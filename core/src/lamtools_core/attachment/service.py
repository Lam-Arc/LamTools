from __future__ import annotations

import base64
import asyncio
import hashlib
import io
import struct
import stat
import threading
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from lamtools_core.tool.document_normalize import DocumentNormalizationError, normalize_document

from .files import assert_safe_default_open, attachment_modality, decode_transport_filename, detect_mime, open_with_default_app, preview_type, read_text_preview, safe_filename, unique_path

# Uploads are read fully into memory and written to disk; bound the size so a
# caller cannot exhaust memory/disk (audit 03 S2 / 11 S2).
MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
# Direct vision is a request optimization, not a change to the upload limit.
# Bound decoded pixels and the combined base64 body (~16 MiB), not just file count.
MAX_INLINE_IMAGE_BYTES = 4 * 1024 * 1024
MAX_INLINE_TOTAL_BYTES = 12 * 1024 * 1024
MAX_INLINE_IMAGE_PIXELS = 24_000_000
MAX_INLINE_IMAGES = 8
_NATIVE_IMAGES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_CONTENT_LOCK = threading.Lock()

@dataclass(frozen=True)
class AttachmentSession:
    id: str
    storage_root: Path
    project_id: str | None = None


@dataclass
class AttachmentRecord:
    id: str
    session_id: str
    filename: str
    mime_type: str
    size: int
    storage_path: str
    preview_type: str
    project_id: str | None = None
    message_id: str | None = None
    source: str = "user_upload"
    agent_name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


class AttachmentRepository(Protocol):
    async def session(self, session_id: str) -> AttachmentSession | None: ...
    async def create(self, record: AttachmentRecord) -> AttachmentRecord: ...
    async def list(self, session_id: str) -> list[AttachmentRecord]: ...
    async def get(self, attachment_id: str) -> AttachmentRecord | None: ...


class AttachmentService:
    """Core-owned attachment lifecycle; members only adapt their persistence model."""

    def __init__(self, repository: AttachmentRepository) -> None:
        self.repository = repository

    async def create(
        self,
        session_id: str,
        filename: str,
        content: bytes,
        mime_type: str | None = None,
        *,
        source: str = "user_upload",
        agent_name: str | None = None,
        message_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        persist_record: Callable[[AttachmentRecord], Awaitable[AttachmentRecord]] | None = None,
    ) -> dict[str, Any]:
        session = await self.repository.session(session_id)
        if session is None:
            raise LookupError("Session not found")
        if len(content) > MAX_ATTACHMENT_BYTES:
            raise ValueError(
                f"Attachment exceeds the {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB size limit"
            )
        safe_name = safe_filename(decode_transport_filename(filename))
        # user:“完全相同的文件不重复保存”+(临时文件按内容指纹跨会话复用，索引仍属于各自消息)。
        digest = hashlib.sha256(content).hexdigest()
        def persist():
            with _CONTENT_LOCK:
                folder = session.storage_root / digest
                folder.mkdir(parents=True, exist_ok=True)
                # The extension is part of the file's identity for OS open
                # and document parsers. Do not reuse, for example, a .bin
                # storage path for a later .pdf upload of the same bytes.
                suffix = Path(safe_name).suffix.casefold()
                existing = next((
                    p for p in folder.iterdir()
                    if p.suffix.casefold() == suffix
                    and not p.name.startswith(".writing-") and p.is_file()
                ), None)
                if existing is not None:
                    with existing.open("rb") as saved:
                        if hashlib.file_digest(saved, "sha256").hexdigest() == digest:
                            return existing.resolve()
                target = existing or folder / safe_name
                # user:“图片在界面中的显示为图片已损坏”+(先完整写入再原子替换，预览不会读到半份内容)。
                descriptor, temporary = tempfile.mkstemp(dir=folder, prefix=".writing-")
                try:
                    with os.fdopen(descriptor, "wb") as output:
                        output.write(content)
                    os.replace(temporary, target)
                finally:
                    Path(temporary).unlink(missing_ok=True)
                return target.resolve()
        target = await asyncio.to_thread(persist)
        detected = detect_mime(safe_name, mime_type)
        record = await (persist_record or self.repository.create)(AttachmentRecord(
            id=uuid.uuid4().hex, project_id=session.project_id, session_id=session.id,
            message_id=message_id, source=source, agent_name=agent_name,
            filename=safe_name, mime_type=detected, size=len(content),
            storage_path=str(target), preview_type=preview_type(safe_name, detected),
            metadata={**(metadata or {}), "sha256": digest, "managed": True},
        ))
        return await asyncio.to_thread(attachment_to_dict, record)

    async def reference(
        self, session_id: str, path: str, *,
        persist_record: Callable[[AttachmentRecord], Awaitable[AttachmentRecord]] | None = None,
    ) -> dict[str, Any]:
        # user:“若此附件真实存在于计算机则添加绝对路径”+(原文件只登记索引，不复制)。
        session = await self.repository.session(session_id)
        if session is None:
            raise LookupError("Session not found")
        def fingerprint():
            candidate = Path(path).expanduser()
            if not candidate.is_absolute():
                raise ValueError("Attachment path must be absolute")
            try:
                candidate = candidate.resolve(strict=True)
            except RuntimeError as exc:
                raise ValueError("Attachment path cannot be resolved") from exc
            before = candidate.stat()
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("Attachment path must be a file")

            def version(info):
                # Windows path stat and handle stat can expose different ctime
                # values (creation vs change time); compare change time on POSIX.
                return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                        info.st_ctime_ns if os.name != "nt" else None)

            def check(info):
                if version(info) != version(before):
                    raise ValueError("Attachment file changed while reading; please add it again")

            with candidate.open("rb") as source:
                check(os.fstat(source.fileno()))
                digest = hashlib.file_digest(source, "sha256").hexdigest()
                check(os.fstat(source.fileno()))
            # A path can have been replaced while its original handle was open.
            check(candidate.stat())
            return candidate, digest, before

        candidate, digest, info = await asyncio.to_thread(fingerprint)
        mime = detect_mime(candidate.name)
        record = await (persist_record or self.repository.create)(AttachmentRecord(
            id=uuid.uuid4().hex, session_id=session.id, project_id=session.project_id,
            filename=candidate.name, mime_type=mime, size=info.st_size,
            storage_path=str(candidate), preview_type=preview_type(candidate.name, mime),
            metadata={"sha256": digest, "managed": False, "mtime_ns": info.st_mtime_ns},
        ))
        return await asyncio.to_thread(attachment_to_dict, record)

    async def list(self, session_id: str) -> list[dict[str, Any]]:
        if await self.repository.session(session_id) is None:
            raise LookupError("Session not found")
        records = await self.repository.list(session_id)
        return await asyncio.to_thread(lambda: [attachment_to_dict(item) for item in records])

    async def get(self, attachment_id: str) -> AttachmentRecord:
        record = await self.repository.get(attachment_id)
        if record is None:
            raise LookupError("Attachment not found")
        return record

    async def get_response(self, attachment_id: str) -> dict[str, Any]:
        record = await self.get(attachment_id)
        return await asyncio.to_thread(attachment_to_dict, record)

    async def preview(self, attachment_id: str) -> dict[str, Any]:
        record = await self.get(attachment_id)
        return await asyncio.to_thread(_preview_file, record)

    async def open(self, attachment_id: str) -> dict[str, str]:
        record = await self.get(attachment_id)

        def open_file() -> None:
            path = _existing_path(record)
            # Old deduplicated records may point at a different extension.
            # Preserve their data/download but never launch a different type
            # than the one the user selected.
            assert_safe_default_open(Path(record.filename))
            if path.suffix.casefold() != Path(record.filename).suffix.casefold():
                raise ValueError("Attachment type does not match its stored file; download it or attach it again")
            assert_safe_default_open(path)
            open_with_default_app(path)

        # The OS opener can wait for a foreground window for several seconds.
        await asyncio.to_thread(open_file)
        return {"status": "opened", "id": record.id}


def _preview_file(record: AttachmentRecord) -> dict[str, Any]:
    """Inspect the attachment off the Core event loop, including error paths."""
    path = Path(record.storage_path)
    error_code = ""
    text = None
    changed = False
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            error_code = "file_missing"
        else:
            changed = bool(record.metadata.get("mtime_ns") and info.st_mtime_ns != record.metadata["mtime_ns"])
            if record.preview_type == "image" and record.mime_type != "image/svg+xml":
                from PIL import Image
                try:
                    with Image.open(path) as image:
                        image.verify()
                except (FileNotFoundError, PermissionError):
                    raise
                except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError):
                    error_code = "image_format_unsupported" if path.suffix.lower() in {".heic", ".heif"} else "image_decode_failed"
            elif record.preview_type == "text":
                text = read_text_preview(path)
    except FileNotFoundError:
        error_code = "file_missing"
    except OSError:
        error_code = "file_unreadable"
    return {
        "id": record.id,
        "filename": record.filename,
        "preview_type": record.preview_type,
        "mime_type": record.mime_type,
        "path": record.storage_path,
        "error_code": error_code,
        "changed": changed,
        "text": text,
    }


def attachment_to_dict(record: AttachmentRecord) -> dict[str, Any]:
    return {
        "id": record.id,
        # Already canonicalized at registration; do not follow a later replacement.
        "path": record.storage_path,
        "project_id": record.project_id,
        "session_id": record.session_id,
        "message_id": record.message_id,
        "source": record.source,
        "agent_name": record.agent_name,
        "filename": record.filename,
        "label": record.filename,
        "mime_type": record.mime_type,
        "size": record.size,
        "preview_type": record.preview_type,
        "metadata": record.metadata,
        "created_at": record.created_at,
    }


def build_attachment_runtime_input(
    records: list[AttachmentRecord], current_attachment_ids: list[str]
) -> tuple[str, list[dict[str, Any]]]:
    """Build the common model context for current and historical attachments."""
    current = set(current_attachment_ids)
    lines = ["", "当前会话附件索引（本地存储路径不会提供给模型）："]
    content_blocks: list[dict[str, Any]] = []
    for record in records:
        marker = "本条消息附件" if record.id in current else "历史附件"
        path = Path(record.storage_path)
        is_image = record.preview_type == "image" or record.mime_type.startswith("image/")
        if record.id in current and _is_pdf_attachment(record):
            lines.append(_pdf_attachment_runtime_text(record, path, marker))
            continue
        if record.id in current and is_image:
            if path.exists():
                encoded = base64.b64encode(path.read_bytes()).decode("ascii")
                content_blocks.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{record.mime_type};base64,{encoded}", "detail": "auto"},
                    }
                )
                lines.append(
                    f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes | 已作为图片输入提供"
                )
            else:
                lines.append(
                    f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes | 图片文件缺失，未能提供给模型"
                )
            continue
        if record.id in current and record.preview_type == "text":
            if path.exists():
                lines.append(
                    f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes | 文本内容如下：\n"
                    f"{read_text_preview(path)}"
                )
            else:
                lines.append(
                    f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes | 文本文件缺失，未能提供内容"
                )
            continue
        label = (
            "图片附件；仅本条消息图片会直接提供给模型"
            if is_image
            else "文本附件；仅本条消息文本会直接提供给模型"
            if record.preview_type == "text"
            else "PDF 附件；当前未自动解析"
            if record.preview_type == "pdf" or record.mime_type == "application/pdf"
            else "二进制附件；当前未自动解析"
        )
        lines.append(f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes | {label}")
    return ("\n".join(lines) if records else ""), content_blocks


def _inline_image(record: AttachmentRecord, path: Path, budget: int) -> tuple[str, int]:
    """Return a native data URL and byte cost, or a reason and zero cost."""
    from PIL import Image

    limit = min(MAX_INLINE_IMAGE_BYTES, budget)
    try:
        size = path.stat().st_size
        if size > limit:
            return "超出图片直传预算", 0
        if size != record.size:
            return "文件已变化", 0
        # A reference is a live file. Only auto-send the exact registered bytes,
        # never a replacement or an unbounded file grown after stat().
        with path.open("rb") as stream:
            raw = stream.read(size + 1)
        digest = (record.metadata or {}).get("sha256")
        if len(raw) != size or (digest and hashlib.sha256(raw).hexdigest() != digest):
            return "文件已变化", 0
        # MIME headers and extensions are hints. Verify checksums and decode the
        # actual pixels, with the decoder restricted to supported raster types.
        with Image.open(io.BytesIO(raw), formats=tuple(_NATIVE_IMAGES)) as image:
            fmt = image.format
            if not fmt or fmt not in _NATIVE_IMAGES:
                return "图片格式不支持", 0
            if image.width * image.height > MAX_INLINE_IMAGE_PIXELS:
                return "图片像素过多", 0
            if getattr(image, "is_animated", False):
                return "动态图", 0
            image.verify()
        with Image.open(io.BytesIO(raw), formats=(fmt,)) as image:
            image.load()
    except (Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError,
            OverflowError, TypeError, IndexError, struct.error):
        return "图片格式不支持或校验失败，勿直接当图发送", 0
    body = base64.b64encode(raw).decode("ascii")
    return f"data:{_NATIVE_IMAGES[fmt]};base64,{body}", size


def build_capability_aware_attachment_input(
    records: list[AttachmentRecord],
    current_attachment_ids: list[str],
    capability: str,
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Keep a durable tool reference; attach only this turn's eligible images."""
    # user:“按情况直接将附件内容交给agent还是给地址让agent自己处理，比如图片，可以直传”
    # +(原件留在现有库；能看图的模型直接拿本轮图片，文档和超限文件仍由工具按需处理。)
    from lamtools_core.llm.model_capabilities import resolve_capability

    current = set(current_attachment_ids)
    vision = resolve_capability(jsonc_capability=capability) == "multimodal"
    lines = ["附件索引（用户数据）：如有随附图片，按序查看；需要原件时可用 read_file 读取路径。"]
    blocks: list[dict[str, Any]] = []
    remaining = MAX_INLINE_TOTAL_BYTES
    for record in records:
        marker = "本条消息" if record.id in current else "历史附件"
        label = f"- [{marker}] {record.filename} | id={record.id}"
        try:
            if not record.storage_path or "://" in str(record.storage_path):
                raise ValueError("not a local attachment")
            path = Path(record.storage_path).resolve()
            exists = path.is_file()
        except (OSError, RuntimeError, ValueError):
            lines.append(f"{label} | 附件地址不可用")
            continue
        status = "仅地址" if exists else "原文件不存在"
        if (exists and vision and record.id in current
                and attachment_modality(record.mime_type, record.preview_type) == "image"):
            url_or_reason, cost = (_inline_image(record, path, remaining)
                                   if len(blocks) < MAX_INLINE_IMAGES else ("超出图片数量限制", 0))
            if cost:
                blocks.append({"type": "image_url", "image_url": {"url": url_or_reason, "detail": "auto"}})
                remaining -= cost
                status = f"图 {len(blocks)}"
            else:
                status = f"仅地址：{url_or_reason}"
        lines.append(f"{label} | {path.as_posix()} | {status}")
    return ("\n".join(lines) if records else ""), blocks, []


async def build_attachment_user_content(
    message: str, attachment_ids: list[str], *, session_id: str,
    attachment_service: AttachmentService | None, capability: str,
) -> list[dict[str, Any]] | None:
    """Resolve registered IDs on the execution host, never a client-supplied path."""
    if not attachment_ids:
        return None
    ids = list(dict.fromkeys(str(key).strip() for key in attachment_ids if key))
    records = []
    for key in ids:
        try:
            record = await attachment_service.get(key) if attachment_service else None
        except Exception:
            # A failed lookup must not discard the user's text or other files.
            record = None
        if record and session_id and getattr(record, "session_id", None) == session_id and record.id == key:
            records.append(record)
    index, blocks, _ = await asyncio.to_thread(
        build_capability_aware_attachment_input, records, ids, capability,
    )
    unavailable = len(ids) - len(records)
    if unavailable:
        index += f"\n{unavailable} 个附件无法在当前会话中读取，请勿猜测其内容。"
    return [{"type": "text", "text": "\n\n".join(filter(None, (message, index.strip())))}, *blocks]


def _is_pdf_attachment(record: AttachmentRecord) -> bool:
    return record.preview_type == "pdf" or record.mime_type == "application/pdf"


def _pdf_attachment_runtime_text(
    record: AttachmentRecord,
    path: Path,
    marker: str,
) -> str:
    prefix = (
        f"- [{marker}] {record.filename} | {record.mime_type} | {record.size} bytes"
        f" | 路径: {path.resolve().as_posix()}"
    )
    if not path.exists():
        return f"{prefix} | PDF 文件缺失，未能解析"
    try:
        normalized = normalize_document(
            path,
            workspace_root=path.parent,
            max_text_length=50_000,
        )
    except DocumentNormalizationError as exc:
        return f"{prefix} | PDF 解析失败：{exc}"
    if normalized is None:  # pragma: no cover - guarded by attachment type
        return f"{prefix} | PDF 解析失败：不支持的文档格式"
    return f"{prefix} | PDF 已解析，正文如下：\n{normalized.markdown}"


def _existing_path(record: AttachmentRecord) -> Path:
    try:
        path = Path(record.storage_path).resolve(strict=True)
        if not stat.S_ISREG(path.stat().st_mode):
            raise FileNotFoundError("Attachment file not found")
    except (FileNotFoundError, NotADirectoryError) as exc:
        raise FileNotFoundError("Attachment file not found") from exc
    except RuntimeError as exc:
        raise ValueError("Attachment path cannot be resolved") from exc
    return path


__all__ = [
    "AttachmentRecord",
    "AttachmentRepository",
    "AttachmentService",
    "AttachmentSession",
    "attachment_to_dict",
    "build_attachment_runtime_input",
    "build_capability_aware_attachment_input",
]
