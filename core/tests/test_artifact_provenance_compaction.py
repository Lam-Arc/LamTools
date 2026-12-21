"""Artifact provenance must stay small enough to leave the backend.

A tool result's metadata is copied into the artifact's provenance.  On the
installed database (2026-11-27) 4,709 artifacts held 22.9 MB of
``tool_metadata.image_data_url`` there, and one ``artifact.list`` reply reached
24,454,335 bytes — past the 4 MiB single-message cap app-server clients enforce,
so the peer aborted with 1009.

These tests pin both halves of the fix: the write side stops storing inline
payloads, and list replies compact legacy rows.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.artifact.provenance import (
    MAX_STRING_CHARS,
    compact_provenance,
)
from lamtools_core.artifact.registry import ArtifactRecord
from lamtools_core.event import RunItemEvent

#: Roughly the size of one ``computer_use`` screenshot as a data URL.
INLINE_SCREENSHOT = "data:image/png;base64," + "A" * 340_000


def test_compact_provenance_drops_inline_payload_and_keeps_labels() -> None:
    source = {
        "tool_name": "computer_use",
        "tool_metadata": {
            "path": ".lam/artifacts/shot.png",
            "mime_type": "image/png",
            "image_data_url": INLINE_SCREENSHOT,
        },
        "label": "window capture",
    }

    compacted = compact_provenance(source)

    metadata = compacted["tool_metadata"]
    assert "image_data_url" not in metadata
    # Everything a reader actually shows survives unchanged.
    assert metadata["path"] == ".lam/artifacts/shot.png"
    assert metadata["mime_type"] == "image/png"
    assert compacted["tool_name"] == "computer_use"
    assert compacted["label"] == "window capture"
    # The input is not mutated: callers may keep using their dict.
    assert "image_data_url" in source["tool_metadata"]


def test_compact_provenance_clamps_long_strings_but_keeps_short_data_urls() -> None:
    long_text = "x" * (MAX_STRING_CHARS + 10)
    compacted = compact_provenance(
        {"note": long_text, "icon": "data:image/png;base64,AAAA", "n": 3}
    )

    assert len(compacted["note"]) == MAX_STRING_CHARS
    assert compacted["note"].endswith("truncated 10 chars)")
    assert compacted["icon"] == "data:image/png;base64,AAAA"
    assert compacted["n"] == 3


def test_list_view_compacts_legacy_provenance_on_the_wire() -> None:
    record = ArtifactRecord(
        artifact_id="a" * 32,
        kind="image",
        mime_type="image/png",
        path="workspace://shot.png",
        name="shot.png",
        source="agent_generated",
        provenance={
            "tool_name": "computer_use",
            "tool_metadata": {"image_data_url": INLINE_SCREENSHOT},
        },
    )

    full = json.dumps(record.to_dict(), ensure_ascii=False)
    listed = json.dumps(record.to_dict(list_view=True), ensure_ascii=False)

    assert len(full) > 300_000
    assert len(listed) < 5_000
    assert "data:image" not in listed
    # Single-record reads keep the stored value; only lists are compacted.
    assert "data:image" in full


def test_list_view_keeps_only_the_display_labels() -> None:
    """A list row must stay bounded no matter what a tool put in provenance.

    The detail read still returns the stored value; the list only keeps the
    fields the UI renders, so an unknown large key cannot grow the reply.
    """
    record = ArtifactRecord(
        artifact_id="b" * 32,
        kind="file",
        mime_type="text/plain",
        path="workspace://note.txt",
        name="note.txt",
        source="agent_generated",
        provenance={
            "label": "笔记",
            "tool_name": "write_file",
            "path": "note.txt",
            "tool_metadata": {"blob": "y" * 5_000},
            "prompt": "p" * 5_000,
        },
    )

    listed = record.to_dict(list_view=True)["provenance"]

    assert set(listed) == {"label", "tool_name", "path"}
    assert len(json.dumps(listed, ensure_ascii=False)) < 200


@pytest.mark.asyncio
async def test_register_stops_storing_inline_screenshot_payloads(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    (work_root / "shot.png").write_bytes(b"png")
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)

    item = RunItemEvent(
        kind="tool_result",
        thread_id="thread-1",
        turn_id="turn-1",
        item_id="item-1",
        event_id="event-1",
        status="completed",
        payload={"tool_name": "computer_use"},
        artifacts=[
            {
                "kind": "image",
                "uri": "shot.png",
                "metadata": {
                    "path": "shot.png",
                    "mime_type": "image/png",
                    "image_data_url": INLINE_SCREENSHOT,
                },
            }
        ],
    )

    await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
    record = (await db.artifact_store.list(project.id))[0]
    provenance = record.to_dict()["provenance"]
    metadata = provenance["tool_metadata"]

    assert "image_data_url" not in metadata
    assert metadata["mime_type"] == "image/png"
    assert len(json.dumps(provenance, ensure_ascii=False)) < 5_000
    await db.close()
