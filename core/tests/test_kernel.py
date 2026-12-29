"""Tests for lamtools_core.kernel module.

Uses mock RuntimeKit, LLMClient, StateStore, and EventSink to verify
CoreLoopKernel behavior without any business logic.
"""

import asyncio
import logging
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from lamtools_core.context_compaction import (
    COMPACTION_PROMPT,
    CompactionExecution,
    ContextCompactionResult,
)
from lamtools_core.event import CollectingEventSink, CoreEvent, EventSink
from lamtools_core.app.base_agent import core_events_to_run_items
from lamtools_core.kernel import (
    CoreLoopKernel,
    KernelError,
    KernelResult,
    KernelStep,
    KernelTurn,
    LoopDecision,
    LoopPhase,
    LoopPolicy,
    ModelCallError,
    RuntimeKit,
    VerificationResult,
)
from lamtools_core.kernel.loop import (
    _repair_incomplete_tool_history,
    _retained_history_messages,
)
from lamtools_core.llm import (
    HISTORICAL_TAIL_SYSTEM_MESSAGE_MARKER,
    TAIL_SYSTEM_MESSAGE_MARKER,
    ChatMessage,
    LLMClient,
    LLMRequest,
    LLMResponse,
    LLMStreamEvent,
    LLMToolCall,
)
from lamtools_core.llm.helpers import normalize_usage
from lamtools_core.llm.policy import RetryPolicy
from lamtools_core.prompt import PromptContext
from lamtools_core.runtime import (
    InMemoryRuntimeStateStore,
    RuntimeState,
    RuntimeStateStore,
    RuntimeTaskRegistry,
    RuntimeToolStep,
    RuntimeTurnInput,
)
from lamtools_core.tool import ToolCall, ToolResult


def _is_compaction_request(request: LLMRequest) -> bool:
    return bool(
        request.messages
        and request.messages[-1].role == "user"
        and request.messages[-1].metadata.get("key") == "context_compaction_instruction"
        and COMPACTION_PROMPT in str(request.messages[-1].content)
    )


def test_partial_tool_arguments_do_not_emit_content_streaming_placeholder():
    summary = CoreLoopKernel._summarize_partial_tool_arguments(
        '{"path":"index.html","content":"<html>'
    )

    assert summary == {"path": "index.html"}


def test_incomplete_tool_history_is_closed_before_next_user_message():
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-1", name="search_files", arguments={})],
        ),
        ChatMessage(role="user", content="continue"),
    ]

    repaired = _repair_incomplete_tool_history(messages)

    assert [message.role for message in repaired] == ["user", "assistant", "tool", "user"]
    assert repaired[2].tool_call_id == "call-1"
    assert "interrupted" in str(repaired[2].content)
    assert repaired[2].metadata["history_repair"] == "interrupted_tool_call"


def test_orphaned_tool_result_is_relabelled_as_user_context():
    """A tool result no call can own must not stay in the tool role.

    Corrupted histories already persisted (guidance interleaved into a tool
    batch) reach a provider that rejects them outright, so loading repairs the
    order: the payload survives as user-role context, merged into the previous
    user message instead of creating two user turns in a row.
    """
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-1", name="run_command", arguments={})],
        ),
        ChatMessage(role="tool", tool_call_id="call-1", content="status: ok\nfirst"),
        ChatMessage(role="user", content="change of plan"),
        ChatMessage(
            role="tool",
            tool_call_id="call-2",
            content="status: blocked\nSkipped because new user guidance changed the active turn.",
        ),
    ]

    repaired = _repair_incomplete_tool_history(messages)

    assert [message.role for message in repaired] == ["user", "assistant", "tool", "user"]
    assert repaired[2].tool_call_id == "call-1"
    assert "change of plan" in str(repaired[3].content)
    assert "Skipped because new user guidance" in str(repaired[3].content)
    assert repaired[3].metadata["history_repair"] == "orphaned_tool_result"


def test_leading_orphaned_tool_result_becomes_a_user_message():
    repaired = _repair_incomplete_tool_history([
        ChatMessage(role="tool", tool_call_id="call-x", content="status: ok\nstale"),
        ChatMessage(role="user", content="continue"),
    ])

    assert [message.role for message in repaired] == ["user", "user"]
    assert "stale" in str(repaired[0].content)
    assert repaired[0].metadata["history_repair"] == "orphaned_tool_result"


def test_history_repair_is_reported_in_backend_log(caplog):
    """A repaired load must leave one greppable warning in the backend log.

    The repair is silent otherwise: the stored history still looks fine, while
    the provider receives a different prefix and the cache is re-read once.
    """
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-1", name="search_files", arguments={})],
        ),
        ChatMessage(role="user", content="continue"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-2", name="run_command", arguments={})],
        ),
        ChatMessage(role="tool", tool_call_id="call-2", content="status: ok\nfirst"),
        ChatMessage(role="tool", tool_call_id="call-9", content="status: ok\norphan"),
    ]

    with caplog.at_level(logging.WARNING, logger="lamtools_core.kernel.loop"):
        repaired = _repair_incomplete_tool_history(messages, session_id="sid-42")

    assert [message.role for message in repaired] == [
        "user", "assistant", "tool", "user", "assistant", "tool", "user",
    ]
    records = [
        record for record in caplog.records
        if "[kernel:history-repair]" in record.getMessage()
    ]
    assert len(records) == 1
    text = records[0].getMessage()
    assert "session=sid-42" in text
    assert "dangling_calls=1" in text
    assert "orphan_results=1" in text
    assert "first_repair_index=2" in text
    assert "call-1" in text
    assert "call-9" in text


def test_clean_history_produces_no_repair_log(caplog):
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-1", name="search_files", arguments={})],
        ),
        ChatMessage(role="tool", tool_call_id="call-1", content="status: ok"),
    ]

    with caplog.at_level(logging.WARNING, logger="lamtools_core.kernel.loop"):
        _repair_incomplete_tool_history(messages, session_id="sid-clean")

    assert not [
        record for record in caplog.records
        if "[kernel:history-repair]" in record.getMessage()
    ]


def _tool_pairing_is_valid(messages: list[ChatMessage]) -> bool:
    """Provider rule: the tool results answering a ``tool_calls`` message follow it at once."""
    pending: set[str] = set()
    for message in messages:
        if message.role == "tool":
            call_id = str(message.tool_call_id or "")
            if not pending or call_id not in pending:
                return False
            pending.discard(call_id)
            continue
        if pending:
            return False
        if message.role == "assistant":
            pending = {
                str(call.id)
                for call in message.tool_calls
                if str(call.id or "").strip()
            }
    return not pending


def test_orphaned_result_never_splits_the_pending_tool_block():
    """A result whose id no call owns must not push a user turn into the block.

    Real session 0efb3530 (2026-11-14): the stored result for ``read_file``
    carried an id from a different model response, so the repair rewrote it as a
    ``user`` message *between* the assistant message and the two results it owed.
    DeepSeek rejected that request with 400 "An assistant message with
    'tool_calls' must be followed by tool messages ... (insufficient tool
    messages following tool_call ...)" and the whole turn died without a retry.
    """
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[
                LLMToolCall(id="call-A", name="read_file", arguments={}),
                LLMToolCall(id="call-B", name="run_command", arguments={}),
            ],
        ),
        ChatMessage(role="tool", name="read_file", tool_call_id="call-X", content="stale file"),
        ChatMessage(role="tool", name="run_command", tool_call_id="call-B", content="status: ok"),
        ChatMessage(role="assistant", content="done"),
    ]

    repaired = _repair_incomplete_tool_history(messages, session_id="sid-mid-block-orphan")

    assert [message.role for message in repaired] == [
        "user", "assistant", "tool", "tool", "user", "assistant",
    ]
    # The real result keeps its tool role; the unanswered call is closed in place.
    assert repaired[2].tool_call_id == "call-B"
    assert repaired[3].tool_call_id == "call-A"
    assert repaired[3].metadata["history_repair"] == "interrupted_tool_call"
    # The orphaned payload survives, but only after the block is closed.
    assert "stale file" in str(repaired[4].content)
    assert repaired[4].metadata["history_repair"] == "orphaned_tool_result"
    assert _tool_pairing_is_valid(repaired)


def test_repaired_history_is_stable_and_reaches_a_valid_shape():
    """Running the repair on its own output must be a no-op (twice-broken data)."""
    messages = [
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[
                LLMToolCall(id="call-A", name="read_file", arguments={}),
                LLMToolCall(id="call-B", name="run_command", arguments={}),
            ],
        ),
        ChatMessage(role="tool", tool_call_id="call-X", content="stale one"),
        ChatMessage(role="tool", tool_call_id="call-B", content="status: ok"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-C", name="computer_use", arguments={})],
        ),
        ChatMessage(role="tool", tool_call_id="call-Y", content="stale two"),
        ChatMessage(role="user", content="continue"),
    ]

    once = _repair_incomplete_tool_history(messages, session_id="sid-stable")
    twice = _repair_incomplete_tool_history(once, session_id="sid-stable")

    assert _tool_pairing_is_valid(once)
    assert twice is once


def test_repair_never_mutates_the_messages_it_is_given():
    """The repair also runs on the live request, so it must not edit shared objects."""
    shared_user = ChatMessage(role="user", content="original question")
    messages = [
        shared_user,
        ChatMessage(role="tool", tool_call_id="call-X", content="status: ok\nstale"),
    ]

    repaired = _repair_incomplete_tool_history(messages, session_id="sid-purity")

    assert shared_user.content == "original question"
    assert shared_user.metadata.get("history_repair") is None
    assert "stale" in str(repaired[0].content)
    assert repaired[0] is not shared_user


def test_clean_history_is_returned_unchanged():
    """No rewrite, no copy: a clean request must stay byte-identical (prompt cache)."""
    messages = [
        ChatMessage(role="system", content="rules"),
        ChatMessage(role="user", content="start"),
        ChatMessage(
            role="assistant",
            tool_calls=[LLMToolCall(id="call-1", name="search_files", arguments={})],
        ),
        ChatMessage(role="tool", tool_call_id="call-1", content="status: ok"),
        ChatMessage(role="assistant", content="done"),
    ]

    assert _repair_incomplete_tool_history(messages, session_id="sid-clean-copy") is messages


@pytest.mark.asyncio
async def test_kernel_re_pairs_tool_messages_before_dispatch():
    """Whatever path builds the request, an invalid tool pairing never ships."""

    class DamagedRequestKit(MockRuntimeKit):
        async def build_model_request(self, state, context):
            return LLMRequest(
                messages=[
                    ChatMessage(role="user", content="start"),
                    ChatMessage(
                        role="assistant",
                        tool_calls=[
                            LLMToolCall(id="call-A", name="read_file", arguments={}),
                            LLMToolCall(id="call-B", name="run_command", arguments={}),
                        ],
                    ),
                    ChatMessage(role="tool", tool_call_id="call-X", content="stale file"),
                    ChatMessage(role="tool", tool_call_id="call-B", content="status: ok"),
                ],
                model="mock-model",
            )

    llm = CapturingLLMClient()
    kernel = _make_kernel(
        DamagedRequestKit(steps=[MockKitStep(reply="done", decision="done")]),
        llm_client=llm,
    )

    result = await kernel.run(_make_turn_input())

    assert result.decision == "done"
    sent = llm.last_request.messages
    assert _tool_pairing_is_valid(sent)
    assert [message.role for message in sent] == ["user", "assistant", "tool", "tool", "user"]


def test_retained_history_keeps_the_original_not_the_request_copy():
    """A request-bound degraded copy must map back to its durable original.

    user:“图片以原图发送，那么在压缩之后还是以原图追加吗？”+压缩保留的消息按 history_seq
    找回原始对象，避免图片被请求期副本的 id 过滤掉，或把低清副本写回存储。
    """
    original = ChatMessage(
        role="tool",
        content="full-resolution image",
        metadata={"history_seq": 7},
    )
    degraded_copy = ChatMessage(
        role="tool",
        content="degraded image",
        metadata={"history_seq": 7, "lam_compaction_resume": True},
    )
    runtime_only = ChatMessage(role="user", content="runtime note")
    synthesized = ChatMessage(role="tool", content="synthesized result")

    result = _retained_history_messages(
        [original],
        [degraded_copy, runtime_only, synthesized],
        {id(degraded_copy), id(runtime_only)},
    )

    assert result[0] is original
    assert result[0].content == "full-resolution image"
    assert result[0].metadata["lam_compaction_resume"] is True
    assert runtime_only not in result
    assert synthesized in result


@pytest.mark.asyncio
async def test_stale_run_takeover_is_recorded_in_state_metadata():
    """A run taken over from a dead process leaves a durable trace.

    The status it had before the takeover and the ownership token that owned it
    are recorded, so a crashed session can be told apart from a clean
    continuation later (2026-09-27).
    """
    import socket

    store = InMemoryStateStore()
    crashed = RuntimeState(
        session_id="stale-session",
        status="running",
        metadata={
            "runtime_owner": {
                "pid": 999_999_999,
                "host": socket.gethostname(),
                "started_at": 0.0,
                "heartbeat_at": 0.0,
            }
        },
    )
    await store.save(crashed)
    kernel = _make_kernel(MockRuntimeKit([MockKitStep(reply="Resumed", decision="done")]), state_store=store)

    result = await kernel.run(_make_turn_input(session_id="stale-session"))

    assert result.decision == "done"
    adopted = result.state.metadata["adopted_stale_run"]
    assert adopted["previous_status"] == "running"
    assert adopted["previous_owner"]["pid"] == 999_999_999


@pytest.mark.asyncio
async def test_clean_continuation_does_not_record_a_takeover():
    """Continuing a session whose previous run finished is not an adoption."""
    import socket

    store = InMemoryStateStore()
    finished = RuntimeState(
        session_id="finished-session",
        status="done",
        metadata={
            "runtime_owner": {
                "pid": 999_999_999,
                "host": socket.gethostname(),
                "started_at": 0.0,
                "heartbeat_at": 0.0,
            }
        },
    )
    await store.save(finished)
    kernel = _make_kernel(MockRuntimeKit([MockKitStep(reply="Next turn", decision="done")]), state_store=store)

    result = await kernel.run(_make_turn_input(session_id="finished-session"))

    assert result.decision == "done"
    assert "adopted_stale_run" not in result.state.metadata


# ---------------------------------------------------------------------------
# Mock implementations
# ---------------------------------------------------------------------------


class InMemoryStateStore:
    """Simple in-memory state store for testing."""

    def __init__(self) -> None:
        self._states: dict[str, RuntimeState] = {}
        self.save_count = 0

    async def get(self, session_id: str) -> RuntimeState | None:
        return self._states.get(session_id)

    async def save(self, state: RuntimeState) -> None:
        self._states[state.session_id] = state
        self.save_count += 1


@dataclass
class MockKitStep:
    """Configuration for one step of the mock kit."""

    reply: str = "working"
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    decision: LoopDecision = "continue"
    verification_passed: bool = False
    verification_required: bool = False
    verification_summary: str = ""
    verification_repair_prompt: str = ""
    verification_attempt: int = 0
    verification_max_attempts: int = 3
    kit_events: list[CoreEvent] = field(default_factory=list)


class MockRuntimeKit:
    """Mock RuntimeKit that follows a scripted sequence of steps."""

    name: str = "mock"
    toolbox = None

    def __init__(self, steps: list[MockKitStep] | None = None) -> None:
        self.steps = steps or [MockKitStep()]
        self._step_index = 0
        self.on_run_start_called = False
        self.on_run_end_called = False
        self.writeback_calls: list[tuple[LoopDecision, ...]] = []
        self.build_context_calls: list[int] = []
        self.context_histories: list[list[ChatMessage]] = []

    def _current_step(self) -> MockKitStep:
        idx = min(self._step_index, len(self.steps) - 1)
        return self.steps[idx]

    async def on_run_start(self, state: RuntimeState, turn_input: RuntimeTurnInput) -> None:
        self.on_run_start_called = True

    async def build_context(
        self,
        state: RuntimeState,
        turn_input: RuntimeTurnInput,
        history: list[ChatMessage],
        step_index: int,
    ) -> PromptContext:
        self.build_context_calls.append(step_index)
        self.context_histories.append(list(history))
        return PromptContext(
            session_id=state.session_id,
            user_message=turn_input.user_message,
            history=history,
        )

    async def build_model_request(
        self,
        state: RuntimeState,
        context: PromptContext,
    ) -> LLMRequest:
        return LLMRequest(
            messages=[ChatMessage(role="user", content="test")],
            model="mock-model",
        )

    async def parse_model_output(
        self,
        state: RuntimeState,
        response: LLMResponse,
    ) -> KernelTurn:
        step = self._current_step()
        self._step_index += 1
        return KernelTurn(
            reply=step.reply,
            tool_calls=step.tool_calls,
            decision_hint=step.decision,
            events=step.kit_events,
        )

    async def execute_tool(
        self,
        state: RuntimeState,
        call: ToolCall,
    ) -> ToolResult:
        # Use the step before the current increment (parse_model_output already incremented)
        idx = min(self._step_index - 1, len(self.steps) - 1)
        step = self.steps[idx]
        # Find matching tool result by call id, or return default
        for tr in step.tool_results:
            if tr.call_id == call.id:
                return tr
        return ToolResult(call_id=call.id, name=call.name, content="mock result")

    async def format_tool_result_for_model(
        self,
        state: RuntimeState,
        call: ToolCall,
        result: ToolResult,
    ) -> ChatMessage:
        return ChatMessage(
            role="tool",
            content=result.content or "tool output",
            tool_call_id=call.id,
            name=call.name,
        )

    async def verify(
        self,
        state: RuntimeState,
        turn: KernelTurn,
        tool_results: list[ToolResult],
    ) -> VerificationResult:
        # Use the step before the current increment (parse_model_output already incremented)
        idx = min(self._step_index - 1, len(self.steps) - 1)
        step = self.steps[idx]
        return VerificationResult(
            passed=step.verification_passed,
            required=step.verification_required,
            summary=step.verification_summary,
            repair_prompt=step.verification_repair_prompt,
            attempt=step.verification_attempt,
            max_attempts=step.verification_max_attempts,
        )

    async def decide_next(
        self,
        state: RuntimeState,
        turn: KernelTurn,
        verification: VerificationResult,
        step: KernelStep,
    ) -> LoopDecision:
        # Use the step_index from the step to get the right decision
        idx = min(step.index, len(self.steps) - 1)
        return self.steps[idx].decision

    async def writeback(
        self,
        state: RuntimeState,
        turn: KernelTurn,
        tool_results: list[ToolResult],
        verification: VerificationResult,
        decision: LoopDecision,
    ) -> None:
        self.writeback_calls.append((decision,))

    async def on_run_end(
        self,
        state: RuntimeState,
        result: KernelResult,
    ) -> None:
        self.on_run_end_called = True


class MockLLMClient:
    """Mock LLM client that returns a fixed response."""

    def __init__(self, response: LLMResponse | None = None) -> None:
        self.response = response or LLMResponse(content="mock response")
        self.call_count = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.call_count += 1
        return self.response

    async def stream(self, request: LLMRequest):
        yield LLMResponse(content="mock stream")


class RecordingSlowToolKit(MockRuntimeKit):
    def __init__(self, steps: list[MockKitStep], delay: float = 0.05) -> None:
        super().__init__(steps)
        self.delay = delay
        self.started: list[str] = []
        self.finished: list[str] = []

    async def execute_tool(
        self,
        state: RuntimeState,
        call: ToolCall,
    ) -> ToolResult:
        self.started.append(call.id)
        await asyncio.sleep(self.delay)
        self.finished.append(call.id)
        return ToolResult(call_id=call.id, name=call.name, content=f"{call.id} done")


class PreflightBlockingToolKit(RecordingSlowToolKit):
    async def preflight_tool_calls(
        self,
        state: RuntimeState,
        calls: list[ToolCall],
    ) -> dict[str, ToolResult]:
        _ = state
        return {
            call.id: ToolResult(call_id=call.id, name=call.name, status="failed", error="blocked")
            for call in calls
        }


class CapturingLLMClient:
    """LLM client that records the final request sent by the kernel."""

    def __init__(self) -> None:
        self.last_request: LLMRequest | None = None
        self.requests: list[LLMRequest] = []
        self.call_count = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.last_request = request
        self.requests.append(request)
        self.call_count += 1
        if _is_compaction_request(request):
            return LLMResponse(content=(
                "1. Current Objective And Done Criteria\n"
                "- Continue the current task.\n\n"
                "2. Active User Instructions\n"
                "- old user 0 requested an earlier constraint.\n"
                "- old user 1 refined the expected behavior.\n\n"
                "3. External Action Authorization\n"
                "- None confirmed.\n\n"
                "4. Confirmed Facts And Decisions\n"
                "- Preserve user decisions and exact paths.\n\n"
                "5. Current Execution State\n"
                "- Old context was reviewed and condensed.\n\n"
                "6. Verification Evidence\n"
                "- No command results in this fixture.\n\n"
                "7. Open Issues, Risks, And Hypotheses\n"
                "- None.\n\n"
                "8. Rejected Or Superseded Directions\n"
                "- None.\n\n"
                "9. Next Actions\n"
                "- Continue from the latest user message."
            ))
        return LLMResponse(content="done")

    async def stream(self, request: LLMRequest):
        raise NotImplementedError


class VerboseCompactionLLMClient(CapturingLLMClient):
    """LLM client that returns an intentionally oversized compaction summary."""

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.last_request = request
        self.requests.append(request)
        self.call_count += 1
        if _is_compaction_request(request):
            return LLMResponse(content=(
                "1. Current Objective And Done Criteria\n"
                "- Continue the current task.\n\n"
                "2. Active User Instructions\n"
                "- Keep the critical user requirement.\n\n"
                "3. External Action Authorization\n"
                "- None confirmed.\n\n"
                "4. Confirmed Facts And Decisions\n"
                "- Preserve only effective information.\n\n"
                "5. Current Execution State\n"
                "- " + ("verbose summary " * 900) + "\n\n"
                "6. Verification Evidence\n"
                "- " + ("tool output " * 900) + "\n\n"
                "7. Open Issues, Risks, And Hypotheses\n"
                "- None.\n\n"
                "8. Rejected Or Superseded Directions\n"
                "- None.\n\n"
                "9. Next Actions\n"
                "- Continue."
            ))
        return LLMResponse(content="done")


class FailingCompactionOnlyLLMClient(CapturingLLMClient):
    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.last_request = request
        self.requests.append(request)
        self.call_count += 1
        if _is_compaction_request(request):
            raise RuntimeError("compaction model unavailable")
        return LLMResponse(content="done")


class FlakyStreamingCompactionLLMClient(CapturingLLMClient):
    def __init__(self, *, compaction_failures: int) -> None:
        super().__init__()
        self.compaction_failures = compaction_failures
        self.stream_requests: list[LLMRequest] = []

    async def stream(self, request: LLMRequest):
        self.stream_requests.append(request)
        if _is_compaction_request(request):
            if self.compaction_failures > 0:
                self.compaction_failures -= 1
                raise RuntimeError("transient compaction model unavailable")
            yield LLMStreamEvent(kind="content_delta", content="1. Current Objective And Done Criteria\n- Continue after retry.\n\n")
            yield LLMStreamEvent(
                kind="content_delta",
                content=(
                    "2. Active User Instructions\n"
                    "- Preserve the compacted user constraints.\n\n"
                    "3. External Action Authorization\n"
                    "- None confirmed.\n\n"
                    "4. Confirmed Facts And Decisions\n"
                    "- Use one retry policy for model calls.\n\n"
                    "5. Current Execution State\n"
                    "- Compaction retried through the shared model path.\n\n"
                    "6. Verification Evidence\n"
                    "- None.\n\n"
                    "7. Open Issues, Risks, And Hypotheses\n"
                    "- None.\n\n"
                    "8. Rejected Or Superseded Directions\n"
                    "- None.\n\n"
                    "9. Next Actions\n"
                    "- Continue."
                ),
            )
            yield LLMStreamEvent(kind="done", metadata={"finish_reason": "stop"})
            return
        raise NotImplementedError


class FailingLLMClient:
    """LLM client that always raises an error."""

    async def complete(self, request: LLMRequest) -> LLMResponse:
        raise RuntimeError("model unavailable")

    async def stream(self, request: LLMRequest):
        raise RuntimeError("model unavailable")
        yield  # make it an async generator  # noqa: unreachable


class SlowLLMClient:
    """LLM client that exceeds the configured timeout."""

    async def complete(self, request: LLMRequest) -> LLMResponse:
        await asyncio.sleep(0.05)
        return LLMResponse(content="too late")

    async def stream(self, request: LLMRequest):
        yield LLMResponse(content="too late")


class SlowToolKit(MockRuntimeKit):
    """RuntimeKit whose tool execution exceeds the configured timeout."""

    async def execute_tool(
        self,
        state: RuntimeState,
        call: ToolCall,
    ) -> ToolResult:
        await asyncio.sleep(0.05)
        return ToolResult(call_id=call.id, name=call.name, content="too late")


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def _make_kernel(
    kit: MockRuntimeKit,
    llm_client: LLMClient | None = None,
    state_store: InMemoryStateStore | None = None,
    event_sink: CollectingEventSink | None = None,
    policy: LoopPolicy | None = None,
    retry_policy: RetryPolicy | None = None,
) -> CoreLoopKernel:
    return CoreLoopKernel(
        kit=kit,
        llm_client=llm_client or MockLLMClient(),
        state_store=state_store or InMemoryStateStore(),
        event_sink=event_sink or CollectingEventSink(),
        policy=policy or LoopPolicy(),
        retry_policy=retry_policy or RetryPolicy(),
    )


def _make_turn_input(
    user_message: str = "hello",
    session_id: str = "test-session",
    user_content: str | list[dict[str, Any]] | None = None,
) -> RuntimeTurnInput:
    return RuntimeTurnInput(
        user_message=user_message,
        user_content=user_content,
        metadata={"session_id": session_id},
    )


# ---------------------------------------------------------------------------
# Tests: Type construction
# ---------------------------------------------------------------------------


class TestKernelTypes:
    def test_loop_decision_values(self):
        decisions: list[LoopDecision] = ["continue", "wait", "done", "failed"]
        assert len(decisions) == 4

    def test_kernel_turn_defaults(self):
        turn = KernelTurn()
        assert turn.reply == ""
        assert turn.tool_calls == []
        assert turn.decision_hint == "continue"
        assert turn.wait_reason == ""
        assert turn.repair_prompt == ""
        assert turn.events == []
        assert turn.metadata == {}

    @pytest.mark.asyncio
    async def test_current_user_content_can_be_multimodal_blocks(self):
        class HistoryEchoKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(messages=context.history, model="mock-model")

        llm = CapturingLLMClient()
        image_content = [
            {"type": "text", "text": "describe this screenshot"},
            {
                "type": "image_url",
                "image_url": {"url": "data:image/png;base64,AA==", "detail": "auto"},
            },
        ]
        kernel = _make_kernel(HistoryEchoKit(steps=[MockKitStep(decision="done")]), llm_client=llm)

        result = await kernel.run(_make_turn_input(user_message="describe this screenshot", user_content=image_content))

        assert result.decision == "done"
        assert llm.last_request is not None
        user_messages = [message for message in llm.last_request.messages if message.role == "user"]
        assert user_messages
        assert user_messages[0].content == image_content

    def test_kernel_turn_with_values(self):
        call = ToolCall(id="c1", name="search", arguments={"q": "test"})
        event = CoreEvent(name="test", category="progress")
        turn = KernelTurn(
            reply="I will search",
            tool_calls=[call],
            decision_hint="continue",
            events=[event],
            metadata={"source": "kit"},
        )
        assert turn.reply == "I will search"
        assert len(turn.tool_calls) == 1
        assert turn.tool_calls[0].name == "search"
        assert len(turn.events) == 1

    def test_verification_result_defaults(self):
        vr = VerificationResult(passed=True)
        assert vr.passed is True
        assert vr.required is False
        assert vr.summary == ""
        assert vr.repair_prompt == ""
        assert vr.checks == []
        assert vr.events == []
        assert vr.metadata == {}

    def test_verification_result_not_done(self):
        """VerificationResult.passed=True does NOT mean task is done."""
        vr = VerificationResult(passed=True, required=True, summary="all checks pass")
        assert vr.passed is True
        # But the task decision is still up to Kit.decide_next

    def test_kernel_step_defaults(self):
        state = RuntimeState(session_id="s1")
        step = KernelStep(index=0, state_before=state)
        assert step.index == 0
        assert step.turn is None
        assert step.tool_steps == []
        assert step.verification is None
        assert step.decision == "continue"
        assert step.error == ""
        assert step.events == []
        assert step.metadata == {}

    def test_kernel_result_defaults(self):
        result = KernelResult(session_id="s1", run_id="r1", decision="done")
        assert result.session_id == "s1"
        assert result.run_id == "r1"
        assert result.decision == "done"
        assert result.message == ""
        assert result.steps == []
        assert result.state is None
        assert result.error == ""
        assert result.metadata == {}

    def test_loop_policy_defaults(self):
        policy = LoopPolicy()
        assert policy.model_timeout_seconds == 360.0
        assert policy.model_retries == 100
        assert policy.empty_response_retries == 3
        assert policy.tool_timeout_seconds is None
        assert policy.emit_debug_events is False
        assert policy.context_window_tokens is None
        assert policy.compact_trigger_ratio == 0.8
        assert policy.compact_limit_ratio == 0.6
        assert policy.compact_summary_output_tokens is None
        assert policy.compact_safety_margin_tokens is None
        assert policy.max_identical_tool_results == 10
        assert policy.consecutive_failure_rounds_threshold == 3
        assert policy.metadata == {}

    def test_kernel_error_hierarchy(self):
        assert issubclass(ModelCallError, KernelError)

    def test_runtime_kit_protocol_checkable(self):
        assert isinstance("not_a_kit", RuntimeKit) is False


# ---------------------------------------------------------------------------
# Tests: Core loop scenarios
# ---------------------------------------------------------------------------


class TestKernelContinue:
    @pytest.mark.asyncio
    async def test_single_continue_then_done(self):
        """Kernel runs one continue step, then done on second step."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="working on it", decision="continue"),
            MockKitStep(reply="all done", decision="done"),
        ])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "all done"
        assert len(result.steps) == 2
        assert result.steps[0].decision == "continue"
        assert result.steps[1].decision == "done"
        assert result.state is not None
        assert result.state.status == "completed"
        assert result.state.turn_count == 2

    @pytest.mark.asyncio
    async def test_continue_updates_turn_count(self):
        """Each continue step increments turn_count."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        store = InMemoryStateStore()
        kernel = _make_kernel(kit, state_store=store)

        result = await kernel.run(_make_turn_input())

        assert result.state is not None
        assert result.state.turn_count == 3


class TestKernelWait:
    @pytest.mark.asyncio
    async def test_wait_saves_state_and_returns(self):
        """Wait saves state as 'waiting' and returns without blocking."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="need more info", decision="wait"),
        ])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "wait"
        assert result.message == "need more info"
        assert result.state is not None
        assert result.state.status == "waiting"
        assert result.state.loop_state == "wait"

        # Verify state was saved
        saved = await store.get(result.state.session_id)
        assert saved is not None
        assert saved.status == "waiting"

        # Verify waiting event was emitted
        waiting_events = [e for e in sink.events if e.name == "runtime.waiting"]
        assert len(waiting_events) == 1

    @pytest.mark.asyncio
    async def test_wait_is_not_failure(self):
        """Wait is a first-class state, not an error or failure."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="wait")])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "wait"
        assert result.error == ""
        assert result.state is not None
        assert result.state.status == "waiting"

    @pytest.mark.asyncio
    async def test_resume_after_wait_continues_step_numbering(self):
        """approval-wait 恢复后 step 编号必须延续：response item id 由
        response_index 生成（{run_id}:response-{index}），若每次 kernel.run 都从
        0 重置，恢复后的新输出复用旧 item id——前端投影按 item_id 合并，新内容
        覆盖旧 part 且排序错乱（ask-user 回复后"输出覆盖 + 审批卡沉底"）。"""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="need more info", decision="wait"),
        ])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        first = await kernel.run(_make_turn_input())
        assert first.decision == "wait"
        assert first.steps[0].index == 0
        # wait 路径保存 state，kernel_steps 保留（跨 run 的 step 计数依据）
        saved = await store.get(first.state.session_id)
        assert isinstance(saved.metadata.get("kernel_steps"), list)
        assert len(saved.metadata["kernel_steps"]) == 1

        # 恢复：同一 session 再跑（模拟 approval 答复后 turn 继续）
        kit2 = MockRuntimeKit(steps=[MockKitStep(reply="all done", decision="done")])
        kernel2 = _make_kernel(kit2, state_store=store)
        resumed = await kernel2.run(_make_turn_input(session_id=first.state.session_id))
        assert resumed.decision == "done"
        assert resumed.steps[0].index == 1  # 延续，不从 0 重置


class TestKernelDone:
    @pytest.mark.asyncio
    async def test_done_completes_run(self):
        """Done marks state as completed and exits loop."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="task finished", decision="done"),
        ])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.state is not None
        assert result.state.status == "completed"
        assert result.state.loop_state == "done"

        # Verify done event
        done_events = [e for e in sink.events if e.name == "runtime.done"]
        assert len(done_events) == 1
        assert isinstance(done_events[0].payload["duration_ms"], int)
        assert done_events[0].payload["duration_ms"] >= 0


class TestKernelFailed:
    @pytest.mark.asyncio
    async def test_failed_marks_state_failed(self):
        """Failed marks state as failed and exits loop."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="something went wrong", decision="failed"),
        ])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert result.state is not None
        assert result.state.status == "failed"
        assert result.state.loop_state == "failed"

        # Verify failed event
        failed_events = [e for e in sink.events if e.name == "runtime.failed"]
        assert len(failed_events) == 1

    @pytest.mark.asyncio
    async def test_setup_failure_converges_instead_of_stranding_running(self):
        """前置段失败（SessionStart hook 抛错）也必须收敛，不能把会话留在 running。

        2026-09-25 审计：mark running / on_run_start / SessionStart /
        UserPromptSubmit / runtime.started 整段裸露在循环的 try 之外，任一抛错
        都会留下 status=running 且没有终态事件。
        """
        kit = MockRuntimeKit(steps=[MockKitStep(reply="unused", decision="done")])
        store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, state_store=store, event_sink=sink)

        async def exploding_hook(state, turn_input):
            raise RuntimeError("SessionStart hook exploded")

        kernel._apply_session_start_hook = exploding_hook  # type: ignore[method-assign]

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert "run setup failed" in result.error
        assert "SessionStart hook exploded" in result.error
        assert result.state is not None
        assert result.state.status == "failed"
        failed_events = [e for e in sink.events if e.name == "runtime.failed"]
        assert len(failed_events) == 1
        # 收敛序列（Kit on_run_end / Stop hook / 终态事件）照常执行
        assert kit.on_run_end_called is True


class TestKernelToolFailure:
    """Tool failure handling — single failures do NOT trigger diagnosis."""

    @pytest.mark.asyncio
    async def test_tool_failure_does_not_auto_fail(self):
        """A single tool failure continues normally without diagnosis injection."""
        failed_tool_result = ToolResult(
            call_id="c1",
            name="search",
            status="failed",
            error="connection timeout",
        )
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="search failed, trying again",
                tool_calls=[ToolCall(id="c1", name="search", arguments={"q": "test"})],
                tool_results=[failed_tool_result],
                decision="continue",
            ),
            MockKitStep(reply="retry succeeded", decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(result.steps) == 2
        assert result.steps[0].tool_steps[0].result.status == "failed"
        # No diagnosis injection for a single failure
        diagnosis_prompts = [
            str(message.content)
            for history in kit.context_histories
            for message in history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert not diagnosis_prompts

    @pytest.mark.asyncio
    async def test_tool_timeout_returns_failed_result_not_kernel_failure(self):
        """Tool timeout becomes a failed ToolResult; single failure, no diagnosis."""
        call = ToolCall(id="c1", name="slow_tool", arguments={})
        kit = SlowToolKit(steps=[
            MockKitStep(tool_calls=[call], decision="done"),
            MockKitStep(reply="done", decision="done"),
        ])
        policy = LoopPolicy(tool_timeout_seconds=0.001)
        kernel = _make_kernel(kit, policy=policy)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        tool_result = result.steps[0].tool_steps[0].result
        assert tool_result is not None
        assert tool_result.status == "failed"
        assert "timed out" in tool_result.error
        # Single failure, no diagnosis
        diagnosis_prompts = [
            str(message.content)
            for history in kit.context_histories
            for message in history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert not diagnosis_prompts

    @pytest.mark.asyncio
    async def test_tool_exception_returns_failed_result_not_kernel_failure(self):
        class RaisingToolKit(MockRuntimeKit):
            async def execute_tool(self, state: RuntimeState, call: ToolCall) -> ToolResult:
                raise TypeError("path must be a string")

        call = ToolCall(id="c1", name="search_files", arguments={"path": None})
        kit = RaisingToolKit(steps=[
            MockKitStep(tool_calls=[call], decision="done"),
            MockKitStep(reply="done", decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        tool_result = result.steps[0].tool_steps[0].result
        assert tool_result is not None
        assert tool_result.status == "failed"
        assert tool_result.metadata["error_type"] == "TypeError"
        assert "path must be a string" in tool_result.error
        # Single failure, no diagnosis
        diagnosis_prompts = [
            str(message.content)
            for history in kit.context_histories
            for message in history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert not diagnosis_prompts


class TestKernelVerification:
    @pytest.mark.asyncio
    async def test_verification_passed_not_auto_done(self):
        """Verification passed does NOT automatically make Kernel done.

        Only Kit.decide_next returning 'done' completes the task.
        """
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="verification passed but more work to do",
                verification_passed=True,
                verification_required=True,
                verification_summary="all checks pass",
                decision="continue",  # Kit decides to continue even though verification passed
            ),
            MockKitStep(
                reply="now truly done",
                decision="done",
            ),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(result.steps) == 2
        # First step: verification passed but decision is continue
        assert result.steps[0].verification is not None
        assert result.steps[0].verification.passed is True
        assert result.steps[0].decision == "continue"

    @pytest.mark.asyncio
    async def test_verification_not_required(self):
        """When verification is not required, it still runs but required=False."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                verification_passed=False,
                verification_required=False,
                decision="done",
            ),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.steps[0].verification is not None
        assert result.steps[0].verification.required is False


class TestKernelUnboundedLoop:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("first_verification_passes", [False, True])
    async def test_steering_remains_open_during_completion_verification(self, first_verification_passes):
        from lamtools_core.runtime import CompletionResult
        registry = RuntimeTaskRegistry()
        registry.accept_run("gate-thread", "gate-run")
        registry.register("gate-thread", asyncio.current_task(), run_id="gate-run")
        accepted = []
        class Gate:
            calls = 0
            async def verify(self, _state, _context):
                self.calls += 1
                if self.calls == 1:
                    accepted.append(registry.accept_guidance(
                        "gate-thread", "steer during verification", run_id="gate-run", guidance_id="gate-guidance",
                    ))
                    return CompletionResult(passed=first_verification_passes, summary="first verification", repair_instruction="continue checking")
                return CompletionResult(passed=True, summary="complete")
        kit = MockRuntimeKit([
            MockKitStep(reply="First", decision="done"), MockKitStep(reply="Final", decision="done"),
        ])
        kernel = _make_kernel(kit)
        kernel.completion_gate = Gate()
        try:
            result = await kernel.run(RuntimeTurnInput(
                user_message="start", run_id="gate-run", metadata={"session_id": "gate-thread"},
                guidance_source=registry.guidance_source("gate-thread", run_id="gate-run", include_metadata=True),
                guidance_finalizer=registry.guidance_finalizer("gate-thread", run_id="gate-run", include_metadata=True),
            ))
            assert result.decision == "done"
            assert accepted == ["accepted"]
            assert any(message.content == "steer during verification" for message in kit.context_histories[1])
            assert registry.accept_guidance("gate-thread", "late", run_id="gate-run", guidance_id="late") == "closed"
        finally:
            registry.release_run("gate-thread", run_id="gate-run")

    @pytest.mark.asyncio
    async def test_no_tool_final_atomically_seals_guidance_before_task_done(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("sealed-thread", "sealed-run") is True
        assert registry.register("sealed-thread", current_task, run_id="sealed-run") is True
        llm = MockLLMClient()
        kernel = _make_kernel(MockRuntimeKit([MockKitStep(reply="Final", decision="done")]), llm_client=llm)

        result = await kernel.run(RuntimeTurnInput(
            user_message="finish",
            run_id="sealed-run",
            turn_id="sealed-run",
            metadata={"session_id": "sealed-thread"},
            guidance_source=registry.guidance_source("sealed-thread", run_id="sealed-run"),
            guidance_finalizer=registry.guidance_finalizer("sealed-thread", run_id="sealed-run"),
        ))

        assert result.decision == "done"
        assert llm.call_count == 1
        assert registry.accept_guidance(
            "sealed-thread",
            "too late",
            run_id="sealed-run",
            guidance_id="late-guidance",
        ) == "closed"

    @pytest.mark.asyncio
    async def test_guidance_present_at_final_check_is_consumed_before_sealing(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("race-thread", "race-run") is True
        assert registry.register("race-thread", current_task, run_id="race-run") is True

        class InjectingLLM:
            def __init__(self) -> None:
                self.call_count = 0

            async def stream(self, request):
                if False:
                    yield request
                raise NotImplementedError

            async def complete(self, request):
                self.call_count += 1
                if self.call_count == 1:
                    assert registry.accept_guidance(
                        "race-thread",
                        "new direction",
                        run_id="race-run",
                        guidance_id="guidance-1",
                    ) == "accepted"
                return LLMResponse(content="Final")

        llm = InjectingLLM()
        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit([
                MockKitStep(reply="First final", decision="done"),
                MockKitStep(reply="Guided final", decision="done"),
            ]),
            llm_client=llm,
            event_sink=sink,
        )

        result = await kernel.run(RuntimeTurnInput(
            user_message="finish",
            run_id="race-run",
            turn_id="race-run",
            metadata={"session_id": "race-thread"},
            guidance_source=registry.guidance_source("race-thread", run_id="race-run"),
            guidance_finalizer=registry.guidance_finalizer("race-thread", run_id="race-run"),
        ))

        assert result.decision == "done"
        assert llm.call_count >= 2
        assert [event.payload["content"] for event in sink.events if event.name == "runtime.guidance_received"] == [
            "new direction"
        ]

    @pytest.mark.asyncio
    async def test_guidance_metadata_is_emitted_but_not_added_to_model_history(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("metadata-thread", "metadata-run") is True
        assert registry.register("metadata-thread", current_task, run_id="metadata-run") is True
        assert registry.accept_guidance(
            "metadata-thread",
            "child evidence",
            run_id="metadata-run",
            guidance_id="sub-agent-message",
            metadata={"source": "sub_agent", "name": "reviewer", "type": "consider"},
        ) == "accepted"
        sink = CollectingEventSink()
        kit = MockRuntimeKit([
            MockKitStep(reply="First", decision="continue"),
            MockKitStep(reply="Final", decision="done"),
        ])
        kernel = _make_kernel(kit, event_sink=sink)

        await kernel.run(RuntimeTurnInput(
            user_message="start",
            run_id="metadata-run",
            turn_id="metadata-run",
            metadata={"session_id": "metadata-thread"},
            guidance_source=registry.guidance_source(
                "metadata-thread", run_id="metadata-run", include_metadata=True
            ),
            guidance_finalizer=registry.guidance_finalizer(
                "metadata-thread", run_id="metadata-run", include_metadata=True
            ),
        ))

        event = next(item for item in sink.events if item.name == "runtime.guidance_received")
        assert event.payload == {
            "content": "child evidence",
            "response_index": 0,
            "metadata": {"source": "sub_agent", "name": "reviewer", "type": "consider", "guidance_id": "sub-agent-message"},
        }
        assert any(
            message.role == "user" and message.content == "child evidence"
            for history in kit.context_histories
            for message in history
        )
        assert all(
            "sub_agent" not in str(message.content)
            for history in kit.context_histories
            for message in history
        )

    @pytest.mark.asyncio
    async def test_guidance_stops_remaining_sequential_tool_calls_before_next_model_round(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("guided-tool-thread", "guided-tool-run") is True
        assert registry.register("guided-tool-thread", current_task, run_id="guided-tool-run") is True
        first = ToolCall(id="first", name="run_command", arguments={"command": "first"})
        second = ToolCall(id="second", name="run_command", arguments={"command": "second"})

        class GuidanceInjectingKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__([
                    MockKitStep(tool_calls=[first, second], decision="continue"),
                    MockKitStep(reply="Guidance applied", decision="done"),
                ])
                self.executed: list[str] = []

            async def execute_tool(self, state, call):
                self.executed.append(call.id)
                if call.id == "first":
                    assert registry.accept_guidance(
                        "guided-tool-thread",
                        "stop the old approach",
                        run_id="guided-tool-run",
                        guidance_id="guidance-mid-batch",
                    ) == "accepted"
                return ToolResult(call_id=call.id, name=call.name, content=f"{call.id} done")

        kit = GuidanceInjectingKit()
        kernel = _make_kernel(kit)
        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            run_id="guided-tool-run",
            turn_id="guided-tool-run",
            metadata={"session_id": "guided-tool-thread"},
            guidance_source=registry.guidance_source("guided-tool-thread", run_id="guided-tool-run"),
            guidance_finalizer=registry.guidance_finalizer("guided-tool-thread", run_id="guided-tool-run"),
        ))

        assert result.decision == "done"
        assert kit.executed == ["first"]
        assert result.steps[0].metadata["guidance_interrupted_tool_batch"] is True
        assert [step.result.status for step in result.steps[0].tool_steps] == ["ok", "blocked"]
        assert any(
            message.role == "user" and message.content == "stop the old approach"
            for message in kit.context_histories[1]
        )

    @pytest.mark.asyncio
    async def test_guidance_lands_after_the_whole_tool_batch_in_history(self):
        """Guidance must not sit between an assistant's calls and their results.

        Providers reject a tool result that does not directly follow the
        assistant message that requested it, so when guidance interrupts a
        sequential batch every result — executed or skipped — has to be written
        back before the guidance user message (2026-09-27: every steered
        sub-agent died on exactly that rejection).
        """
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("ordered-thread", "ordered-run") is True
        assert registry.register("ordered-thread", current_task, run_id="ordered-run") is True
        calls = [
            ToolCall(id=f"call-{index}", name="run_command", arguments={"command": str(index)})
            for index in range(4)
        ]

        class GuidanceInjectingKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__([
                    MockKitStep(tool_calls=calls, decision="continue"),
                    MockKitStep(reply="Guidance applied", decision="done"),
                ])

            async def execute_tool(self, state, call):
                if call.id == "call-0":
                    assert registry.accept_guidance(
                        "ordered-thread",
                        "change of plan",
                        run_id="ordered-run",
                        guidance_id="guidance-mid-batch",
                    ) == "accepted"
                return ToolResult(call_id=call.id, name=call.name, content=f"{call.id} done")

        kit = GuidanceInjectingKit()
        kernel = _make_kernel(kit)
        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            run_id="ordered-run",
            turn_id="ordered-run",
            metadata={"session_id": "ordered-thread"},
            guidance_source=registry.guidance_source("ordered-thread", run_id="ordered-run"),
            guidance_finalizer=registry.guidance_finalizer("ordered-thread", run_id="ordered-run"),
        ))

        assert result.decision == "done"
        messages = kit.context_histories[1]
        assert [message.role for message in messages] == [
            "user", "assistant", "tool", "tool", "tool", "tool", "user",
        ]
        tool_call_ids = [message.tool_call_id for message in messages if message.role == "tool"]
        assert tool_call_ids == [call.id for call in calls]
        assert messages[-1].content == "change of plan"
        # The invariant the provider enforces: every tool message directly
        # follows an assistant message or another tool message of the same batch.
        for index, message in enumerate(messages):
            if message.role == "tool":
                assert messages[index - 1].role in {"assistant", "tool"}

    @pytest.mark.asyncio
    async def test_registry_rejects_run_overwrite_and_deduplicates_guidance_ids(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None

        assert registry.accept_run("thread-1", "run-1") is True
        assert registry.accept_run("thread-1", "run-2") is False
        assert registry.register("thread-1", current_task, run_id="run-2") is False
        assert registry.register("thread-1", current_task, run_id="run-1") is True
        assert registry.active_run_id("thread-1") == "run-1"
        assert registry.accept_guidance(
            "thread-1", "once", run_id="run-1", guidance_id="client-1"
        ) == "accepted"
        assert registry.accept_guidance(
            "thread-1", "twice", run_id="run-1", guidance_id="client-1"
        ) == "duplicate"
        assert registry.consume_guidance("thread-1", run_id="run-1") == ["once"]

    @pytest.mark.asyncio
    async def test_retract_keeps_seen_id_after_kernel_consumed_guidance(self):
        registry = RuntimeTaskRegistry()
        current_task = asyncio.current_task()
        assert current_task is not None
        assert registry.accept_run("thread-consumed", "run-consumed") is True
        assert registry.register("thread-consumed", current_task, run_id="run-consumed") is True
        assert registry.accept_guidance(
            "thread-consumed",
            "consume once",
            run_id="run-consumed",
            guidance_id="client-consumed",
        ) == "accepted"
        assert registry.consume_guidance("thread-consumed", run_id="run-consumed") == ["consume once"]

        registry.retract_guidance(
            "thread-consumed",
            run_id="run-consumed",
            guidance_id="client-consumed",
        )

        assert registry.accept_guidance(
            "thread-consumed",
            "must not re-inject",
            run_id="run-consumed",
            guidance_id="client-consumed",
        ) == "duplicate"

    @pytest.mark.asyncio
    async def test_many_tool_rounds_continue_until_final_text(self):
        """Tool rounds continue until the model returns no-tool final text."""
        steps = [
            MockKitStep(
                reply="",
                tool_calls=[ToolCall(id=f"c{i}", name="run_command", arguments={"command": f"echo {i}"})],
                decision="done",
            )
            for i in range(8)
        ]
        steps.append(MockKitStep(reply="Final answer after many tools", decision="done"))
        kit = MockRuntimeKit(steps=steps)
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "Final answer after many tools"
        assert result.error == ""
        assert len(result.steps) == 9
        assert result.state is not None

    @pytest.mark.asyncio
    async def test_tool_calls_force_continue_until_no_tool_final_text(self):
        """A tool call is never terminal; the next no-tool text can finish."""
        call = ToolCall(id="c1", name="run_command", arguments={"command": "echo ok"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="", tool_calls=[call], decision="done"),
            MockKitStep(reply="Final answer from tool results", decision="done"),
        ])
        llm = MockLLMClient()
        kernel = _make_kernel(kit, llm_client=llm)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "Final answer from tool results"
        assert result.state is not None
        assert result.state.metadata.get("tool_calls_force_continue") is True
        assert len(result.steps) == 2
        assert result.steps[0].metadata.get("tool_calls_force_continue") is True
        assert result.steps[-1].turn is not None
        assert result.steps[-1].turn.tool_calls == []

    @pytest.mark.asyncio
    async def test_done_requires_visible_final_text(self):
        """A no-tool empty response is not a successful final answer."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="", decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "wait"
        assert result.message == ""
        assert result.state is not None
        assert result.state.status == "waiting"
        assert result.state.metadata.get("done_without_final_text") is True


class TestKernelEvents:
    @pytest.mark.asyncio
    async def test_lifecycle_events_emitted(self):
        """Kernel emits started and terminal events."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        started = [e for e in sink.events if e.name == "runtime.started"]
        done = [e for e in sink.events if e.name == "runtime.done"]
        assert len(started) == 1
        assert len(done) == 1

    @pytest.mark.asyncio
    async def test_reply_event_emitted(self):
        """Kernel emits reply event for user-visible text."""
        kit = MockRuntimeKit(steps=[MockKitStep(reply="hello user", decision="done")])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        reply_events = [e for e in sink.events if e.name == "runtime.reply"]
        assert len(reply_events) == 1
        assert reply_events[0].payload["content"] == "hello user"

    @pytest.mark.asyncio
    async def test_long_tool_input_stream_is_coalesced_and_flushes_complete_arguments(self):
        """Tiny argument deltas keep live feedback without becoming one event per character."""

        content = "x" * 2048
        arguments_text = '{"path":"draft.txt","content":"' + content + '"}'

        class CharacterToolInputStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                for index, character in enumerate(arguments_text):
                    tool_delta: dict[str, Any] = {
                        "index": 0,
                        "function": {"arguments": character},
                    }
                    if index == 0:
                        tool_delta.update({"id": "call-write", "type": "function"})
                        tool_delta["function"]["name"] = "write_file"
                    yield LLMStreamEvent(
                        kind="tool_call_delta",
                        metadata={"tool_calls_delta": [tool_delta]},
                    )
                yield LLMStreamEvent(kind="done", metadata={"finish_reason": "tool_calls"})

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(),
            llm_client=CharacterToolInputStreamLLM(),
            event_sink=sink,
        )

        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="write")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        input_events = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "tool_input_delta"
            and event.metadata.get("delivery") != "transient"
        ]
        input_deltas = [
            event.payload["delta"]
            for event in sink.events
            if event.name == "runtime.part"
            and event.payload.get("part_type") == "tool_input_delta"
            and event.metadata.get("delivery") == "transient"
        ]
        assert response is not None
        assert response.tool_calls[0].arguments == {"path": "draft.txt", "content": content}
        assert input_deltas == list(arguments_text)
        assert 2 <= len(input_events) <= 8
        assert input_events[-1].payload["arguments_text"] == arguments_text

    @pytest.mark.asyncio
    async def test_standalone_usage_event_survives_into_done(self):
        """A standalone usage chunk (usage without finish_reason, as sent by
        OpenAI-compatible providers with stream_options.include_usage) must be
        carried into the done event instead of dropped — otherwise streaming
        turns lose cached-token / cache-hit-rate metrics entirely."""

        class StandaloneUsageStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="hi")
                yield LLMStreamEvent(
                    kind="usage",
                    usage=normalize_usage({
                        "prompt_tokens": 1000,
                        "completion_tokens": 50,
                        "prompt_cache_hit_tokens": 800,
                        "prompt_cache_miss_tokens": 200,
                    }),
                )
                yield LLMStreamEvent(kind="done", metadata={"finish_reason": "stop"})

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(),
            llm_client=StandaloneUsageStreamLLM(),
            event_sink=sink,
        )

        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="hi")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.usage is not None
        assert response.usage.cached_tokens == 800
        done_deltas = [
            event
            for event in sink.events
            if event.name == "runtime.reply_delta" and "done" in (event.tags or [])
        ]
        assert len(done_deltas) == 1
        assert done_deltas[0].payload.get("usage", {}).get("cached_tokens") == 800

    @pytest.mark.asyncio
    async def test_finish_does_not_stop_stream_before_usage_chunk(self):
        """A provider finish chunk is not the transport terminator."""

        class FinishThenUsageStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="OK")
                yield LLMStreamEvent(kind="finish", finish_reason="stop")
                yield LLMStreamEvent(
                    kind="usage",
                    usage=normalize_usage({
                        "prompt_tokens": 100,
                        "completion_tokens": 20,
                        "total_tokens": 120,
                    }),
                )
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        kernel = _make_kernel(MockRuntimeKit(), llm_client=FinishThenUsageStreamLLM())
        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="hi")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.content == "OK"
        assert response.finish_reason == "stop"
        assert response.usage is not None
        assert response.usage.prompt_tokens == 100
        assert response.usage.completion_tokens == 20

    @pytest.mark.asyncio
    async def test_stream_without_provider_usage_keeps_usage_missing(self):
        class NoUsageStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="OK")
                yield LLMStreamEvent(kind="finish", finish_reason="stop")
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        kernel = _make_kernel(MockRuntimeKit(), llm_client=NoUsageStreamLLM())
        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="hi")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.usage is None

    @pytest.mark.asyncio
    async def test_finish_usage_stream_without_done_reaches_eof(self):
        class FinishUsageEofStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="OK")
                yield LLMStreamEvent(kind="finish", finish_reason="stop")
                yield LLMStreamEvent(
                    kind="usage",
                    usage=normalize_usage({
                        "prompt_tokens": 100,
                        "completion_tokens": 20,
                    }),
                )

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        kernel = _make_kernel(MockRuntimeKit(), llm_client=FinishUsageEofStreamLLM())
        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="hi")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.usage is not None
        assert response.usage.total_tokens == 120

    @pytest.mark.asyncio
    async def test_tool_call_finish_usage_and_done_are_all_preserved(self):
        class ToolFinishUsageStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(
                    kind="tool_call_delta",
                    metadata={"tool_calls_delta": [{
                        "index": 0,
                        "id": "call-1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": '{"path":"a.txt"}'},
                    }]},
                )
                yield LLMStreamEvent(kind="finish", finish_reason="tool_calls")
                yield LLMStreamEvent(
                    kind="usage",
                    usage=normalize_usage({
                        "prompt_tokens": 100,
                        "completion_tokens": 20,
                    }),
                )
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        kernel = _make_kernel(MockRuntimeKit(), llm_client=ToolFinishUsageStreamLLM())
        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="read")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.finish_reason == "tool_calls"
        assert response.tool_calls[0].name == "read_file"
        assert response.usage is not None
        assert response.usage.total_tokens == 120

    @pytest.mark.asyncio
    async def test_usage_survives_when_stream_ends_without_done(self):
        """Some providers end the stream with a usage-only chunk and never
        send a done event (e.g. the plain adapter path where a DeepSeek-style
        final usage chunk used to be misread as a usage event). The captured
        usage must still reach the LLMResponse so the turn keeps its token /
        cache-hit metrics."""

        class UsageOnlyStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="hi")
                yield LLMStreamEvent(
                    kind="usage",
                    usage=normalize_usage({
                        "prompt_tokens": 1000,
                        "completion_tokens": 50,
                        "prompt_cache_hit_tokens": 800,
                        "prompt_cache_miss_tokens": 200,
                    }),
                )

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(),
            llm_client=UsageOnlyStreamLLM(),
            event_sink=sink,
        )

        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="hi")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        assert response is not None
        assert response.usage is not None
        assert response.usage.cached_tokens == 800
        assert response.usage.prompt_tokens == 1000

    @pytest.mark.asyncio
    async def test_truncated_streamed_tool_arguments_are_not_executed(self):
        """An output-limit cutoff must not turn partial JSON into an empty tool call."""

        incomplete_arguments = '{"path":"css/style.css","content":"' + ("x" * 2048)

        class TruncatedToolInputStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(
                    kind="tool_call_delta",
                    metadata={
                        "tool_calls_delta": [{
                            "index": 0,
                            "id": "call-truncated-write",
                            "type": "function",
                            "function": {
                                "name": "write_file",
                                "arguments": incomplete_arguments,
                            },
                        }]
                    },
                )
                yield LLMStreamEvent(kind="done", metadata={"finish_reason": "length"})

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        class ResponseDrivenKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__([MockKitStep(reply="", decision="done")])
                self.executed = False

            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                self._step_index += 1
                return KernelTurn(
                    tool_calls=[
                        ToolCall(
                            id=call.id,
                            name=call.name,
                            arguments=call.arguments if isinstance(call.arguments, dict) else {},
                        )
                        for call in response.tool_calls
                    ]
                )

            async def execute_tool(self, state: RuntimeState, call: ToolCall) -> ToolResult:
                self.executed = True
                return await super().execute_tool(state, call)

        kit = ResponseDrivenKit()
        sink = CollectingEventSink()
        kernel = _make_kernel(
            kit,
            llm_client=TruncatedToolInputStreamLLM(),
            event_sink=sink,
        )

        await kernel.run(_make_turn_input())

        assert kit.executed is False
        failed_results = [
            event for event in sink.events
            if event.name == "runtime.tool.finished" and event.payload.get("status") == "failed"
        ]
        assert failed_results
        assert all(
            "incomplete or invalid JSON" in event.payload["error"]
            for event in failed_results
        )

    @pytest.mark.asyncio
    async def test_character_text_and_reasoning_streams_are_coalesced_and_flush_complete_content(self):
        """Text-like streams stay live without persisting one cumulative snapshot per character."""

        text = "answer-" + ("x" * 1024)
        reasoning = "plan-" + ("y" * 1024)

        class CharacterTextStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                for character in reasoning:
                    yield LLMStreamEvent(kind="thinking_delta", content=character)
                for character in text:
                    yield LLMStreamEvent(kind="content_delta", content=character)
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(),
            llm_client=CharacterTextStreamLLM(),
            event_sink=sink,
        )

        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="stream")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        text_events = [
            event for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "text"
            and event.metadata.get("delivery") != "transient"
        ]
        reasoning_events = [
            event for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "reasoning"
            and event.metadata.get("delivery") != "transient"
        ]
        text_deltas = [
            event.payload["content"]
            for event in sink.events
            if event.name == "runtime.reply_delta" and event.payload.get("content")
        ]
        reasoning_deltas = [
            event.payload["delta"]
            for event in sink.events
            if event.name == "runtime.part"
            and event.payload.get("part_type") == "reasoning"
            and event.metadata.get("delivery") == "transient"
            and "delta" in event.payload
        ]
        assert response is not None
        assert response.content == text
        assert response.thinking == reasoning
        assert text_deltas == list(text)
        assert reasoning_deltas == list(reasoning)
        # Streaming progress snapshots (every _STREAM_TEXT_PROGRESS_CHARS) are
        # transient now — only the final content event is persisted, so the
        # non-transient part set is exactly the final flush.
        assert 1 <= len(text_events) <= 3
        assert 1 <= len(reasoning_events) <= 3
        assert text_events[-1].payload["content"] == text
        assert reasoning_events[-1].payload["content"] == reasoning

    @pytest.mark.asyncio
    async def test_short_non_write_tool_input_stream_flushes_complete_arguments(self):
        """Coalescing must not leave other tools showing only their first argument fragment."""

        arguments_text = '{"path":"notes.txt"}'

        class ShortReadToolInputStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                for index, character in enumerate(arguments_text):
                    tool_delta: dict[str, Any] = {
                        "index": 0,
                        "function": {"arguments": character},
                    }
                    if index == 0:
                        tool_delta.update({"id": "call-read", "type": "function"})
                        tool_delta["function"]["name"] = "read_file"
                    yield LLMStreamEvent(
                        kind="tool_call_delta",
                        metadata={"tool_calls_delta": [tool_delta]},
                    )
                yield LLMStreamEvent(kind="done", metadata={"finish_reason": "tool_calls"})

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(),
            llm_client=ShortReadToolInputStreamLLM(),
            event_sink=sink,
        )

        response = await kernel._stream_model(
            LLMRequest(messages=[ChatMessage(role="user", content="read")]),
            RuntimeState(session_id="stream-session", run_id="stream-run"),
            response_index=0,
        )

        input_events = [
            event for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "tool_input_delta"
        ]
        assert response is not None
        assert response.tool_calls[0].arguments == {"path": "notes.txt"}
        assert input_events[-1].payload["arguments_text"] == arguments_text

    @pytest.mark.asyncio
    async def test_non_streaming_thinking_is_emitted_as_reasoning_part(self):
        """Kernel renders non-streaming thinking with the same reasoning part contract."""
        kit = MockRuntimeKit(steps=[MockKitStep(reply="final answer", decision="done")])
        sink = CollectingEventSink()
        llm = MockLLMClient(LLMResponse(content="final answer", thinking="visible shallow plan"))
        kernel = _make_kernel(kit, llm_client=llm, event_sink=sink)

        await kernel.run(_make_turn_input())

        reasoning_parts = [
            event.payload
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "reasoning"
        ]
        assert len(reasoning_parts) == 1
        assert reasoning_parts[0]["content"] == "visible shallow plan"
        assert reasoning_parts[0]["status"] == "completed"

    @pytest.mark.asyncio
    async def test_shallow_thinking_missing_does_not_block_tool_execution(self):
        """A shallow-thinking miss is diagnostic and must not replace model output."""
        call = LLMToolCall(id="call-1", name="search", arguments={"q": "test"})

        class ResponseDrivenToolKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__([MockKitStep(decision="failed")])
                self.executed: list[str] = []

            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                return KernelTurn(
                    reply=response.content,
                    tool_calls=[
                        ToolCall(id=tc.id, name=tc.name, arguments=tc.arguments if isinstance(tc.arguments, dict) else {})
                        for tc in response.tool_calls
                    ],
                    decision_hint="continue",
                )

            async def execute_tool(self, state: RuntimeState, call: ToolCall) -> ToolResult:
                self.executed.append(call.id)
                return await super().execute_tool(state, call)

        kit = ResponseDrivenToolKit()
        sink = CollectingEventSink()
        llm = MockLLMClient(LLMResponse(
            content="I will search first",
            tool_calls=[call],
            finish_reason="tool_calls",
            metadata={"shallow_thinking_missing": True},
        ))
        kernel = _make_kernel(kit, llm_client=llm, event_sink=sink)

        await kernel.run(_make_turn_input())

        assert kit.executed == ["call-1"]
        assert [event for event in sink.events if event.name == "runtime.tool.started"]
        replies = [event.payload["content"] for event in sink.events if event.name == "runtime.reply"]
        assert replies == []
        text_parts = [
            event.payload
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "text"
        ]
        assert any(part["content"] == "I will search first" for part in text_parts)

    @pytest.mark.asyncio
    async def test_tool_turn_text_is_process_not_reply(self):
        """Text from a tool-calling model response is process text, not final reply."""
        call = ToolCall(id="c1", name="search", arguments={"q": "test"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(reply="I will search first", tool_calls=[call], decision="continue"),
            MockKitStep(reply="Final answer", decision="done"),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        await kernel.run(_make_turn_input())

        reply_events = [e for e in sink.events if e.name == "runtime.reply"]
        assert [e.payload["content"] for e in reply_events] == ["Final answer"]

        text_parts = [
            e.payload
            for e in sink.events
            if e.name == "runtime.part" and e.payload.get("part_type") == "text"
        ]
        process_part = next(p for p in text_parts if p["content"] == "I will search first")
        final_part = next(p for p in text_parts if p["content"] == "Final answer")
        assert process_part["has_tool_calls"] is True
        assert process_part["final_response"] is False
        assert final_part["has_tool_calls"] is False
        assert final_part["final_response"] is True

    @pytest.mark.asyncio
    async def test_stream_timeout_falls_back_to_non_streaming_completion(self):
        """A stalled stream uses the model timeout and falls back to complete()."""

        class ResponseEchoKit(MockRuntimeKit):
            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                return KernelTurn(reply=response.content)

            async def decide_next(self, state, turn, verification, step):
                return "done" if turn.reply else "failed"

        class SlowStreamFastCompleteLLM:
            def __init__(self) -> None:
                self.stream_calls = 0
                self.complete_calls = 0

            async def stream(self, request: LLMRequest):
                self.stream_calls += 1
                await asyncio.sleep(0.05)
                yield LLMStreamEvent(kind="content_delta", content="late stream text")
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                self.complete_calls += 1
                return LLMResponse(content="fallback final text")

        llm = SlowStreamFastCompleteLLM()
        kernel = _make_kernel(
            ResponseEchoKit(),
            llm_client=llm,
            policy=LoopPolicy(
                model_timeout_seconds=1,
                model_retries=1,
                model_stream_idle_timeout_seconds=0.01,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "fallback final text"
        assert llm.stream_calls == 1
        assert llm.complete_calls == 1

    @pytest.mark.asyncio
    async def test_non_streaming_fallback_retries_an_undecodable_response(self):
        """A reply the client cannot decode is retried, not treated as local config.

        The 2026-10-05 chain: a stalled stream falls back to a one-shot request,
        the provider answers with a body the client cannot decode (compressed
        bytes without their encoding header), and the turn died on the first
        attempt because a decoding failure was classified as a fatal local
        configuration error. It is a payload problem, so it must spend the
        retry budget instead.
        """

        class ResponseEchoKit(MockRuntimeKit):
            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                return KernelTurn(reply=response.content)

            async def decide_next(self, state, turn, verification, step):
                return "done" if turn.reply else "failed"

        class UndecodableOnceLLM:
            def __init__(self) -> None:
                self.complete_calls = 0

            async def stream(self, request: LLMRequest):
                self.stream_calls = getattr(self, "stream_calls", 0) + 1
                await asyncio.sleep(0.05)
                yield LLMStreamEvent(kind="content_delta", content="late stream text")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                self.complete_calls += 1
                if self.complete_calls == 1:
                    raise UnicodeDecodeError(
                        "utf-8", b"\x28\xb5\x2f\xfd", 1, 2, "invalid start byte"
                    )
                return LLMResponse(content="decoded on retry")

        llm = UndecodableOnceLLM()
        sink = CollectingEventSink()
        kernel = _make_kernel(
            ResponseEchoKit(),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                model_timeout_seconds=1,
                model_retries=2,
                model_stream_idle_timeout_seconds=0.01,
            ),
            retry_policy=RetryPolicy(delay_sequence_seconds=(0.0,), jitter=False),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "decoded on retry"
        assert llm.stream_calls == 1
        assert llm.complete_calls == 2
        # The stall is still announced, and the retry is visible in the thread.
        fallback_parts = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "error"
        ]
        assert fallback_parts
        assert "TimeoutError" in fallback_parts[0].payload.get("detail", "")
        retry_parts = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("status") == "retrying"
        ]
        assert [event.payload["attempt"] for event in retry_parts] == [1]

    @pytest.mark.asyncio
    async def test_active_stream_is_not_cancelled_by_non_streaming_model_timeout(self):
        """A stream that keeps producing data is governed by idle timeout, not total wall time."""

        class ResponseEchoKit(MockRuntimeKit):
            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                return KernelTurn(reply=response.content)

            async def decide_next(self, state, turn, verification, step):
                return "done" if turn.reply else "failed"

        class LongActiveStreamLLM:
            def __init__(self) -> None:
                self.complete_calls = 0

            async def stream(self, request: LLMRequest):
                for chunk in ("long ", "active ", "stream"):
                    await asyncio.sleep(0.03)
                    yield LLMStreamEvent(kind="content_delta", content=chunk)
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                self.complete_calls += 1
                return LLMResponse(content="unexpected fallback")

        llm = LongActiveStreamLLM()
        kernel = _make_kernel(
            ResponseEchoKit(),
            llm_client=llm,
            policy=LoopPolicy(
                model_timeout_seconds=0.05,
                model_retries=1,
                model_stream_idle_timeout_seconds=0.1,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert result.message == "long active stream"
        assert llm.complete_calls == 0

    @pytest.mark.asyncio
    async def test_tool_events_emitted(self):
        """Kernel emits tool started and finished events."""
        call = ToolCall(id="c1", name="search", arguments={"q": "test"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[call],
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        started = [e for e in sink.events if e.name == "runtime.tool.started"]
        finished = [e for e in sink.events if e.name == "runtime.tool.finished"]
        assert len(started) == 1
        assert len(finished) == 1
        assert started[0].payload["tool_name"] == "search"

    @pytest.mark.asyncio
    async def test_checklist_snapshot_is_emitted_after_writeback(self):
        call = ToolCall(
            id="checklist-1",
            name="write_checklist",
            arguments={"design_summary": "Plan", "steps": [{"id": "s1", "description": "Do it"}]},
        )
        result = ToolResult(
            call_id=call.id,
            name=call.name,
            status="ok",
            content="Checklist recorded",
            metadata={"task_plan": {"steps": [{"id": "s1", "description": "Do it", "status": "in_progress"}]}},
        )

        class PlanKit(MockRuntimeKit):
            async def writeback(self, state, turn, tool_results, verification, decision):
                state.metadata["task_plan"] = {
                    "goal": "Plan",
                    "status": "active",
                    "current_step_id": "s1",
                    "steps": [{"id": "s1", "description": "Do it", "status": "completed"}],
                }
                state.metadata["active_plan"] = {
                    "plan_steps": state.metadata["task_plan"]["steps"],
                    "plan_summary": "Plan",
                }

        sink = CollectingEventSink()
        kernel = _make_kernel(
            PlanKit(steps=[MockKitStep(tool_calls=[call], tool_results=[result], decision="done")]),
            event_sink=sink,
        )

        await kernel.run(_make_turn_input())

        parts = [event for event in sink.events if event.name == "runtime.part"]
        snapshot = next(event for event in parts if event.payload.get("metadata", {}).get("checklist_snapshot") is True)
        assert snapshot.payload["part_id"] == "part-checklist-1"
        assert snapshot.payload["metadata"]["checklist_snapshot"] is True
        assert snapshot.payload["metadata"]["task_plan"]["steps"][0]["status"] == "completed"
        assert snapshot.payload["metadata"]["active_plan"]["plan_summary"] == "Plan"
        assert snapshot.payload["replace"] is True

    @pytest.mark.asyncio
    async def test_batched_checklist_updates_publish_one_plan_card(self):
        """One round = one plan card, even when it batches several updates.

        Every checklist update in a round is followed by the same post-writeback
        plan, so a snapshot per call stacked identical cards in the UI.
        """
        first = ToolCall(
            id="checklist-1",
            name="update_checklist",
            arguments={"action": "update_step", "step_id": "s1", "reason": "s1 done"},
        )
        second = ToolCall(
            id="checklist-2",
            name="update_checklist",
            arguments={"action": "update_step", "step_id": "s2", "reason": "s2 done"},
        )
        results = [
            ToolResult(
                call_id=call.id,
                name=call.name,
                status="ok",
                content=f"- [ ] update_step {call.arguments['step_id']}",
                metadata={"checklist_update": dict(call.arguments)},
            )
            for call in (first, second)
        ]

        class PlanKit(MockRuntimeKit):
            async def writeback(self, state, turn, tool_results, verification, decision):
                state.metadata["task_plan"] = {
                    "goal": "Plan",
                    "status": "active",
                    "steps": [
                        {"id": "s1", "description": "First", "status": "completed"},
                        {"id": "s2", "description": "Second", "status": "completed"},
                    ],
                }
                state.metadata["active_plan"] = {"plan_steps": state.metadata["task_plan"]["steps"]}

        sink = CollectingEventSink()
        kernel = _make_kernel(
            PlanKit(steps=[
                MockKitStep(
                    reply="updating the plan",
                    tool_calls=[first, second],
                    tool_results=results,
                    decision="continue",
                ),
                MockKitStep(reply="final answer", decision="done"),
            ]),
            event_sink=sink,
        )

        await kernel.run(_make_turn_input())

        card_parts = [
            event.payload for event in sink.events
            if event.name == "runtime.part"
            and event.payload.get("tool_name") == "update_checklist"
            and event.payload.get("replace") is True
        ]
        snapshots = [p for p in card_parts if p["metadata"].get("checklist_snapshot") is True]
        merged = [p for p in card_parts if p["metadata"].get("checklist_merged") is True]

        assert [p["part_id"] for p in snapshots] == ["part-checklist-2"]
        assert snapshots[0]["metadata"]["task_plan"]["steps"][1]["status"] == "completed"
        assert [p["part_id"] for p in merged] == ["part-checklist-1"]
        assert "task_plan" not in merged[0]["metadata"]

    async def test_verification_event_emitted(self):
        """Kernel emits verification result event."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                verification_passed=True,
                verification_required=True,
                verification_summary="all good",
                decision="done",
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        ver_events = [e for e in sink.events if e.name == "runtime.verification"]
        assert len(ver_events) == 1
        assert ver_events[0].payload["passed"] is True

    @pytest.mark.asyncio
    async def test_kit_events_forwarded(self):
        """Kit-produced events are forwarded through the event sink."""
        kit_event = CoreEvent(name="custom.business", category="progress", payload={"detail": "x"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(kit_events=[kit_event], decision="done"),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        custom = [e for e in sink.events if e.name == "custom.business"]
        assert len(custom) == 1
        assert custom[0].payload["detail"] == "x"

    @pytest.mark.asyncio
    async def test_verification_events_forwarded(self):
        """Verification events are forwarded through the event sink."""
        ver_event = CoreEvent(name="check.complete", category="verification")
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                verification_passed=True,
                decision="done",
            ),
        ])
        # Override verify to include events
        original_verify = kit.verify

        async def verify_with_events(state, turn, tool_results):
            vr = await original_verify(state, turn, tool_results)
            vr.events = [ver_event]
            return vr

        kit.verify = verify_with_events
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        check_events = [e for e in sink.events if e.name == "check.complete"]
        assert len(check_events) == 1


class TestKernelStateSave:
    @pytest.mark.asyncio
    async def test_state_saved_on_each_step(self):
        """State is saved after each loop iteration."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        store = InMemoryStateStore()
        kernel = _make_kernel(kit, state_store=store)

        result = await kernel.run(_make_turn_input())

        # Initial save (mark running) + 3 step saves + final status save
        assert store.save_count >= 4

    @pytest.mark.asyncio
    async def test_state_preserved_across_steps(self):
        """State accumulates turn_count across steps."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        store = InMemoryStateStore()
        kernel = _make_kernel(kit, state_store=store)

        result = await kernel.run(_make_turn_input())

        assert result.state is not None
        assert result.state.turn_count == 2
        # Verify saved state matches
        saved = await store.get(result.state.session_id)
        assert saved is not None
        assert saved.turn_count == 2

    @pytest.mark.asyncio
    async def test_state_loaded_from_store(self):
        """Kernel loads session state but starts a fresh run for new input."""
        existing_state = RuntimeState(
            session_id="existing-session",
            run_id="existing-run",
            status="running",
            loop_state="continue",
            position="tool",
            turn_count=5,
            metadata={"existing": True},
        )
        store = InMemoryStateStore()
        await store.save(existing_state)

        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit, state_store=store)

        result = await kernel.run(RuntimeTurnInput(
            user_message="resume",
            metadata={"session_id": "existing-session"},
        ))

        assert result.session_id == "existing-session"
        assert result.run_id
        assert result.run_id != "existing-run"
        assert result.state is not None
        assert result.state.turn_count == 6
        assert result.state.loop_state == "done"
        assert result.state.position == ""
        assert result.state.metadata.get("existing") is True

    @pytest.mark.asyncio
    async def test_new_user_turn_clears_prior_no_progress_wait(self):
        existing_state = RuntimeState(
            session_id="no-progress-session",
            status="waiting",
            loop_state="wait",
            metadata={
                "no_progress": {"recoverable": True},
                "pending_waiting_request": {"request_kind": "no_progress"},
            },
        )
        store = InMemoryStateStore()
        await store.save(existing_state)
        kernel = _make_kernel(
            MockRuntimeKit(steps=[MockKitStep(decision="done")]),
            state_store=store,
        )

        result = await kernel.run(RuntimeTurnInput(
            user_message="try a different approach",
            metadata={"session_id": existing_state.session_id},
        ))

        assert result.decision == "done"
        assert result.state is not None
        assert "no_progress" not in result.state.metadata
        assert "pending_waiting_request" not in result.state.metadata


    @pytest.mark.asyncio
    async def test_three_consecutive_failures_triggers_diagnosis_hint(self):
        """After 3 consecutive rounds with tool failures, inject failure_diagnosis_hint."""
        failed_call = ToolCall(id="failed", name="run_command", arguments={"command": "broken"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[failed_call],
                tool_results=[ToolResult(call_id="failed", name="run_command", status="failed", error="exit 1")],
            ),
            MockKitStep(
                tool_calls=[failed_call],
                tool_results=[ToolResult(call_id="failed", name="run_command", status="failed", error="exit 1")],
            ),
            MockKitStep(
                tool_calls=[failed_call],
                tool_results=[ToolResult(call_id="failed", name="run_command", status="failed", error="exit 1")],
            ),
            MockKitStep(reply="got it, will fix", decision="done"),
        ])

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        assert result.steps[2].metadata["failure_diagnosis_hint"] is True
        final_history = kit.context_histories[-1]
        diagnosis_prompts = [
            str(message.content)
            for message in final_history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert len(diagnosis_prompts) == 1
        assert "exit 1" in diagnosis_prompts[0]
        diagnosis_message = next(
            message
            for message in final_history
            if "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        )
        assert diagnosis_message.metadata == {
            "key": "failure_diagnosis_required",
            "internal": True,
        }

    @pytest.mark.asyncio
    async def test_single_failure_does_not_trigger_diagnosis(self):
        """A single failure round does NOT trigger any diagnosis hint."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[ToolCall(id="f1", name="run_command", arguments={"command": "bad"})],
                tool_results=[ToolResult(call_id="f1", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(reply="fixed", decision="done"),
        ])

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        diagnosis_prompts = [
            str(message.content)
            for history in kit.context_histories
            for message in history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert not diagnosis_prompts

    @pytest.mark.asyncio
    async def test_consecutive_failures_reset_on_success(self):
        """Counter resets when a round has zero failures."""
        failed = ToolCall(id="f", name="run_command", arguments={"command": "bad"})
        success = ToolCall(id="ok", name="run_command", arguments={"command": "good"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[success],
                tool_results=[ToolResult(call_id="ok", name="run_command", status="ok", content="fine")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(reply="done", decision="done"),
        ])

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        diagnosis_prompts = [
            str(message.content)
            for history in kit.context_histories
            for message in history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert not diagnosis_prompts

    @pytest.mark.asyncio
    async def test_diagnosis_hint_injected_only_once_per_cycle(self):
        """After 3 consecutive failures trigger the hint, counter resets immediately;
        the next 3 consecutive failures can trigger it again."""
        failed = ToolCall(id="f", name="run_command", arguments={"command": "bad"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(reply="ok"),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(reply="done", decision="done"),
        ])

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        # Use the final history snapshot (last build_context call) to avoid
        # double-counting prompts that appear in every subsequent round.
        final_history = kit.context_histories[-1]
        diagnosis_prompts = [
            str(message.content)
            for message in final_history
            if message.role == "user" and "FAILURE_DIAGNOSIS_REQUIRED" in str(message.content)
        ]
        assert len(diagnosis_prompts) == 2

    @pytest.mark.asyncio
    async def test_failure_diagnosis_does_not_block_tools(self):
        """Even after diagnosis hint is injected, subsequent tools execute normally."""
        failed = ToolCall(id="f", name="run_command", arguments={"command": "bad"})
        fix_call = ToolCall(id="fix", name="run_command", arguments={"command": "fix"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                tool_calls=[failed],
                tool_results=[ToolResult(call_id="f", name="run_command", status="failed", error="bad")],
            ),
            MockKitStep(
                reply="let me try a fix",
                tool_calls=[fix_call],
                tool_results=[ToolResult(call_id="fix", name="run_command", status="ok", content="fixed")],
            ),
            MockKitStep(reply="done", decision="done"),
        ])

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        assert result.steps[3].tool_steps[0].result.status == "ok"

    @pytest.mark.asyncio
    async def test_identical_side_effect_tool_calls_in_one_turn_are_not_merged(self):
        calls = [
            ToolCall(id="write-1", name="write_file", arguments={"path": "same.txt", "content": "value"}),
            ToolCall(id="write-2", name="write_file", arguments={"path": "same.txt", "content": "value"}),
        ]

        class RecordingKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__(steps=[MockKitStep(tool_calls=calls), MockKitStep(reply="完成", decision="done")])
                self.executed_call_ids: list[str] = []

            async def execute_tool(self, state: RuntimeState, call: ToolCall) -> ToolResult:
                self.executed_call_ids.append(call.id)
                return await super().execute_tool(state, call)

        kit = RecordingKit()

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "done"
        assert kit.executed_call_ids == ["write-1", "write-2"]

    @pytest.mark.asyncio
    async def test_repeated_identical_results_wait_at_threshold(self):
        steps = [
            MockKitStep(
                tool_calls=[ToolCall(id=f"success-{index}", name="read_file", arguments={"path": "same.txt"})],
                tool_results=[ToolResult(call_id=f"success-{index}", name="read_file", content="same result")],
            )
            for index in range(10)
        ]
        kit = MockRuntimeKit(steps=steps)

        result = await _make_kernel(kit).run(_make_turn_input())

        assert result.decision == "wait"
        assert result.steps[-1].metadata["no_progress"] is True

    @pytest.mark.asyncio
    async def test_repeated_large_payload_is_reconsidered_then_blocked_before_third_write(self):
        base = "\n".join(f"line {index}: stable probe body" for index in range(80))
        revised = base.replace("line 12:", "line 12: clarified")
        calls = [
            ToolCall(id="write-1", name="write_file", arguments={"path": "probe1.py", "content": base}),
            ToolCall(id="write-2", name="write_file", arguments={"path": "probe2.py", "content": revised}),
            ToolCall(id="write-3", name="write_file", arguments={"path": "probe3.py", "content": revised}),
        ]

        class RecordingKit(MockRuntimeKit):
            def __init__(self) -> None:
                progress = "[已确认事实] 探针已存在 [剩余不确定性] 无 [下一步] 复用现有结果"
                super().__init__(steps=[
                    MockKitStep(reply="writing first", tool_calls=[calls[0]]),
                    MockKitStep(reply=progress, tool_calls=[calls[1]]),
                    MockKitStep(reply=progress, tool_calls=[calls[2]]),
                    MockKitStep(reply="完成", decision="done"),
                ])
                self.executed: list[str] = []

            async def execute_tool(self, state: RuntimeState, call: ToolCall) -> ToolResult:
                self.executed.append(call.id)
                return ToolResult(call_id=call.id, name=call.name, content=f"Created {call.arguments['path']}")

        kit = RecordingKit()
        policy = LoopPolicy()

        result = await _make_kernel(kit, policy=policy).run(_make_turn_input())

        assert result.decision == "done"
        assert kit.executed == ["write-1", "write-2"]
        assert result.steps[1].metadata["substantive_payload_reassessment_required"] is True
        blocked = result.steps[2].tool_steps[0].result
        assert blocked is not None
        assert blocked.status == "blocked"
        assert blocked.metadata["duplicate_substantive_payload"] is True

    @pytest.mark.asyncio
    async def test_repeated_identical_tool_failures_wait_as_a_last_resort(self):
        steps = []
        for index in range(10):
            command = "get project"
            steps.append(MockKitStep(
                tool_calls=[ToolCall(
                    id=f"c{index}",
                    name="run_command",
                    arguments={"command": command},
                )],
                tool_results=[ToolResult(
                    call_id=f"c{index}",
                    name="run_command",
                    status="failed",
                    content="[exit_code: 1]\n[no output]",
                    error="Command exited with code 1",
                    metadata={"duration_seconds": index / 10, "stderr_log": f"run-{index}.log"},
                )],
                decision="continue",
            ))
        kit = MockRuntimeKit(steps=steps)
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "wait"
        assert result.error == ""
        assert len(result.steps) == 10
        assert result.steps[-1].metadata["no_progress"] is True
        assert result.state is not None
        assert result.state.metadata["no_progress"]["response_index"] == 9
        assert result.state.metadata["no_progress"]["recoverable"] is True
        assert result.state.turn_count == 10
        assert result.state.loop_state == "wait"
        audit = result.state.metadata["runtime_audit"]
        observation = audit["no_progress_observations"][-1]
        assert len(observation["fingerprint_sha256"]) == 64
        assert observation["count"] == 10
        assert observation["threshold"] == 10
        assert "get project" not in repr(observation)

    @pytest.mark.asyncio
    async def test_explicit_input_error_blocks_identical_call_before_reexecution(self):
        calls = [
            ToolCall(id="c1", name="demo", arguments={"path": "outside"}),
            ToolCall(id="c2", name="demo", arguments={"path": "outside"}),
            ToolCall(id="c3", name="demo", arguments={"path": "inside"}),
        ]
        steps = [
            MockKitStep(
                tool_calls=[calls[0]],
                tool_results=[ToolResult(
                    call_id="c1",
                    name="demo",
                    status="failed",
                    error="outside workspace",
                    metadata={"input_error": True},
                )],
            ),
            MockKitStep(tool_calls=[calls[1]]),
            MockKitStep(tool_calls=[calls[2]], decision="continue"),
            MockKitStep(
                reply=(
                    "[根因] 路径越界 [证据] outside workspace "
                    "[方案1] 改用工作区内路径 [方案2] 请求扩大范围 "
                    "[选择] 方案1 [验证信号] 工具调用成功"
                ),
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ]
        kit = MockRuntimeKit(steps=steps)
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        blocked = result.steps[1].tool_steps[0].result
        assert blocked is not None
        assert blocked.status == "blocked"
        assert blocked.metadata["duplicate_input_error"] is True
        assert blocked.error == "outside workspace"

    @pytest.mark.asyncio
    async def test_state_from_turn_input(self):
        """Kernel uses provided session state but still starts a fresh run."""
        provided_state = RuntimeState(
            session_id="provided-session",
            run_id="provided-run",
            turn_count=3,
        )
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit)

        result = await kernel.run(RuntimeTurnInput(
            user_message="continue",
            state=provided_state,
        ))

        assert result.session_id == "provided-session"
        assert result.run_id
        assert result.run_id != "provided-run"
        assert result.state is not None
        assert result.state.turn_count == 4


class TestKernelModelCall:
    @pytest.mark.asyncio
    async def test_model_call_per_step(self):
        """Kernel calls the model once per step."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        llm = MockLLMClient()
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, llm_client=llm, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert llm.call_count == 2
        usage_events = [event for event in sink.events if event.name == "runtime.usage"]
        assert len(usage_events) == 2
        assert [event.payload["usage"]["llm_calls"] for event in usage_events] == [1, 1]

    @pytest.mark.asyncio
    async def test_streamed_response_emits_one_canonical_usage_event(self):
        class OneResponseStreamLLM:
            async def stream(self, request: LLMRequest):
                _ = request
                yield LLMStreamEvent(kind="content_delta", content="hello")
                yield LLMStreamEvent(kind="done", metadata={"finish_reason": "stop"})

            async def complete(self, request: LLMRequest) -> LLMResponse:
                raise AssertionError("streaming fixture must not fall back to complete()")

        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(steps=[MockKitStep(decision="done")]),
            llm_client=OneResponseStreamLLM(),
            event_sink=sink,
        )

        await kernel.run(_make_turn_input())

        usage_events = [event for event in sink.events if event.name == "runtime.usage"]
        terminal_events = [
            event for event in sink.events
            if event.name == "runtime.reply_delta" and "done" in (event.tags or [])
        ]
        assert len(usage_events) == 1
        assert usage_events[0].payload["usage"] == {
            "llm_calls": 1,
            "usage_available": False,
            "usage_status": "missing",
            "usage_source": "provider",
        }
        assert len(terminal_events) == 1
        assert terminal_events[0].payload["usage_reported_separately"] is True
        projected = core_events_to_run_items(sink.events, thread_id="session-1")
        assert len([item for item in projected if item.kind == "usage"]) == 1

    @pytest.mark.asyncio
    async def test_model_failure_retries(self):
        """Kernel retries model calls on failure."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        llm = FailingLLMClient()
        policy = LoopPolicy(model_retries=2)
        kernel = _make_kernel(kit, llm_client=llm, policy=policy)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert ("Model call failed" in result.error) or ("model unavailable" in result.error)

    @pytest.mark.asyncio
    async def test_model_failure_uses_retry_backoff(self, monkeypatch):
        """Kernel waits according to RetryPolicy between model retries."""
        sleeps: list[float] = []

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)

        monkeypatch.setattr(asyncio, "sleep", fake_sleep)
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        llm = FailingLLMClient()
        policy = LoopPolicy(model_retries=3)
        retry_policy = RetryPolicy(
            delay_sequence_seconds=(0.25, 0.5),
            jitter=False,
        )
        kernel = _make_kernel(
            kit,
            llm_client=llm,
            policy=policy,
            retry_policy=retry_policy,
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        # Stream retries (3 attempts → 2 sleeps) then non-stream fallback
        # retries (3 attempts → 2 sleeps) = 4 total sleeps.
        assert sleeps == [0.25, 0.5, 0.25, 0.5]

    @pytest.mark.asyncio
    async def test_model_failure_uses_staged_retry_schedule_and_emits_progress(self, monkeypatch):
        """Default model retry policy is visible and starts with short waits."""
        sleeps: list[float] = []

        async def fake_sleep(delay: float) -> None:
            sleeps.append(delay)

        monkeypatch.setattr(asyncio, "sleep", fake_sleep)
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        llm = FailingLLMClient()
        policy = LoopPolicy(model_retries=10)
        retry_policy = RetryPolicy(jitter=False)
        sink = CollectingEventSink()
        kernel = _make_kernel(
            kit,
            llm_client=llm,
            event_sink=sink,
            policy=policy,
            retry_policy=retry_policy,
        )

        result = await kernel.run(_make_turn_input())

        retry_events = [
            e for e in sink.events
            if e.name == "runtime.part" and e.payload.get("part_type") == "status"
        ]
        assert result.decision == "failed"
        # Stream retries (10 attempts → 9 sleeps) then non-stream fallback
        # retries (10 attempts → 9 sleeps) = 18 total sleeps.
        assert len(sleeps) == 18
        assert len(retry_events) == 18
        assert [e.payload["attempt"] for e in retry_events[:9]] == list(range(1, 10))
        assert retry_events[0].payload["label"] == "模型请求重试中 (1/9)"
        assert retry_events[8].payload["label"] == "模型请求重试中 (9/9)"

    @pytest.mark.asyncio
    async def test_model_call_timeout_uses_policy(self):
        """Kernel enforces model timeout from LoopPolicy."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        llm = SlowLLMClient()
        policy = LoopPolicy(model_retries=1, model_timeout_seconds=0.001)
        kernel = _make_kernel(kit, llm_client=llm, policy=policy)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert ("Model call failed" in result.error) or ("too slow" in result.error)


class TestKernelKitHooks:
    @pytest.mark.asyncio
    async def test_on_run_start_called(self):
        """Kit.on_run_start is called at the beginning of a run."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit)

        await kernel.run(_make_turn_input())

        assert kit.on_run_start_called is True

    @pytest.mark.asyncio
    async def test_on_run_end_called(self):
        """Kit.on_run_end is called at the end of a run."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit)

        await kernel.run(_make_turn_input())

        assert kit.on_run_end_called is True

    @pytest.mark.asyncio
    async def test_writeback_called_per_step(self):
        """Kit.writeback is called once per step."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        kernel = _make_kernel(kit)

        await kernel.run(_make_turn_input())

        assert len(kit.writeback_calls) == 2

    @pytest.mark.asyncio
    async def test_build_context_called_per_step(self):
        """Kit.build_context is called once per step with correct index."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        kernel = _make_kernel(kit)

        await kernel.run(_make_turn_input())

        assert kit.build_context_calls == [0, 1]


class TestKernelToolResults:
    @pytest.mark.asyncio
    async def test_tool_results_appended_to_history(self):
        """Formatted tool results are appended to model history."""
        call = ToolCall(id="c1", name="search", arguments={"q": "test"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(tool_calls=[call], decision="done"),
            MockKitStep(reply="done", decision="done"),
        ])
        llm = MockLLMClient()
        kernel = _make_kernel(kit, llm_client=llm)

        result = await kernel.run(_make_turn_input())

        # The second model call should include the tool result in history
        # (We verify indirectly through the step recording)
        assert len(result.steps[0].tool_steps) == 1
        assert result.steps[0].tool_steps[0].call.name == "search"

    @pytest.mark.asyncio
    async def test_multiple_tool_calls_in_one_step(self):
        """Multiple tool calls in one step are all executed."""
        call1 = ToolCall(id="c1", name="search", arguments={"q": "a"})
        call2 = ToolCall(id="c2", name="read", arguments={"path": "b"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(tool_calls=[call1, call2], decision="done"),
            MockKitStep(reply="done", decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert len(result.steps[0].tool_steps) == 2
        assert result.steps[0].tool_steps[0].call.name == "search"
        assert result.steps[0].tool_steps[1].call.name == "read"


class TestKernelNoBusinessPollution:
    def test_kernel_source_no_artist_writer_imager(self):
        """Kernel source code must not contain Artist/Writer/Imager business logic."""
        import lamtools_core.kernel.loop as loop_mod
        import lamtools_core.kernel.state as state_mod
        import lamtools_core.kernel.kit as kit_mod
        import lamtools_core.kernel.policy as policy_mod
        import lamtools_core.kernel.errors as errors_mod

        for mod in [loop_mod, state_mod, kit_mod, policy_mod, errors_mod]:
            source = open(mod.__file__, encoding="utf-8").read()
            # Business names should NOT appear in kernel source
            assert "Artist" not in source, f"Artist found in {mod.__file__}"
            assert "Writer" not in source, f"Writer found in {mod.__file__}"
            assert "Imager" not in source, f"Imager found in {mod.__file__}"
            # No references or app.* imports
            assert "references" not in source, f"references import in {mod.__file__}"
            assert "app." not in source, f"app.* import in {mod.__file__}"

    def test_kernel_no_if_product_branching(self):
        """Kernel must not contain if artist / if writer branching."""
        import lamtools_core.kernel.loop as loop_mod

        source = open(loop_mod.__file__, encoding="utf-8").read()
        assert 'if "artist"' not in source
        assert 'if "writer"' not in source
        assert "if product" not in source


class TestKernelRunId:
    @pytest.mark.asyncio
    async def test_supplied_live_run_id_prefixes_projected_item_ids_and_metadata(self):
        accepted_turn_id = "thread-1:turn:accepted-run"
        kit = MockRuntimeKit(steps=[MockKitStep(reply="done", decision="done")])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            run_id=accepted_turn_id,
            turn_id=accepted_turn_id,
            metadata={"session_id": "thread-1"},
        ))
        items = core_events_to_run_items(sink.events, thread_id="thread-1")

        assert result.run_id == accepted_turn_id
        assert items
        assert {item.run_id for item in items} == {accepted_turn_id}
        assert {item.turn_id for item in items} == {accepted_turn_id}
        assert all(item.item_id.startswith(accepted_turn_id) for item in items)
        assert {item.metadata["run_id"] for item in items} == {accepted_turn_id}

    @pytest.mark.asyncio
    async def test_run_id_generated_when_missing(self):
        """Kernel generates a run_id if state doesn't have one."""
        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit)

        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            state=RuntimeState(session_id="s1"),
        ))

        assert result.run_id != ""
        assert result.state is not None
        assert result.state.run_id != ""


# ---------------------------------------------------------------------------
# Tests: Repair loop
# ---------------------------------------------------------------------------


class TestKernelRepairLoop:
    @pytest.mark.asyncio
    async def test_repair_prompt_not_injected_in_new_kernel(self):
        """Verification failure does NOT trigger repair injection.
        The model self-corrects based on tool results directly (OpenAI-style)."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="first attempt",
                decision="continue",
                verification_passed=False,
                verification_required=True,
                verification_repair_prompt="Fix the formatting errors",
                verification_attempt=0,
                verification_max_attempts=3,
            ),
            MockKitStep(
                reply="repaired version",
                decision="done",
                verification_passed=True,
                verification_required=True,
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(result.steps) == 2

        # No repair events — the kernel no longer injects repair prompts
        repair_events = [e for e in sink.events if e.name == "runtime.repair"]
        assert len(repair_events) == 0

    @pytest.mark.asyncio
    async def test_repair_loop_verify_fail_then_pass_no_injection(self):
        """Verification fail→continue→verify pass→done. No repair prompt injection."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="draft",
                decision="continue",
                verification_passed=False,
                verification_required=True,
                verification_repair_prompt="Add missing section",
                verification_attempt=0,
                verification_max_attempts=3,
            ),
            MockKitStep(
                reply="repaired draft",
                decision="done",
                verification_passed=True,
                verification_required=True,
                verification_summary="all checks pass",
            ),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(result.steps) == 2
        # First step: verification failed
        assert result.steps[0].verification is not None
        assert result.steps[0].verification.passed is False
        # Second step: verification passed
        assert result.steps[1].verification is not None
        assert result.steps[1].verification.passed is True

    @pytest.mark.asyncio
    async def test_no_max_repair_attempts_enforcement(self):
        """Kernel no longer enforces max repair attempts.
        The loop continues until the kit returns a terminal decision."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="final attempt",
                decision="continue",
                verification_passed=False,
                verification_required=True,
                verification_repair_prompt="Try again",
                verification_attempt=3,
                verification_max_attempts=3,
            ),
            MockKitStep(
                reply="kit decided to stop",
                decision="failed",
                verification_passed=False,
                verification_required=True,
                verification_repair_prompt="Try again",
                verification_attempt=4,
                verification_max_attempts=3,
            ),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert result.error == ""
        assert result.state is not None
        assert result.state.status == "failed"
        assert len(result.steps) == 2

    @pytest.mark.asyncio
    async def test_no_repair_prompt_when_verification_passes(self):
        """When verification passes, no repair prompt is injected."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="good work",
                decision="continue",
                verification_passed=True,
                verification_required=True,
            ),
            MockKitStep(
                reply="done",
                decision="done",
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        repair_events = [e for e in sink.events if e.name == "runtime.repair"]
        assert len(repair_events) == 0

    @pytest.mark.asyncio
    async def test_verification_event_includes_attempt_info(self):
        """Verification event payload includes attempt and max_attempts."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="trying",
                decision="done",
                verification_passed=False,
                verification_required=True,
                verification_attempt=1,
                verification_max_attempts=5,
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        verif_events = [e for e in sink.events if e.name == "runtime.verification"]
        assert len(verif_events) == 1
        assert verif_events[0].payload["attempt"] == 1
        assert verif_events[0].payload["max_attempts"] == 5


class TestKernelParallelToolWhitelist:
    @pytest.mark.asyncio
    async def test_parallelizes_only_whitelisted_tool_names(self):
        calls = [
            ToolCall(id="agent-1", name="sub_agent", arguments={"task": "A"}),
            ToolCall(id="agent-2", name="sub_agent", arguments={"task": "B"}),
        ]
        kit = RecordingSlowToolKit([
            MockKitStep(
                tool_calls=calls,
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        kernel = _make_kernel(
            kit,
            policy=LoopPolicy(parallel_tool_names=("sub_agent",)),
        )

        start = asyncio.get_running_loop().time()
        result = await kernel.run(_make_turn_input())
        elapsed = asyncio.get_running_loop().time() - start

        assert result.decision == "done"
        assert set(kit.started) == {"agent-1", "agent-2"}
        assert elapsed < 0.09

    @pytest.mark.asyncio
    async def test_parallel_preflight_can_block_tool_execution(self):
        calls = [
            ToolCall(id="agent-1", name="sub_agent", arguments={"task": "A"}),
            ToolCall(id="agent-2", name="sub_agent", arguments={"task": "B"}),
        ]
        kit = PreflightBlockingToolKit([
            MockKitStep(
                tool_calls=calls,
                decision="done",
            ),
            MockKitStep(
                reply=(
                    "[根因] 预检拒绝执行 [证据] 两个调用均返回 failed "
                    "[方案1] 修正请求 [方案2] 请求用户授权 [选择] 方案1 "
                    "[验证信号] 预检通过"
                ),
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        kernel = _make_kernel(
            kit,
            policy=LoopPolicy(parallel_tool_names=("sub_agent",)),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert kit.started == []
        assert [tool.result.status for tool in result.steps[0].tool_steps] == ["failed", "failed"]


# ---------------------------------------------------------------------------
# Tests: Token-based context compaction
# ---------------------------------------------------------------------------


class TestKernelContextCompaction:
    @pytest.mark.asyncio
    async def test_successful_auto_compaction_replaces_persisted_history_once(self):
        class SeededCheckpointStore:
            def __init__(self, history: list[ChatMessage]) -> None:
                self.state: RuntimeState | None = None
                self.history = [message.to_dict() for message in history]

            async def get(self, session_id: str) -> RuntimeState | None:
                return self.state

            async def save(self, state: RuntimeState) -> None:
                self.state = state

            async def get_history(self, session_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
                return list(self.history[after_seq:])

            async def history_max_seq(self, session_id: str) -> int:
                return len(self.history)

            async def save_checkpoint(
                self, state: RuntimeState, history: list[dict[str, Any]]
            ) -> None:
                self.state = state
                self.history = list(history)

            async def append_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history.extend(messages)

            async def replace_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history = list(messages)

        class HistoryRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        *context.history,
                    ],
                    model="mock-model",
                )

        old_history: list[ChatMessage] = []
        for index in range(5):
            old_history.append(ChatMessage(
                role="user",
                content=f"old user {index} " + ("x" * 500),
            ))
            old_history.append(ChatMessage(
                role="assistant",
                content=f"old assistant {index} " + ("y" * 500),
            ))
        store = SeededCheckpointStore(old_history)
        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        history_kit = HistoryRequestKit(steps=[
            MockKitStep(
                tool_calls=[ToolCall(id="inspect-1", name="read_file")],
                decision="continue",
            ),
            MockKitStep(reply="complete", decision="done"),
        ])
        kernel = _make_kernel(
            history_kit,
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                # The compacted context measures ~3.1k here, so the trigger must
                # sit above it or the same turn immediately compacts again.
                compact_trigger_tokens=4_000,
                compact_limit_tokens=3_000,
            ),
        )

        result = await kernel.run(_make_turn_input(user_message="current task"))

        assert result.decision == "done"
        compacted_events = [
            event for event in sink.events if event.name == "runtime.context_compacted"
        ]
        assert len(compacted_events) == 1
        # The compaction summary lives in state metadata; the resume boundary
        # is re-anchored to the first retained message when the loop exit
        # rewrites history rows, so the next run loads [summary, *retained].
        compaction_meta = store.state.metadata.get("context_compaction") if store.state else None
        assert compaction_meta is not None
        assert "1. Current Objective And Done Criteria" in str(
            compaction_meta.get("summary", "")
        )
        # The full rewrite keeps only the retained span as rows and re-anchors
        # the boundary, because the summary itself lives in metadata and never
        # becomes a history row.
        # Compaction is a view over the source rows, not a delete: the raw
        # messages stay on disk (recall, rollback, crash recovery) and this
        # boundary is what shortens the model-facing history.
        assert compaction_meta.get("summary_seq") == 10
        assert len(store.history) > 0
        persisted_content = "\n".join(str(item.get("content") or "") for item in store.history)
        # Default zero-Step retention removes the complete old raw history.
        assert "old user 4" in persisted_content
        assert "old assistant 4" in persisted_content
        # The retained latest turn survives the rewrite on purpose.
        assert "current task" in persisted_content

        # The summary is the structured nine-section text; no user appendix is
        # appended to it any more.
        assert "## Recent user messages" not in str(compaction_meta["summary"])
        assert str(compaction_meta["summary"]).startswith("1. Current Objective")
        raw_old_body = "x" * 500
        assert raw_old_body in persisted_content
        model_facing = "\n".join(
            str(message.content) for message in history_kit.context_histories[-1]
        )
        # The summary may name the old message, but its raw row must not be part
        # of the model-facing history any more.
        assert raw_old_body not in model_facing
        assert "current task" in model_facing
        assert all(
            item.get("metadata", {}).get("key") != "context_compaction_summary"
            for item in store.history
        )
        # The compacted summary remains available to the next model Step in
        # this same run, exactly once, while the request-local row is filtered
        # out of the durable history checkpoint above.
        assert len(history_kit.context_histories) >= 2
        same_run_summaries = [
            message
            for message in history_kit.context_histories[1]
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(same_run_summaries) == 1

    @pytest.mark.asyncio
    async def test_auto_compaction_does_not_resurface_fitter_dropped_step_in_same_or_next_run(
        self, monkeypatch
    ):
        """A retained Step dropped by the exact fitter must stay dropped.

        Compaction is a model-facing view over retained durable source rows.
        A fitter-dropped Step must remain available for recall, but must not
        resurface in the current or the next model-facing context.
        """

        session_id = "auto-fitter-drop-session"
        store = InMemoryRuntimeStateStore()
        await store.save_checkpoint(
            RuntimeState(session_id=session_id),
            [
                {
                    "role": "user",
                    "content": "old user 0 " + ("x" * 2000),
                    "metadata": {"history_seq": 1},
                },
                {
                    "role": "assistant",
                    "content": "dropped assistant step " + ("y" * 2000),
                    "tool_calls": [{"id": "dropped-call", "name": "read_file", "arguments": {"path": "dropped.txt"}}],
                    "metadata": {"history_seq": 2},
                },
                {
                    "role": "tool",
                    "content": "dropped tool result " + ("z" * 2000),
                    "tool_call_id": "dropped-call",
                    "metadata": {"history_seq": 3},
                },
                {
                    "role": "user",
                    "content": "old user 1 " + ("x" * 2000),
                    "metadata": {"history_seq": 4},
                },
                {
                    "role": "assistant",
                    "content": "retained assistant step " + ("y" * 100),
                    "tool_calls": [{"id": "retained-call", "name": "read_file", "arguments": {"path": "retained.txt"}}],
                    "metadata": {"history_seq": 5},
                },
                {
                    "role": "tool",
                    "content": "retained tool result " + ("z" * 100),
                    "tool_call_id": "retained-call",
                    "metadata": {"history_seq": 6},
                },
            ],
        )

        class HistoryRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        *context.history,
                    ],
                    model="mock-model",
                )

        kit = HistoryRequestKit(
            steps=[
                MockKitStep(reply="first pass", decision="continue"),
                MockKitStep(reply="completed", decision="done"),
            ]
        )
        compaction_sources: list[list[str]] = []

        async def fake_compact(self, messages, **kwargs):
            _ = self
            compaction_sources.append([str(message.content) for message in messages])
            prefix = [messages[0]]
            by_seq = {
                int(message.metadata["history_seq"]): message
                for message in messages
                if isinstance(message.metadata.get("history_seq"), int)
            }
            retained = [
                message
                for seq in (5, 6)
                if (message := by_seq.get(seq)) is not None
            ]
            # This is the exact shape produced when the fitter drops the
            # oldest selected retained Step (seqs 2–3): those rows are
            # intentionally absent from both result lists.
            dropped_ids = {
                id(message)
                for seq in (2, 3)
                if (message := by_seq.get(seq)) is not None
            }
            retained_ids = {id(message) for message in retained}
            prefix_ids = {id(message) for message in prefix}
            compacted = [
                message
                for message in messages
                if id(message) not in prefix_ids
                and id(message) not in retained_ids
                and id(message) not in dropped_ids
                and message.metadata.get("key") != "context_compaction_summary"
            ]
            summary = ChatMessage(
                role="system",
                content="[Compacted Context]\n- summary excludes dropped step",
                metadata={"key": "context_compaction_summary"},
            )
            result = ContextCompactionResult(
                status="compacted",
                trigger="auto",
                summary=summary.content,
                summary_message=summary,
                prefix_messages=prefix,
                compacted_messages=compacted,
                retained_messages=retained,
                replacement_messages=[*prefix, summary, *retained],
                before_tokens=100,
                after_tokens=20,
                limit_tokens=60,
            )
            return CompactionExecution(
                result=result,
                measurement=kwargs["measurement"],
                execution_model="mock-model",
                strategy="drop_oldest_recent_unit",
            )

        monkeypatch.setattr(
            "lamtools_core.kernel.loop.ContextCompactionController.compact",
            fake_compact,
        )
        llm = CapturingLLMClient()
        policy = LoopPolicy(
            # The seeded transcript clears the trigger, and the target sits
            # above the request overhead floor: the kernel re-checks the final
            # assembly, so a target below that floor can never be met.
            context_window_tokens=128_000,
            compact_trigger_tokens=4_000,
            compact_limit_tokens=3_000,
            compact_retained_steps=2,
            model_retries=1,
        )
        kernel = _make_kernel(
            kit,
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            policy=policy,
        )

        first = await kernel.run(
            _make_turn_input(user_message="first request", session_id=session_id)
        )
        assert first.decision == "done", first.error
        assert compaction_sources
        assert any("dropped assistant step" in content for content in compaction_sources[0])
        assert any("dropped tool result" in content for content in compaction_sources[0])

        def visible_raw(history: list[ChatMessage]) -> list[str]:
            return [
                str(message.content)
                for message in history
                if message.metadata.get("key") != "context_compaction_summary"
            ]

        # The second model Step of the same run receives the compacted view,
        # not the Step that the fitter discarded.
        assert len(kit.context_histories) >= 2
        assert all(
            "dropped assistant step" not in content
            and "dropped tool result" not in content
            for content in visible_raw(kit.context_histories[1])
        )

        assert any("retained assistant step" in content for content in visible_raw(kit.context_histories[1]))
        assert any("retained tool result" in content for content in visible_raw(kit.context_histories[1]))
        persisted = await store.get_history(session_id)
        persisted_text = "\n".join(str(item.get("content") or "") for item in persisted)
        assert "dropped assistant step" in persisted_text
        assert "dropped tool result" in persisted_text
        assert "retained assistant step" in persisted_text
        assert "retained tool result" in persisted_text
        assert first.state.metadata["context_compaction"]["summary_seq"] == 4

        # A new run must not resurrect the fitter-dropped Step from durable
        # history or from the compaction boundary loader.
        second = await kernel.run(
            _make_turn_input(user_message="next request", session_id=session_id)
        )
        assert second.decision == "done"
        assert len(kit.context_histories) >= 3
        assert all(
            "dropped assistant step" not in content
            and "dropped tool result" not in content
            for content in visible_raw(kit.context_histories[2])
        )
        assert llm.last_request is not None
        final_text = "\n".join(
            str(message.content)
            for message in llm.last_request.messages
            if message.metadata.get("key") != "context_compaction_summary"
        )
        assert "dropped assistant step" not in final_text
        assert "dropped tool result" not in final_text
        assert "retained assistant step" in final_text
        assert "retained tool result" in final_text

    @pytest.mark.asyncio
    async def test_model_switch_tries_previous_model_once_before_current_sampling(self):
        class SwitchedModelKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for index in range(5):
                    messages.append(ChatMessage(role="user", content=f"old user {index} " + ("x" * 500)))
                    messages.append(ChatMessage(role="assistant", content=f"old answer {index} " + ("y" * 500)))
                messages.append(ChatMessage(role="user", content="new-model request"))
                return LLMRequest(messages=messages, model="current-model")

        state = RuntimeState(
            session_id="model-switch-session",
            metadata={
                "runtime_context_metrics": {
                    "model_id": "previous-model",
                    "context_window_tokens": 12_000,
                }
            },
        )
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            SwitchedModelKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(
            RuntimeTurnInput(
                user_message="continue after model switch",
                state=state,
            )
        )

        assert result.decision == "done"
        compaction_models = [
            request.model
            for request in llm.requests
            if _is_compaction_request(request)
        ]
        assert compaction_models == ["previous-model"]
        assert llm.last_request is not None
        assert llm.last_request.model == "current-model"
        assert state.metadata["runtime_context_metrics"]["model_id"] == "current-model"

    @pytest.mark.asyncio
    async def test_model_switch_falls_back_to_segmented_current_model_after_previous_failure(self):
        class PreviousModelFailsClient(CapturingLLMClient):
            async def complete(self, request: LLMRequest) -> LLMResponse:
                if request.model == "previous-model" and _is_compaction_request(request):
                    self.last_request = request
                    self.requests.append(request)
                    self.call_count += 1
                    raise RuntimeError("previous model unavailable")
                return await super().complete(request)

        class SwitchedModelKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for index in range(8):
                    messages.append(ChatMessage(role="user", content=f"old user {index} " + ("x" * 500)))
                    messages.append(ChatMessage(role="assistant", content=f"old answer {index} " + ("y" * 500)))
                messages.append(ChatMessage(role="user", content="new-model request"))
                return LLMRequest(messages=messages, model="current-model")

        state = RuntimeState(
            session_id="model-switch-fallback",
            metadata={
                "runtime_context_metrics": {
                    "model_id": "previous-model",
                    "context_window_tokens": 20_000,
                }
            },
        )
        sink = CollectingEventSink()
        llm = PreviousModelFailsClient()
        kernel = _make_kernel(
            SwitchedModelKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real-sized window with absolute thresholds: the old pairs fit
                # above the trigger and the compacted view fits under 2_400.
                context_window_tokens=128_000,
                compact_trigger_tokens=2_000,
                compact_limit_tokens=2_400,
                model_retries=1,
            ),
        )

        result = await kernel.run(RuntimeTurnInput(user_message="continue", state=state))

        assert result.decision == "done"
        compaction_models = [
            request.model
            for request in llm.requests
            if _is_compaction_request(request)
        ]
        assert compaction_models[0] == "previous-model"
        assert compaction_models.count("previous-model") == 1
        assert "current-model" in compaction_models[1:]
        assert any(
            event.payload.get("phase") == "fallback"
            for event in sink.events
            if event.name == "runtime.part"
        )

    @pytest.mark.asyncio
    async def test_compacts_request_when_estimate_reaches_80_percent(self):
        class LargeRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for i in range(5):
                    messages.append(ChatMessage(
                        role="user",
                        content=f"old user {i} " + ("x" * 500),
                        metadata={"message_id": f"user-{i}"},
                    ))
                    messages.append(ChatMessage(
                        role="assistant",
                        content=f"old assistant {i} " + ("y" * 500),
                        metadata={"message_id": f"assistant-{i}"},
                    ))
                messages.append(ChatMessage(role="user", content="current task"))
                return LLMRequest(messages=messages, model="mock-model")

        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            LargeRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert llm.last_request is not None
        assert llm.call_count >= 2
        assert llm.last_request.metadata["context_compacted"] is True
        assert llm.last_request.metadata["context_compaction_mode"] == "structured_summary"
        assert llm.last_request.metadata["context_tokens_before_compaction"] >= 1_600
        assert llm.last_request.metadata["context_tokens_after_compaction"] <= 2_400
        assert llm.last_request.messages[0].role == "system"
        summary_messages = [
            message
            for message in llm.last_request.messages
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(summary_messages) == 1
        assert "Current Objective And Done Criteria" in summary_messages[0].content
        assert "Active User Instructions" in summary_messages[0].content
        # The standing verbatim user appendix is gone (controller.py), and the
        # latest user turn now keeps its own role instead of being appended as
        # a numbered entry.
        assert "## Recent user messages" not in summary_messages[0].content
        assert "6. current task" not in summary_messages[0].content
        assert any(
            message.role == "user" and str(message.content) == "current task"
            for message in llm.last_request.messages
        )
        raw_messages = [
            str(m.content)
            for m in llm.last_request.messages
            if m.metadata.get("key") != "context_compaction_summary"
        ]
        assert "old user 0" not in "\n".join(raw_messages)
        # The latest user turn keeps its own role instead of trailing the
        # summary as a numbered appendix entry.
        assert llm.last_request.messages[-1].role == "user"
        assert llm.last_request.messages[-1].content == "current task"

        events = [event for event in sink.events if event.name == "runtime.context_compacted"]
        assert len(events) == 1
        assert events[0].payload["trigger_tokens"] == 3_000
        assert events[0].payload["limit_tokens"] == 2_400
        assert events[0].payload["removed"] > 0
        assert events[0].payload["compacted_message_ids"][:2] == ["user-0", "assistant-0"]
        assert len(events[0].payload["compacted_message_ids"]) >= 2

        part_events = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "compaction"
        ]
        delta_events = [event for event in part_events if event.payload.get("delta")]
        assert delta_events
        assert all(event.metadata.get("delivery") == "transient" for event in delta_events)
        assert part_events[0].payload["status"] == "running"
        assert part_events[-1].payload["status"] == "compacted"
        assert part_events[-1].payload["label"] == "上下文已压缩"
        assert part_events[-1].payload["trigger"] == "auto"
        assert "Current Objective And Done Criteria" in part_events[-1].payload["content"]

    @pytest.mark.asyncio
    async def test_cjk_context_uses_exact_estimate_for_compaction_trigger(self):
        class CjkRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        ChatMessage(role="user", content="中" * 1500),
                        ChatMessage(role="user", content="latest task"),
                    ],
                    model="mock-model",
                )

        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            CjkRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert llm.last_request is not None
        assert llm.last_request.metadata["context_compacted"] is True
        assert any(
            event.payload["runtime_metrics"]["estimated_prompt_tokens"] >= 3_000
            for event in sink.events
            if event.name == "runtime.metrics"
            and "runtime_metrics" in event.payload
        )
        assert any(_is_compaction_request(request) for request in llm.requests)

    @pytest.mark.asyncio
    async def test_compaction_limit_ratio_is_a_hard_upper_bound(self):
        class OversizedSummaryKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for i in range(5):
                    messages.append(ChatMessage(role="user", content=f"important user {i} " + ("x" * 500)))
                    messages.append(ChatMessage(role="assistant", content=f"noisy assistant {i} " + ("y" * 500)))
                messages.append(ChatMessage(role="user", content="current task"))
                return LLMRequest(messages=messages, model="mock-model")

        sink = CollectingEventSink()
        llm = VerboseCompactionLLMClient()
        kernel = _make_kernel(
            OversizedSummaryKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert llm.last_request is not None
        assert llm.last_request.metadata["context_tokens_after_compaction"] <= 2_400
        summary_messages = [
            message
            for message in llm.last_request.messages
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(summary_messages) == 1
        assert "## Recent user messages" not in summary_messages[0].content
        assert "tool output " not in summary_messages[0].content

    @pytest.mark.asyncio
    async def test_compaction_stream_model_call_uses_kernel_retry_policy(self):
        class LargeRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for i in range(5):
                    messages.append(ChatMessage(role="user", content=f"old user {i} " + ("x" * 500)))
                    messages.append(ChatMessage(role="assistant", content=f"old assistant {i} " + ("y" * 500)))
                messages.append(ChatMessage(role="user", content="current task"))
                return LLMRequest(messages=messages, model="mock-model")

        sink = CollectingEventSink()
        llm = FlakyStreamingCompactionLLMClient(compaction_failures=2)
        kernel = _make_kernel(
            LargeRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # A 2k window cannot hold the request overhead plus a summary,
                # so the fixture uses real-sized windows with absolute
                # thresholds: it triggers at 1800 and targets 1700.
                context_window_tokens=128_000,
                compact_trigger_tokens=1_800,
                compact_limit_tokens=1_700,
                model_retries=3,
            ),
            retry_policy=RetryPolicy(
                delay_sequence_seconds=(0.0,),
                jitter=False,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        compaction_requests = [
            request
            for request in llm.stream_requests
            if _is_compaction_request(request)
        ]
        assert len(compaction_requests) >= 3
        compaction_complete_requests = [
            request
            for request in llm.requests
            if _is_compaction_request(request)
        ]
        assert compaction_complete_requests == []
        retry_events = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("status") == "retrying"
        ]
        assert [event.payload["attempt"] for event in retry_events] == [1, 2]
        assert [event.payload["max_retries"] for event in retry_events] == [2, 2]
        compaction_parts = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "compaction"
        ]
        transient_deltas = [
            event.payload["delta"]
            for event in compaction_parts
            if event.metadata.get("delivery") == "transient" and event.payload.get("delta")
        ]
        expected_first_delta = "1. Current Objective And Done Criteria\n- Continue after retry.\n\n"
        assert compaction_parts[0].payload["status"] == "running"
        assert compaction_parts[-1].payload["status"] == "compacted"
        assert transient_deltas
        assert transient_deltas[0] == expected_first_delta
        assert [event for event in sink.events if event.name == "runtime.context_compacted"]

    @pytest.mark.asyncio
    async def test_compaction_model_failure_stops_run_without_success_event(self):
        class LargeRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [ChatMessage(role="system", content="stable prefix")]
                for i in range(5):
                    messages.append(ChatMessage(role="user", content=f"old user {i} " + ("x" * 500)))
                    messages.append(ChatMessage(role="assistant", content=f"old assistant {i} " + ("y" * 500)))
                messages.append(ChatMessage(role="user", content="current task"))
                return LLMRequest(messages=messages, model="mock-model")

        sink = CollectingEventSink()
        llm = FailingCompactionOnlyLLMClient()
        kernel = _make_kernel(
            LargeRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                context_window_tokens=2_000,
                compact_trigger_ratio=0.8,
                compact_limit_ratio=0.6,
                model_retries=3,
            ),
            retry_policy=RetryPolicy(
                delay_sequence_seconds=(0.0,),
                jitter=False,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert result.error == (
            "Context compaction failed: "
            "Model call failed after 3 attempts: compaction model unavailable"
        )
        assert llm.call_count == 3
        assert [event for event in sink.events if event.name == "runtime.context_compacted"] == []
        compaction_parts = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("part_type") == "compaction"
        ]
        assert compaction_parts[0].payload["status"] == "running"
        assert compaction_parts[-1].payload["status"] == "failed"
        retry_events = [
            event
            for event in sink.events
            if event.name == "runtime.part" and event.payload.get("status") == "retrying"
        ]
        assert [event.payload["attempt"] for event in retry_events] == [1, 2]
        failed_events = [event for event in sink.events if event.name == "runtime.failed"]
        assert len(failed_events) == 1
        assert failed_events[0].payload["error"] == result.error

    @pytest.mark.asyncio
    async def test_compaction_fails_clearly_when_preserved_context_exceeds_limit(self):
        class UncompressibleCurrentRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        ChatMessage(role="assistant", content="old context " + ("x" * 1200)),
                        ChatMessage(role="user", content="current huge message " + ("y" * 6000)),
                    ],
                    model="mock-model",
                )

        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            UncompressibleCurrentRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert result.error.startswith("Context compaction failed to fit within limit:")
        assert "Unexpected error" not in result.error
        assert [event for event in sink.events if event.name == "runtime.context_compacted"] == []

    @pytest.mark.asyncio
    async def test_compacts_tool_heavy_current_turn_after_latest_user_message(self):
        class ToolHeavyCurrentTurnKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                messages = [
                    ChatMessage(role="system", content="stable prefix"),
                    ChatMessage(role="user", content="current long task with exact acceptance criteria"),
                ]
                for i in range(8):
                    messages.append(ChatMessage(role="assistant", content=f"inspecting step {i}"))
                    messages.append(
                        ChatMessage(
                            role="tool",
                            name="run_command",
                            tool_call_id=f"call-{i}",
                            content=f"CURRENT_TOOL_RESULT_SENTINEL {i} " + ("z" * 900),
                        )
                    )
                return LLMRequest(messages=messages, model="mock-model")

        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            ToolHeavyCurrentTurnKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(
                # Real windows are 128k-1m.  A 2k window is not a supported
                # configuration (the compaction prompt alone is ~1.3k tokens),
                # so the window is realistic and the absolute thresholds are
                # explicit policy values that keep the fixture payload small.
                context_window_tokens=128_000,
                compact_trigger_tokens=3_000,
                compact_limit_tokens=2_400,
            ),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert llm.last_request is not None
        assert llm.last_request.metadata["context_compacted"] is True
        assert llm.last_request.metadata["context_tokens_after_compaction"] <= 2_400
        summary_context = "\n".join(str(message.content) for message in llm.requests[0].messages)
        assert "CURRENT_TOOL_RESULT_SENTINEL" in summary_context
        raw_messages = [
            str(message.content)
            for message in llm.last_request.messages
            if message.metadata.get("key") != "context_compaction_summary"
        ]
        assert "CURRENT_TOOL_RESULT_SENTINEL" not in "\n".join(raw_messages)
        # The latest user turn is retained as its own message, so it is last
        # and unambiguous rather than being a numbered line inside the summary.
        assert llm.last_request.messages[-1].role == "user"
        assert llm.last_request.messages[-1].content == (
            "current long task with exact acceptance criteria"
        )
        metrics_events = [event for event in sink.events if event.name == "runtime.metrics"]
        assert len(metrics_events) >= 2
        assert metrics_events[-1].payload["runtime_metrics"]["estimated_prompt_tokens"] == llm.last_request.metadata["context_tokens_after_compaction"]

    @pytest.mark.asyncio
    async def test_does_not_compact_below_80_percent(self):
        class SmallRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        ChatMessage(role="user", content="current task"),
                    ],
                    model="mock-model",
                    max_tokens=2_000,
                )

        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            SmallRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            event_sink=sink,
            policy=LoopPolicy(context_window_tokens=10_000, compact_trigger_ratio=0.8),
        )

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert llm.last_request is not None
        assert "context_compacted" not in llm.last_request.metadata
        assert [event for event in sink.events if event.name == "runtime.context_compacted"] == []
        metrics = next(event for event in sink.events if event.name == "runtime.metrics")
        assert metrics.payload["runtime_metrics"]["context_window_tokens"] == 8_000
        assert metrics.payload["runtime_metrics"]["total_context_window_tokens"] == 10_000
        assert metrics.payload["runtime_metrics"]["reserved_output_tokens"] == 2_000
        assert metrics.payload["runtime_metrics"]["context_compaction_trigger_tokens"] == 6_400
        done = next(event for event in sink.events if event.name == "runtime.done")
        assert done.payload["runtime_metrics"]["context_window_tokens"] == 8_000
        assert done.payload["runtime_metrics"]["estimated_prompt_tokens"] > 0
        assert done.payload["runtime_metrics"]["steps_total"] == 1

    @pytest.mark.asyncio
    async def test_next_run_after_compaction_loads_summary_plus_retained_span(self):
        class SeededCheckpointStore:
            def __init__(self, history: list[ChatMessage]) -> None:
                self.state: RuntimeState | None = None
                self.history = [message.to_dict() for message in history]

            async def get(self, session_id: str) -> RuntimeState | None:
                return self.state

            async def save(self, state: RuntimeState) -> None:
                self.state = state

            async def get_history(self, session_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
                return list(self.history[after_seq:])

            async def history_max_seq(self, session_id: str) -> int:
                return len(self.history)

            async def save_checkpoint(
                self, state: RuntimeState, history: list[dict[str, Any]]
            ) -> None:
                self.state = state
                self.history = list(history)

            async def append_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history.extend(messages)

            async def replace_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history = list(messages)

        class HistoryRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        *context.history,
                    ],
                    model="mock-model",
                )

        old_history: list[ChatMessage] = []
        for index in range(5):
            old_history.append(ChatMessage(
                role="user",
                content=f"old user {index} " + ("x" * 500),
            ))
            old_history.append(ChatMessage(
                role="assistant",
                content=f"old assistant {index} " + ("y" * 500),
            ))
        store = SeededCheckpointStore(old_history)
        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            HistoryRequestKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            event_sink=sink,
            policy=LoopPolicy(
                # Keep the second request below the new exact trigger so this
                # test isolates resume-boundary loading rather than triggering
                # a second, legitimate compaction.
                context_window_tokens=6_000,
                compact_trigger_ratio=0.8,
                compact_limit_ratio=0.6,
            ),
        )

        first = await kernel.run(_make_turn_input(user_message="current task"))
        assert first.decision == "done"
        compaction_meta = store.state.metadata["context_compaction"]
        assert "1. Current Objective And Done Criteria" in compaction_meta["summary"]

        # Second turn on the same session: context must be
        # [summary, *retained, *new] — the retained span must NOT be dropped
        # (regression: the boundary used the history tail, so the next run
        # degraded to a summary-only ghost context).
        second = await kernel.run(_make_turn_input(user_message="follow-up"))
        assert second.decision == "done"
        final_request = llm.last_request
        summaries = [
            message
            for message in final_request.messages
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(summaries) == 1
        text = "\n".join(str(message.content) for message in final_request.messages)
        # Older raw user messages stay summarized away: the appendix that used
        # to carry them verbatim no longer exists, so only the retained span and
        # the new turn may appear outside the summary.
        assert "old user 4" not in text
        assert "current task" in text
        # The compacted raw messages must not resurface; the summary may still
        # reference them by content, so only inspect non-summary messages.
        raw_text = "\n".join(
            str(message.content)
            for message in final_request.messages
            if message.metadata.get("key") != "context_compaction_summary"
        )
        assert "old user 0" not in raw_text
        assert final_request.messages[-1].content == "follow-up"

    def test_recompute_compaction_boundary_uses_newest_resume_marker(self):
        state = RuntimeState(
            session_id="boundary-session",
            metadata={"context_compaction": {"summary_seq": 99}},
        )
        history = [
            ChatMessage(role="user", content="m0"),
            ChatMessage(
                role="user",
                content="m1",
                metadata={"lam_compaction_resume": True},
            ),
            ChatMessage(
                role="user",
                content="m2",
                metadata={"lam_compaction_resume": True},
            ),
            ChatMessage(role="user", content="m3"),
        ]

        CoreLoopKernel._recompute_compaction_boundary(state, history)

        assert state.metadata["context_compaction"]["summary_seq"] == 2

    def test_recompute_compaction_boundary_resets_stale_anchor(self):
        state = RuntimeState(
            session_id="boundary-session",
            metadata={"context_compaction": {"summary_seq": 10}},
        )
        history = [ChatMessage(role="user", content=f"m{index}") for index in range(3)]

        CoreLoopKernel._recompute_compaction_boundary(state, history)

        assert state.metadata["context_compaction"]["summary_seq"] == 0

    @pytest.mark.asyncio
    async def test_compaction_boundary_drift_falls_back_to_full_history(self):
        class SeededCheckpointStore:
            def __init__(self, history: list[ChatMessage]) -> None:
                self.state: RuntimeState | None = None
                self.history = [message.to_dict() for message in history]

            async def get(self, session_id: str) -> RuntimeState | None:
                return self.state

            async def save(self, state: RuntimeState) -> None:
                self.state = state

            async def get_history(self, session_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
                return list(self.history[after_seq:])

            async def history_max_seq(self, session_id: str) -> int:
                return len(self.history)

            async def save_checkpoint(
                self, state: RuntimeState, history: list[dict[str, Any]]
            ) -> None:
                self.state = state
                self.history = list(history)

            async def append_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history.extend(messages)

            async def replace_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history = list(messages)

        class EchoKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(messages=[ChatMessage(role="system", content="stable prefix"), *context.history], model="mock-model")

        store = SeededCheckpointStore(
            [ChatMessage(role="user", content="surviving message 0"), ChatMessage(role="user", content="surviving message 1")]
        )
        await store.save(RuntimeState(
            session_id="drift-session",
            metadata={
                "context_compaction": {
                    "summary_seq": 5,  # stale: history only has two rows
                    "summary": "[Compacted Context]\n1. Current Objective And Done Criteria\n- Continue.\n\n"
                    "2. Active User Instructions\n- None.\n\n"
                    "3. External Action Authorization\n- None.\n\n"
                    "4. Confirmed Facts And Decisions\n- None.\n\n"
                    "5. Current Execution State\n- Compacted earlier.\n\n"
                    "6. Verification Evidence\n- None.\n\n"
                    "7. Open Issues, Risks, And Hypotheses\n- None.\n\n"
                    "8. Rejected Or Superseded Directions\n- None.\n\n"
                    "9. Next Actions\n- Continue.",
                }
            },
        ))
        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            EchoKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            event_sink=sink,
        )

        result = await kernel.run(_make_turn_input(user_message="new turn", session_id="drift-session"))

        assert result.decision == "done"
        text = "\n".join(str(message.content) for message in llm.last_request.messages)
        assert "surviving message 0" in text
        assert "surviving message 1" in text
        assert "new turn" in text
        summaries = [
            message
            for message in llm.last_request.messages
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(summaries) == 1

    @pytest.mark.asyncio
    async def test_legacy_summary_row_in_history_is_skipped_not_duplicated(self):
        class SeededCheckpointStore:
            def __init__(self, history: list[ChatMessage]) -> None:
                self.state: RuntimeState | None = None
                self.history = [message.to_dict() for message in history]

            async def get(self, session_id: str) -> RuntimeState | None:
                return self.state

            async def save(self, state: RuntimeState) -> None:
                self.state = state

            async def get_history(self, session_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
                return list(self.history[after_seq:])

            async def history_max_seq(self, session_id: str) -> int:
                return len(self.history)

            async def save_checkpoint(
                self, state: RuntimeState, history: list[dict[str, Any]]
            ) -> None:
                self.state = state
                self.history = list(history)

            async def append_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history.extend(messages)

            async def replace_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
                self.history = list(messages)

        class EchoKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(messages=[ChatMessage(role="system", content="stable prefix"), *context.history], model="mock-model")

        legacy_summary = (
            "[Compacted Context]\n"
            "1. Current Objective And Done Criteria\n- Continue.\n\n"
            "2. Active User Instructions\n- None.\n\n"
            "3. External Action Authorization\n- None.\n\n"
            "4. Confirmed Facts And Decisions\n- None.\n\n"
            "5. Current Execution State\n- Legacy polluted row.\n\n"
            "6. Verification Evidence\n- None.\n\n"
            "7. Open Issues, Risks, And Hypotheses\n- None.\n\n"
            "8. Rejected Or Superseded Directions\n- None.\n\n"
            "9. Next Actions\n- Continue."
        )
        store = SeededCheckpointStore([
            ChatMessage(role="user", content="message 0"),
            ChatMessage(
                role="system",
                content=legacy_summary,
                metadata={"key": "context_compaction_summary", "kind": "history"},
            ),
            ChatMessage(role="user", content="message 1"),
        ])
        await store.save(RuntimeState(
            session_id="legacy-session",
            metadata={
                "context_compaction": {
                    "summary_seq": 1,
                    "summary": legacy_summary,
                }
            },
        ))
        sink = CollectingEventSink()
        llm = CapturingLLMClient()
        kernel = _make_kernel(
            EchoKit(steps=[MockKitStep(decision="done")]),
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            event_sink=sink,
        )

        result = await kernel.run(_make_turn_input(user_message="new turn", session_id="legacy-session"))

        assert result.decision == "done"
        summaries = [
            message
            for message in llm.last_request.messages
            if message.metadata.get("key") == "context_compaction_summary"
        ]
        assert len(summaries) == 1
        assert summaries[0].content.startswith("[Compacted Context]")
        text = "\n".join(str(message.content) for message in llm.last_request.messages)
        assert "message 1" in text
        assert text.count("[Compacted Context]") == 1

    @pytest.mark.asyncio
    async def test_provider_usage_drives_trigger_over_local_estimate(self):
        """Real provider usage compacts context the local estimate calls small."""

        def build_request() -> LLMRequest:
            return LLMRequest(
                messages=[
                    ChatMessage(role="system", content="stable prefix"),
                    *[
                        ChatMessage(role="user", content=f"old user {index} " + ("x" * 500))
                        for index in range(5)
                    ],
                    ChatMessage(role="user", content="current task"),
                ],
                model="mock-model",
            )

        async def run_decision(*, usage: int | None) -> tuple[RuntimeState, CollectingEventSink]:
            request = build_request()
            state = RuntimeState(session_id="usage-anchor-session")
            if usage is not None:
                state.metadata["runtime_context_metrics"] = {
                    "model_id": "mock-model",
                    "context_usage_prompt_tokens": usage,
                }
            sink = CollectingEventSink()
            kernel = _make_kernel(
                MockRuntimeKit(steps=[MockKitStep(decision="done")]),
                llm_client=CapturingLLMClient(),
                state_store=InMemoryStateStore(),
                event_sink=sink,
                policy=LoopPolicy(
                    context_window_tokens=1_000_000,
                    compact_trigger_ratio=0.8,
                    compact_limit_ratio=0.6,
                ),
            )
            await kernel._compact_request_if_needed(state, request, history=None)
            return state, sink

        anchored_state, anchored_sink = await run_decision(usage=900_000)
        assert [
            event.name for event in anchored_sink.events if event.name == "runtime.context_compacted"
        ] == ["runtime.context_compacted"]
        anchored_metrics = anchored_state.metadata["runtime_context_metrics"]
        assert anchored_metrics["context_compacted"] is True
        # After compaction the recorded metrics describe the new, smaller
        # request: the provider count belonged to the request that was just
        # replaced, so it is dropped and the fresh estimate becomes the source.
        assert anchored_metrics["context_measurement_source"] == "estimate"
        assert "context_usage_prompt_tokens" not in anchored_metrics

        # Same messages, same policy, no provider usage: the local estimate sees
        # a small prompt and leaves the context alone.
        unanchored_state, unanchored_sink = await run_decision(usage=None)
        assert not [
            event for event in unanchored_sink.events if event.name == "runtime.context_compacted"
        ]
        unanchored_metrics = unanchored_state.metadata["runtime_context_metrics"]
        assert unanchored_metrics["context_measurement_source"] == "estimate"
        assert "context_usage_prompt_tokens" not in unanchored_metrics
        assert unanchored_metrics["context_compacted"] is False

    @pytest.mark.asyncio
    async def test_recorded_provider_usage_drives_the_next_run(self):
        """Usage from one run measures the next run's request before it is sent."""
        session_id = "usage-anchor-two-runs"

        class HistoryRequestKit(MockRuntimeKit):
            async def build_model_request(self, state, context):
                return LLMRequest(
                    messages=[
                        ChatMessage(role="system", content="stable prefix"),
                        *context.history,
                    ],
                    model="mock-model",
                )

        class UsageReportingLLMClient(CapturingLLMClient):
            """Reports a near-window prompt count for non-compaction requests."""

            def __init__(self, *, prompt_tokens: int) -> None:
                super().__init__()
                self.prompt_tokens = prompt_tokens

            async def complete(self, request: LLMRequest) -> LLMResponse:
                response = await super().complete(request)
                if not _is_compaction_request(request):
                    response.usage = normalize_usage({"prompt_tokens": self.prompt_tokens})
                return response

        store = InMemoryRuntimeStateStore()
        await store.save_checkpoint(
            RuntimeState(session_id=session_id),
            [
                {"role": "user", "content": "old user 0", "metadata": {"history_seq": 1}},
            ],
        )
        sink = CollectingEventSink()
        llm = UsageReportingLLMClient(prompt_tokens=900_000)
        kernel = _make_kernel(
            HistoryRequestKit(steps=[MockKitStep(reply="first reply", decision="done")]),
            llm_client=llm,
            state_store=store,  # type: ignore[arg-type]
            event_sink=sink,
            policy=LoopPolicy(
                context_window_tokens=1_000_000,
                compact_trigger_ratio=0.8,
                compact_limit_ratio=0.6,
            ),
        )

        first = await kernel.run(_make_turn_input(user_message="first turn", session_id=session_id))

        assert first.decision == "done"
        first_state = await store.get(session_id)
        assert first_state is not None
        first_metrics = first_state.metadata["runtime_context_metrics"]
        assert first_metrics["context_usage_prompt_tokens"] == 900_000
        # The near-window count did not retroactively compact the first request:
        # compaction is a pre-sampling decision and run one was already small.
        assert not [
            event for event in sink.events if event.name == "runtime.context_compacted"
        ]

        second = await kernel.run(_make_turn_input(user_message="second turn", session_id=session_id))

        assert second.decision == "done"
        # Nothing about the messages changed except that real usage is now
        # known, yet the next request is compacted before it is sent.
        assert len([
            event for event in sink.events if event.name == "runtime.context_compacted"
        ]) == 1
        second_state = await store.get(session_id)
        assert second_state is not None
        metrics = second_state.metadata["runtime_context_metrics"]
        assert metrics["context_measurement_source"] == "usage"
        assert metrics["context_compacted"] is True

    @pytest.mark.asyncio
    async def test_usage_anchor_is_dropped_when_compaction_rewrites_the_context(self):
        """A provider count for the pre-compaction request must not survive it."""
        messages = [
            ChatMessage(role="system", content="stable prefix"),
            ChatMessage(role="user", content="old user " + ("x" * 500)),
            ChatMessage(role="user", content="current task"),
        ]
        request = LLMRequest(messages=messages, model="mock-model")
        state = RuntimeState(session_id="anchor-reset-session")
        state.metadata["runtime_context_metrics"] = {
            "model_id": "mock-model",
            "context_usage_prompt_tokens": 900_000,
        }
        # Legacy anchor from an older session must still be cleaned up.
        state.metadata["context_usage_anchor"] = {"prompt_tokens": 900_000}
        kernel = _make_kernel(
            MockRuntimeKit(steps=[MockKitStep(decision="done")]),
            llm_client=CapturingLLMClient(),
            state_store=InMemoryStateStore(),
            event_sink=CollectingEventSink(),
            policy=LoopPolicy(
                context_window_tokens=1_000_000,
                compact_trigger_ratio=0.8,
                compact_limit_ratio=0.6,
            ),
        )

        await kernel._compact_request_if_needed(state, request, history=None)

        assert state.metadata["runtime_context_metrics"]["context_compacted"] is True
        assert "context_usage_anchor" not in state.metadata


# ---------------------------------------------------------------------------
# Tests: LoopPhase
# ---------------------------------------------------------------------------


class TestKernelLoopPhase:
    def test_loop_phase_type_values(self):
        """LoopPhase accepts the four defined values."""
        phases: list[LoopPhase] = ["idle", "plan", "execute", "verify"]
        assert len(phases) == 4

    def test_kernel_step_default_phase_is_execute(self):
        """KernelStep defaults to 'execute' phase."""
        state = RuntimeState(session_id="s1")
        step = KernelStep(index=0, state_before=state)
        assert step.phase == "execute"

    def test_kernel_step_phase_can_be_set(self):
        """KernelStep phase can be explicitly set."""
        state = RuntimeState(session_id="s1")
        step = KernelStep(index=0, state_before=state, phase="verify")
        assert step.phase == "verify"

    @pytest.mark.asyncio
    async def test_new_run_resets_stale_state_position(self):
        """A new user input starts from execute instead of prior-run position."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            state=RuntimeState(session_id="s1", position="verify"),
        ))

        assert len(result.steps) == 1
        assert result.steps[0].phase == "execute"

    @pytest.mark.asyncio
    async def test_step_phase_defaults_to_execute_for_invalid_position(self):
        """When state.position is not a valid LoopPhase, step.phase defaults to 'execute'."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(RuntimeTurnInput(
            user_message="start",
            state=RuntimeState(session_id="s1", position="some_custom_value"),
        ))

        assert len(result.steps) == 1
        assert result.steps[0].phase == "execute"


# ---------------------------------------------------------------------------
# Tests: Cancellation
# ---------------------------------------------------------------------------


class TestKernelCancellation:
    @pytest.mark.asyncio
    async def test_external_task_cancel_persists_cancelled_state(self):
        """Cancelling the asyncio task must converge the shared runtime state."""
        started = asyncio.Event()

        class BlockingStartKit(MockRuntimeKit):
            async def on_run_start(self, state, turn_input):
                await super().on_run_start(state, turn_input)
                started.set()
                await asyncio.Event().wait()

        store = InMemoryStateStore()
        kernel = _make_kernel(BlockingStartKit(), state_store=store)
        task = asyncio.create_task(kernel.run(_make_turn_input(session_id="externally-cancelled")))

        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await kernel.await_background_persistence()

        saved = await store.get("externally-cancelled")
        assert saved is not None
        assert saved.status == "cancelled"
        assert saved.loop_state == "failed"
        assert "pending_approval" not in saved.metadata
        assert "pending_waiting_request" not in saved.metadata

    @pytest.mark.asyncio
    async def test_external_task_cancel_keeps_this_turns_history(self):
        """Stop must keep what the turn had already produced.

        The app layer's Stop cancels the run task outright
        (``RuntimeTaskRegistry.request_cancel(force=True)``). Assistant replies
        and tool results are still only in the in-memory history at that
        moment, so the cancel path has to persist that list; reloading the
        stored rows instead dropped them and the next message was sent with no
        record of the stopped turn.
        """

        class ReplyThenBlockLLM:
            """Answers the first call with a tool call, then blocks forever."""

            def __init__(self) -> None:
                self.calls = 0
                self.second_call_started = asyncio.Event()

            async def complete(self, request: LLMRequest) -> LLMResponse:
                self.calls += 1
                if self.calls == 1:
                    return LLMResponse(
                        content="I will read the file first.",
                        tool_calls=[
                            LLMToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})
                        ],
                    )
                self.second_call_started.set()
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="I will read the file first.",
                tool_calls=[ToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})],
                decision="continue",
            ),
            MockKitStep(reply="all done", decision="done"),
        ])
        store = InMemoryRuntimeStateStore()
        llm = ReplyThenBlockLLM()
        kernel = _make_kernel(
            kit,
            llm_client=llm,
            state_store=store,
            policy=LoopPolicy(model_timeout_seconds=60, model_retries=1),
        )

        task = asyncio.create_task(kernel.run(_make_turn_input(session_id="stopped-turn-history")))
        # Let step 0 finish (reply + tool result in history), then stop mid step 1.
        await asyncio.wait_for(llm.second_call_started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await kernel.await_background_persistence()

        history = await store.get_history("stopped-turn-history")
        assert [message["role"] for message in history] == ["user", "assistant", "tool"]
        assert history[1]["content"] == "I will read the file first."
        assert history[1]["tool_calls"][0]["id"] == "c1"
        assert history[2]["tool_call_id"] == "c1"

    @pytest.mark.asyncio
    async def test_external_task_cancel_closes_an_unanswered_tool_call(self):
        """Stop between a tool call and its result must not leave a dangling call.

        Providers reject an assistant tool call with no matching tool message,
        so the next run's history load has to close it. (Mobile fixed the same
        contract in 7a95ea1c.)
        """
        tool_started = asyncio.Event()

        class BlockingToolKit(MockRuntimeKit):
            async def execute_tool(self, state, call):
                tool_started.set()
                await asyncio.Event().wait()
                raise AssertionError("unreachable")

        kit = BlockingToolKit(steps=[
            MockKitStep(
                reply="reading",
                tool_calls=[ToolCall(id="c1", name="read_file", arguments={"path": "a.txt"})],
                decision="done",
            ),
        ])
        store = InMemoryRuntimeStateStore()
        kernel = _make_kernel(kit, state_store=store)

        task = asyncio.create_task(kernel.run(_make_turn_input(session_id="stopped-dangling-call")))
        await asyncio.wait_for(tool_started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await kernel.await_background_persistence()

        # The assistant call is kept — only its result never arrived.
        persisted = await store.get_history("stopped-dangling-call")
        assert [message["role"] for message in persisted] == ["user", "assistant"]

        # The next run loads it provider-safe: the call is answered.
        seen: list[list[ChatMessage]] = []

        class RecordingKit(MockRuntimeKit):
            async def build_context(self, state, turn_input, history, step_index):
                seen.append(list(history))
                return await super().build_context(state, turn_input, history, step_index)

        follow_up = RecordingKit(steps=[MockKitStep(reply="ok", decision="done")])
        await _make_kernel(follow_up, state_store=store).run(_make_turn_input(
            user_message="continue",
            session_id="stopped-dangling-call",
        ))

        assert [message.role for message in seen[0]] == ["user", "assistant", "tool", "user"]
        closing = seen[0][2]
        assert closing.tool_call_id == "c1"
        assert "interrupted" in str(closing.content)

    @pytest.mark.asyncio
    async def test_cancel_stops_loop(self):
        """Calling cancel() during an async gap causes the kernel to stop with error='cancelled'."""
        cancel_event = asyncio.Event()

        class CancelAfterFirstStep(MockRuntimeKit):
            """Kit that triggers cancel after the first step completes."""
            step_count = 0

            async def decide_next(self, state, turn, verification, step):
                self.step_count += 1
                if self.step_count == 1:
                    # After first step, signal cancel
                    cancel_event.set()
                return await super().decide_next(state, turn, verification, step)

        kit = CancelAfterFirstStep(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        kernel = _make_kernel(kit)
        # Wire cancel_event to kernel's cancel
        kernel._cancel_event = cancel_event

        result = await kernel.run(_make_turn_input())

        assert result.decision == "failed"
        assert result.error == "cancelled"

    @pytest.mark.asyncio
    async def test_cancel_detected_at_loop_start(self):
        """If cancel is set during a step, the next iteration detects it and fails."""
        # Use a kit that sets cancel during writeback (an async method)
        class CancelDuringWriteback(MockRuntimeKit):
            cancel_target: asyncio.Event | None = None

            async def writeback(self, state, turn, tool_results, verification, decision):
                if self.cancel_target and decision == "continue":
                    self.cancel_target.set()
                await super().writeback(state, turn, tool_results, verification, decision)

        cancel_event = asyncio.Event()
        kit = CancelDuringWriteback(steps=[
            MockKitStep(decision="continue"),
            MockKitStep(decision="done"),
        ])
        kit.cancel_target = cancel_event
        kernel = _make_kernel(kit)
        kernel._cancel_event = cancel_event

        result = await kernel.run(_make_turn_input())

        # Cancel was set during step 0's writeback, detected at step 1's start
        assert result.decision == "failed"
        assert result.error == "cancelled"

    @pytest.mark.asyncio
    async def test_cancel_resets_between_runs(self):
        """Cancel event is cleared at the start of each run, so a new run works normally."""
        cancel_event = asyncio.Event()
        cancel_event.set()

        kit = MockRuntimeKit(steps=[MockKitStep(decision="done")])
        kernel = _make_kernel(kit)
        kernel._cancel_event = cancel_event

        # First run: cancel is set, but run() clears it at start
        result1 = await kernel.run(_make_turn_input())
        assert result1.decision == "done"
        assert result1.error == ""

        # Now set cancel and run again — should be cleared again
        cancel_event.set()
        result2 = await kernel.run(_make_turn_input())
        assert result2.decision == "done"
        assert result2.error == ""

    @pytest.mark.asyncio
    async def test_external_cancel_aborts_streaming_model_call(self):
        """A cancel set on cancel_event_source mid-stream aborts the streaming
        model call cooperatively (Fix #3b) — the 2b34c636 "stop 无效" symptom.

        Without the mid-stream check, the kernel would wait for the slow stream
        to finish (or for an idle timeout) before noticing cancel, making Stop
        appear to do nothing while the model is streaming.
        """

        class SlowStreamingLLM:
            """Streams one chunk every 0.05s, long enough to cancel mid-flight."""
            def __init__(self) -> None:
                self.complete_calls = 0

            async def stream(self, request: LLMRequest):
                for chunk in ("alpha ", "beta ", "gamma ", "delta "):
                    await asyncio.sleep(0.05)
                    yield LLMStreamEvent(kind="content_delta", content=chunk)
                yield LLMStreamEvent(kind="done")

            async def complete(self, request: LLMRequest) -> LLMResponse:
                self.complete_calls += 1
                return LLMResponse(content="unexpected fallback")

        class DoneOnReplyKit(MockRuntimeKit):
            async def parse_model_output(self, state: RuntimeState, response: LLMResponse) -> KernelTurn:
                return KernelTurn(reply=response.content)

            async def decide_next(self, state, turn, verification, step):
                return "done" if turn.reply else "failed"

        cancel_event = asyncio.Event()
        llm = SlowStreamingLLM()
        kernel = _make_kernel(
            DoneOnReplyKit(),
            llm_client=llm,
            policy=LoopPolicy(
                model_timeout_seconds=5,
                model_retries=1,
                # Generous idle timeout so the cancel — not idle expiry —
                # is what aborts the stream.
                model_stream_idle_timeout_seconds=5,
            ),
        )
        kernel.cancel_event_source = cancel_event

        async def run_kernel():
            return await kernel.run(_make_turn_input())

        task = asyncio.create_task(run_kernel())
        # Let the stream emit its first chunk, then cancel mid-stream.
        await asyncio.sleep(0.08)
        cancel_event.set()

        # The kernel should abort via CancelledError (raised from
        # _stream_model when _is_external_cancelled() is true), which run()
        # catches and persists as a cancelled terminal.
        try:
            result = await asyncio.wait_for(task, timeout=3)
        except asyncio.CancelledError:
            # run() re-raises CancelledError after persisting the terminal
            # state — that's the expected path.
            result = None

        if result is not None:
            assert result.decision == "failed"
            assert result.error == "cancelled"
        # The fallback complete() must NOT have been called — cancel
        # preempted it.
        assert llm.complete_calls == 0


# ---------------------------------------------------------------------------
# Tests: Assistant response in history
# ---------------------------------------------------------------------------


class TestKernelAssistantHistory:
    @pytest.mark.asyncio
    async def test_assistant_reply_appended_to_history(self):
        """Assistant reply is appended to history before tool results."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="I will search",
                tool_calls=[ToolCall(id="c1", name="search", arguments={"q": "test"})],
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        # We need to capture the history passed to build_context
        # Use a custom kit that records history
        history_snapshots: list[list[ChatMessage]] = []

        class HistoryCapturingKit(MockRuntimeKit):
            async def build_context(self, state, turn_input, history, step_index):
                history_snapshots.append(list(history))
                return await super().build_context(state, turn_input, history, step_index)

        capturing_kit = HistoryCapturingKit(steps=[
            MockKitStep(
                reply="I will search",
                tool_calls=[ToolCall(id="c1", name="search", arguments={"q": "test"})],
                decision="done",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        kernel = _make_kernel(capturing_kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        # The first turn still keeps assistant text alongside its tool call.
        assert result.steps[0].turn is not None
        assert result.steps[0].turn.reply == "I will search"

    @pytest.mark.asyncio
    async def test_assistant_history_visible_in_next_iteration(self):
        """Assistant response from step N is visible in history at step N+1."""
        history_snapshots: list[list[ChatMessage]] = []

        class HistoryCapturingKit(MockRuntimeKit):
            async def build_context(self, state, turn_input, history, step_index):
                history_snapshots.append([ChatMessage(role=m.role, content=m.content) for m in history])
                return await super().build_context(state, turn_input, history, step_index)

        capturing_kit = HistoryCapturingKit(steps=[
            MockKitStep(
                reply="step 1 reply",
                decision="continue",
            ),
            MockKitStep(
                reply="step 2 reply",
                decision="done",
            ),
        ])
        kernel = _make_kernel(capturing_kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(history_snapshots) == 2

        # Step 0 history: just the user message
        assert len(history_snapshots[0]) == 1
        assert history_snapshots[0][0].role == "user"

        # Step 1 history: user message + assistant reply from step 0
        assert len(history_snapshots[1]) == 2
        assert history_snapshots[1][0].role == "user"
        assert history_snapshots[1][1].role == "assistant"
        assert history_snapshots[1][1].content == "step 1 reply"

    @pytest.mark.asyncio
    async def test_movable_context_notice_is_committed_to_history_once(self):
        """A tail notice returned by the Kit becomes durable history exactly once.

        user:“当存在更改时，将更改内容追加到最后，但是不动前面的”+通知由 Kernel 写进历史，
        下一步仍然可见，且不会重复生成。
        """
        history_snapshots: list[list[ChatMessage]] = []
        notice = ChatMessage(role="system", content="movable notice")

        class NoticeKit(MockRuntimeKit):
            def __init__(self, steps):
                super().__init__(steps)
                self.emitted = False

            async def build_context(self, state, turn_input, history, step_index):
                history_snapshots.append(list(history))
                return await super().build_context(state, turn_input, history, step_index)

            async def build_model_request(self, state, context):
                request = await super().build_model_request(state, context)
                if not self.emitted:
                    self.emitted = True
                    request.metadata["_movable_context_notices"] = [notice]
                return request

        kit = NoticeKit([
            MockKitStep(reply="step 1", decision="continue"),
            MockKitStep(reply="step 2", decision="done"),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(history_snapshots) == 2
        assert not any(
            message.content == notice.content for message in history_snapshots[0]
        )
        assert (
            sum(
                1
                for message in history_snapshots[1]
                if message.content == notice.content
            )
            == 1
        )
        committed = next(
            message
            for message in history_snapshots[1]
            if message.content == notice.content
        )
        assert committed is not notice
        assert committed.metadata.get(TAIL_SYSTEM_MESSAGE_MARKER) is False
        assert committed.metadata.get(HISTORICAL_TAIL_SYSTEM_MESSAGE_MARKER) is True

    @pytest.mark.asyncio
    async def test_assistant_tool_calls_visible_in_next_iteration(self):
        """Assistant history preserves tool call IDs before tool result messages."""
        history_snapshots: list[list[ChatMessage]] = []

        class HistoryCapturingKit(MockRuntimeKit):
            async def build_context(self, state, turn_input, history, step_index):
                history_snapshots.append([
                    ChatMessage(
                        role=m.role,
                        content=m.content,
                        tool_call_id=m.tool_call_id,
                        tool_calls=list(m.tool_calls),
                    )
                    for m in history
                ])
                return await super().build_context(state, turn_input, history, step_index)

        call = ToolCall(id="call-1", name="search", arguments={"q": "cat"}, reason="look up fact")
        kit = HistoryCapturingKit(steps=[
            MockKitStep(
                reply="checking",
                tool_calls=[call],
                decision="continue",
                verification_passed=True,
            ),
            MockKitStep(reply="done", decision="done", verification_passed=True),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        step1_history = history_snapshots[1]
        assistant_messages = [m for m in step1_history if m.role == "assistant"]
        tool_messages = [m for m in step1_history if m.role == "tool"]
        assert len(assistant_messages) == 1
        assert len(assistant_messages[0].tool_calls) == 1
        assert assistant_messages[0].tool_calls[0].id == "call-1"
        assert assistant_messages[0].tool_calls[0].name == "search"
        assert assistant_messages[0].tool_calls[0].arguments == {"q": "cat"}
        assert assistant_messages[0].tool_calls[0].metadata["reason"] == "look up fact"
        assert len(tool_messages) == 1
        assert tool_messages[0].tool_call_id == "call-1"

    @pytest.mark.asyncio
    async def test_repair_prompt_not_in_history(self):
        """Repair prompt appears as a user message in the next iteration's history."""
        history_snapshots: list[list[ChatMessage]] = []

        class HistoryCapturingKit(MockRuntimeKit):
            async def build_context(self, state, turn_input, history, step_index):
                history_snapshots.append([ChatMessage(role=m.role, content=m.content) for m in history])
                return await super().build_context(state, turn_input, history, step_index)

        capturing_kit = HistoryCapturingKit(steps=[
            MockKitStep(
                reply="first attempt",
                decision="continue",
                verification_passed=False,
                verification_required=True,
                verification_repair_prompt="Fix the errors",
                verification_attempt=0,
                verification_max_attempts=3,
            ),
            MockKitStep(
                reply="repaired",
                decision="done",
                verification_passed=True,
            ),
        ])
        kernel = _make_kernel(capturing_kit)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        assert len(history_snapshots) == 2

        # Step 1 history should NOT contain a repair prompt injection
        # (the kernel no longer injects repair prompts into history)
        step1_history = history_snapshots[1]
        assert step1_history[0].role == "user"  # original user message
        assert step1_history[1].role == "assistant"  # assistant reply from step 0
        # No repair prompt injection — the model self-corrects from tool results
        assert len(step1_history) == 2


# ---------------------------------------------------------------------------
# Tests: VerificationResult attempt/max_attempts
# ---------------------------------------------------------------------------


class TestVerificationResultAttempt:
    def test_verification_result_attempt_defaults(self):
        """VerificationResult defaults: attempt=0, max_attempts=3."""
        vr = VerificationResult(passed=False)
        assert vr.attempt == 0
        assert vr.max_attempts == 3

    def test_verification_result_attempt_can_be_set(self):
        """VerificationResult attempt and max_attempts can be set."""
        vr = VerificationResult(passed=False, attempt=2, max_attempts=5)
        assert vr.attempt == 2
        assert vr.max_attempts == 5

    @pytest.mark.asyncio
    async def test_step_verification_captures_attempt_info(self):
        """KernelStep.verification captures attempt and max_attempts from Kit."""
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                decision="done",
                verification_passed=False,
                verification_required=True,
                verification_attempt=1,
                verification_max_attempts=5,
            ),
        ])
        kernel = _make_kernel(kit)

        result = await kernel.run(_make_turn_input())

        assert result.steps[0].verification is not None
        assert result.steps[0].verification.attempt == 1
        assert result.steps[0].verification.max_attempts == 5


# ---------------------------------------------------------------------------
# Tests: empty-stop retry via CoreBaseAgentKit.decide_next
# ---------------------------------------------------------------------------

class _EmptyStopLLM:
    """Yields empty content with finish_reason='stop' for the first N calls,
    then a non-empty final response."""

    def __init__(self, empty_count: int) -> None:
        self.empty_count = empty_count
        self.calls = 0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.calls <= self.empty_count:
            return LLMResponse(content="", finish_reason="stop")
        return LLMResponse(content="final answer", finish_reason="stop")


@pytest.mark.asyncio
async def test_empty_stop_retries_then_succeeds(tmp_path):
    """When the model returns empty content with finish_reason='stop', the
    kernel should retry (via _resolve_empty_stop setting decision_hint='continue')
    instead of failing immediately. After up to 2 empty rounds, a real response
    completes the task."""
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit

    llm = _EmptyStopLLM(empty_count=2)
    kernel = CoreLoopKernel(
        kit=CoreBaseAgentKit(
            work_root=tmp_path,
            config=CoreBaseAgentConfig(model_id="fake-model", approval_policy="auto_approve"),
        ),
        llm_client=llm,
        state_store=InMemoryStateStore(),
        event_sink=CollectingEventSink(),
        policy=LoopPolicy(),
    )

    result = await kernel.run(_make_turn_input())

    assert result.decision == "done"
    assert result.message == "final answer"
    # 2 empty retries + 1 successful response = 3 model calls
    assert llm.calls == 3


@pytest.mark.asyncio
async def test_empty_stop_fails_after_max_retries(tmp_path):
    """When the model keeps returning empty content beyond the retry limit
    (attempts > 2), the kernel should fail with a clear error."""
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit

    llm = _EmptyStopLLM(empty_count=99)  # always empty
    kernel = CoreLoopKernel(
        kit=CoreBaseAgentKit(
            work_root=tmp_path,
            config=CoreBaseAgentConfig(model_id="fake-model", approval_policy="auto_approve"),
        ),
        llm_client=llm,
        state_store=InMemoryStateStore(),
        event_sink=CollectingEventSink(),
        policy=LoopPolicy(),
    )

    result = await kernel.run(_make_turn_input())

    assert result.decision == "failed"
    # _resolve_empty_stop allows attempts <= 2 (3 retries), then fails on the 4th
    assert llm.calls == 4


class TestHistoryCompactedEvent:
    """The pre-sampling trim must report trimmed/remaining counts consistent
    with the actual history (audit 13 S3 — a count mismatch was flagged in
    audit 05 and never covered by a test)."""

    async def test_emits_trimmed_and_remaining_counts(self):
        kit = MockRuntimeKit([
            MockKitStep(reply="step-1", decision="continue"),
            MockKitStep(reply="step-2", decision="continue"),
            MockKitStep(reply="step-3", decision="continue"),
            MockKitStep(reply="done", decision="done"),
        ])
        sink = CollectingEventSink()
        policy = LoopPolicy(max_history_messages=3)
        kernel = _make_kernel(kit, event_sink=sink, policy=policy)

        await kernel.run(_make_turn_input(user_message="start"))

        compacted = [e for e in sink.events if e.name == "runtime.history_compacted"]
        assert compacted, "expected at least one history_compacted event"
        last = compacted[-1]
        trimmed = int(last.payload["trimmed"])
        remaining = int(last.payload["remaining"])
        # The trim cut the history down to max_history_messages; the event
        # must agree with the history the kit observed afterwards.
        assert remaining == policy.max_history_messages
        assert trimmed > 0
        # The kit's build_context saw a history of exactly `remaining` entries.
        assert kit.context_histories
        assert len(kit.context_histories[-1]) == remaining

    async def test_no_event_when_under_limit(self):
        kit = MockRuntimeKit([MockKitStep(reply="done", decision="done")])
        sink = CollectingEventSink()
        policy = LoopPolicy(max_history_messages=50)
        kernel = _make_kernel(kit, event_sink=sink, policy=policy)

        await kernel.run(_make_turn_input(user_message="start"))

        compacted = [e for e in sink.events if e.name == "runtime.history_compacted"]
        assert compacted == []


class TestApprovalRequestMessage:
    """Approval cards must state what the user is consenting to."""

    def test_outside_workdir_ask_shows_the_path(self):
        from lamtools_core.kernel.loop import CoreLoopKernel

        call = ToolCall(
            id="read-outside",
            name="read_file",
            arguments={"path": r"E:\outside\notes.md"},
            metadata={
                "approval": {
                    "outside_workdir": True,
                    "reason": r"需要访问工作目录之外的路径：E:\outside\notes.md",
                }
            },
        )

        message = CoreLoopKernel._approval_request_message(call)

        assert message == r"需要授权：需要访问工作目录之外的路径：E:\outside\notes.md"

    def test_regular_tool_ask_keeps_the_generic_copy(self):
        from lamtools_core.kernel.loop import CoreLoopKernel

        call = ToolCall(id="write", name="write_file", arguments={"path": "out.txt"})

        assert CoreLoopKernel._approval_request_message(call) == "需要授权后才能执行工具：write_file"

    def test_command_ask_lists_the_command(self):
        from lamtools_core.kernel.loop import CoreLoopKernel

        call = ToolCall(id="cmd", name="run_command", arguments={"command": "git push"})
        message = CoreLoopKernel._approval_request_message(call)

        assert "git push" in message


class _LivePresetToolbox:
    """Stands in for ``CoreToolbox.prepare_call`` against live session state.

    ``prepare_call`` refreshes the approval gate from the session's current
    permission state, so after a preset switch it returns the call with
    ``requires_approval=False`` for anything the new preset auto-approves.
    """

    def __init__(self, auto_approve: set[str] | None = None) -> None:
        self.auto_approve = set(auto_approve or set())
        self.prepared: list[str] = []

    def tool_specs(self) -> list[Any]:
        return []

    def prepare_call(self, call: ToolCall) -> ToolCall:
        self.prepared.append(call.name)
        if call.name not in self.auto_approve:
            return call
        approval = {"blocked": False, "requires_approval": False, "auto_approved": True}
        return replace(
            call,
            requires_approval=False,
            metadata={**dict(call.metadata or {}), "approval": approval},
        )


class TestLivePermissionRefreshAtTheWaitingGate:
    """A preset switch must not leave a stale approval card behind.

    The call carries the ``requires_approval`` decision computed when it was
    parsed.  If the session preset changed in between, the waiting gate
    re-evaluates the call against the live permissions: a preset that already
    covers it must not surface a card, while ``question`` keeps its card
    because it is a user-input request, never a permission decision.
    """

    @pytest.mark.asyncio
    async def test_a_live_preset_that_covers_the_call_emits_no_card(self):
        toolbox = _LivePresetToolbox(auto_approve={"write_file"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="",
                tool_calls=[ToolCall(id="call-write", name="write_file", arguments={"path": "a.md"}, requires_approval=True)],
                tool_results=[ToolResult(call_id="call-write", name="write_file", status="ok", content="written")],
                decision="continue",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        kit.toolbox = toolbox
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert toolbox.prepared == ["write_file"], "the gate did not refresh the live permission state"
        assert [e for e in sink.events if e.name == "runtime.approval_request"] == []
        assert result.decision == "done"
        assert result.state is not None
        assert "pending_approval" not in result.state.metadata

    @pytest.mark.asyncio
    async def test_a_question_keeps_its_card_even_when_the_preset_covers_everything(self):
        toolbox = _LivePresetToolbox(auto_approve={"question"})
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="",
                tool_calls=[ToolCall(id="call-ask", name="question", arguments={"question": "which one?", "options": ["A", "B"]}, requires_approval=True)],
                decision="wait",
            ),
        ])
        kit.toolbox = toolbox
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert toolbox.prepared == [], "question must never be routed through the permission refresh"
        assert not [e for e in sink.events if e.name == "runtime.approval_request"]
        cards = [e for e in sink.events if e.name == "runtime.question_group"]
        assert len(cards) == 1
        assert result.decision == "wait"
        assert result.state is not None
        assert result.state.metadata["pause_reason"] == "question"
        assert "pending_approval" not in result.state.metadata
        group = result.state.metadata["question_groups"][0]
        assert group["status"] == "pending"
        assert group["group_id"] == cards[0].payload["group_id"]
        assert group["questions"] == cards[0].payload["questions"]
        assert group["questions"][0]["id"] == "q1"
        assert group["questions"][0]["required"] is True
        assert [option["label"] for option in group["questions"][0]["options"]] == ["A", "B"]

    @pytest.mark.asyncio
    async def test_a_switch_landing_after_the_card_is_persisted_is_released_on_the_spot(self):
        """The switch side looked before the card was durable; the post-persist
        re-check must catch it and release instead of emitting a stale card."""

        class _FlipOnSecondRefreshToolbox:
            """First prepare_call (pre-emission) still asks; the second (after
            the card is durable) already covers the call — exactly the window
            the switch side could not see."""

            def __init__(self) -> None:
                self.calls = 0

            def tool_specs(self) -> list[Any]:
                return []

            def prepare_call(self, call: ToolCall) -> ToolCall:
                self.calls += 1
                if self.calls == 1:
                    return call
                return replace(
                    call,
                    requires_approval=False,
                    metadata={
                        **dict(call.metadata or {}),
                        "approval": {"blocked": False, "requires_approval": False, "auto_approved": True},
                    },
                )

        toolbox = _FlipOnSecondRefreshToolbox()
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="",
                tool_calls=[ToolCall(id="call-write", name="write_file", arguments={"path": "a.md"}, requires_approval=True)],
                tool_results=[ToolResult(call_id="call-write", name="write_file", status="ok", content="written")],
                decision="continue",
            ),
            MockKitStep(reply="done", decision="done"),
        ])
        kit.toolbox = toolbox
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert toolbox.calls == 2, "the post-persist re-check did not run"
        assert [e for e in sink.events if e.name == "runtime.approval_request"] == []
        assert [
            e for e in sink.events
            if e.name == "runtime.part"
            and e.payload.get("part_id") == "part-call-write"
            and e.payload.get("status") == "waiting"
        ] == []
        assert result.decision == "done"
        assert result.state is not None
        assert "pending_approval" not in result.state.metadata
        # The released call actually ran rather than being left blocked.
        assert result.steps[0].tool_steps[0].result.status == "ok"


class TestApprovalBatchSerialization:
    """A step may mix ordinary calls with more than one approval call.

    The ordinary calls must run before the run parks; the second approval must
    be recorded as a named deferral instead of disappearing or being executed
    twice.  Questions have their own lifecycle and are tested separately.
    """

    @pytest.mark.asyncio
    async def test_non_approval_calls_run_and_extra_approvals_are_deferred(self):
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="",
                tool_calls=[
                    ToolCall(id="read", name="read_file", arguments={"path": "a.txt"}),
                    ToolCall(
                        id="cmd",
                        name="run_command",
                        arguments={"command": "echo hi"},
                        requires_approval=True,
                    ),
                    ToolCall(
                        id="write",
                        name="write_file",
                        arguments={"path": "b.txt", "content": "body"},
                        requires_approval=True,
                    ),
                ],
                tool_results=[
                    ToolResult(call_id="read", name="read_file", status="ok", content="FILE BODY"),
                ],
                decision="wait",
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "wait"
        state = result.state
        assert state is not None
        pending = state.metadata.get("pending_approval")
        assert isinstance(pending, dict)
        assert pending["tool_call"]["id"] == "cmd"
        assert [call["id"] for call in pending.get("deferred_calls", [])] == ["write"]

        finished = [
            event.payload.get("call_id")
            for event in sink.events
            if event.name == "runtime.tool.finished"
        ]
        assert "read" in finished, "the ordinary call in the batch must execute before parking"
        cards = [event for event in sink.events if event.name == "runtime.approval_request"]
        assert len(cards) == 1
        assert cards[0].payload.get("request_id", "").endswith(":cmd")
        assert cards[0].payload.get("request_kind") == "permission"
        assert cards[0].payload.get("options", [])[0]["id"] == "approve"
        assert "cmd" not in finished
        assert "write" not in finished

    @pytest.mark.asyncio
    async def test_required_question_pauses_mixed_batch_before_other_tools(self):
        kit = MockRuntimeKit(steps=[
            MockKitStep(
                reply="",
                tool_calls=[
                    ToolCall(id="read", name="read_file", arguments={"path": "a.txt"}),
                    ToolCall(id="cmd", name="run_command", arguments={"command": "echo hi"}, requires_approval=True),
                    ToolCall(id="ask", name="question", arguments={"question": "which one?", "options": ["A", "B"]}),
                ],
                decision="wait",
            ),
        ])
        sink = CollectingEventSink()
        kernel = _make_kernel(kit, event_sink=sink)
        result = await kernel.run(_make_turn_input())
        assert result.decision == "wait"
        assert result.state.metadata["pause_reason"] == "question"
        assert "pending_approval" not in result.state.metadata
        groups = [e for e in sink.events if e.name == "runtime.question_group"]
        assert len(groups) == 1 and groups[0].payload["call_id"] == "ask"
        assert not [e for e in sink.events if e.name == "runtime.approval_request"]
        finished = [e.payload.get("call_id") for e in sink.events if e.name == "runtime.tool.finished"]
        assert "read" not in finished and "cmd" not in finished

class _MemoryExhaustedKit(MockRuntimeKit):
    """Kit whose context build runs the machine out of memory (the step body)."""

    async def build_context(self, state, turn_input, history, step_index):
        raise MemoryError()


class TestMemoryExhaustionInterruption:
    """A host-memory crash is a named failure, not "Unexpected error: ".

    The interruption has to explain itself and arm the auto resume, and it has
    to survive on the state (not only in the step error) because every terminal
    writer — kernel event, app-layer failure record, startup/periodic
    reconcile — reads it from there.
    """

    @pytest.mark.asyncio
    async def test_memory_error_is_named_and_arms_the_resume(self, isolated_config_root):
        from lamtools_core.runtime.memory_guard import (
            HOST_MEMORY_EXHAUSTED,
            pending_memory_resume,
        )

        state_store = InMemoryStateStore()
        sink = CollectingEventSink()
        kernel = _make_kernel(_MemoryExhaustedKit(), state_store=state_store, event_sink=sink)

        result = await kernel.run(_make_turn_input(session_id="thread-oom"))

        assert result.decision == "failed"
        assert "内存不足" in result.error
        assert "4 GB" in result.error

        state = await state_store.get("thread-oom")
        assert state is not None
        # Memory exhaustion parks the turn instead of failing it: the watchdog
        # continues it once memory is back, so the durable status is the
        # resumable one and the reason rides the metadata.
        assert state.status == "paused"
        assert state.loop_state == "paused"
        assert state.metadata["pause_reason"] == "host_memory"
        assert state.metadata["failure_code"] == HOST_MEMORY_EXHAUSTED
        assert state.metadata["failure_message"] == result.error
        pending = pending_memory_resume(state)
        assert pending is not None and pending["turn_id"] == state.run_id

        # The decision event carries the code and the explanation onward.
        paused = [e for e in sink.events if e.name == "runtime.paused"]
        assert len(paused) == 1
        assert paused[0].payload["failure_code"] == HOST_MEMORY_EXHAUSTED
        assert paused[0].payload["failure_message"] == result.error
        assert paused[0].payload["pause_reason"] == "host_memory"

    @pytest.mark.asyncio
    async def test_spent_resume_budget_stops_promising(self, isolated_config_root):
        from lamtools_core.runtime.memory_guard import (
            MEMORY_RESUME_MAX_ATTEMPTS,
            HOST_MEMORY_EXHAUSTED,
            pending_memory_resume,
        )

        state_store = InMemoryStateStore()
        await state_store.save(
            RuntimeState(
                session_id="thread-oom",
                run_id="turn-old",
                status="idle",
                # The budget is counted in interruptions: MAX of them already
                # happened, so this one must not promise another resume.
                metadata={"memory_resume_attempts": MEMORY_RESUME_MAX_ATTEMPTS},
            )
        )
        kernel = _make_kernel(_MemoryExhaustedKit(), state_store=state_store)

        result = await kernel.run(_make_turn_input(session_id="thread-oom"))

        assert result.decision == "failed"
        assert "不再自动继续" in result.error
        state = await state_store.get("thread-oom")
        assert state is not None
        assert state.metadata["failure_code"] == HOST_MEMORY_EXHAUSTED
        # Still armed on purpose: the watchdog decides, and it disarms when the
        # budget is spent so the state stays truthful in the meantime.
        assert pending_memory_resume(state) is not None

    @pytest.mark.asyncio
    async def test_a_clean_turn_resets_the_streak(self, isolated_config_root):
        from lamtools_core.runtime.memory_guard import memory_resume_attempts

        state_store = InMemoryStateStore()
        await state_store.save(
            RuntimeState(
                session_id="test-session",
                run_id="turn-old",
                status="idle",
                metadata={"memory_resume_attempts": 2},
            )
        )
        kernel = _make_kernel(MockRuntimeKit(steps=[MockKitStep(decision="done")]), state_store=state_store)

        result = await kernel.run(_make_turn_input())

        assert result.decision == "done"
        state = await state_store.get("test-session")
        assert state is not None
        assert memory_resume_attempts(state) == 0

    @pytest.mark.asyncio
    async def test_a_new_turn_disarms_a_pending_resume(self, isolated_config_root):
        """A turn the user sent by hand must cancel the armed auto resume."""
        from lamtools_core.runtime.memory_guard import (
            HOST_MEMORY_EXHAUSTED,
            pending_memory_resume,
        )

        state_store = InMemoryStateStore()
        await state_store.save(
            RuntimeState(
                session_id="test-session",
                run_id="turn-old",
                status="failed",
                metadata={
                    "failure_code": HOST_MEMORY_EXHAUSTED,
                    "memory_resume": {"thread_id": "test-session", "turn_id": "turn-old"},
                },
            )
        )
        kernel = _make_kernel(MockRuntimeKit(steps=[MockKitStep(decision="done")]), state_store=state_store)

        await kernel.run(_make_turn_input())

        state = await state_store.get("test-session")
        assert state is not None
        assert pending_memory_resume(state) is None


class TestStaleFailureDetail:
    """A previous failure's explanation must not leak into a later turn."""

    @pytest.mark.asyncio
    async def test_a_new_turn_does_not_advertise_the_old_reason(self, isolated_config_root):
        from lamtools_core.runtime.memory_guard import HOST_MEMORY_EXHAUSTED

        state_store = InMemoryStateStore()
        await state_store.save(
            RuntimeState(
                session_id="test-session",
                run_id="turn-old",
                status="failed",
                metadata={
                    "failure_code": HOST_MEMORY_EXHAUSTED,
                    "failure_message": "本机内存不足，本轮已中断。",
                    "failure_turn_id": "turn-old",
                },
            )
        )
        sink = CollectingEventSink()
        kernel = _make_kernel(
            MockRuntimeKit(steps=[MockKitStep(decision="done")]),
            state_store=state_store,
            event_sink=sink,
        )

        await kernel.run(_make_turn_input())

        state = await state_store.get("test-session")
        assert state is not None
        assert state.metadata.get("failure_code") is None
        # Nothing claims the (successful) turn was a memory interruption.
        failed = [e for e in sink.events if e.name == "runtime.failed"]
        assert failed == []
        done = [e for e in sink.events if e.name == "runtime.done"]
        assert done and "failure_code" not in done[0].payload


class TestKernelRuntimeSettings:
    """user:“模式、权限、思考强度在下一步生效（即时生效）”

    The kernel pulls the newest composer patch at each step boundary, before
    the next prompt/tool array/model request is built.
    """

    @pytest.mark.asyncio
    async def test_settings_patch_applies_before_the_next_model_request(self):
        calls = {"model": 0}

        class _CountingLLM(MockLLMClient):
            async def complete(self, request: LLMRequest) -> LLMResponse:
                calls["model"] += 1
                return await super().complete(request)

        class _SettingsKit(MockRuntimeKit):
            def __init__(self) -> None:
                super().__init__(steps=[MockKitStep(decision="continue"), MockKitStep(decision="done")])
                self.applied: list[dict[str, Any]] = []
                self.order: list[str] = []

            async def build_model_request(self, state, context):
                self.order.append("build")
                return await super().build_model_request(state, context)

            def apply_runtime_settings(self, state, patch):
                self.order.append("apply")
                self.applied.append(dict(patch))
                return set(patch)

        def source(applied_generation: int):
            # Nothing newer before the first model call; after it, the user
            # changed the thinking level while the turn was running.
            if calls["model"] >= 1 and applied_generation == 0:
                return 1, {"reasoning_level": "high"}
            return None

        kit = _SettingsKit()
        kernel = _make_kernel(kit, llm_client=_CountingLLM())
        turn_input = RuntimeTurnInput(
            user_message="hello",
            metadata={"session_id": "test-session"},
            settings_source=source,
        )

        await kernel.run(turn_input)

        assert kit.applied == [{"reasoning_level": "high"}]
        assert kit.order == ["build", "apply", "build"]
        # The same generation is never applied twice.
        assert len(kit.applied) == 1

    @pytest.mark.asyncio
    async def test_mode_change_resets_the_frozen_tool_array(self):
        from lamtools_core.runtime.tool_freeze import (
            freeze_tool_specs,
            frozen_tool_names,
            reset_tool_freeze_cache,
        )

        class _ModeKit(MockRuntimeKit):
            def apply_runtime_settings(self, state, patch):
                return {"active_mode"}

        reset_tool_freeze_cache()
        freeze_tool_specs(
            "test-session",
            "static",
            [{"type": "function", "function": {"name": "write_file"}}],
        )
        assert frozen_tool_names("test-session", "static") == {"write_file"}

        def source(applied_generation: int):
            if applied_generation == 0:
                return 1, {"active_mode": "consider"}
            return None

        kit = _ModeKit(steps=[MockKitStep(decision="continue"), MockKitStep(decision="done")])
        kernel = _make_kernel(kit)
        await kernel.run(
            RuntimeTurnInput(
                user_message="hello",
                metadata={"session_id": "test-session"},
                settings_source=source,
            )
        )

        # The next request must advertise the new mode's tools, so the old
        # frozen array has to be dropped.
        assert frozen_tool_names("test-session", "static") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("provider_extra", "model_extra", "expected_count"), [
    ({"folded_tool_call_repair": False}, {}, 1),
    ({}, {"folded_tool_call_repair": False}, 1),
    ({"folded_tool_call_repair": False}, {"folded_tool_call_repair": True}, 2),
])
async def test_routed_stream_honors_folded_tool_call_repair(
    monkeypatch, provider_extra, model_extra, expected_count
):
    from types import SimpleNamespace

    from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient
    from lamtools_core.llm.shallow_thinking import ShallowThinkingClient

    class FoldedStream:
        async def stream(self, request):
            yield LLMStreamEvent(kind="tool_call_delta", metadata={"tool_calls_delta": [{
                "index": 0,
                "id": "call-read",
                "function": {"name": "read_file", "arguments": '{"path":"a"}{"path":"b"}'},
            }]})
            yield LLMStreamEvent(kind="finish", finish_reason="tool_calls")

    router = CoreConfigRoutingLLMClient(default_model_ref="test/model")
    config = SimpleNamespace(model_id="test-model", provider_extra=provider_extra, model_extra=model_extra)
    monkeypatch.setattr(router, "_client_for_request", lambda request: (config, FoldedStream()))
    kernel = _make_kernel(MockRuntimeKit(), llm_client=ShallowThinkingClient(router, enabled=True))
    response = await kernel._stream_model(
        LLMRequest(model="test/model", messages=[ChatMessage(role="user", content="read")]),
        RuntimeState(session_id="stream-session", run_id="stream-run"),
        response_index=0,
    )

    assert response is not None
    assert len(response.tool_calls) == expected_count
