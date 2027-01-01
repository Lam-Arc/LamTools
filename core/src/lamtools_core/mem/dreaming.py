"""Dreaming — asynchronous maintenance of the memory library and its L1 document.

PRD 5: while the user talks to Sunday, a background pass periodically reads the
*new* part of finished conversations, decides what is worth keeping, writes the
detail into ordinary memory files and rewrites ``memory.md`` (the core cognition
injected into every request).

Design rules this module implements:

* **Incremental.**  A per-session cursor (``.dreaming/state.json``) means only
  newly committed, successful user turns are sent to the model. Unresolved
  turns form a cursor barrier; terminal failures never supply memory.
* **Cheap.** Automatic passes are batched by the existing periodic sweep.
  Each sweep allows one model attempt, with bounded incremental input/output.
* **Evolvable, not append-only.**  The pass rewrites ``memory.md`` as a whole so
  contradictions get resolved instead of piling up, with two guards: regions the
  user pinned between ``memory:keep`` markers are carried over verbatim, and every
  replaced version is kept on disk.  A failed pass writes nothing at all.
* **Honest.**  Inferences are labelled as such in the prompt; secrets are
  stripped before anything is stored; entries the user deleted stay on a
  "forgotten" list that the prompt forbids restoring.
* **Safe under concurrency.**  One pass per process and one per tier at a time;
  the core document is written only if it still matches the version sent to
  the model, preserving any concurrent user save.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.retry import complete_with_retry
from lamtools_core.mem import library as memory_library
from lamtools_core.mem import settings as memory_settings
from lamtools_core.runtime.single_instance import SchedulerLease

# ---------------------------------------------------------------------------
# Budgets and thresholds (engineering defaults; the PRD leaves them open)
# ---------------------------------------------------------------------------

#: Automatic passes are batched on the existing supervisor (no per-turn call).
DREAM_MIN_INTERVAL_SECONDS = 1_800.0

#: Bounds on one pass.
DREAM_MAX_NEW_CHARS = 12_000
DREAM_MAX_TURNS = 40
DREAM_MAX_TURN_CHARS = 1_500
DREAM_MAX_INDEX_CHARS = 4_000
DREAM_MAX_MEMORY_CHARS = 20_000
DREAM_MAX_MEMORIES_PER_SCOPE = 8

#: Exception guard for a runaway model answer; size is otherwise controlled by
#: the prompt's ~3000-character target (distillation, not truncation).
DREAM_MAX_CORE_CHARS = memory_library.MAX_CORE_PROMPT_CHARS

DREAM_CALL_TIMEOUT_SECONDS = 180.0
DREAM_SWEEP_SECONDS = DREAM_MIN_INTERVAL_SECONDS

STATE_DIRNAME = ".dreaming"
STATE_FILENAME = "state.json"
LOCK_FILENAME = "lease-v2"
PROMPT_VERSION = 2
MAX_FORGOTTEN_ENTRIES = 200

#: Model output paths that would corrupt the library are refused outright.
_RESERVED_DREAM_PATHS: frozenset[str] = frozenset(
    {memory_library.INDEX_FILENAME, memory_library.CORE_FILENAME}
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{20,}"),
    re.compile(
        r"(?i)\b(api[_-]?key|password|passwd|secret|access[_-]?token|refresh[_-]?token|token"
        r"|密钥|密码|口令|令牌)\b\s*[:=]\s*\S{6,}"
    ),
)


# ---------------------------------------------------------------------------
# State (cursor, throttle, forgotten list)
# ---------------------------------------------------------------------------


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Any) -> float:
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "prompt_version": PROMPT_VERSION,
        "sessions": {},
        "last_dream_at": "",
        "last_error": "",
        "forgotten": [],
    }


def _state_path(scope: str, work_root: str | Path | None) -> Path:
    return (
        memory_library.memory_root(scope, work_root) / STATE_DIRNAME / STATE_FILENAME
    )


def load_state(scope: str, work_root: str | Path | None) -> dict[str, Any]:
    """Read the tier's dream state, falling back to an empty one."""
    try:
        path = _state_path(scope, work_root)
    except memory_library.MemoryError:
        return _default_state()
    if not path.is_file():
        return _default_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _default_state()
    state = _default_state()
    if isinstance(data, dict):
        sessions = data.get("sessions")
        if isinstance(sessions, dict):
            state["sessions"] = {
                str(key): value
                for key, value in sessions.items()
                if isinstance(value, dict)
            }
        forgotten = data.get("forgotten")
        if isinstance(forgotten, list):
            state["forgotten"] = [item for item in forgotten if isinstance(item, dict)]
        state["last_dream_at"] = str(data.get("last_dream_at") or "")
        state["last_error"] = str(data.get("last_error") or "")
    return state


def save_state(scope: str, work_root: str | Path | None, state: dict[str, Any]) -> None:
    memory_library._atomic_write(
        _state_path(scope, work_root), json.dumps(state, ensure_ascii=False, indent=2)
    )


def record_forgotten(
    scope: str, work_root: str | Path | None, path: str, title: str = ""
) -> None:
    """Remember that the user deleted *path*, so no pass restores it (PRD 6)."""
    entry = {
        "path": str(path or "").strip(),
        "title": str(title or "").strip()[:200],
        "at": _now_iso(),
    }
    if not entry["path"]:
        return
    try:
        state = load_state(scope, work_root)
        forgotten = [
            item for item in state.get("forgotten", []) if item.get("path") != entry["path"]
        ]
        forgotten.append(entry)
        state["forgotten"] = forgotten[-MAX_FORGOTTEN_ENTRIES:]
        save_state(scope, work_root, state)
    except (OSError, memory_library.MemoryError):
        # Losing a tombstone must never fail the delete the user asked for.
        return


def dream_status(scope: str, work_root: str | Path | None) -> dict[str, Any]:
    """Everything the UI needs about the last pass of one tier."""
    state = load_state(scope, work_root)
    return {
        "enabled": dreaming_enabled(),
        "last_dream_at": state.get("last_dream_at", ""),
        "last_error": state.get("last_error", ""),
        "sessions": len(state.get("sessions", {})),
        "forgotten": len(state.get("forgotten", [])),
    }


def dreaming_enabled() -> bool:
    return memory_settings.memory_enabled()


# ---------------------------------------------------------------------------
# Lock
# ---------------------------------------------------------------------------


def acquire_dream_lock(scope: str, work_root: str | Path | None) -> SchedulerLease | None:
    """The process-owned handle, not the age of a pathname, owns this pass."""
    try:
        root = memory_library.memory_root(scope, work_root)
    except memory_library.MemoryError:
        return None
    lease = SchedulerLease(root / STATE_DIRNAME / LOCK_FILENAME)
    return lease if lease.acquire() else None


def release_dream_lock(lock: SchedulerLease | None) -> None:
    if lock is not None:
        lock.release()


# ---------------------------------------------------------------------------
# Turn selection
# ---------------------------------------------------------------------------


async def _committed_delta(
    context: Any, thread_id: str, last_seq: int,
) -> tuple[list[dict[str, Any]], int]:
    """Read user prompts and matching durable *turn* terminals, not live excerpts.

    The user item seq stays the cursor, including for existing installations.
    An unresolved turn is a barrier: a later turn cannot move the cursor over it.
    """
    from lamtools_core.app.thread_outline import build_thread_outline
    from lamtools_core.turn.model import TERMINAL_TURN_STATUSES

    cursor = last_seq
    turns: list[dict[str, Any]] = []
    async with context.session_factory() as db:
        store = context.persistence
        snapshot = await store.load_metadata(db, thread_id)
        # Metadata contains the outer user items. Never hydrate the historical
        # agentMessage/tool rows: the committed event itself carries the answer.
        users = {}
        for key, item in (snapshot.get("items") or {}).items():
            if not isinstance(item, dict) or item.get("type") != "userMessage":
                continue
            if item.get("parent_item_id") or item.get("origin") or item.get("role") == "system":
                continue
            seq = item.get("seq")
            if type(seq) is not int or seq < 1:
                # A synthetic order-list position is not a durable cursor.
                return [], last_seq
            if seq > last_seq:
                users[key] = item
        if not users:
            return [], last_seq
        outline = build_thread_outline(
            {"items": users, "turns": snapshot.get("turns", {})},
            thread_id=thread_id, char_limit=DREAM_MAX_TURN_CHARS,
        )
        for item in outline["items"][:DREAM_MAX_TURNS]:
            turn_id = item["turn_id"]
            if not turn_id:
                break
            # The control mirror may say "completed" on a tool approval.
            # terminal_only reads the actual, typed turn event (Python/Rust).
            opts = {}
            current = (snapshot.get("turns") or {}).get(turn_id) or {}
            start_seq = item["seq"]
            if current.get("resumed"):
                # Late frames also update the projected run_id. Read the exact
                # immutable Resume event, not that mirror, to identify the run.
                start = await store.find_turn_event(db, thread_id=thread_id, turn_id=turn_id, method="turn/started")
                if (not start or start.method != "turn/started" or start.turn_id != turn_id
                        or not start.payload.get("resumed") or not start.payload.get("run_id")):
                    break
                start_seq = start.seq
                opts["run_id"] = start.payload["run_id"]
            event = await store.find_turn_event(
                db, thread_id=thread_id, turn_id=turn_id, terminal_only=True, **opts,
            )
            if (event is None or event.turn_id != turn_id or event.thread_id != thread_id
                    or event.parent_item_id or event.seq <= start_seq):
                break
            record = event.payload
            body = record.get("payload") or {}
            status = record.get("status")
            if (record.get("kind") != "status" or body.get("type") != "turn"
                    or body.get("sub_agent") or body.get("status", status) != status
                    or (opts and record.get("run_id") != opts["run_id"])):
                break
            if status == "error":  # legacy typed terminal failure
                status = "failed"
            if status == "interrupted" and current.get("status") in {"failed", "cancelled"}:
                status = current["status"]
            if status not in TERMINAL_TURN_STATUSES:
                break  # ambiguous legacy interruption may still resume
            cursor = item["seq"]
            if status == "completed":
                response = str(body.get("message") or "").strip()[:DREAM_MAX_TURN_CHARS]
                if item["prompt"] or response:
                    turns.append({"seq": cursor, "prompt": item["prompt"], "response": response})
    return turns, cursor


def truncate_turns(
    turns: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Bound one pass; the cursor only advances past turns actually included."""
    kept: list[dict[str, Any]] = []
    used = 0
    cursor = 0
    for turn in turns:
        size = len(str(turn.get("prompt") or "")) + len(str(turn.get("response") or ""))
        if kept and (used + size > DREAM_MAX_NEW_CHARS or len(kept) >= DREAM_MAX_TURNS):
            break
        kept.append(turn)
        used += size
        cursor = max(cursor, int(turn.get("seq") or 0))
    return kept, cursor


# ---------------------------------------------------------------------------
# Prompt
# ---------------------------------------------------------------------------

DREAM_SYSTEM_PROMPT = """You are Sunday's memory distillation pass ("Dreaming").
You read a slice of a finished conversation and keep the assistant's long-term
knowledge about the user, their projects and their decisions accurate.

What to keep (only durable value):
- facts the user stated about themselves, their setup, their preferences;
- decisions the user confirmed, with the reason and the date when it matters;
- hard constraints and design principles that will still matter next week;
- lessons from failures and conclusions that were actually reached;
- ongoing work and its latest agreed state.

What not to keep:
- small talk, one-off requests, transient states;
- anything you merely guessed: label an inference as 推断 explicitly;
- credentials, API keys, tokens, passwords, private keys — never;
- anything listed below as forgotten/deleted by the user.

How to write:
- `core` is the whole memory.md: the cognition the assistant carries into every
  request. Rewrite the document as a whole, not as an append-only log — merge
  duplicates and replace conclusions that were superseded, so the document never
  contains two answers to the same question.
- Text between `<!-- memory:keep:start -->` and `<!-- memory:keep:end -->` is
  pinned by the user. Keep those regions verbatim.
- Keep the document around 3000 characters. When it grows, move the detail into
  `memories` and leave one line here: compress by organising, never by dropping
  facts that still matter.
- Do NOT repeat the whole conversation; this is cognition, not a transcript.
- `memories` are detailed files. One topic per file. The first line is the
  trigger: "when X, read this" (the condition under which the file is useful),
  never just a topic label. 3-10 lines per file. Reuse an existing path (see the
  index) instead of creating a near-duplicate; use mode "append" to add to it.
- Global scope = the user across projects. Project scope = this workspace only.
  Never put project-specific facts into the global scope.

Output STRICT JSON, no prose, no code fence:
{"global": {"core": "", "memories": [{"path": "", "mode": "append|write", "content": ""}]},
 "project": {"core": "", "memories": []},
 "notes": ""}
Leave a section empty when nothing durable belongs there."""


def scrub_secrets(text: str) -> tuple[str, int]:
    """Drop lines that look like credentials; return the text and drop count."""
    dropped = 0
    kept: list[str] = []
    for line in str(text or "").splitlines():
        if any(pattern.search(line) for pattern in _SECRET_PATTERNS):
            dropped += 1
            continue
        kept.append(line)
    return "\n".join(kept), dropped


def _bound_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    newline = cut.rfind("\n")
    if newline > limit // 2:
        cut = cut[:newline]
    return cut.rstrip() + "\n（已按预算截断）"


def _cut_at_paragraph(text: str, limit: int) -> str:
    cut = text[:limit]
    boundary = cut.rfind("\n\n")
    if boundary > limit // 2:
        cut = cut[:boundary]
    return cut.rstrip()


def _read_core_documents(work_root: str | Path | None) -> dict[str, str]:
    documents = {
        memory_library.SCOPE_GLOBAL: memory_library.read_core_document(memory_library.SCOPE_GLOBAL, None)
    }
    if work_root:
        documents[memory_library.SCOPE_PROJECT] = memory_library.read_core_document(
            memory_library.SCOPE_PROJECT, work_root
        )
    return documents


def build_dream_messages(
    *,
    work_root: str | Path | None,
    session_id: str,
    turns: list[dict[str, Any]],
    scope: str | None = None,
    core_before: dict[str, str] | None = None,
) -> list[ChatMessage]:
    """Assemble the single prompt of one pass."""
    tier = (
        memory_library.SCOPE_PROJECT
        if (work_root and scope != memory_library.SCOPE_GLOBAL)
        else memory_library.SCOPE_GLOBAL
    )
    state = load_state(tier, work_root if tier == memory_library.SCOPE_PROJECT else None)

    if core_before is None:
        core_before = _read_core_documents(work_root if tier == memory_library.SCOPE_PROJECT else None)
    project_core = core_before.get(memory_library.SCOPE_PROJECT, "")
    index = (
        memory_library.render_index(memory_library.SCOPE_PROJECT, work_root)
        if tier == memory_library.SCOPE_PROJECT
        else ""
    )
    global_core, _ = scrub_secrets(core_before[memory_library.SCOPE_GLOBAL])
    project_core, _ = scrub_secrets(project_core)
    index, _ = scrub_secrets(index)

    forgotten = state.get("forgotten") or []
    forgotten_lines = (
        "\n".join(
            f"- {item.get('path') or ''}"
            + (f" — {item.get('title')}" if item.get("title") else "")
            for item in forgotten
            if item.get("path")
        )
        or "(none)"
    )

    transcript: list[str] = []
    for turn in turns:
        transcript.append(f"[turn seq {turn.get('seq')}]")
        if turn.get("prompt"):
            prompt, _ = scrub_secrets(str(turn["prompt"]))
            if prompt:
                transcript.append(f"User: {prompt}")
        if turn.get("response"):
            response, _ = scrub_secrets(str(turn["response"]))
            if response:
                transcript.append(f"Assistant: {response}")
    transcript_text = "\n".join(transcript)

    sections = [
        "## Existing global cognition (memory.md)",
        _bound_text(global_core.strip(), 2_000) if global_core.strip() else "(empty)",
        "",
        "## Existing project core cognition (memory.md)",
        _bound_text(project_core.strip(), 4_000) if project_core.strip() else "(empty)",
        "",
        "## Project memory index (file titles only)",
        _bound_text(index.strip(), DREAM_MAX_INDEX_CHARS) if index.strip() else "(empty)",
        "",
        "## 已被用户删除或要求忘记（不要恢复 / forgotten — never restore）",
        forgotten_lines,
        "",
        "project scope" if tier == memory_library.SCOPE_PROJECT else "global scope only",
        "## New conversation turns to digest",
        transcript_text or "(empty)",
        "",
        "Return the JSON object only.",
    ]
    outbound, _ = scrub_secrets("\n".join(sections))
    return [
        ChatMessage(role="system", content=DREAM_SYSTEM_PROMPT),
        ChatMessage(role="user", content=outbound),
    ]


def parse_dream_output(text: str) -> dict[str, Any]:
    """Parse the model's strict-JSON answer (tolerating a code fence)."""
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("empty dream response")
    if raw.startswith("```"):
        raw = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("dream response is not a JSON object")
    data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("dream response must be a JSON object")
    return data


# ---------------------------------------------------------------------------
# Applying one parsed pass
# ---------------------------------------------------------------------------


def _apply_core_document(
    scope: str, work_root: str | Path | None, core_text: str, *, expected: str
) -> bool:
    text, _ = scrub_secrets(str(core_text or ""))
    text = text.strip()
    if not text:
        return False
    if len(text) > DREAM_MAX_CORE_CHARS:
        # Size is supposed to be controlled by distillation; this branch only
        # stops a runaway answer from turning the document into a dump.
        text = _cut_at_paragraph(text, DREAM_MAX_CORE_CHARS)
        text += "\n\n（整理结果超出体积上限，末尾已截断；更细的内容应放进独立记忆文件）"
    # user:“全修，但是不要过度工程化”+(以送给模型的原文校验；整理期间手动保存或清空后，丢弃这次旧稿)。
    merged = memory_library.merge_core_document(expected, text)
    if merged == expected:
        return False
    try:
        memory_library.write_core_document(scope, work_root, merged, expected=expected)
    except memory_library.CoreDocumentChangedError:
        # A manual edit/clear superseded this draft. Do not retry its historic
        # turns or discard unrelated valid output. A busy write lock, I/O error,
        # or other conflict must still propagate so genuine failures can retry.
        return False
    return True


def _apply_memories(
    scope: str, work_root: str | Path | None, items: Any
) -> list[dict[str, str]]:
    written: list[dict[str, str]] = []
    if not isinstance(items, list):
        return written
    root = memory_library.memory_root(scope, work_root).resolve()
    # user:“全修，但是不要过度工程化”+(在写入前用最新的删除记录挡住已删除路径)。
    forgotten = {
        Path(entry["path"])
        for entry in load_state(scope, work_root).get("forgotten", [])
        if isinstance(entry.get("path"), str)
    }
    for item in items[:DREAM_MAX_MEMORIES_PER_SCOPE]:
        if not isinstance(item, dict):
            continue
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            continue
        try:
            memory_library.resolve_memory_path(scope, work_root, raw_path)
        except memory_library.MemoryError:
            # Escaping paths and generated files are refused silently: the pass
            # must never be able to rewrite INDEX.md or memory.md.
            continue
        cleaned = str(raw_path).replace("\\", "/").strip("/")
        if cleaned.split("/")[-1] in _RESERVED_DREAM_PATHS:
            continue
        if not cleaned.lower().endswith(".md"):
            continue
        content, _ = scrub_secrets(str(item.get("content") or ""))
        content = content.strip()
        if not content:
            continue
        content = content[:DREAM_MAX_MEMORY_CHARS]
        try:
            relative = (
                memory_library.resolve_memory_path(scope, work_root, cleaned)
                .relative_to(root)
                .as_posix()
            )
        except (ValueError, memory_library.MemoryError):
            continue
        path = Path(relative)
        if path in forgotten or not forgotten.isdisjoint(path.parents):
            continue
        mode = str(item.get("mode") or "write").strip().lower()
        if mode == "append":
            memory_library.append_memory(scope, work_root, relative, content + "\n", once=True)
        else:
            memory_library.write_memory(scope, work_root, relative, content + "\n")
        written.append({"scope": scope, "path": relative})
    return written


def apply_dream_output(
    *,
    work_root: str | Path | None,
    output: dict[str, Any],
    core_before: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Reject malformed output before it can acknowledge a conversation cursor."""
    keys = ("global", "project")
    if not any(key in output for key in keys):
        raise ValueError("dream output has no memory section")
    for key in keys:
        if key not in output:
            continue
        section = output[key]
        if not isinstance(section, dict):
            raise ValueError("dream output memory section must be an object")
        if any(field in section and not isinstance(section[field], str) for field in ("core", "core_auto")):
            raise ValueError("dream output core must be text")
        if "memories" in section and not isinstance(section["memories"], list):
            raise ValueError("dream output memories must be a list")
    if core_before is None:
        core_before = _read_core_documents(work_root)
    written: list[dict[str, str]] = []
    global_section = output.get("global") if isinstance(output.get("global"), dict) else {}
    project_section = output.get("project") if isinstance(output.get("project"), dict) else {}

    global_core = global_section.get("core") or global_section.get("core_auto") or ""
    if _apply_core_document(
        memory_library.SCOPE_GLOBAL, None, global_core, expected=core_before[memory_library.SCOPE_GLOBAL]
    ):
        written.append({"scope": memory_library.SCOPE_GLOBAL, "path": memory_library.CORE_FILENAME})
    written.extend(
        _apply_memories(memory_library.SCOPE_GLOBAL, None, global_section.get("memories"))
    )

    if work_root:
        project_core = project_section.get("core") or project_section.get("core_auto") or ""
        if _apply_core_document(
            memory_library.SCOPE_PROJECT, work_root, project_core,
            expected=core_before[memory_library.SCOPE_PROJECT],
        ):
            written.append(
                {"scope": memory_library.SCOPE_PROJECT, "path": memory_library.CORE_FILENAME}
            )
        written.extend(
            _apply_memories(
                memory_library.SCOPE_PROJECT, work_root, project_section.get("memories")
            )
        )
    return written


# ---------------------------------------------------------------------------
# One pass
# ---------------------------------------------------------------------------

#: One pass at a time inside the process. The per-tier file lock only guards
#: same-tier passes across processes; two sessions in two different projects can
#: still write the *global* tier at once, so the process also serializes them.
#: The settings generation guard serializes the claim across in-process loops.
_PASS_ACTIVE = False


class _RetiredDreamPass(Exception):
    """The setting changed before the already-prepared request could start."""


def _discarded_pass(attempted: bool = False) -> dict[str, Any]:
    reason = "settings_changed" if dreaming_enabled() else "disabled"
    return {"status": "skipped", "reason": reason, "written": [], "model_attempted": attempted}


async def dream_session(
    *,
    llm_client: Any,
    model_id: str,
    work_root: str | Path | None,
    session_id: str,
    turns: list[dict[str, Any]],
    scope: str | None = None,
    force: bool = False,
    now: float | None = None,
    examined_through: int = 0,
    _generation: int | None = None,
) -> dict[str, Any]:
    """Digest *turns* for one session.

    Returns ``{"status": applied|skipped|failed, "reason": str, "written": [...]}``.
    """
    generation = _generation if _generation is not None else memory_settings.memory_enable_generation()
    if generation is None:
        return _discarded_pass()

    tier = (
        memory_library.SCOPE_PROJECT
        if (work_root and scope != memory_library.SCOPE_GLOBAL)
        else memory_library.SCOPE_GLOBAL
    )
    root = work_root if tier == memory_library.SCOPE_PROJECT else None

    global _PASS_ACTIVE
    with memory_settings.guard_memory_generation(generation) as current:
        if not current:
            return _discarded_pass()
        if not turns and not examined_through:
            return {"status": "skipped", "reason": "no_new_turns", "written": []}
        if _PASS_ACTIVE:
            return {"status": "skipped", "reason": "busy", "written": []}
        _PASS_ACTIVE = True
    try:
        return await _run_pass(
            llm_client=llm_client,
            model_id=model_id,
            tier=tier,
            root=root,
            session_id=session_id,
            turns=turns,
            examined_through=examined_through,
            generation=generation,
            force=force,
            now=now,
        )
    finally:
        _PASS_ACTIVE = False


async def _run_pass(
    *,
    llm_client: Any,
    model_id: str,
    tier: str,
    root: str | Path | None,
    session_id: str,
    turns: list[dict[str, Any]],
    examined_through: int,
    generation: int,
    force: bool,
    now: float | None,
) -> dict[str, Any]:
    """The part of a pass that talks to the model and writes state."""
    with memory_settings.guard_memory_generation(generation) as current:
        if not current:
            return _discarded_pass()
        lock = acquire_dream_lock(tier, root)
    if lock is None:
        return {"status": "skipped", "reason": "busy", "written": []}
    attempted = False
    try:
        # Another trigger/process may have committed the same delta while we
        # loaded its terminal events. Recheck under the existing tier lock.
        state = load_state(tier, root)
        last_seq = int(state["sessions"].get(session_id, {}).get("last_seq") or 0)
        pending = [turn for turn in turns if turn["seq"] > last_seq]
        kept, cursor = truncate_turns(pending)
        if len(kept) == len(pending):
            cursor = max(cursor, examined_through)
        if not kept:
            with memory_settings.guard_memory_generation(generation) as current:
                if not current:
                    return _discarded_pass()
                if cursor > last_seq:
                    state["sessions"][session_id] = {**state["sessions"].get(session_id, {}), "last_seq": cursor}
                    save_state(tier, root, state)
            return {"status": "skipped", "reason": "no_new_turns", "written": []}
        last = _parse_iso(state.get("last_dream_at"))
        current = now if now is not None else time.time()
        if not force and last and current - last < DREAM_MIN_INTERVAL_SECONDS:
            return {"status": "skipped", "reason": "cooldown", "written": []}
        core_before = _read_core_documents(root)
        messages = build_dream_messages(
            work_root=root,
            session_id=session_id,
            turns=kept,
            scope=tier,
            core_before=core_before,
        )
        request = LLMRequest(
            messages=messages,
            model=str(model_id or ""),
            temperature=0,
            metadata={
                "thinking_enabled": False,
                "reasoning_level": "off",
                "_runtime_session_id": session_id,
                "_memory_dream": PROMPT_VERSION,
            },
        )
        class CurrentModel:
            async def complete(self, model_request: LLMRequest):
                # The retry helper schedules completion in another task. Check
                # at that actual entry, not just before it queues the call.
                nonlocal attempted
                with memory_settings.guard_memory_generation(generation) as current:
                    if not current:
                        raise _RetiredDreamPass
                    attempted = True
                    call = llm_client.complete(model_request)
                return await call

        response = await complete_with_retry(
            CurrentModel(),
            request,
            max_attempts=1,
            timeout_seconds=DREAM_CALL_TIMEOUT_SECONDS,
        )
        with memory_settings.guard_memory_generation(generation) as current:
            if not current:
                return _discarded_pass(attempted)
        output = parse_dream_output(getattr(response, "content", "") or "")
        # Commit the output and cursor under the same lock used by the switch.
        # A switch persisted before this section can retire it; nothing awaits
        # inside this section or holds the switch while waiting on the model.
        with memory_settings.guard_memory_generation(generation) as current:
            if not current:
                return _discarded_pass(attempted)
            written = apply_dream_output(work_root=root, output=output, core_before=core_before)

            # Re-read before writing the cursor to preserve any new tombstone.
            latest = load_state(tier, root)
            sessions = dict(latest.get("sessions") or {})
            sessions[session_id] = {"last_seq": cursor, "dreamt_at": _now_iso()}
            latest["sessions"] = sessions
            latest["last_dream_at"] = _now_iso()
            latest["last_error"] = ""
            latest["prompt_version"] = PROMPT_VERSION
            save_state(tier, root, latest)
        return {"status": "applied", "reason": "", "written": written, "turns": len(kept), "model_attempted": attempted}
    except _RetiredDreamPass:
        return _discarded_pass(attempted)
    except Exception as exc:  # noqa: BLE001 - a failed pass must never break the app
        with memory_settings.guard_memory_generation(generation) as current:
            if not current:
                return _discarded_pass(attempted)
            try:
                failed = load_state(tier, root)
                failed["last_error"] = f"{type(exc).__name__}: {exc}"[:500]
                save_state(tier, root, failed)
            except (OSError, memory_library.MemoryError):
                pass
        return {"status": "failed", "reason": str(exc), "written": [], "model_attempted": attempted}
    finally:
        release_dream_lock(lock)


# ---------------------------------------------------------------------------
# Triggers (turn end, periodic sweep, manual request)
# ---------------------------------------------------------------------------

_SUPERVISOR: "DreamSupervisor | None" = None
_MISSING_MODEL_NOTIFIED = False


async def _session_metadata(context: Any, thread_id: str) -> dict[str, Any]:
    store = getattr(getattr(context, "host", None), "session_store", None)
    if store is None:
        return {}
    try:
        session = await store.get(thread_id)
    except Exception:  # noqa: BLE001 - a missing session simply has no project
        return {}
    metadata = getattr(session, "metadata", None)
    return metadata if isinstance(metadata, dict) else {}


def _background_model_id(current_chat_model: str = "") -> str:
    from lamtools_core.config.model_selection import (
        SCENE_BACKGROUND,
        ModelResolutionError,
        record_model_notice,
        resolve_scene_model,
    )

    # user:“改，然后再搞一套兜底逻辑，兜到当前/最新聊天模型，能做到吗？”+
    # (兜底也失败才提醒，同一次连续不可用只提示一次。)
    global _MISSING_MODEL_NOTIFIED
    try:
        model_id = resolve_scene_model(SCENE_BACKGROUND, current_chat_model=current_chat_model).model_id
    except ModelResolutionError:
        if not _MISSING_MODEL_NOTIFIED:
            record_model_notice(
                "记忆整理需要可用模型。请在「设置 → 模型与供应商」选择后台模型，或先用可用模型聊一次。"
            )
            _MISSING_MODEL_NOTIFIED = True
        return ""
    _MISSING_MODEL_NOTIFIED = False
    return model_id


async def maybe_dream_after_turn(
    *,
    context: Any,
    thread_id: str,
    work_root: str = "",
    force: bool = False,
    ignore_size_gate: bool = False,
    _generation: int | None = None,
) -> dict[str, Any]:
    """The common entry point. Automatic turn-end hints do no IO or model work;
    the periodic sweep coalesces them. Explicit requests bypass cadence only.
    """
    if not (force or ignore_size_gate):
        return {"status": "skipped", "reason": "waiting_for_sweep", "written": []}
    generation = _generation if _generation is not None else memory_settings.memory_enable_generation()
    if generation is None:
        return _discarded_pass()
    llm_client = getattr(getattr(context, "host", None), "llm_client", None)
    if llm_client is None:
        return {"status": "skipped", "reason": "no_model", "written": []}

    root = str(work_root or "").strip()
    session_metadata = await _session_metadata(context, thread_id) if not root else None
    if session_metadata is not None:
        root = str(session_metadata.get("work_root") or "").strip()
    tier = memory_library.SCOPE_PROJECT if root else memory_library.SCOPE_GLOBAL
    state = load_state(tier, root or None)
    now = time.time()
    if not force:
        last = _parse_iso(state.get("last_dream_at"))
        if last and now - last < DREAM_MIN_INTERVAL_SECONDS:
            return {"status": "skipped", "reason": "cooldown", "written": []}
    last_seq = int(state["sessions"].get(thread_id, {}).get("last_seq") or 0)
    try:
        turns, cursor = await _committed_delta(context, thread_id, last_seq)
    except Exception as exc:  # noqa: BLE001 - never break a turn
        return {"status": "failed", "reason": f"turns unavailable: {exc}", "written": []}
    with memory_settings.guard_memory_generation(generation) as current:
        if not current:
            return _discarded_pass()
    if not turns and cursor <= last_seq:
        return {"status": "skipped", "reason": "no_new_turns", "written": []}
    model_id = ""
    if turns:
        if session_metadata is None:
            session_metadata = await _session_metadata(context, thread_id)
        model_id = _background_model_id(str(session_metadata.get("model_id") or "").strip())
        if not model_id:
            return {"status": "skipped", "reason": "no_model", "written": []}
    return await dream_session(
        llm_client=llm_client,
        model_id=model_id,
        work_root=root or None,
        session_id=thread_id,
        turns=turns,
        examined_through=cursor,
        force=force,
        now=now,
        _generation=generation,
    )


class DreamSupervisor:
    """The sole automatic trigger; the same loop also serves explicit requests."""

    def __init__(self, *, context: Any, poll_seconds: float = DREAM_SWEEP_SECONDS) -> None:
        self._context = context
        self._poll_seconds = max(60.0, float(poll_seconds))
        self._task: Any = None
        self._wake: Any = None
        self._stopping = False
        self._manual_request: tuple[str, int] | None = None
        self._last_checked = ""

    async def start(self) -> None:
        global _SUPERVISOR
        if self._task is not None:
            return
        import asyncio

        self._wake = asyncio.Event()
        self._stopping = False
        _SUPERVISOR = self
        self._task = asyncio.create_task(self._run(), name="memory-dream-supervisor")

    async def stop(self) -> None:
        global _SUPERVISOR
        self._stopping = True
        if self._wake is not None:
            self._wake.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except BaseException:  # noqa: BLE001 - shutdown must not raise
                pass
            self._task = None
        if _SUPERVISOR is self:
            _SUPERVISOR = None

    def kick(self, work_root: str = "") -> bool:
        """Ask for a pass soon (manual "整理记忆" request)."""
        generation = memory_settings.memory_enable_generation()
        if generation is None:
            return False
        self._manual_request = (str(work_root or ""), generation)
        if self._wake is not None:
            self._wake.set()
        return True

    async def _run(self) -> None:
        import asyncio

        while not self._stopping:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self._poll_seconds)
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                raise
            self._wake.clear()
            wanted, self._manual_request = self._manual_request, None
            try:
                if wanted is None:
                    await self._sweep()
                else:
                    root, generation = wanted
                    await self._sweep(force=True, wanted=root, _generation=generation)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must survive its own bugs
                continue

    async def _sweep(
        self, *, force: bool = False, wanted: str = "", _generation: int | None = None,
    ) -> None:
        generation = _generation if _generation is not None else memory_settings.memory_enable_generation()
        if generation is None:
            return
        with memory_settings.guard_memory_generation(generation) as current:
            if not current:
                return
        store = getattr(getattr(self._context, "host", None), "session_store", None)
        if store is None:
            return
        try:
            sessions = await store.list()
        except Exception:  # noqa: BLE001
            return
        sessions = sorted(
            sessions,
            # ISO/UTC strings sort chronologically; never mix datetime and int.
            key=lambda item: str(getattr(item, "updated_at", "") or ""),
            reverse=True,
        )
        if wanted:
            sessions = [s for s in sessions if (getattr(s, "metadata", {}) or {}).get("work_root") == wanted]
        # Resume after the last checked session. A perpetually busy recent
        # project or a failing model must not strand an older session forever.
        if not force and self._last_checked:
            offset = next((i + 1 for i, s in enumerate(sessions)
                           if getattr(s, "id", "") == self._last_checked), 0)
            sessions = sessions[offset:] + sessions[:offset]
        for session in (sessions if force else sessions[:10]):
            with memory_settings.guard_memory_generation(generation) as current:
                if not current:
                    return
            thread_id = str(getattr(session, "id", "") or "")
            if not thread_id:
                continue
            metadata = getattr(session, "metadata", None)
            root = str((metadata or {}).get("work_root") or "") if isinstance(metadata, dict) else ""
            if not force:
                self._last_checked = thread_id
            try:
                result = await maybe_dream_after_turn(
                    context=self._context,
                    thread_id=thread_id,
                    work_root=root,
                    force=force,
                    ignore_size_gate=True,
                    _generation=generation,
                )
            except Exception:  # noqa: BLE001
                continue
            if result.get("model_attempted"):
                # A provider failure still spent this sweep's single attempt.
                break


async def start_memory_dream_supervisor(*, context: Any) -> "DreamSupervisor | None":
    """Start the periodic loop against the live context (best effort)."""
    global _SUPERVISOR
    if _SUPERVISOR is not None:
        return _SUPERVISOR
    try:
        supervisor = DreamSupervisor(context=context)
        await supervisor.start()
        _SUPERVISOR = supervisor
        return supervisor
    except Exception:  # noqa: BLE001 - memory maintenance must not block boot
        return None


async def stop_memory_dream_supervisor() -> None:
    global _SUPERVISOR
    supervisor, _SUPERVISOR = _SUPERVISOR, None
    if supervisor is None:
        return
    try:
        await supervisor.stop()
    except Exception:  # noqa: BLE001 - shutdown must not raise
        return


def request_dream(work_root: str = "") -> bool:
    """Manual trigger used by the RPC layer; False when no supervisor runs."""
    supervisor = _SUPERVISOR
    if supervisor is None:
        return False
    return supervisor.kick(work_root)


__all__ = [
    "DREAM_MAX_CORE_CHARS",
    "DREAM_MAX_MEMORY_CHARS",
    "DREAM_MAX_NEW_CHARS",
    "DREAM_MAX_TURNS",
    "DREAM_MIN_INTERVAL_SECONDS",
    "DreamSupervisor",
    "PROMPT_VERSION",
    "acquire_dream_lock",
    "apply_dream_output",
    "build_dream_messages",
    "dream_session",
    "dream_status",
    "dreaming_enabled",
    "load_state",
    "maybe_dream_after_turn",
    "parse_dream_output",
    "record_forgotten",
    "release_dream_lock",
    "request_dream",
    "save_state",
    "scrub_secrets",
    "start_memory_dream_supervisor",
    "stop_memory_dream_supervisor",
    "truncate_turns",
]
