"""Scheduled-run response storage: a live turn reference or an exact legacy archive."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from typing import Any
import zlib

MAX_LEGACY_RAW_BYTES = 512 * 1024 * 1024

# Both SQLite implementations delete occurrences. Their application
# connections do not universally enable FK checks, so ownership is explicit.
ARRANGE_ARCHIVE_DELETE_TRIGGER = """
CREATE TRIGGER IF NOT EXISTS delete_arrange_result_archive_after_occurrence
AFTER DELETE ON core_arrange_occurrences
BEGIN
    DELETE FROM core_arrange_result_archive WHERE occurrence_id=OLD.id;
END
"""


def turn_snapshot_fields(
    snapshot: dict[str, Any], *, persisted: bool, arranged: bool, thread_id: str,
    run_id: str, turn_id: str,
) -> dict[str, Any]:
    """Only replace a snapshot loaded straight from committed Core persistence.

    A reference selects the canonical turn, not a frozen copy of a mutable whole
    thread. Non-Arrange and non-durable fallback responses remain unchanged.
    """
    if not (persisted and arranged and thread_id and run_id and turn_id):
        return {"snapshot": snapshot}
    return {
        "snapshot_ref": {
            "kind": "core-turn",
            "thread_id": thread_id,
            "run_id": run_id,
            "turn_id": turn_id,
        }
    }


@dataclass(frozen=True)
class LegacyArrangeResult:
    compressed: bytes
    original_size: int
    sha256_hex: str


def pack_legacy_result(raw: bytes) -> LegacyArrangeResult | None:
    """Losslessly represent a known legacy result with a full snapshot, or leave it intact."""
    if not raw or len(raw) > MAX_LEGACY_RAW_BYTES:
        return None
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or payload.get("name") != "turn.start":
        return None
    content = payload.get("payload")
    if not isinstance(content, dict) or not isinstance(content.get("snapshot"), dict):
        return None
    packed = LegacyArrangeResult(zlib.compress(raw, level=6), len(raw), sha256(raw).hexdigest())
    if len(packed.compressed) + 256 >= len(raw):
        return None
    if unpack_legacy_result(packed) != raw:
        raise ValueError("Arrange legacy result did not round-trip")
    return packed


def unpack_legacy_result(packed: LegacyArrangeResult) -> bytes:
    if not 0 < packed.original_size <= MAX_LEGACY_RAW_BYTES:
        raise ValueError("Unexpected archived Arrange result size")
    reader = zlib.decompressobj()
    try:
        raw = reader.decompress(packed.compressed, packed.original_size + 1)
    except zlib.error as exc:
        raise ValueError("Damaged archived Arrange result") from exc
    if (
        len(raw) != packed.original_size or not reader.eof or reader.unused_data
        or reader.unconsumed_tail or sha256(raw).hexdigest() != packed.sha256_hex
    ):
        raise ValueError("Archived Arrange result failed its integrity check")
    return raw
