"""Acceptance tests for Dreaming — asynchronous maintenance of memory.md.

PRD: 方案/Sunday-Memory-主动记忆与认知系统-PRD-V1.0.md（第 5、6、8 章）

What is proven here:

* only *new* turns are digested (a per-session cursor), never the whole history;
* short small talk is not turned into memory;
* one model call produces independent memory files plus the auto block of
  memory.md, and hand-written content always survives;
* a failed or disabled pass leaves the stored memory untouched;
* secrets are dropped instead of being stored as cognition;
* reserved files (INDEX.md, memory.md) cannot be written by the dream pass;
* "forgotten" entries reach the prompt so the model cannot silently restore
  what the user removed.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lamtools_core import mem as memory
from lamtools_core.llm import LLMResponse
from lamtools_core.mem import dreaming
from lamtools_core.mem import settings as memory_settings


class StubLLM:
    """Minimal LLM client: records requests, returns one canned response."""

    def __init__(self, content: str = "", *, raises: Exception | None = None):
        self.content = content
        self.raises = raises
        self.requests: list[object] = []

    async def complete(self, request):
        self.requests.append(request)
        if self.raises is not None:
            raise self.raises
        return LLMResponse(content=self.content)

    async def stream(self, request):  # pragma: no cover - unused by dreaming
        yield None


@pytest.fixture()
def project_work(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    return work


def _output(**overrides) -> str:
    payload = {
        "global": {"core": "", "memories": []},
        "project": {"core": "", "memories": []},
        "notes": "",
    }
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False)


def _turns(count: int = 2, *, text: str = None):
    prompt = text or (
        "我们决定以后所有方案先写进方案目录再实现，并且在动手前先写验收测试；"
        "项目的后端是 Python 与 Rust 混合、前端是 Vue 与 TypeScript、桌面用 Tauri；"
        "数据放在 data/core.db，配置在 .lam/core/config，文档在 agent_docs；"
        "提交前先看一遍相关测试是否通过，涉及界面的改动要复用已有控件，"
        "不要新建重复的样式与组件。这些约定以后都按这个来，不需要每次再问。"
    )
    return [{"seq": index + 1, "prompt": prompt, "response": "了解，我会这样做。"} for index in range(count)]


def _run(work: Path, llm, turns=None, **kwargs):
    return dreaming.dream_session(
        llm_client=llm,
        model_id="test/model",
        work_root=work,
        scope="project",
        session_id="s1",
        turns=turns if turns is not None else _turns(),
        force=kwargs.pop("force", True),
        now=kwargs.pop("now", None),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Incremental selection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_short_turn_waits_but_is_never_dropped(project_work, monkeypatch):
    # No per-turn calls. Even a short committed turn reaches the next batch.
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _current_model: "test/model")
    llm = StubLLM(_output(project={"core": "- 用户在改用 Rust\n", "memories": []}))
    context = _FakeContext(_outline_snapshot("决定改用 Rust 重写。"), llm)

    deferred = await dreaming.maybe_dream_after_turn(
        context=context, thread_id="s1", work_root=str(project_work)
    )
    assert deferred["status"] == "skipped"
    assert deferred["reason"] == "waiting_for_sweep"
    assert llm.requests == []

    swept = await dreaming.maybe_dream_after_turn(
        context=context,
        thread_id="s1",
        work_root=str(project_work),
        ignore_size_gate=True,
    )
    assert swept["status"] == "applied"
    assert "用户在改用 Rust" in memory.read_core_document(memory.SCOPE_PROJECT, project_work)


# ---------------------------------------------------------------------------
# Applying a pass
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dream_writes_memories_and_the_core_document(project_work):
    # Cognition evolves as a whole (contradictions get resolved), pinned text
    # survives, and the replaced version stays recoverable.
    memory.write_core_document(
        memory.SCOPE_PROJECT,
        project_work,
        "# 项目认知\n旧的手写内容。\n\n"
        f"{memory.CORE_PINNED_START}\n必须保留的一句。\n{memory.CORE_PINNED_END}\n",
    )
    llm = StubLLM(
        _output(
            **{
                "global": {"core_auto": "- 用户偏好直接给结论", "memories": []},
                "project": {
                    "core": "# 项目认知\n方案先落盘再实现。\n",
                    "memories": [
                        {
                            "path": "decisions/plan-first.md",
                            "mode": "write",
                            "content": "当要开始一个新需求时，读这条：先写方案再实现。\n",
                        }
                    ],
                },
            }
        )
    )

    result = await _run(project_work, llm)

    assert result["status"] == "applied"
    project_core = memory.read_core_document(memory.SCOPE_PROJECT, project_work)
    assert "方案先落盘再实现" in project_core
    assert "必须保留的一句。" in project_core
    assert "旧的手写内容。" not in project_core
    versions = memory.list_core_versions(memory.SCOPE_PROJECT, project_work)
    assert versions, "the replaced document must stay recoverable"
    snapshot = (
        memory.memory_root(memory.SCOPE_PROJECT, project_work)
        / memory.library.VERSIONS_DIRNAME
        / str(versions[0]["id"])
    )
    assert "旧的手写内容。" in snapshot.read_text(encoding="utf-8")
    assert memory.read_memory(
        memory.SCOPE_PROJECT, project_work, "decisions/plan-first.md"
    ).startswith("当要开始一个新需求时")

    global_core = memory.read_core_document(memory.SCOPE_GLOBAL, None)
    assert "用户偏好直接给结论" in global_core

    state = dreaming.load_state(memory.SCOPE_PROJECT, project_work)
    assert state["sessions"]["s1"]["last_seq"] == 2
    assert state["last_dream_at"]


@pytest.mark.asyncio
async def test_dream_appends_to_an_existing_memory_file(project_work):
    memory.write_memory(
        memory.SCOPE_PROJECT, project_work, "notes/stack.md", "first line\n"
    )
    llm = StubLLM(
        _output(
            project={
                "core_auto": "",
                "memories": [
                    {"path": "notes/stack.md", "mode": "append", "content": "second line\n"}
                ],
            }
        )
    )

    await _run(project_work, llm)

    content = memory.read_memory(memory.SCOPE_PROJECT, project_work, "notes/stack.md")
    assert "first line" in content and "second line" in content


@pytest.mark.asyncio
async def test_failure_keeps_existing_memory(project_work):
    memory.write_core_document(memory.SCOPE_PROJECT, project_work, "# 认知\n已存在。\n")
    llm = StubLLM(raises=RuntimeError("provider down"))

    result = await _run(project_work, llm)

    assert result["status"] == "failed"
    assert "provider down" in result["reason"]
    assert memory.read_core_document(memory.SCOPE_PROJECT, project_work) == "# 认知\n已存在。\n"
    state = dreaming.load_state(memory.SCOPE_PROJECT, project_work)
    assert "provider down" in state["last_error"]
    assert state["sessions"] == {}


@pytest.mark.asyncio
async def test_invalid_json_is_a_failed_pass(project_work):
    llm = StubLLM("这不是 JSON")
    result = await _run(project_work, llm)
    assert result["status"] == "failed"
    assert memory.read_core_document(memory.SCOPE_PROJECT, project_work) == ""


# ---------------------------------------------------------------------------
# Safety rails
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_secrets_are_dropped_instead_of_stored(project_work):
    llm = StubLLM(
        _output(
            project={
                "core_auto": "- 用户常用 OpenAI\n- api_key: sk-abcdef0123456789abcdef",
                "memories": [
                    {
                        "path": "ops/secrets.md",
                        "mode": "write",
                        "content": "密码: hunter2hunter2\n正常内容一行。\n",
                    }
                ],
            }
        )
    )

    await _run(project_work, llm)

    core = memory.read_core_document(memory.SCOPE_PROJECT, project_work)
    assert "用户常用 OpenAI" in core
    assert "sk-abcdef0123456789abcdef" not in core
    stored = memory.read_memory(memory.SCOPE_PROJECT, project_work, "ops/secrets.md")
    assert "hunter2hunter2" not in stored
    assert "正常内容一行。" in stored


@pytest.mark.asyncio
async def test_reserved_files_cannot_be_written_by_dreaming(project_work):
    llm = StubLLM(
        _output(
            project={
                "core_auto": "",
                "memories": [
                    {"path": "INDEX.md", "mode": "write", "content": "伪造索引"},
                    {"path": "memory.md", "mode": "write", "content": "伪造认知"},
                    {"path": "../escape.md", "mode": "write", "content": "逃逸"},
                    {"path": "notes/ok.md", "mode": "write", "content": "正常"},
                ],
            }
        )
    )

    result = await _run(project_work, llm)

    assert "notes/ok.md" in [item["path"] for item in result["written"]]
    assert memory.read_core_document(memory.SCOPE_PROJECT, project_work) != "伪造认知"
    assert not (project_work / ".lam" / "memory" / "INDEX.md").read_text(
        encoding="utf-8"
    ).startswith("伪造索引")


@pytest.mark.asyncio
async def test_disabled_switch_stops_the_pass(project_work):
    memory_settings.set_memory_enabled(False)
    llm = StubLLM(_output(project={"core_auto": "- 不应写入", "memories": []}))

    result = await _run(project_work, llm)

    assert result["status"] == "skipped"
    assert result["reason"] == "disabled"
    assert llm.requests == []
    assert "不应写入" not in memory.read_core_document(memory.SCOPE_PROJECT, project_work)
    memory_settings.set_memory_enabled(True)


@pytest.mark.asyncio
async def test_disabled_while_the_model_runs_discards_the_result(project_work):
    class DisablingLLM(StubLLM):
        async def complete(self, request):
            memory_settings.set_memory_enabled(False)
            return await super().complete(request)

    llm = DisablingLLM(_output(project={"core_auto": "- 关闭后不应落盘", "memories": []}))
    result = await _run(project_work, llm)

    assert result["status"] == "skipped"
    assert result["reason"] == "disabled"
    assert "关闭后不应落盘" not in memory.read_core_document(memory.SCOPE_PROJECT, project_work)
    memory_settings.set_memory_enabled(True)


@pytest.mark.asyncio
async def test_concurrent_pass_is_refused_not_merged(project_work):
    handle = dreaming.acquire_dream_lock(memory.SCOPE_PROJECT, project_work)
    assert handle is not None
    try:
        llm = StubLLM(_output(project={"core_auto": "- 并发", "memories": []}))
        result = await _run(project_work, llm)
        assert result["status"] == "skipped"
        assert result["reason"] == "busy"
        assert llm.requests == []
    finally:
        dreaming.release_dream_lock(handle)


@pytest.mark.asyncio
async def test_cooldown_blocks_a_second_automatic_pass(project_work):
    llm = StubLLM(_output(project={"core_auto": "", "memories": []}))

    first = await dreaming.dream_session(
        llm_client=llm,
        model_id="test/model",
        work_root=project_work,
        scope="project",
        session_id="s1",
        turns=_turns(),
        now=time.time(),
    )
    assert first["status"] == "applied"

    second = await dreaming.dream_session(
        llm_client=llm,
        model_id="test/model",
        work_root=project_work,
        scope="project",
        session_id="s2",
        turns=_turns(),
        now=time.time(),
    )
    assert second["status"] == "skipped"
    assert second["reason"] == "cooldown"

    forced = await dreaming.dream_session(
        llm_client=llm,
        model_id="test/model",
        work_root=project_work,
        scope="project",
        session_id="s2",
        turns=_turns(),
        force=True,
        now=time.time(),
    )
    assert forced["status"] == "applied"


# ---------------------------------------------------------------------------
# Forgotten entries
# ---------------------------------------------------------------------------


def test_forgotten_entries_are_persisted_with_the_tier(project_work):
    dreaming.record_forgotten(memory.SCOPE_PROJECT, project_work, "notes/old.md", title="旧结论")

    state = dreaming.load_state(memory.SCOPE_PROJECT, project_work)
    assert state["forgotten"][0]["path"] == "notes/old.md"
    assert state["forgotten"][0]["title"] == "旧结论"


@pytest.mark.asyncio
async def test_forgotten_entries_reach_the_prompt(project_work):
    dreaming.record_forgotten(memory.SCOPE_PROJECT, project_work, "notes/old.md", title="旧结论")
    llm = StubLLM(_output())

    await _run(project_work, llm)

    assert llm.requests, "the model must have been called"
    prompt = "\n".join(str(message.content) for message in llm.requests[0].messages)
    assert "notes/old.md" in prompt
    assert "忘记" in prompt or "forgotten" in prompt.lower()


# ---------------------------------------------------------------------------
# Turn-end trigger (what `_run_core_turn` actually calls)
# ---------------------------------------------------------------------------


class _AsyncCM:
    def __init__(self, value=None):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, *exc):
        return False


class _FakePersistence:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    async def load_metadata(self, db, thread_id):
        return self.snapshot

    async def find_turn_event(self, db, *, thread_id, turn_id, terminal_only=False, run_id=None, method=None):
        if method == "turn/started":
            return next(iter(self.snapshot.get("starts", [])), None)
        assert terminal_only
        return self.snapshot.get("terminals", {}).get(turn_id)


class _FakeHost:
    def __init__(self, llm_client, session_store=None):
        self.llm_client = llm_client
        self.session_store = session_store


class _FakeContext:
    def __init__(self, snapshot, llm_client, session_store=None):
        self.persistence = _FakePersistence(snapshot)
        self.host = _FakeHost(llm_client, session_store)

    def session_factory(self):
        return _AsyncCM(None)


def _outline_snapshot(prompt: str, response: str = "了解。") -> dict:
    return {
        "thread_id": "s1",
        "items": {
            "u1": {"type": "userMessage", "turn_id": "t1", "content": prompt, "seq": 1, "status": "completed"},
            "a1": {"type": "agentMessage", "turn_id": "t1", "content": "intermediate", "seq": 2},
        },
        "item_order": ["u1", "a1"],
        "terminals": {"t1": _terminal("t1", 3, "completed", response)},
    }


def _terminal(turn_id, seq, status, answer):
    return SimpleNamespace(turn_id=turn_id, seq=seq, thread_id="s1", parent_item_id=None,
                           payload={"kind": "status", "status": status,
                                    "payload": {"type": "turn", "status": status, "message": answer}})


@pytest.mark.asyncio
async def test_turn_end_pass_dreams_only_the_new_turns(project_work, monkeypatch):
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _current_model: "test/model")
    llm = StubLLM(_output(project={"core_auto": "- 用户偏好方案先行", "memories": []}))
    prompt = (
        "我们约定：以后先写方案再实现，方案放进方案目录；改代码前先写验收测试，"
        "只跑本次新增的相关测试；界面改动优先复用已有控件。" * 5
    )

    context = _FakeContext(_outline_snapshot(prompt), llm)

    result = await dreaming.maybe_dream_after_turn(
        context=context, thread_id="s1", work_root=str(project_work), force=True
    )

    assert result["status"] == "applied"
    assert "用户偏好方案先行" in memory.read_core_document(memory.SCOPE_PROJECT, project_work)
    state = dreaming.load_state(memory.SCOPE_PROJECT, project_work)
    # 游标记的是「这一轮」的序号（用户条目的 seq），下一轮从它之后继续。
    assert state["sessions"]["s1"]["last_seq"] == 1

    # 同一段对话不会被反复整理：游标之后没有新回合就不再调用模型。
    calls_before = len(llm.requests)
    again = await dreaming.maybe_dream_after_turn(
        context=context, thread_id="s1", work_root=str(project_work), force=True
    )
    assert again["status"] == "skipped"
    assert again["reason"] == "no_new_turns"
    assert len(llm.requests) == calls_before


@pytest.mark.asyncio
async def test_turn_end_pass_skips_without_a_model(project_work):
    context = _FakeContext(_outline_snapshot("随便聊聊。"), None)
    result = await dreaming.maybe_dream_after_turn(
        context=context, thread_id="s1", work_root=str(project_work), force=True
    )
    assert result["status"] == "skipped"
    assert result["reason"] == "no_model"


@pytest.mark.asyncio
async def test_memory_dream_uses_current_chat_model_before_other_recent_chat_models(
    project_work, isolated_config_root,
):
    from lamtools_core.config.model_selection import SCENE_CHAT, remember_scene_model

    providers = isolated_config_root / "providers"
    providers.mkdir(parents=True, exist_ok=True)
    (providers / "p.jsonc").write_text(
        json.dumps({"id": "p", "name": "Provider", "base_url": "https://example.test/v1"}),
        encoding="utf-8",
    )
    models = isolated_config_root / "models"
    models.mkdir(exist_ok=True)
    for model_id in ("current", "latest"):
        (models / f"{model_id}.jsonc").write_text(
            json.dumps({"id": model_id, "model_id": model_id, "provider_id": "p"}),
            encoding="utf-8",
        )
    remember_scene_model(SCENE_CHAT, "latest")
    llm = StubLLM(_output())
    store = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(metadata={"model_id": "current"})))
    context = _FakeContext(_outline_snapshot("需要整理的内容"), llm, session_store=store)

    result = await dreaming.maybe_dream_after_turn(
        context=context, thread_id="s1", work_root=str(project_work), force=True,
    )

    assert result["status"] == "applied"
    assert [request.model for request in llm.requests] == ["current"]


@pytest.mark.asyncio
@pytest.mark.parametrize("edited", ["用户刚保存的普通编辑。", ""])
async def test_an_inflight_dream_preserves_edits_and_clears(project_work, edited):
    scope = memory.SCOPE_PROJECT
    memory.write_core_document(scope, project_work, "旧的核心认知。")

    class EditingModel(StubLLM):
        async def complete(self, request):
            assert "旧的核心认知。" in request.messages[-1].content
            memory.write_core_document(scope, project_work, edited)
            return await super().complete(request)

    result = await _run(project_work, EditingModel(_output(project={"core": "旧版本的整理结果。"})))

    assert result["status"] == "applied"
    assert not result["written"]
    assert memory.read_core_document(scope, project_work) == edited


@pytest.mark.asyncio
async def test_an_inflight_dream_cannot_recreate_a_deleted_memory(project_work):
    scope = memory.SCOPE_PROJECT
    path = "notes/old.md"
    memory.write_memory(scope, project_work, path, "用户要忘记的内容。")

    class DeletingModel(StubLLM):
        async def complete(self, request):
            memory.delete_memory(scope, project_work, path)
            dreaming.record_forgotten(scope, project_work, path)
            return await super().complete(request)

    llm = DeletingModel(_output(project={"memories": [
        {"path": "notes/./old.md", "content": "用户要忘记的内容。"},
        {"path": "notes/new.md", "content": "应保留的另一条记忆。"},
    ]}))
    result = await _run(project_work, llm)

    assert result["written"] == [{"scope": scope, "path": "notes/new.md"}]
    assert not (memory.memory_root(scope, project_work) / path).exists()


@pytest.mark.asyncio
async def test_only_one_pass_runs_at_a_time(project_work, monkeypatch):
    # A pass in another project can still write the shared global tier; the
    # process therefore serializes passes instead of letting them interleave.
    monkeypatch.setattr(dreaming, "_PASS_ACTIVE", True)
    llm = StubLLM(_output(project={"core_auto": "- 不应写入", "memories": []}))

    result = await _run(project_work, llm)

    assert result["status"] == "skipped"
    assert result["reason"] == "busy"
    assert llm.requests == []
    assert "不应写入" not in memory.read_core_document(memory.SCOPE_PROJECT, project_work)


def test_a_stale_lock_is_reclaimed(project_work):
    import os
    import time

    root = memory.memory_root(memory.SCOPE_PROJECT, project_work)
    lock = root / dreaming.STATE_DIRNAME / dreaming.LOCK_FILENAME
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("999999 0", encoding="utf-8")
    stale = time.time() - dreaming.DREAM_LOCK_STALE_SECONDS - 60
    os.utime(lock, (stale, stale))

    acquired = dreaming.acquire_dream_lock(memory.SCOPE_PROJECT, project_work)
    try:
        assert acquired is not None, "a dead pass must not block later passes"
    finally:
        dreaming.release_dream_lock(acquired)
    assert not lock.exists()


def test_a_corrupt_state_file_falls_back_to_defaults(project_work):
    state_path = dreaming._state_path(memory.SCOPE_PROJECT, project_work)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text("{ not json", encoding="utf-8")

    state = dreaming.load_state(memory.SCOPE_PROJECT, project_work)

    assert state["version"] == 1
    assert state["sessions"] == {}
    assert state["last_error"] == ""


@pytest.mark.asyncio
async def test_sqlite_approval_gap_until_true_terminal_then_batch_once(project_work, monkeypatch):
    """Real event store + user projection. An accepted input and a finished tool are not a finished turn."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from lamtools_core.app.core_db import CoreAppEvent
    from lamtools_core.app.event_store import AppEventInput, SqlAlchemyAppEventStore
    from lamtools_core.app.snapshot_store import CoreAppSnapshotProjector
    from lamtools_core.event import RunItemEvent

    engine = create_async_engine(f"sqlite+aiosqlite:///{project_work / 'synthetic.db'}")
    sf = async_sessionmaker(engine, expire_on_commit=False)
    store = SqlAlchemyAppEventStore(CoreAppEvent, protocol_version="test.v1")
    projector = CoreAppSnapshotProjector()
    snapshot = projector.empty("s1")
    llm = StubLLM(_output())
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _: "test/model")
    ctx = SimpleNamespace(persistence=SimpleNamespace(
        load_metadata=AsyncMock(return_value=snapshot), find_turn_event=store.find_turn_event,
    ), session_factory=sf, host=_FakeHost(llm))

    def run(**kwargs):
        return dreaming.maybe_dream_after_turn(context=ctx, thread_id="s1", work_root=str(project_work), **kwargs)

    async def user(turn_id, prompt, **payload):
        async with sf.begin() as db:
            ev = await store.append(db, AppEventInput(
                thread_id="s1", turn_id=turn_id, item_id=f"{turn_id}-user", method="item/started",
                payload={"type": "userMessage", "status": "completed", "content": prompt, **payload},
            ))
        projector.apply_in_place(snapshot, ev)
        return ev.seq

    async def frame(turn_id, kind, item, status, body, run_id=""):
        async with sf.begin() as db:
            event = RunItemEvent(kind=kind, thread_id="s1", turn_id=turn_id, run_id=run_id,
                                 item_id=item, status=status, payload=body)
            ev = await store.append_run_item_event(db, event)
        projector.apply_in_place(snapshot, ev)

    async def terminal(turn_id, status, answer):
        await frame(turn_id, "status", turn_id + ":terminal", status,
                    {"type": "turn", "status": status, "message": answer})

    try:
        async with engine.begin() as conn:
            await conn.run_sync(CoreAppEvent.__table__.create)
        for i, status in enumerate(("completed", "failed", "cancelled", "skipped", "error", "interrupted",
                                    "waiting", "running", "paused", "stopping", "queued")):
            async with sf.begin() as db:
                for attempt, kind, typ in (("new", "status", "turn"), ("old", "status", "turn"), ("new", "tool_result", "dynamicToolCall")):
                    ev = RunItemEvent(kind=kind, thread_id="matrix", turn_id=status, run_id=attempt,
                                      status=status, payload={"type": typ, "status": status})
                    await store.append_run_item_event(db, ev)
                found = await store.find_turn_event(db, thread_id="matrix", turn_id=status, terminal_only=True, run_id="new")
                if i < 6:
                    assert found.payload["run_id"] == "new" and found.payload["kind"] == "status"
                else:
                    assert found is None
        await user("A", "real first question")
        await frame("A", "message", "a-middle", "completed", {"type": "agentMessage", "content": "LIVE-DRAFT"})
        await frame("A", "tool_result", "a-tool", "completed", {"type": "dynamicToolCall"})
        await frame("A", "approval_request", "a-approval", "waiting", {"type": "serverRequest"})
        # Deliberately more misleading than the incident: even the outer turn
        # and session report completion while there is no terminal commit.
        snapshot["turns"]["A"]["status"] = snapshot["status"] = "completed"
        await user("B", "real second question")
        await terminal("B", "completed", "B-FINAL")
        await user("C", "FAILED-SECRET")
        await terminal("C", "failed", "C-FAILURE")
        await user("D", "CANCELLED-SECRET")
        await terminal("D", "cancelled", "D-CANCELLED")
        end = await user("SKIP", "SKIPPED-SECRET")
        await terminal("SKIP", "skipped", "SKIPPED-SECRET")
        # Last accepted prompt is still running, despite the completed tool item.
        await user("E", "RUNNING-SECRET")
        await frame("E", "message", "e-middle", "completed", {"type": "agentMessage", "content": "E-DRAFT"})
        for flags in [{}, {"force": True}, {"ignore_size_gate": True}]:
            assert (await run(**flags))["status"] == "skipped"
        assert not llm.requests
        assert not dreaming.load_state("project", project_work)["sessions"]
        await frame("A", "approval_response", "a-approval", "completed", {"type": "serverRequest"})
        assert (await run(force=True))["status"] == "skipped"
        await terminal("A", "completed", "A-FINAL")
        assert (await run(ignore_size_gate=True))["turns"] == 2
        assert dreaming.load_state("project", project_work)["sessions"]["s1"]["last_seq"] == end
        sent = llm.requests[0].messages[-1].content
        assert sent.index("real first question") < sent.index("A-FINAL") < sent.index("real second question") < sent.index("B-FINAL")
        assert all(word not in sent for word in ["DRAFT", "FAILED-SECRET", "CANCELLED-SECRET", "SKIPPED-SECRET", "RUNNING-SECRET"])
        assert (await run(force=True))["status"] == "skipped"
        assert len(llm.requests) == 1
        await terminal("E", "completed", "E-FINAL")
        assert (await run(ignore_size_gate=True))["reason"] == "cooldown"
        assert (await run(force=True))["turns"] == 1
        assert "E-FINAL" in llm.requests[1].messages[-1].content
        assert "A-FINAL" not in llm.requests[1].messages[-1].content
        await user("F", "resume with a new execution")
        await frame("F", "status", "F:paused", "paused", {"type": "turn", "status": "paused"}, "retired")
        async with sf.begin() as db:
            resume = await store.append(db, AppEventInput(thread_id="s1", turn_id="F", method="turn/started",
                 payload={"status": "running", "resumed": True, "run_id": "fresh"}))
            steering = await store.append(db, AppEventInput(thread_id="s1", turn_id="F", method="turn/steered",
                payload={"type": "turn", "input": [{"type": "text", "text": "resume guidance"}], "guidance_id": "g"}))
        projector.apply_in_place(snapshot, resume)
        projector.apply_in_place(snapshot, steering)
        assert snapshot["turns"]["F"]["seq"] > resume.seq  # steering updates the projection, not the accepted execution
        async def finish_attempt(attempt, answer):
            await frame("F", "status", "F:terminal", "completed",
                        {"type": "turn", "status": "completed", "message": answer}, attempt)
        await finish_attempt("retired", "STALE")
        assert (await run(force=True))["reason"] == "no_new_turns"
        await finish_attempt("fresh", "CURRENT-FINAL")
        # The late stale frame is now the last terminal under the logical ID,
        # and overwrote the projected run id. The durable Resume still owns it.
        await finish_attempt("retired", "LATER-STALE")
        assert (await run(force=True))["turns"] == 1
        assert "CURRENT-FINAL" in llm.requests[-1].messages[-1].content
        assert "STALE" not in llm.requests[-1].messages[-1].content
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_terminal_failures_advance_without_a_model_attempt(project_work, monkeypatch):
    ctx = _FakeContext(_outline_snapshot("failed private input"), StubLLM(_output()))
    ctx.persistence.snapshot["terminals"]["t1"] = _terminal("t1", 3, "cancelled", "private")
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _: pytest.fail("no model needed"))
    for _ in range(2):
        result = await dreaming.maybe_dream_after_turn(context=ctx, thread_id="s1", work_root=str(project_work), force=True)
        assert result["reason"] == "no_new_turns"
    state = dreaming.load_state("project", project_work)
    assert state["sessions"]["s1"]["last_seq"] == 1 and not state["last_dream_at"]
    assert not ctx.host.llm_client.requests


@pytest.mark.asyncio
async def test_stale_trigger_cannot_redigest_or_overrun_truncation(project_work, monkeypatch):
    llm = StubLLM(_output())
    monkeypatch.setattr(dreaming, "DREAM_MAX_TURNS", 1)
    pending = _turns(2)
    assert (await _run(project_work, llm, pending, examined_through=5))["turns"] == 1
    assert dreaming.load_state("project", project_work)["sessions"]["s1"]["last_seq"] == 1
    assert (await _run(project_work, llm, pending, examined_through=5))["turns"] == 1
    assert (await _run(project_work, llm, pending, examined_through=5))["reason"] == "no_new_turns"
    assert len(llm.requests) == 2
    assert "[turn seq 1]" not in llm.requests[1].messages[-1].content
    assert dreaming.load_state("project", project_work)["sessions"]["s1"]["last_seq"] == 5


@pytest.mark.asyncio
async def test_sweep_budget_fairness_and_manual_scope(monkeypatch):
    assert dreaming.DREAM_SWEEP_SECONDS == 30 * 60
    sessions = [SimpleNamespace(id=str(i), metadata={"work_root": "old" if i == 11 else "recent"},
                                updated_at=f"{20-i:02}") for i in range(12)]
    ctx = SimpleNamespace(host=SimpleNamespace(session_store=SimpleNamespace(list=AsyncMock(return_value=sessions))))
    supervisor = dreaming.DreamSupervisor(context=ctx)
    checked = []
    async def fake(**kwargs):
        ident = kwargs["thread_id"]
        checked.append((ident, kwargs["force"]))
        return {"model_attempted": ident in {"9", "10", "11"}, "status": "failed"}
    monkeypatch.setattr(dreaming, "maybe_dream_after_turn", fake)
    await supervisor._sweep()
    assert checked == [(str(i), False) for i in range(10)]
    await supervisor._sweep()
    assert checked[-1] == ("10", False)
    await supervisor._sweep(force=True, wanted="old")
    assert checked[-1] == ("11", True)


def test_background_prefix_is_shared_and_only_turn_suffix_varies(project_work):
    one = dreaming.build_dream_messages(work_root=project_work, session_id="session-A", turns=_turns(1, text="FIRST"))
    two = dreaming.build_dream_messages(work_root=project_work, session_id="session-B", turns=_turns(1, text="SECOND"))
    assert one[0].content.encode() == two[0].content.encode()
    delim = "## New conversation turns to digest"
    assert one[1].content.split(delim)[0].encode() == two[1].content.split(delim)[0].encode()
    assert "FIRST" not in two[1].content and "SECOND" not in one[1].content


@pytest.mark.asyncio
async def test_resumed_turn_rejects_earlier_attempt_terminal(project_work, monkeypatch):
    llm = StubLLM(_output())
    snap = _outline_snapshot("original question", "OLD-ANSWER")
    snap["turns"] = {"t1": {"turn_id": "t1", "status": "running", "seq": 12, "resumed": True}}
    snap["starts"] = [SimpleNamespace(seq=12, method="turn/started", turn_id="t1",
                                      payload={"resumed": True, "run_id": "new"})]
    ctx = _FakeContext(snap, llm)
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _: "test/model")
    async def run():
        return await dreaming.maybe_dream_after_turn(context=ctx, thread_id="s1", work_root=str(project_work), force=True)
    assert (await run())["reason"] == "no_new_turns"
    assert not llm.requests
    stale = snap["terminals"]["t1"]
    stale.seq = 14  # a late write from the retired attempt
    stale.payload["run_id"] = "old"
    assert (await run())["reason"] == "no_new_turns"
    snap["terminals"]["t1"] = _terminal("t1", 15, "completed", "NEW-FINAL")
    snap["terminals"]["t1"].payload["run_id"] = "new"
    assert (await run())["turns"] == 1
    assert "NEW-FINAL" in llm.requests[0].messages[-1].content
    assert "OLD-ANSWER" not in llm.requests[0].messages[-1].content


@pytest.mark.asyncio
async def test_sweep_and_manual_overlap_make_one_request(project_work, monkeypatch):
    import asyncio
    entered = asyncio.Event()
    release = asyncio.Event()
    class WaitingModel(StubLLM):
        async def complete(self, req):
            entered.set()
            await release.wait()
            return await super().complete(req)
    model = WaitingModel(_output())
    ctx = _FakeContext(_outline_snapshot("one question"), model)
    async def run(**flags):
        return await dreaming.maybe_dream_after_turn(context=ctx, thread_id="s1", work_root=str(project_work), **flags)
    monkeypatch.setattr(dreaming, "_background_model_id", lambda _: "test/model")
    scheduled = asyncio.create_task(run(ignore_size_gate=True))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert (await run(force=True))["reason"] == "busy"
    finally:
        release.set()
        await scheduled
    assert (await run(force=True))["reason"] == "no_new_turns"
    assert len(model.requests) == 1
