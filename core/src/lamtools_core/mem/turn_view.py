"""Freeze automatically injected memory at the logical-turn boundary."""

from __future__ import annotations

import json
from pathlib import Path

from lamtools_core.app.project_context import (
    AUTOMATIC_MEMORY_LABELS,
    automatic_memory_files,
)
from lamtools_core.mem import library
from lamtools_core.prompt import PromptPart
from lamtools_core.prompt.movable import block_digest, is_movable_context_notice

VIEW_KEY = "automatic_memory_view"
SCOPES = (library.SCOPE_GLOBAL, library.SCOPE_PROJECT)


def turn_memory_view(
    metadata: dict,
    work_root: str | Path | None,
    *,
    enabled: bool,
) -> dict:
    """Keep the view in the existing checkpoint, not in a new memory store.

    A delete invalidates its scope immediately. In that turn we omit the affected
    scope rather than taking a fresh snapshot that could reveal background writes.
    """
    turn_id = str(metadata.get("turn_id") or "").strip()
    root = str(Path(work_root).resolve()) if work_root else ""
    old = metadata.get(VIEW_KEY)
    same_turn = (
        bool(turn_id) and isinstance(old, dict)
        and old.get("turn_id") == turn_id and old.get("root") == root
        and isinstance(old.get("scopes"), dict)
    )
    result = {}
    for scope in SCOPES:
        if not enabled or (scope == library.SCOPE_PROJECT and not root):
            continue
        scope_root = None if scope == library.SCOPE_GLOBAL else root
        with library.prompt_privacy_lock():
            revision = library.prompt_privacy_revision(scope, scope_root)
            previous = old["scopes"].get(scope) if same_turn else None
            if same_turn:
                # Re-enabling during the same turn waits for the next snapshot.
                data = previous if isinstance(previous, dict) and previous.get("revision") == revision else None
                sections = data.get("parts", []) if data is not None and revision is not None else []
            elif revision is not None:
                sections = [
                    [part.key, part.metadata["source_name"], part.content]
                    for file in automatic_memory_files(scope, scope_root)
                    for part in [file.to_prompt_part()]
                ]
                if library.prompt_privacy_revision(scope, scope_root) != revision:
                    sections = []
            else:
                sections = []
            result[scope] = {"revision": revision, "parts": sections}
    view = {"turn_id": turn_id, "root": root, "scopes": result}
    if same_turn and result == old["scopes"] and isinstance(old.get("digest"), str):
        return old
    content = [data["parts"] for data in result.values() if data["parts"]]
    view["digest"] = block_digest(json.dumps(content, ensure_ascii=False)) if content else ""
    metadata[VIEW_KEY] = view
    return view


def add_turn_memory(parts: list[PromptPart], view: dict) -> list[PromptPart]:
    def memory_parts(scope):
        return [
            PromptPart(key=key, kind="memory", content=content, priority=0, metadata={"source_name": label})
            for key, label, content in view["scopes"].get(scope, {}).get("parts", [])
        ]

    # Keep the original prefix order: global instructions, global memory, project
    # instructions, project memory. Plugin instructions follow as before.
    global_end = 1 if parts and (parts[0].metadata or {}).get("source_name") == "GLOBAL_AGENTS.md" else 0
    return [
        *parts[:global_end], *memory_parts(library.SCOPE_GLOBAL), *parts[global_end:],
        *memory_parts(library.SCOPE_PROJECT),
    ]


def is_legacy_automatic_memory_notice(message) -> bool:
    """The old patch put auto-memory in durable notices. Don't send those copies."""
    if not is_movable_context_notice(message):
        return False
    return any(
        f'System message "{label}" are ' in str(message.content)
        for label in AUTOMATIC_MEMORY_LABELS
    )
