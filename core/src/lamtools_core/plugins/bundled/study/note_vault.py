"""Filesystem-backed Study note vault."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
SOURCE_FOOTER_START = "\n<!-- lamtools:sources-begin -->\n"
SOURCE_FOOTER_RE = re.compile(
    r"(?:\n|\A)<!-- lamtools:sources-begin -->\n.*?\n<!-- lamtools:sources ([^\n]*) -->\s*\Z",
    re.DOTALL,
)
INVALID_SEGMENT_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED = {'con', 'prn', 'aux', 'nul', *(f'com{i}' for i in range(1, 10)), *(f'lpt{i}' for i in range(1, 10))}

@dataclass(frozen=True)
class NoteDocument:
    metadata: dict[str, Any]
    content: str
    content_hash: str

def content_hash(content: str) -> str:
    """Hash the editable body, excluding host-owned frontmatter/footer."""
    return hashlib.sha256(content.encode('utf-8')).hexdigest()

def vault_root(database_path: Path, scope_key: str) -> Path:
    digest = hashlib.sha256(scope_key.encode('utf-8')).hexdigest()[:24]
    return database_path.parent / 'study-notes' / digest

def _safe_segment(value: str, fallback: str) -> str:
    segment = INVALID_SEGMENT_RE.sub('-', value.strip()).strip(' .-')
    segment = re.sub(r'\s+', ' ', segment)[:96].strip()
    if not segment or segment.casefold() in WINDOWS_RESERVED:
        segment = fallback
    return segment

def normalize_relative_path(requested: str | None, *, title: str, note_id: str,
                            existing: set[str] | None = None) -> str:
    """Normalize a safe POSIX path and reject Windows case collisions."""
    existing = existing or set()
    folded = {item.casefold() for item in existing}
    raw = str(requested or '').replace('\\', '/').strip()
    if raw:
        path = PurePosixPath(raw)
        if path.is_absolute() or any(part in ('', '.', '..') for part in path.parts):
            raise ValueError('INVALID_NOTE_PATH')
        parts = [_safe_segment(part, f'folder-{i + 1}') for i, part in enumerate(path.parts)]
        if not parts[-1].casefold().endswith('.md'):
            parts[-1] += '.md'
        relative = PurePosixPath(*parts).as_posix()
    else:
        relative = f"{_safe_segment(title, 'note')}.md"
    if relative.casefold() not in folded:
        return relative
    path = PurePosixPath(relative)
    suffix = hashlib.sha256(note_id.encode('utf-8')).hexdigest()[:8]
    candidate = path.with_name(f'{path.stem}-{suffix}.md').as_posix()
    if candidate.casefold() in folded:
        raise ValueError('NOTE_PATH_EXISTS')
    return candidate

def _footer(metadata: dict[str, Any]) -> str:
    resource_ids = list(metadata.get('resource_ids') or [])
    references = metadata.get('resource_refs') or [{'id': value, 'title': value} for value in resource_ids]
    links = ' · '.join(
        f"[{_markdown_label(item.get('title') or item.get('id'))}]"
        f"(lamtools-resource://{quote(str(item.get('id')), safe='')})"
        for item in references if item.get('id')
    )
    sentinel = '<!-- lamtools:sources ' + json.dumps(resource_ids, ensure_ascii=False, separators=(',', ':')) + ' -->'
    return f'<!-- lamtools:sources-begin -->\n> 来源：{links}\n{sentinel}'


def _markdown_label(value: Any) -> str:
    """Keep host-owned source lines single-line and Markdown-safe."""
    label = ' '.join(str(value).split())
    return label.replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]')

def canonical_body(content: str) -> str:
    """Unify line endings without changing body whitespace or trailing lines."""
    return content.replace("\r\n", "\n").replace("\r", "\n")


def serialize_document(metadata: dict[str, Any], content: str) -> str:
    lines = ['---']
    for key in ('id', 'title', 'parent_id', 'resource_ids', 'revision'):
        lines.append(f'{key}: {json.dumps(metadata.get(key), ensure_ascii=False, separators=(",", ":"))}')
    lines.extend(('---', canonical_body(content), '', _footer(metadata)))
    return '\n'.join(lines)

def parse_document(raw: str) -> NoteDocument:
    raw = canonical_body(raw)
    metadata: dict[str, Any] = {}
    match = FRONTMATTER_RE.match(raw)
    content = raw[match.end():] if match else raw
    if match:
        for line in match.group(1).splitlines():
            if ':' not in line:
                continue
            key, encoded = line.split(':', 1)
            try:
                metadata[key.strip()] = json.loads(encoded.strip())
            except json.JSONDecodeError:
                metadata[key.strip()] = encoded.strip().strip('"').strip("'")
    footer_at = content.rfind(SOURCE_FOOTER_START)
    if footer_at >= 0 and SOURCE_FOOTER_RE.fullmatch(content, footer_at):
        # The serializer contributes two line breaks before the footer, not
        # the entire run of line breaks the user deliberately put at the end.
        content = content[:footer_at].removesuffix("\n")
    return NoteDocument(metadata, content, content_hash(content))

def resolve_document_path(root: Path, relative_path: str) -> Path:
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or any(part in ('', '.', '..') for part in relative.parts):
        raise ValueError('INVALID_NOTE_PATH')
    # The vault is host-owned storage next to the Study database.  Resolving
    # the supplied root as the trust anchor would accept a symlink to anywhere.
    container = root.parent
    if container.is_symlink() or root.is_symlink():
        raise ValueError('INVALID_NOTE_PATH')
    expected_root = container.parent.resolve() / container.name / root.name
    if root.resolve() != expected_root:
        raise ValueError('INVALID_NOTE_PATH')
    target, resolved_root = root.joinpath(*relative.parts).resolve(), root.resolve()
    try:
        target.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError('INVALID_NOTE_PATH') from exc
    if target.suffix.casefold() != '.md':
        raise ValueError('INVALID_NOTE_PATH')
    return target

def read_document(root: Path, relative_path: str) -> NoteDocument:
    try:
        return parse_document(resolve_document_path(root, relative_path).read_text(encoding='utf-8'))
    except FileNotFoundError as exc:
        raise ValueError('NOTE_FILE_MISSING') from exc
    except UnicodeDecodeError as exc:
        raise ValueError('NOTE_FILE_NOT_UTF8') from exc

def write_document(root: Path, relative_path: str, metadata: dict[str, Any], content: str,
                   *, replace: bool = True, expected_bytes: bytes | None = None) -> NoteDocument:
    target = resolve_document_path(root, relative_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    serialized = serialize_document(metadata, content)
    document = parse_document(serialized)
    fd, name = tempfile.mkstemp(prefix=f'.{target.name}.', suffix='.tmp', dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            if expected_bytes is not None and target.read_bytes() != expected_bytes:
                raise ValueError('NOTE_EXTERNAL_CHANGE')
            os.replace(temporary, target)
        else:
            try:
                os.link(temporary, target)
            except FileExistsError as exc:
                raise ValueError('NOTE_PATH_EXISTS') from exc
    finally:
        if temporary.exists():
            temporary.unlink()
    return NoteDocument(dict(metadata), document.content, document.content_hash)


def _recovery_path(root: Path) -> Path:
    # Validate the host-owned directory with the same vault boundary as notes.
    resolve_document_path(root, '.note-recovery-boundary.md')
    journal = root / '.note-write-recovery.json'
    if journal.is_symlink():
        raise ValueError('NOTE_RECOVERY_INVALID')
    return journal


def note_recovery_pending(root: Path) -> bool:
    return _recovery_path(root).exists()


def _raw_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_bytes(
    path: Path, content: bytes, *, replace: bool, expected_bytes: bytes | None = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            if expected_bytes is not None and path.read_bytes() != expected_bytes:
                raise ValueError('NOTE_RECOVERY_CONFLICT')
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def stage_note_change(
    root: Path, relative_path: str, metadata: dict[str, Any], content: str,
    *, before_index: tuple[int, str] | None, expected_body_hash: str = '',
) -> NoteDocument:
    """Write a durable recovery witness before exposing the new Markdown."""
    target = resolve_document_path(root, relative_path)
    previous = target.read_bytes() if before_index is not None else None
    if previous is not None and parse_document(previous.decode('utf-8')).content_hash != expected_body_hash:
        raise ValueError('NOTE_EXTERNAL_CHANGE')
    if previous is None and target.exists():
        raise ValueError('NOTE_PATH_EXISTS')
    new_bytes = serialize_document(metadata, content).encode('utf-8')
    new_index = (
        int(metadata['revision']),
        parse_document(new_bytes.decode('utf-8')).content_hash,
    )
    witness = {
        'id': str(metadata['id']),
        'path': relative_path,
        'before_index': before_index,
        'after_index': new_index,
        'before_bytes': base64.b64encode(previous).decode('ascii') if previous is not None else None,
        'after_bytes_sha256': _raw_hash(new_bytes),
    }
    _atomic_bytes(
        _recovery_path(root), json.dumps(witness, ensure_ascii=False).encode('utf-8'), replace=False,
    )
    return write_document(
        root, relative_path, metadata, content, replace=previous is not None, expected_bytes=previous,
    )


def reconcile_note_change(
    root: Path, lookup_index: Callable[[str, str], tuple[int, str] | None],
) -> None:
    """Resolve a single interrupted Markdown mutation under the SQLite writer lock."""
    journal = _recovery_path(root)
    try:
        record = json.loads(journal.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return
    if not isinstance(record, dict) or not isinstance(record.get('path'), str) or not isinstance(record.get('id'), str):
        raise ValueError('NOTE_RECOVERY_INVALID')
    path = record['path']
    target = resolve_document_path(root, path)
    expected_before = record.get('before_index')
    expected_after = record.get('after_index')
    if not isinstance(expected_after, list) or len(expected_after) != 2:
        raise ValueError('NOTE_RECOVERY_INVALID')
    if expected_before is not None and (not isinstance(expected_before, list) or len(expected_before) != 2):
        raise ValueError('NOTE_RECOVERY_INVALID')
    indexed = lookup_index(record['id'], path)
    if indexed == tuple(expected_after):
        # The database committed. Never overwrite a subsequent external edit.
        journal.unlink()
        return
    encoded_backup = record.get('before_bytes')
    if (expected_before is None and encoded_backup is not None) or (
        expected_before is not None and not isinstance(encoded_backup, str)
    ):
        raise ValueError('NOTE_RECOVERY_INVALID')
    previous = base64.b64decode(encoded_backup, validate=True) if isinstance(encoded_backup, str) else None
    try:
        current = target.read_bytes()
    except FileNotFoundError:
        current = None
    if indexed == (tuple(expected_before) if expected_before is not None else None):
        if current == previous:
            journal.unlink()
            return
        if current is not None and _raw_hash(current) == record.get('after_bytes_sha256'):
            # Recheck the bytes just before recovery; an unrelated edit wins.
            if target.read_bytes() == current:
                if previous is None:
                    target.unlink()
                else:
                    _atomic_bytes(target, previous, replace=True, expected_bytes=current)
                journal.unlink()
                return

    # Neither generation matches. Keep the user file and stale witness locally
    # instead of guessing which one to overwrite, then expose the conflict.
    evidence = journal.with_name(f'{journal.name}.conflict-{uuid.uuid4().hex}')
    os.replace(journal, evidence)
    raise ValueError('NOTE_RECOVERY_CONFLICT')
