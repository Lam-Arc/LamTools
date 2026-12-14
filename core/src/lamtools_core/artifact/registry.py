"""Artifact registry: per-id JSON manifests under ``{work_root}/.lam/artifact/``.

每个 artifact 一个 manifest（``.lam/artifact/<id>.json``），记录类型、来源
（agent 生成 / 用户上传）、生成 prompt、父子引用（参考图 → 生成图）与软删
墓碑。删除只标记 ``deleted``，保留 manifest（id 不清理、父子关系引用保留）。

path 用协议区分产物位置：
- ``workspace://<相对 work_root 的 posix 路径>`` — work_root 内文件（如生图产物）
- ``attachment://<attachment_id>`` — 附件系统托管的上传文件
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .provenance import compact_provenance, list_view_provenance

WORKSPACE_PREFIX = "workspace://"
ATTACHMENT_PREFIX = "attachment://"

_DOCUMENT_MIME_HINTS = (
    "application/vnd.openxmlformats-officedocument",
    "application/msword",
    "application/vnd.ms-excel",
    "application/json",
    "text/",
    "application/octet-stream",
)


def kind_from_mime(mime_type: str) -> str:
    """Map a MIME type to the artifact kind used by the UI/panel."""
    mime = (mime_type or "").lower()
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime.endswith("pdf") or mime == "application/pdf":
        return "pdf"
    if mime.startswith(_DOCUMENT_MIME_HINTS):
        return "document"
    return "file"


@dataclass
class ArtifactRecord:
    artifact_id: str
    kind: str
    mime_type: str
    name: str
    path: str
    source: str  # agent_generated | user_upload
    prompt: str = ""
    parent_ids: list[str] = field(default_factory=list)
    children_ids: list[str] = field(default_factory=list)
    created_at: str = ""
    deleted: bool = False
    role: str = "deliverable"
    project_id: str = ""
    work_root: str = ""
    thread_id: str = ""
    turn_id: str = ""
    item_id: str = ""
    tool_name: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)
    availability: str = "available"
    # 资料库的用户状态与列表展示需要的最小字段。
    favorite: bool = False
    folder: str = ""
    # user:“让库能打 tag 和评分”+(检索键与质量评价，和收藏各自独立)。
    tags: list[str] = field(default_factory=list)
    rating: int = 0
    # user:“素材必须自带用法”“用完没有痕迹”+(用法跟着素材走；取用痕迹单独记，不另存一张表)。
    usage: dict[str, str] = field(default_factory=dict)
    usage_count: int = 0
    last_used_at: str = ""
    used_in: list[dict[str, str]] = field(default_factory=list)
    updated_at: str = ""

    def to_dict(self, *, list_view: bool = False) -> dict[str, Any]:
        """Serialize the record.

        ``list_view`` compacts provenance for list replies: legacy rows still
        carry inline image data URLs that were copied before the write side
        started compacting, and a 4.7 k-entry library then produced a 24 MB
        ``artifact.list`` message — past the 4 MiB app-server cap.  Callers that
        need the stored provenance verbatim (single-record reads) keep the
        default.
        """
        data = asdict(self)
        if list_view:
            data["provenance"] = list_view_provenance(data.get("provenance"))
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ArtifactRecord":
        data = dict(data)
        artifact_id = str(data.pop("artifact_id", ""))
        return cls(
            artifact_id=artifact_id,
            kind=str(data.get("kind") or "file"),
            mime_type=str(data.get("mime_type") or ""),
            name=str(data.get("name") or ""),
            path=str(data.get("path") or ""),
            source=str(data.get("source") or "user_upload"),
            prompt=str(data.get("prompt") or ""),
            parent_ids=[str(i) for i in data.get("parent_ids") or []],
            children_ids=[str(i) for i in data.get("children_ids") or []],
            created_at=str(data.get("created_at") or ""),
            deleted=bool(data.get("deleted")),
            role=str(data.get("role") or ("input" if data.get("source") == "user_upload" else "deliverable")),
            project_id=str(data.get("project_id") or ""),
            work_root=str(data.get("work_root") or ""),
            thread_id=str(data.get("thread_id") or ""),
            turn_id=str(data.get("turn_id") or ""),
            item_id=str(data.get("item_id") or ""),
            tool_name=str(data.get("tool_name") or ""),
            provenance=dict(data.get("provenance") or {}),
            availability=str(data.get("availability") or "available"),
            tags=[str(item) for item in data.get("tags") or []],
            rating=int(data.get("rating") or 0),
            usage={
                str(key): str(value)
                for key, value in (data.get("usage") if isinstance(data.get("usage"), dict) else {}).items()
                if str(value).strip()
            },
            usage_count=int(data.get("usage_count") or 0),
            last_used_at=str(data.get("last_used_at") or ""),
            used_in=[
                {"at": str(item.get("at") or ""), "where": str(item.get("where") or "")}
                for item in (data.get("used_in") or [])
                if isinstance(item, dict) and str(item.get("where") or "").strip()
            ],
        )


class ArtifactRegistry:
    """Filesystem-backed artifact registry rooted at ``{work_root}/.lam/artifact``."""

    def __init__(self, work_root: str | Path) -> None:
        self.work_root = Path(work_root).resolve()
        self.root = self.work_root / ".lam" / "artifact"
        self.root.mkdir(parents=True, exist_ok=True)

    # ── registration ────────────────────────────────────────────────────────

    def register(
        self,
        *,
        kind: str,
        mime_type: str,
        name: str,
        path: str,
        source: str,
        prompt: str = "",
        parent_ids: list[str] | None = None,
    ) -> ArtifactRecord:
        """Register a new artifact and link it into its parents' children lists."""
        artifact_id = uuid.uuid4().hex
        record = ArtifactRecord(
            artifact_id=artifact_id,
            kind=kind,
            mime_type=mime_type,
            name=name,
            path=path,
            source=source,
            prompt=prompt,
            parent_ids=[str(i) for i in parent_ids or []],
            created_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"),
        )
        self._write(record)
        for parent_id in record.parent_ids:
            parent = self._read(parent_id)
            if parent is not None and artifact_id not in parent.children_ids:
                parent.children_ids.append(artifact_id)
                self._write(parent)
        return record

    def register_generated_images(
        self,
        *,
        prompt: str,
        files: list[tuple[str, int, str]],
        parent_ids: list[str] | None = None,
    ) -> list[str]:
        """Register generated images: files = [(mime, size_bytes, rel_path), ...].

        Returns the artifact ids (aligned with ``files`` order).
        """
        ids: list[str] = []
        for mime, _size, rel in files:
            record = self.register(
                kind="image",
                mime_type=mime,
                name=Path(rel).name,
                path=f"{WORKSPACE_PREFIX}{rel}",
                source="agent_generated",
                prompt=prompt,
                parent_ids=parent_ids,
            )
            ids.append(record.artifact_id)
        return ids

    # ── lookup / listing ────────────────────────────────────────────────────

    def get(self, artifact_id: str) -> ArtifactRecord | None:
        return self._read(artifact_id)

    def list(self, include_deleted: bool = False) -> list[ArtifactRecord]:
        records: list[ArtifactRecord] = []
        for path in sorted(self.root.glob("*.json")):
            record = self._read(path.stem)
            if record is None:
                continue
            if not include_deleted and record.deleted:
                continue
            records.append(record)
        records.sort(key=lambda r: (r.created_at, r.artifact_id))
        return records

    def resolve_artifact_id(self, ref: str, work_root: str | Path | None = None) -> str | None:
        """Best-effort map of a reference (URL / relative path / workspace URI /
        attachment id) to a registered artifact id, or None."""
        ref = (ref or "").strip()
        if not ref:
            return None
        base = Path(work_root or self.work_root).resolve()
        # attachment://<id> — exact match against path
        if ref.startswith(ATTACHMENT_PREFIX):
            target_id = ref[len(ATTACHMENT_PREFIX):].strip()
            canonical = f"{ATTACHMENT_PREFIX}{target_id}"
            for record in self.list(include_deleted=True):
                # Exact match only: `endswith` matched any artifact whose path
                # merely ended with the same id text (2026-09-25 审计 P3).
                if record.path == ref or record.path == canonical:
                    return record.artifact_id
            return None
        # workspace://rel or plain relative path → normalize to workspace URI
        if ref.startswith(WORKSPACE_PREFIX):
            rel = ref[len(WORKSPACE_PREFIX):]
        else:
            candidate = Path(ref)
            if candidate.is_absolute():
                try:
                    rel = candidate.resolve().relative_to(base).as_posix()
                except ValueError:
                    return None
            else:
                rel = candidate.as_posix()
        target_uri = f"{WORKSPACE_PREFIX}{rel}"
        for record in self.list(include_deleted=True):
            if record.path == target_uri:
                return record.artifact_id
        # http(s) URL references cannot be matched to local files.
        return None

    # ── deletion (soft) ─────────────────────────────────────────────────────

    def soft_delete(self, artifact_ids: list[str]) -> int:
        """Mark artifacts deleted; keep manifests (id 保留、父子引用保留)."""
        deleted = 0
        for artifact_id in artifact_ids:
            record = self._read(artifact_id)
            if record is None or record.deleted:
                continue
            record.deleted = True
            self._write(record)
            deleted += 1
        return deleted

    # ── internals ───────────────────────────────────────────────────────────

    def _manifest_path(self, artifact_id: str) -> Path:
        return self.root / f"{artifact_id}.json"

    def _read(self, artifact_id: str) -> ArtifactRecord | None:
        path = self._manifest_path(artifact_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        data.setdefault("artifact_id", artifact_id)
        return ArtifactRecord.from_dict(data)

    def _write(self, record: ArtifactRecord) -> None:
        path = self._manifest_path(record.artifact_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)


__all__ = [
    "ATTACHMENT_PREFIX",
    "WORKSPACE_PREFIX",
    "ArtifactRecord",
    "ArtifactRegistry",
    "kind_from_mime",
]
