"""Keep artifact provenance small enough to travel over the app-server.

Provenance is copied from tool metadata when a tool result is registered as a
library artifact (``ArtifactStore.ingest_run_item``).  Some tools put inline
binary payloads in that metadata — ``computer_use`` screenshots arrive as a
``data:image/png;base64,…`` string roughly 340 KB long — and the copy used to be
stored and returned verbatim.

Measured on the installed database (2026-11-27): 4,709 artifacts carried 22.9 MB
of ``tool_metadata.image_data_url`` inside ``provenance_json``; a single
``artifact.list`` reply reached 24,454,335 bytes, over the 4 MiB single-message
cap most app-server clients enforce.  The UI only reads small label fields from
provenance (``label``/``name``/``source``), so the inline payload and oversized
strings can be dropped without changing what is displayed.

Two call sites use this module:

* write side — ``ArtifactStore.register`` compacts once, so new rows stay small;
* read side — ``ArtifactRecord.to_dict(list_view=True)`` compacts legacy rows
  before they are put on the wire.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "INLINE_PAYLOAD_KEYS",
    "LIST_VIEW_PROVENANCE_KEYS",
    "MAX_STRING_CHARS",
    "compact_provenance",
    "list_view_provenance",
]

#: Keys whose value is an inline binary payload (base64 data URL), never a label.
INLINE_PAYLOAD_KEYS = frozenset({"image_data_url", "inline_image_data_url"})

#: Longest string kept verbatim; anything longer is clamped with a marker.
MAX_STRING_CHARS = 2_048

#: A ``data:`` URL at least this long is an inline payload, not a real URL.
DATA_URL_MIN_CHARS = 512

#: Provenance keys the list view keeps: the UI only renders these labels.
LIST_VIEW_PROVENANCE_KEYS = frozenset(
    {"label", "name", "source", "tool_name", "path", "mime_type"}
)

#: Guards against self-referencing or absurdly nested provenance.
MAX_DEPTH = 8

_TRUNCATION_SUFFIX = "…(truncated {} chars)"


def list_view_provenance(value: Any) -> Any:
    """Keep only the small display labels a list row actually renders.

    Compaction alone bounds each leaf, not the reply: a library can grow without
    limit and a future tool can put large strings under new keys.  A list row
    therefore keeps a fixed allowlist (``label`` / ``name`` / ``source`` plus the
    tool and path hints) and drops the rest; the single-record read still returns
    the stored provenance verbatim.
    """
    if not isinstance(value, dict):
        return compact_provenance(value)
    picked = {
        str(key): item
        for key, item in value.items()
        if key in LIST_VIEW_PROVENANCE_KEYS
    }
    return compact_provenance(picked)



def compact_provenance(value: Any, *, _depth: int = 0) -> Any:
    """Return ``value`` with inline payloads removed and long strings clamped.

    The shape is preserved (dicts stay dicts, lists stay lists, scalars stay
    scalars) so existing readers keep working; only oversized leaves change.
    A clean value is returned unchanged by value (never mutated in place).
    """
    if _depth > MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        return {
            str(key): compact_provenance(item, _depth=_depth + 1)
            for key, item in value.items()
            if key not in INLINE_PAYLOAD_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [compact_provenance(item, _depth=_depth + 1) for item in value]
    if isinstance(value, str):
        if len(value) >= DATA_URL_MIN_CHARS and value.lstrip().startswith("data:"):
            return "<inline data omitted>"
        if len(value) > MAX_STRING_CHARS:
            suffix = _TRUNCATION_SUFFIX.format(len(value) - MAX_STRING_CHARS)
            keep = max(0, MAX_STRING_CHARS - len(suffix))
            return value[:keep] + suffix
    return value
