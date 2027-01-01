"""SQLite-backed artifact facts for the project library.

成果只记录"当前是什么"：路径、类型、来源、角色与出处。内容就是磁盘上的
那个文件（或附件系统托管的上传原件），不再保留历史版本——改错了直接改回来，
项目自带的版本管理也在。
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import uuid
from urllib.parse import urlsplit, urlunsplit, unquote
from datetime import datetime
from itertools import chain, islice
from pathlib import Path
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import async_sessionmaker

_logger = logging.getLogger(__name__)

from lamtools_core.app.core_db import (
    CoreArtifact,
    CoreArtifactAlias,
    CoreAttachment,
    CoreDbMetadata,
    CoreProject,
)
from lamtools_core.app.sqlite_write import SQLiteWriteCoordinator

from .provenance import compact_provenance
from .registry import ATTACHMENT_PREFIX, WORKSPACE_PREFIX, ArtifactRecord, kind_from_mime

ARTIFACT_PAGE_ROWS = 128
ARTIFACT_PAGE_BYTES = 3 * 1024 * 1024


ELIGIBLE_OUTPUT_KINDS = {"file_change", "image", "memory", "link"}
EXCLUDED_KINDS = {
    "command_output", "file_read", "web_fetch", "web_fetch_content",
    "web_search", "web_search_result", "test_evidence", "verification",
}

_MARKDOWN_LINK_PATH = re.compile(r"\[[^\]\r\n]*\]\(<?([^)>\r\n]+)>?\)")
_INLINE_CODE_PATH = re.compile(r"`([^`\r\n]+)`")
_COMPOSER_FILE_PATH = re.compile(r'@("(?:[^"\\\r\n]|\\.)*")')
_WINDOWS_ABSOLUTE_PATH = re.compile(
    r"(?<![\w])([A-Za-z]:[\\/][^\r\n<>|?*\"]+?\.[A-Za-z0-9]{1,16})"
    r"(?=$|[\s)\]};,，。；])"
)
_LINE_SUFFIX = re.compile(r":\d+(?::\d+)?$")
_BARE_OUTPUT_PATH = re.compile(r"(?<![\w/\\])(?:[\w.\u0080-\uffff-]+[/\\])*[\w.\u0080-\uffff-]+\.[A-Za-z0-9]{1,16}(?=$|[\s,;，。；])")
MAX_FINAL_REFERENCE_CHARS = 128 * 1024
MAX_FINAL_TURN_ARTIFACTS = 128
MAX_FINAL_REFERENCES = 24
MAX_REFERENCE_PROBES = 96
MAX_CONCURRENT_FINAL_FILE_CHECKS = 2
FINAL_FILE_CHECK_TIMEOUT = 0.25


class ArtifactStore:
    """Durable artifact registry sharing Core's runtime SQLite database."""

    def __init__(
        self,
        session_factory: async_sessionmaker,
        write_coordinator: SQLiteWriteCoordinator | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator or SQLiteWriteCoordinator(session_factory)
        self._legacy_import_lock = asyncio.Lock()
        self._final_file_checks: set[asyncio.Task] = set()

    async def migrate_legacy(self, *, project_id: str, work_root: str | Path) -> int:
        root = Path(work_root).resolve()
        marker_key = f"artifact_v2_legacy_migrated:{project_id}"
        manifest_root = root / ".lam" / "artifact"

        def fingerprint():
            try:
                files = sorted(manifest_root.glob("*.json"))
                markers = []
                for file in files:
                    info = file.stat()
                    markers.append((file.name, info.st_size, info.st_mtime_ns))
                return files, json.dumps(markers, ensure_ascii=False, separators=(",", ":"))
            except OSError:
                return None

        async with self._legacy_import_lock:
            scan = await asyncio.to_thread(fingerprint)
            if scan is None:
                return 0  # Neither inaccessible inputs nor a partial scan are completion.
            manifests, identity = scan
            if not manifests:
                return 0  # No migration marker needed when this project has no old inputs.
            async with self.session_factory() as db:
                marker = await db.get(CoreDbMetadata, marker_key)
                if marker is not None and marker.value == identity:
                    return 0

            imported = 0
            pending = False
            for manifest in manifests:
                try:
                    raw = json.loads(await asyncio.to_thread(manifest.read_text, encoding="utf-8"))
                except (OSError, ValueError):
                    pending = True
                    continue
                if not isinstance(raw, dict):
                    pending = True
                    continue
                legacy = ArtifactRecord.from_dict({"artifact_id": manifest.stem, **raw})
                record = await self.register(
                    project_id=project_id, work_root=root, path=legacy.path, kind=legacy.kind,
                    mime_type=legacy.mime_type, name=legacy.name, source=legacy.source,
                    role="input" if legacy.source == "user_upload" else "deliverable",
                    prompt=legacy.prompt, parent_ids=legacy.parent_ids, preferred_id=legacy.artifact_id,
                    deleted=legacy.deleted, provenance={"legacy_manifest": str(manifest)}, reactivate=False,
                )
                await self.add_alias(legacy.artifact_id, record.artifact_id)
                imported += 1

            current = await asyncio.to_thread(fingerprint)
            if not pending and current is not None and current[1] == identity:
                async def mark(db: Any) -> None:
                    existing = await db.get(CoreDbMetadata, marker_key)
                    if existing is None:
                        db.add(CoreDbMetadata(key=marker_key, value=identity, updated_at=datetime.now()))
                    else:
                        existing.value = identity
                        existing.updated_at = datetime.now()

                await self.write_coordinator.run(mark)
            return imported

    async def register(
        self,
        *,
        project_id: str,
        work_root: str | Path,
        path: str,
        kind: str,
        mime_type: str = "",
        name: str = "",
        source: str = "agent_generated",
        role: str = "deliverable",
        prompt: str = "",
        parent_ids: list[str] | None = None,
        preferred_id: str = "",
        deleted: bool = False,
        provenance: dict[str, Any] | None = None,
        reactivate: bool = True,
        transaction: Any = None,
        check_availability: bool = True,
    ) -> ArtifactRecord:
        """登记（或刷新）一份成果：只记"当前是什么"，内容就是路径上的文件。

        同一路径再次登记仍是同一条成果——刷新元信息，默认把软删状态复活；
        不保留任何历史版本。
        """
        def normalize():
            root = Path(work_root).resolve()
            return root, _normalize_path(root, path)

        root, (normalized, canonical_path, _local_path) = await asyncio.to_thread(normalize)
        if not mime_type:
            mime_type = mimetypes.guess_type(name or canonical_path)[0] or ""
        now = datetime.now()
        # Provenance carries the tool metadata it came from. compact_provenance
        # drops inline binary payloads (computer_use screenshots as data URLs)
        # and clamps oversized strings, so one row cannot bloat artifact.list
        # (a 24,454,335-byte reply was observed on 2026-11-26).
        provenance = compact_provenance(dict(provenance or {}))

        async def write(db: Any) -> ArtifactRecord:
            row = (await db.execute(select(CoreArtifact).where(
                CoreArtifact.project_id == project_id,
                CoreArtifact.normalized_path == normalized,
            ))).scalar_one_or_none()
            if row is None:
                row = CoreArtifact(
                    id=preferred_id or uuid.uuid4().hex,
                    project_id=project_id,
                    work_root=str(root),
                    normalized_path=normalized,
                    kind=kind_from_mime(mime_type) if kind == "file_change" else (kind or "file"),
                    mime_type=mime_type,
                    name=name or Path(canonical_path.removeprefix(WORKSPACE_PREFIX)).name,
                    path=canonical_path,
                    source=source,
                    role=role,
                    prompt=prompt,
                    parent_ids_json=list(parent_ids or []),
                    provenance_json=provenance,
                    deleted=deleted,
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                await db.flush()
            else:
                row.kind = kind_from_mime(mime_type) if kind == "file_change" else (kind or row.kind)
                row.mime_type = mime_type or row.mime_type
                row.name = name or row.name
                row.source = source or row.source
                row.role = role or row.role
                row.prompt = prompt or row.prompt
                if reactivate:
                    row.deleted = False
                row.updated_at = now
                if provenance:
                    row.provenance_json = {**dict(row.provenance_json or {}), **provenance}

            for parent_id in list(parent_ids or []):
                parent = await db.get(CoreArtifact, parent_id)
                if parent is not None and row.id not in list(parent.children_ids_json or []):
                    parent.children_ids_json = [*list(parent.children_ids_json or []), row.id]

            row.thread_id = str(provenance.get("thread_id") or row.thread_id or "")
            row.turn_id = str(provenance.get("turn_id") or row.turn_id or "")
            row.item_id = str(provenance.get("item_id") or row.item_id or "")
            row.tool_name = str(provenance.get("tool_name") or row.tool_name or "")
            await db.flush()
            return _artifact_record(row, check_availability=False)

        record = await write(transaction) if transaction is not None else await self.write_coordinator.run(write)
        # A caller recording a durable receipt may need only the committed
        # metadata. It must not consume availability when skipping this probe.
        return await asyncio.to_thread(_refresh_availability, record) if check_availability else record

    async def ingest_run_item(
        self,
        item: Any,
        *,
        project_id: str = "",
        work_root: str | Path,
    ) -> Any:
        item_kind = str(getattr(item, "kind", "") or "")
        if item_kind == "message":
            return await self._ingest_final_message_paths(
                item,
                project_id=project_id,
                work_root=work_root,
            )
        if item_kind != "tool_result":
            return item
        if not project_id:
            async with self.session_factory() as db:
                project = (await db.execute(select(CoreProject).where(
                    CoreProject.work_root == str(Path(work_root).resolve())
                ))).scalar_one_or_none()
                project_id = str(project.id) if project is not None else ""
        if not project_id:
            return item
        tool_name = str(getattr(item, "payload", {}).get("tool_name") or "")
        canonical: list[dict[str, Any]] = []
        for raw in list(getattr(item, "artifacts", []) or []):
            if not isinstance(raw, dict):
                continue
            kind = str(raw.get("kind") or "")
            if kind in EXCLUDED_KINDS or kind not in ELIGIBLE_OUTPUT_KINDS:
                canonical.append(raw)
                continue
            metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
            path = str(raw.get("uri") or raw.get("path") or metadata.get("path") or "")
            if not path:
                canonical.append(raw)
                continue
            if not Path(path).is_absolute() and not _web_link(path) and _workspace_candidate(Path(work_root).resolve(), path) is None:
                # An approved out-of-workspace file is not a project artifact:
                # the library only means something inside the project.  Keep the
                # tool's own entry (the file card still renders) instead of
                # failing the turn.
                _logger.info("[artifact] skipped out-of-workspace path %s", path)
                canonical.append(raw)
                continue
            record = await self.register(
                project_id=project_id,
                work_root=work_root,
                path=path,
                kind=kind,
                mime_type=str(metadata.get("mime_type") or ""),
                name=Path(path).name,
                source=str(raw.get("source") or "agent_generated"),
                role=str(raw.get("role") or metadata.get("role") or "deliverable"),
                prompt=str(metadata.get("prompt") or ""),
                parent_ids=[str(value) for value in (raw.get("parent_ids") or metadata.get("parent_ids") or [])],
                provenance={
                    "event_id": str(getattr(item, "event_id", "") or ""),
                    "thread_id": str(getattr(item, "thread_id", "") or ""),
                    "turn_id": str(getattr(item, "turn_id", "") or ""),
                    "item_id": str(getattr(item, "item_id", "") or ""),
                    "tool_name": tool_name,
                    "tool_metadata": metadata,
                },
            )
            projected = {k: v for k, v in raw.items() if k != "content"}
            historical_id = str(raw.get("artifact_id") or raw.get("id") or "")
            if historical_id and historical_id != record.artifact_id:
                await self.add_alias(historical_id, record.artifact_id)
            projected["artifact_id"] = record.artifact_id
            projected["path"] = record.path
            canonical.append(projected)
        item.artifacts = canonical
        return item

    async def _ingest_final_message_paths(
        self,
        item: Any,
        *,
        project_id: str,
        work_root: str | Path,
    ) -> Any:
        """Report confirmed outputs and textual references without writing to Library."""
        payload = getattr(item, "payload", {})
        metadata = getattr(item, "metadata", {})
        if (
            getattr(item, "status", "") != "completed"
            or not isinstance(payload, dict)
            or str(payload.get("type") or "") != "agentMessage"
            or payload.get("sub_agent_terminal") is True
            or (isinstance(metadata, dict) and isinstance(metadata.get("sub_agent"), dict))
        ):
            return item
        content = str(payload.get("content") or "").strip()
        if not content:
            return item
        if len(content) > MAX_FINAL_REFERENCE_CHARS:
            half = MAX_FINAL_REFERENCE_CHARS // 2
            content = content[:half] + "\n" + content[-half:]

        root = Path(os.path.abspath(work_root))
        checks = self._queue_final_file_checks(root, content)
        model = CoreArtifact
        thread_id = str(getattr(item, "thread_id", "") or "")
        turn_id = str(getattr(item, "turn_id", "") or "")
        canonical = list(getattr(item, "artifacts", []) or [])
        known = {str(a.get("artifact_id") or "") for a in canonical if isinstance(a, dict)}
        keys = {
            _reference_key(str(value))
            for card in canonical if isinstance(card, dict)
            for value in (card.get("path"), card.get("uri")) if value
        }
        records = []
        async with self.session_factory() as db:
            if not project_id:
                project_id = str((await db.execute(select(CoreProject.id).where(
                    CoreProject.work_root == str(root)
                ))).scalar_one_or_none() or "")
            if project_id and thread_id and turn_id:
                records = (await db.execute(
                    select(model.id, model.kind, model.name, model.path, model.mime_type, model.role, model.source)
                    .where(
                        model.project_id == project_id, model.thread_id == thread_id,
                        model.turn_id == turn_id, model.deleted.is_(False),
                    ).order_by(model.created_at, model.id).limit(MAX_FINAL_TURN_ARTIFACTS)
                )).all()
        for record in records:
            if record.id in known:
                continue
            key = _reference_key(record.path)
            if key in keys:
                continue
            canonical.append({
                "artifact_id": record.id, "kind": record.kind, "name": record.name,
                "path": record.path, "uri": record.path, "mime_type": record.mime_type,
                "role": record.role, "source": record.source,
                "metadata": {"path": record.path, "mime_type": record.mime_type},
            })
            known.add(record.id)
            keys.add(key)

        file_refs = []
        if checks is not None:
            try:
                file_refs = await asyncio.wait_for(asyncio.shield(checks), timeout=FINAL_FILE_CHECK_TIMEOUT)
            except (TimeoutError, OSError, ValueError, RuntimeError):
                pass  # Inaccessible storage must not hold the completed answer.
        link_refs = [
            ("url:" + url, url, url, urlsplit(url).hostname or url, "", "link")
            for url in _output_links(content)[:MAX_FINAL_REFERENCES]
        ]
        references = [*file_refs, *link_refs]
        hidden = set()
        if references and project_id:
            async with self.session_factory() as db:
                hidden = set((await db.execute(
                    select(model.normalized_path).where(
                        model.project_id == project_id, model.deleted.is_(True),
                        model.normalized_path.in_([entry[0] for entry in references]),
                    )
                )).scalars())
        for normalized, path, uri, name, mime_type, kind in references:
            key = _reference_key(path)
            if key in keys or _reference_key(uri) in keys or normalized in hidden:
                continue
            canonical.append({
                "kind": kind, "name": name, "path": path, "uri": uri, "mime_type": mime_type,
                "role": "reference", "source": "agent_reference",
                "metadata": {"path": path, "mime_type": mime_type, "reference_only": True},
            })
            keys.update({key, _reference_key(uri)})
        item.artifacts = canonical
        return item

    def _queue_final_file_checks(self, root: Path, content: str) -> asyncio.Task | None:
        if "." not in content or len(self._final_file_checks) >= MAX_CONCURRENT_FINAL_FILE_CHECKS:
            return None
        task = asyncio.create_task(asyncio.to_thread(_final_file_references, root, content))
        self._final_file_checks.add(task)

        def release(done: asyncio.Task) -> None:
            self._final_file_checks.discard(done)
            if not done.cancelled():
                done.exception()

        task.add_done_callback(release)
        return task

    async def get(self, artifact_id_or_alias: str, *, check_availability: bool = True) -> ArtifactRecord | None:
        async with self.session_factory() as db:
            row = await db.get(CoreArtifact, artifact_id_or_alias)
            if row is None:
                alias = await db.get(CoreArtifactAlias, artifact_id_or_alias)
                row = await db.get(CoreArtifact, alias.artifact_id) if alias is not None else None
        return await asyncio.to_thread(_artifact_record, row, check_availability=check_availability) if row is not None else None

    async def list(self, project_id: str, *, include_deleted: bool = False) -> list[ArtifactRecord]:
        async with self.session_factory() as db:
            query = select(CoreArtifact).where(CoreArtifact.project_id == project_id)
            if not include_deleted:
                query = query.where(CoreArtifact.deleted.is_(False))
            rows = list((await db.execute(query.order_by(CoreArtifact.created_at, CoreArtifact.id))).scalars())
        return await asyncio.to_thread(_artifact_records, rows)

    async def reference_candidates(self, project_id: str) -> list[tuple[str, str]]:
        """Read just the indexed path and display name; the caller probes matches."""
        async with self.session_factory() as db:
            query = select(CoreArtifact.path, CoreArtifact.name).where(
                CoreArtifact.project_id == project_id, CoreArtifact.deleted.is_(False),
            ).order_by(CoreArtifact.created_at, CoreArtifact.id)
            return [(path, name) for path, name in (await db.execute(query)).all()]

    async def list_all(self, *, include_deleted: bool = False) -> list[ArtifactRecord]:
        # user:“库本身的全局与项目划分也仅是一个文件划分”+(库是全局的：一次列出所有项目的资料，
        # 项目只是条目的归属；不再要求先选中项目才能看到库)。
        async with self.session_factory() as db:
            query = select(CoreArtifact)
            if not include_deleted:
                query = query.where(CoreArtifact.deleted.is_(False))
            rows = list((await db.execute(query.order_by(CoreArtifact.created_at, CoreArtifact.id))).scalars())
        return await asyncio.to_thread(_artifact_records, rows)

    async def list_page(
        self, project_id: str | None, *, include_deleted: bool = False, cursor: str = "",
    ) -> dict[str, Any]:
        # user:“检修”+(资料库按稳定位置续读，同时限制每条响应的 UTF-8 字节数)。
        query = select(CoreArtifact)
        if project_id is not None:
            query = query.where(CoreArtifact.project_id == project_id)
        if not include_deleted:
            query = query.where(CoreArtifact.deleted.is_(False))
        if cursor:
            try:
                created_at, artifact_id = cursor.split("|", 1)
                after = datetime.fromisoformat(created_at)
                if not artifact_id or len(artifact_id) > 64 or after.tzinfo is not None:
                    raise ValueError
            except ValueError:
                raise ValueError("Invalid artifact list cursor") from None
            query = query.where(tuple_(CoreArtifact.created_at, CoreArtifact.id) > (after, artifact_id))
        query = query.order_by(CoreArtifact.created_at, CoreArtifact.id).limit(ARTIFACT_PAGE_ROWS + 1)
        async with self.session_factory() as db:
            rows = list((await db.execute(query)).scalars())

        # Availability probes can touch slow/offline volumes. Render the page
        # after the database session closes, without blocking Core's loop.
        return await asyncio.to_thread(_artifact_page_payload, rows)

    async def resolve_project_id(self, work_root: str | Path) -> str:
        """按工作根定位项目；当前运行时没有对应项目就返回空串。"""
        async with self.session_factory() as db:
            project = (await db.execute(select(CoreProject).where(
                CoreProject.work_root == str(Path(work_root).resolve())
            ))).scalar_one_or_none()
            return str(project.id) if project is not None else ""

    async def content_path(self, artifact_id: str) -> Path | None:
        """成果当前内容的落点；文件不在了就返回 ``None``。"""
        record = await self.get(artifact_id)
        if record is None:
            return None
        return await self.current_content_path(record)

    async def current_content_path(self, record: ArtifactRecord) -> Path | None:
        """把成果的路径解析到磁盘上的当前文件（工作区文件或上传原件）。"""
        path = str(record.path or "")
        if path.startswith(ATTACHMENT_PREFIX):
            attachment_id = path[len(ATTACHMENT_PREFIX):].strip()
            async with self.session_factory() as db:
                row = await db.get(CoreAttachment, attachment_id)
            if row is None:
                return None
            return await asyncio.to_thread(_existing_content_path, Path(row.storage_path))
        return await asyncio.to_thread(_resolve_artifact_content, record.work_root, path)

    async def set_favorite(self, artifact_id: str, favorite: bool) -> ArtifactRecord:
        """资料库里的收藏标记；只改这一个字段，不动 updated_at（整理不等于修改）。"""
        async def write(db: Any) -> ArtifactRecord:
            row = await db.get(CoreArtifact, artifact_id)
            if row is None:
                raise LookupError(f"Artifact not found: {artifact_id}")
            row.favorite = bool(favorite)
            return _artifact_record(row, check_availability=False)
        record = await self.write_coordinator.run(write)
        return await asyncio.to_thread(_refresh_availability, record)

    async def set_tags(self, artifact_id: str, tags: list[str]) -> ArtifactRecord:
        """资料库的标签：自由字符串，规范成小写去重，最多 12 个，单个不超过 32 字。"""
        cleaned = _clean_artifact_tags(tags)

        async def write(db: Any) -> ArtifactRecord:
            row = await db.get(CoreArtifact, artifact_id)
            if row is None:
                raise LookupError(f"Artifact not found: {artifact_id}")
            row.tags_json = cleaned
            return _artifact_record(row, check_availability=False)

        record = await self.write_coordinator.run(write)
        return await asyncio.to_thread(_refresh_availability, record)

    async def set_usage(self, artifact_id: str, usage: dict[str, Any]) -> ArtifactRecord:
        """素材的用法三行：从哪进、依赖什么、最小片段；空对象表示清空。

        user:“素材必须自带用法”+(没有 entry 的素材，取用会退化成重新读源码)。
        """
        cleaned = _clean_artifact_usage(usage)

        async def write(db: Any) -> ArtifactRecord:
            row = await db.get(CoreArtifact, artifact_id)
            if row is None:
                raise LookupError(f"Artifact not found: {artifact_id}")
            row.usage_json = cleaned
            return _artifact_record(row, check_availability=False)

        record = await self.write_coordinator.run(write)
        return await asyncio.to_thread(_refresh_availability, record)

    async def record_use(self, artifact_ids: list[str], *, used_in: str) -> list[ArtifactRecord]:
        """一次取用落痕：次数 +1，记下时间与位置；同一位置只保留最近一次。

        user:“用完没有痕迹”+(代码落地之后回写，人才看得出哪个素材真被用过、用在哪)。
        """
        where = " ".join(str(used_in or "").split()).strip()[:512]
        if not where:
            raise ValueError("used_in is required")
        stamp = datetime.now()

        async def write(db: Any) -> list[ArtifactRecord]:
            updated: list[ArtifactRecord] = []
            for artifact_id in artifact_ids:
                row = await db.get(CoreArtifact, artifact_id)
                if row is None:
                    alias = await db.get(CoreArtifactAlias, artifact_id)
                    row = await db.get(CoreArtifact, alias.artifact_id) if alias is not None else None
                if row is None:
                    raise LookupError(f"Artifact not found: {artifact_id}")
                history = [
                    item for item in _clean_used_in(row.used_in_json)
                    if item["where"] != where
                ]
                history.insert(0, {"at": stamp.isoformat(timespec="seconds"), "where": where})
                row.used_in_json = history[:20]
                row.usage_count = int(row.usage_count or 0) + 1
                row.last_used_at = stamp
                updated.append(_artifact_record(row, check_availability=False))
            return updated

        records = await self.write_coordinator.run(write)
        return await asyncio.to_thread(lambda: [_refresh_availability(record) for record in records])

    async def set_rating(self, artifact_id: str, rating: int) -> ArtifactRecord:
        """评分 0 到 5，0 表示未评。"""
        value = max(0, min(5, int(rating)))

        async def write(db: Any) -> ArtifactRecord:
            row = await db.get(CoreArtifact, artifact_id)
            if row is None:
                raise LookupError(f"Artifact not found: {artifact_id}")
            row.rating = value
            return _artifact_record(row, check_availability=False)

        record = await self.write_coordinator.run(write)
        return await asyncio.to_thread(_refresh_availability, record)

    async def set_folder(self, artifact_id: str, folder: str) -> ArtifactRecord:
        """把一个成果归到资料库的某一层（空串 = 取消归档）。"""
        cleaned = _clean_artifact_folder(folder)
        async def write(db: Any) -> ArtifactRecord:
            row = await db.get(CoreArtifact, artifact_id)
            if row is None:
                raise LookupError(f"Artifact not found: {artifact_id}")
            row.folder = cleaned
            return _artifact_record(row, check_availability=False)
        record = await self.write_coordinator.run(write)
        return await asyncio.to_thread(_refresh_availability, record)

    async def upload(
        self,
        *,
        project_id: str,
        work_root: str | Path,
        name: str,
        content: bytes,
        mime_type: str = "",
        folder: str = "",
        role: str = "input",
    ) -> ArtifactRecord:
        """用户从资料库放进来的文件。

        落在「资料/」下（真实文件，助手能直接读，和方案同一套语义），并登记成
        一份 source=user_upload 的成果；重名自动改名，不覆盖既有文件。
        """
        safe_name = _safe_upload_name(name)
        cleaned = _clean_artifact_folder(folder)
        prefix = f"{UPLOAD_DIRNAME}/{cleaned}/" if cleaned else f"{UPLOAD_DIRNAME}/"
        # The actual file write can be slow (large upload, removable or network
        # storage). Keep it off the Core loop and reserve names exclusively.
        root, target = await asyncio.to_thread(
            _write_new_upload, work_root, f"{prefix}{safe_name}", content,
        )
        relative = target.relative_to(root).as_posix()
        record = await self.register(
            project_id=project_id,
            work_root=root,
            path=f"{WORKSPACE_PREFIX}{relative}",
            kind=kind_from_mime(mime_type or safe_name),
            mime_type=mime_type,
            name=target.name,
            source="user_upload",
            role=role,
        )
        return await self.set_folder(record.artifact_id, cleaned) if cleaned else record

    async def stats(self, project_id: str) -> dict[str, int]:
        """资料库的占用：成果条数，以及各成果当前文件的字节合计。"""
        return await self._stats_for(project_id)

    async def stats_all(self) -> dict[str, int]:
        """Global library statistics."""
        return await self._stats_for(None)

    async def _stats_for(self, project_id: str | None) -> dict[str, int]:
        # Stats need only the paths, not full provenance or another round
        # of availability probes. Resolve legacy attachment references while
        # the database session is available, then batch filesystem work.
        query = select(CoreArtifact.work_root, CoreArtifact.path).where(CoreArtifact.deleted.is_(False))
        if project_id is not None:
            query = query.where(CoreArtifact.project_id == project_id)
        async with self.session_factory() as db:
            rows = (await db.execute(query)).all()
            candidates: list[tuple[str, str] | Path] = []
            for root, path in rows:
                path = str(path or "")
                if path.startswith(ATTACHMENT_PREFIX):
                    attachment = await db.get(CoreAttachment, path[len(ATTACHMENT_PREFIX):].strip())
                    if attachment is not None:
                        candidates.append(Path(attachment.storage_path))
                else:
                    candidates.append((root, path))
        total = await asyncio.to_thread(_sum_current_artifact_sizes, candidates)
        return {"count": len(rows), "bytes": int(total)}

    async def soft_remove(
        self,
        artifact_ids: list[str],
        *,
        deleted: bool = True,
        project_id: str = "",
    ) -> int:
        async def write(db: Any) -> int:
            changed = 0
            for artifact_id in artifact_ids:
                row = await db.get(CoreArtifact, artifact_id)
                if row is None:
                    alias = await db.get(CoreArtifactAlias, artifact_id)
                    row = await db.get(CoreArtifact, alias.artifact_id) if alias is not None else None
                if (
                    row is not None
                    and (not project_id or row.project_id == project_id)
                    and bool(row.deleted) != deleted
                ):
                    row.deleted = deleted
                    row.updated_at = datetime.now()
                    changed += 1
            return changed
        return await self.write_coordinator.run(write)

    async def add_alias(self, alias: str, artifact_id: str) -> None:
        if not alias:
            return
        async def write(db: Any) -> None:
            if await db.get(CoreArtifactAlias, alias) is None:
                db.add(CoreArtifactAlias(alias=alias, artifact_id=artifact_id))
        await self.write_coordinator.run(write)


def _workspace_candidate(work_root: Path, value: str) -> Path | None:
    """Resolve a stored path against the project root, or ``None`` when it lands outside.

    Tool results name files relative to the workspace, but for a file the
    operator allowed outside it (``relative_workspace_uri`` falls back to an
    absolute path) the name is absolute.  Artifact records only mean something
    inside the project, so callers that ingest run items skip those instead
    of failing the turn that produced them.
    """

    rel = str(value or "").strip().removeprefix(WORKSPACE_PREFIX).replace("\\", "/")
    if not rel:
        return None
    candidate = Path(rel)
    if candidate.is_absolute():
        candidate = candidate.resolve()
    else:
        candidate = (work_root / candidate).resolve()
    try:
        candidate.relative_to(work_root)
    except ValueError:
        return None
    return candidate


def _normalize_path(work_root: Path, value: str) -> tuple[str, str, Path | None]:
    raw = str(value or "").strip()
    if raw.startswith(ATTACHMENT_PREFIX):
        attachment_id = raw.removeprefix(ATTACHMENT_PREFIX).strip()
        return f"attachment:{attachment_id}", f"{ATTACHMENT_PREFIX}{attachment_id}", None
    # user:“自动检验输出的 绝对地址和项目相对地址”+(绝对路径可指向项目外的真实文件)。
    url = _web_link(raw)
    if url:
        return "url:" + url, url, None
    if Path(raw).is_absolute():
        candidate = Path(raw).resolve()
        try:
            candidate.relative_to(work_root)
        except ValueError:
            return "absolute:" + os.path.normcase(str(candidate)), candidate.as_posix(), candidate
    candidate = _workspace_candidate(work_root, raw)
    if candidate is None:
        raise ValueError("Artifact path escapes project")
    normalized_rel = candidate.relative_to(work_root).as_posix()
    return f"workspace:{normalized_rel.casefold()}", f"{WORKSPACE_PREFIX}{normalized_rel}", candidate


def _safe_workspace_path(root: Path, relative: str) -> Path:
    candidate = (root.resolve() / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError("Artifact path escapes project") from exc
    return candidate


#: 用户从资料库放进来的文件所在目录（项目根下，和「方案/」同一层语义）。
UPLOAD_DIRNAME = "资料"


def _clean_artifact_tags(values: list[str]) -> list[str]:
    """标签规范化：去空白、转小写、去重、限量；空串直接丢掉。"""
    result: list[str] = []
    seen: set[str] = set()
    for raw in values or []:
        text = " ".join(str(raw).split()).strip().lower()
        if not text:
            continue
        text = text[:32]
        if text in seen:
            continue
        seen.add(text)
        result.append(text)
        if len(result) >= 12:
            break
    return result


#: 用法三行只有这三键，别的一律不落库。
USAGE_FIELDS = ("entry", "requires", "example")


def _clean_artifact_usage(value: Any) -> dict[str, str]:
    """用法规范化：只留 entry / requires / example，去空白、丢空串、限量。"""
    if not isinstance(value, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key in USAGE_FIELDS:
        text = str(value.get(key) or "").strip()
        if text:
            cleaned[key] = text[:2000]
    return cleaned


def _clean_used_in(value: Any) -> list[dict[str, str]]:
    """使用位置列表：只留 {at, where}，丢掉没有位置的行。"""
    if not isinstance(value, list):
        return []
    result: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        where = str(item.get("where") or "").strip()
        if not where:
            continue
        result.append({"at": str(item.get("at") or ""), "where": where})
    return result


def _clean_artifact_folder(value: str) -> str:
    """资料库的归档层级：相对路径，逐段校验，拒绝越界。"""
    raw = str(value or "").strip().replace("\\", "/").strip("/")
    if not raw:
        return ""
    segments = [segment.strip() for segment in raw.split("/") if segment.strip()]
    if any(segment in {".", ".."} for segment in segments):
        raise ValueError("folder must not contain '..'")
    return "/".join(segments)


def _safe_upload_name(value: str) -> str:
    name = Path(str(value or "").strip()).name.strip()
    if not name or name in {".", ".."}:
        raise ValueError("upload name is required")
    if os.name == "nt":
        # A phone can upload names that are valid on Android but cannot be
        # created in a Windows project. Keep hidden files (e.g. .env) intact.
        from lamtools_core.attachment.files import portable_basename
        return portable_basename(name)
    return name


def _write_new_upload(work_root: str | Path, relative: str, content: bytes) -> tuple[Path, Path]:
    """Write a new workspace file, never truncate a competing writer's file."""
    root = Path(work_root).resolve()
    requested = Path(relative)
    parent = _safe_workspace_path(root, str(requested.parent))
    parent.mkdir(parents=True, exist_ok=True)
    first = parent / requested.name
    for index in range(1, 1000):
        # Resolve the directory, not the possibly open competing file.
        # Exclusive create also refuses existing links at the destination.
        candidate = first if index == 1 else parent / f"{first.stem} ({index}){first.suffix}"
        if candidate.exists():
            continue
        try:
            handle = candidate.open("xb")
        except FileExistsError:
            # The name may have been claimed after the existence check.
            continue
        with handle:
            handle.write(content)
        return root, candidate
    raise ValueError("too many files with the same name")


def _artifact_list_item_bytes(item: dict[str, Any]) -> int:
    # Same encoding as the app-server sender, plus the list separator.
    return len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1


def _fit_large_artifact_list_item(item: dict[str, Any]) -> tuple[dict[str, Any], int]:
    optional = ("tags", "usage", "used_in", "parent_ids", "children_ids", "provenance", "prompt")
    fitted = {
        key: value[:32_768] if isinstance(value, str) else value
        for key, value in item.items()
        if key not in optional
    }
    size = _artifact_list_item_bytes(fitted)
    for key in optional:
        candidate = {**fitted, key: item[key]}
        candidate_size = _artifact_list_item_bytes(candidate)
        if candidate_size <= ARTIFACT_PAGE_BYTES:
            fitted, size = candidate, candidate_size
    return fitted, size


def _existing_content_path(candidate: Path) -> Path | None:
    return candidate if candidate.is_file() else None


def _resolve_artifact_content(work_root: str, path: str) -> Path | None:
    if path.startswith(WORKSPACE_PREFIX):
        relative = path[len(WORKSPACE_PREFIX):]
        try:
            candidate = _safe_workspace_path(Path(work_root), relative)
        except ValueError:
            return None
    elif Path(path).is_absolute():
        candidate = Path(path).resolve()
    else:
        return None
    return _existing_content_path(candidate)


def _sum_current_artifact_sizes(candidates: list[tuple[str, str] | Path]) -> int:
    total = 0
    for entry in candidates:
        path = _existing_content_path(entry) if isinstance(entry, Path) else _resolve_artifact_content(*entry)
        if path is not None:
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def _artifact_records(rows: list[CoreArtifact]) -> list[ArtifactRecord]:
    return [_artifact_record(row) for row in rows]


def _artifact_page_payload(rows: list[CoreArtifact]) -> dict[str, Any]:
    artifacts = []
    remaining_bytes = ARTIFACT_PAGE_BYTES
    for row in rows[:ARTIFACT_PAGE_ROWS]:
        record = _artifact_record(row)
        item = record.to_dict(list_view=True)
        size = _artifact_list_item_bytes(item)
        if size > ARTIFACT_PAGE_BYTES:
            # One legacy record can exceed a whole page. Keep its list identity and
            # path operable. The detail endpoint retains the original metadata.
            item, size = _fit_large_artifact_list_item(item)
        if size > remaining_bytes:
            break
        artifacts.append(item)
        remaining_bytes -= size

    payload: dict[str, Any] = {"artifacts": artifacts}
    if len(artifacts) < len(rows):
        last = rows[len(artifacts) - 1]
        payload["next_cursor"] = f"{last.created_at.isoformat()}|{last.id}"
    return payload


def _artifact_record(row: CoreArtifact, *, check_availability: bool = True) -> ArtifactRecord:
    return ArtifactRecord(
        artifact_id=row.id,
        kind=row.kind,
        mime_type=row.mime_type,
        name=row.name,
        path=row.path,
        source=row.source,
        prompt=row.prompt,
        parent_ids=list(row.parent_ids_json or []),
        children_ids=list(row.children_ids_json or []),
        created_at=row.created_at.isoformat(),
        deleted=bool(row.deleted),
        role=row.role,
        project_id=row.project_id,
        work_root=row.work_root,
        thread_id=row.thread_id,
        turn_id=row.turn_id,
        item_id=row.item_id,
        tool_name=row.tool_name,
        provenance=dict(row.provenance_json or {}),
        availability="available" if not check_availability or _content_exists(row) else "missing",
        favorite=bool(row.favorite),
        folder=row.folder or "",
        tags=[str(item) for item in (row.tags_json or [])],
        rating=int(row.rating or 0),
        usage=_clean_artifact_usage(row.usage_json),
        usage_count=int(row.usage_count or 0),
        last_used_at=row.last_used_at.isoformat() if row.last_used_at else "",
        used_in=_clean_used_in(row.used_in_json),
        updated_at=row.updated_at.isoformat() if row.updated_at else row.created_at.isoformat(),
    )


def _refresh_availability(record: ArtifactRecord) -> ArtifactRecord:
    # Availability is live filesystem state, not part of the SQLite mutation.
    record.availability = "available" if _content_exists(record) else "missing"
    return record


def _content_exists(row: CoreArtifact | ArtifactRecord) -> bool:
    """工作区成果看文件在不在；附件与别的形态交给读取时判定。"""
    path = str(row.path or "")
    if Path(path).is_absolute():
        return Path(path).is_file()
    if not path.startswith(WORKSPACE_PREFIX):
        return True
    try:
        return _safe_workspace_path(Path(row.work_root), path[len(WORKSPACE_PREFIX):]).is_file()
    except (OSError, ValueError):
        return False


__all__ = ["ArtifactStore", "ELIGIBLE_OUTPUT_KINDS", "EXCLUDED_KINDS"]


def _reference_key(path: str) -> str:
    if path.startswith(("http://", "https://")):
        return path  # URL paths are case-sensitive even when the host is not.
    return os.path.normcase(path.removeprefix(WORKSPACE_PREFIX)).replace("\\", "/")


def _composer_file_references(content: str):
    """Decode the same quoted path syntax emitted by the composer."""
    for match in _COMPOSER_FILE_PATH.finditer(content):
        try:
            value = json.loads(match.group(1))
        except ValueError:
            continue
        if isinstance(value, str) and Path(value).is_absolute():
            yield value


def _final_file_references(work_root: Path, content: str) -> list[tuple[str, str, str, str, str, str]]:
    """Verify a bounded set of explicit references in a worker, without reading bytes."""
    raw_candidates = chain(
        _composer_file_references(content),
        (match.group(1) for match in _MARKDOWN_LINK_PATH.finditer(content)),
        (match.group(1) for match in _INLINE_CODE_PATH.finditer(content)),
        (match.group(1) for match in _WINDOWS_ABSOLUTE_PATH.finditer(content)),
        (line.strip().removeprefix("- ").strip('"') for line in content.splitlines()
         if line and len(line) <= 2048 and "." in line),
        (match.group(0) for match in _BARE_OUTPUT_PATH.finditer(content)),
    )
    root = work_root.resolve()
    resolved = []
    seen = set()
    for raw in islice(raw_candidates, MAX_REFERENCE_PROBES):
        value = str(raw).strip().strip("<>\"'").rstrip(".,;，。；")
        if not value or len(value) > 2048 or value.startswith(("http://", "https://", "data:", "attachment://")):
            continue
        decoded = unquote(value.removeprefix(WORKSPACE_PREFIX))
        if os.name == "nt" and (decoded.startswith(("\\\\", "//"))):
            continue  # A chat reference must not initiate access to a UNC host.
        path = Path(decoded)
        try:
            if not path.is_absolute() and any(part == ".." for part in path.parts):
                continue
            candidate = (root / path).resolve() if not path.is_absolute() else path.resolve()
            if not candidate.is_file() and _LINE_SUFFIX.search(str(candidate)):
                candidate = Path(_LINE_SUFFIX.sub("", str(candidate))).resolve()
            if not candidate.is_file():
                continue
            try:
                relative = candidate.relative_to(root).as_posix()
                normalized, canonical = "workspace:" + relative.casefold(), WORKSPACE_PREFIX + relative
            except ValueError:
                # A relative path that escapes through a symlink is not an
                # explicit absolute reference from the message.
                if not path.is_absolute():
                    continue
                relative = candidate.as_posix()
                normalized, canonical = "absolute:" + os.path.normcase(str(candidate)), relative
        except (OSError, ValueError, RuntimeError):
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        mime = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        resolved.append((normalized, canonical, relative, candidate.name, mime, "file_change"))
        if len(resolved) >= MAX_FINAL_REFERENCES:
            break
    return resolved

# user:“无论带不带https的链接”+(识别域名并补齐协议，不把普通文件名当成链接，也不访问外网)。
_WEB_TLDS = "[a-z]{2,63}|xn--[a-z0-9-]{2,59}"
_FILE_SUFFIXES = set("md txt pdf png jpg jpeg gif svg webp bmp avif heic csv tsv xls xlsx doc docx ppt pptx zip tar gz json jsonc yaml yml toml xml ini cfg log ts tsx js jsx py rs vue css html htm exe dll ps1 bat cmd sh sql".split())
_WEB_HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:" + _WEB_TLDS + r")(?::\d+)?(?:[/#?]|$)", re.I)
_WEB_SCAN = re.compile(r"(?<![\w/@:\\.-])(?:https?://|//)?(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:" + _WEB_TLDS + r")(?::\d+)?(?:[/#?][^\s<>\"'，。；！？]*)?", re.I)

def _web_link(value: str) -> str | None:
    raw = value.strip().rstrip(".,;，。；")
    explicit = raw.lower().startswith(("http://", "https://"))
    if not raw or re.search(r"[\s\\]", raw) or (not explicit and not _WEB_HOST.match(raw.removeprefix("//"))):
        return None
    if not explicit and re.split(r"[/:?#]", raw.removeprefix("//"))[0].rsplit(".", 1)[-1].lower() in _FILE_SUFFIXES:
        return None
    try:
        parts = urlsplit(raw if explicit else "https://" + raw.removeprefix("//"))
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            return None
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, parts.fragment))
    except ValueError:
        return None

def _output_links(content: str) -> list[str]:
    values = [match.group(1) for match in _MARKDOWN_LINK_PATH.finditer(content)] + [match.group(0) for match in _WEB_SCAN.finditer(content)]
    return list(dict.fromkeys(url for value in values if (url := _web_link(value.rstrip(")]")))))
