"""Core-owned lifecycle for resolving a claimed tool approval."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from lamtools_core.event import CoreEvent
from lamtools_core.llm import ChatMessage
from lamtools_core.llm.image_payload import MESSAGE_ADDED_AT_STEP
from lamtools_core.runtime import RuntimeState, RuntimeStateConflictError, RuntimeStateStore

from .operation_catalog import OperationResult


PersistRunItems = Callable[[list[Any]], Awaitable[dict[str, Any] | None]]
CommitReceipt = Callable[[dict[str, Any] | None], None]
PersistWithReceipt = Callable[[list[Any], CommitReceipt, bool], Awaitable[dict[str, Any] | None]]


class ApprovalDecisionAlreadyCommitted(RuntimeError):
    """The persisted decision has already consumed this request."""
RunItemsFactory = Callable[[list[CoreEvent]], list[Any]]
SnapshotFactory = Callable[[list[CoreEvent]], dict[str, Any]]


@dataclass
class ApprovalResolutionLifecycle:
    """Enforces claim -> durable decision -> continue -> durable terminal ordering."""

    operation_name: str
    thread_id: str
    state: RuntimeState
    state_store: RuntimeStateStore
    request_id: str
    tool_call: dict[str, Any]
    decision: str
    guidance: str
    persist_run_items: PersistRunItems
    run_items_from_events: RunItemsFactory
    snapshot_from_events: SnapshotFactory
    persist_with_receipt: PersistWithReceipt | None = None
    decision_durable: bool = field(default=False, init=False)
    decision_event: CoreEvent = field(init=False)
    decision_run_items: list[Any] = field(default_factory=list, init=False)
    decision_snapshot: dict[str, Any] | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.decision_event = self.approval_response_event()

    def approval_response_event(self) -> CoreEvent:
        payload = {
            "request_id": self.request_id,
            "tool_call_id": str(self.tool_call.get("id") or ""),
            # Compatibility alias: a client or persisted test may still
            # address the request by the provider's tool-call id.
            "legacy_request_id": str(self.tool_call.get("id") or ""),
            "decision": self.decision,
            "action": self.decision,
            "guidance": self.guidance,
            "status": "resolved",
            **self._scope_payload("resolved"),
        }
        return CoreEvent(
            name="runtime.approval_response",
            category="decision",
            payload=payload,
            event_id=_stable_event_id(self.thread_id, self.request_id, "decision"),
            session_id=self.thread_id,
            run_id=self.state.run_id,
            # This row lands on the thread that renders the card, so it must name
            # that thread's turn. A delegated child's own state carries the
            # child's run, and deriving a turn from it invented a turn nobody
            # owns: it stayed `running` forever and pinned the session to
            # "running" long after everything had finished (2026-10-14).
            turn_id=self.answered_turn_id(),
            tags=["approval", "resolved"],
        )

    def answered_turn_id(self) -> str:
        """The turn whose card this response answers (empty when unknown)."""
        metadata = self.state.metadata if isinstance(self.state.metadata, dict) else {}
        delegated = metadata.get("delegated_session")
        if isinstance(delegated, dict):
            parent_turn = str(delegated.get("parent_turn_id") or "").strip()
            if parent_turn:
                return parent_turn
        return str(metadata.get("turn_id") or self.state.run_id or "").strip()

    def _delegated_session(self) -> dict[str, Any] | None:
        metadata = self.state.metadata if isinstance(self.state.metadata, dict) else {}
        delegated = metadata.get("delegated_session")
        return delegated if isinstance(delegated, dict) else None

    def _scope_payload(self, status: str) -> dict[str, Any]:
        """Provenance that keeps a child's ending out of the parent turn.

        A delegated member's terminal fact must be projected as a nested child
        item.  Without this payload the reducer treated it as a main-line
        terminal and cancelled a turn nobody owned (the phantom-turn defect).
        """
        delegated = self._delegated_session()
        if delegated is None:
            return {}
        agent = str(delegated.get("agent") or delegated.get("name") or "")
        return {
            "sub_agent": {
                "agent": agent,
                "name": agent,
                "type": str(delegated.get("type") or ""),
                "task": str(delegated.get("task") or ""),
                "status": status,
                "session_id": str(delegated.get("session_id") or self.state.session_id or ""),
                "sub_session_id": str(delegated.get("session_id") or self.state.session_id or ""),
                "run_id": str(delegated.get("run_id") or self.state.run_id or ""),
                "invocation_id": str(delegated.get("invocation_id") or ""),
                "parent_call_id": str(delegated.get("parent_call_id") or ""),
                "parent_run_id": str(delegated.get("parent_run_id") or ""),
                "parent_turn_id": str(delegated.get("parent_turn_id") or ""),
                "summary": str(delegated.get("task") or "")[:1000],
                "completed_at": None,
                "elapsed_ms": 0,
            }
        }

    async def persist_decision(self) -> OperationResult | None:
        self.decision_run_items = self.run_items_from_events([self.decision_event])
        try:
            if self.persist_with_receipt is not None:
                snapshot = await self.persist_with_receipt(self.decision_run_items, self._mark_decision_committed, True)
            else:
                snapshot = await self.persist_run_items(self.decision_run_items)
        except asyncio.CancelledError:
            # A cancelled worker cannot reopen a decision whose commit may
            # already have happened. Turn control or recovery owns the next state.
            raise
        except ApprovalDecisionAlreadyCommitted:
            return OperationResult(
                name=self.operation_name,
                status="error",
                payload={"thread_id": self.thread_id, "error": "approval already decided"},
            )
        except Exception as exc:
            if self.decision_durable:
                return None
            return await self._restore_retryable_pending(exc)
        if not self.decision_durable:
            self._mark_decision_committed(snapshot)
        if self.decision_snapshot is None:
            self.decision_snapshot = self.snapshot_from_events([self.decision_event])
        return None

    def _mark_decision_committed(self, snapshot: dict[str, Any] | None) -> None:
        self.decision_durable = True
        self.decision_snapshot = snapshot

    async def settle_failed_admission(self, exc: Exception) -> OperationResult:
        """Admission failed before tool dispatch. Preserve the recorded answer."""
        try:
            return await self.finalize_failure(exc, failure_origin="approval_admission")
        except RuntimeStateConflictError:
            return OperationResult(
                name=self.operation_name,
                status="error",
                payload={"thread_id": self.thread_id, "error": "approval continuation was superseded"},
            )

    async def clear_pending_for_execution(self) -> None:
        self._require_durable_decision()
        candidate = deepcopy(self.state)
        self._clear_pending(candidate)
        self._set_resolution_metadata(candidate, phase="continuing", recoverable=False)
        await self._commit_state(candidate)

    async def persist_tool_history(self, tool_history: ChatMessage) -> None:
        await self.persist_tool_history_batch([tool_history])

    async def persist_tool_history_batch(self, tool_results: list[ChatMessage]) -> None:
        if not tool_results:
            return
        # The whole batch and its durable once-per-call receipt travel together.
        candidate = deepcopy(self.state)
        await self._commit_state(candidate, tool_results=tool_results)

    async def finalize_cancelled(self) -> OperationResult:
        self._require_durable_decision()
        candidate = deepcopy(self.state)
        self._clear_pending(candidate)
        candidate.status = "cancelled"
        candidate.loop_state = "failed"
        self._set_resolution_metadata(candidate, phase="terminal_pending", recoverable=True)
        await self._commit_state(candidate)
        terminal_events = [
            CoreEvent(
                name="runtime.cancelled",
                category="lifecycle",
                payload={"message": "approval denied", "decision": "denied", **self._scope_payload("cancelled")},
                session_id=self.thread_id,
                run_id=self.state.run_id,
                turn_id=self.answered_turn_id(),
                tags=["terminal", "cancelled"],
            ),
        ]
        return await self._persist_terminal_events(
            terminal_events,
            status="ok",
            decision="denied",
            message="approval denied",
        )

    async def finalize_failure(
        self,
        exc: BaseException | str,
        *,
        tool_event: CoreEvent | None = None,
        tool_history: ChatMessage | None = None,
        failure_origin: str = "approval_resolution",
    ) -> OperationResult:
        if not self.decision_durable:
            return await self._restore_retryable_pending(exc)

        reason = self._failure_reason(exc)
        candidate = deepcopy(self.state)
        self._clear_pending(candidate)
        candidate.status = "failed"
        candidate.loop_state = "failed"
        self._set_resolution_metadata(
            candidate,
            phase="terminal_pending",
            recoverable=True,
            error=reason,
        )
        await self._commit_state(candidate, tool_history=tool_history)
        failure_event = tool_event or self._failed_tool_event(reason)
        if tool_event is not None:
            metadata = tool_event.payload.get("metadata")
            tool_event.payload["metadata"] = {
                **(metadata if isinstance(metadata, dict) else {}),
                "failure_reason": reason,
            }
        terminal_events = [failure_event]
        terminal_events.append(
            CoreEvent(
                name="runtime.failed",
                category="lifecycle",
                payload={
                    "error": reason,
                    "failure_reason": reason,
                    # Name the fact, not the layer: when this failure is the
                    # outcome of the user-approved tool itself, the
                    # machine-readable reason must say which tool outcome it
                    # was instead of blaming the approval step (2026-10-12).
                    # Everything else here is genuinely an approval-resolution
                    # failure.
                    "decision": _failure_decision(failure_origin, tool_event),
                    **_state_failure_detail(self.state),
                    **self._scope_payload("failed"),
                },
                session_id=self.thread_id,
                run_id=self.state.run_id,
                turn_id=self.answered_turn_id(),
                tags=["terminal", "failed"],
            )
        )
        return await self._persist_terminal_events(
            terminal_events,
            status="error",
            decision="failed",
            message=reason,
        )

    async def _restore_retryable_pending(self, exc: BaseException | str) -> OperationResult:
        reason = _failure_reason(exc)
        candidate = deepcopy(self.state)
        pending = candidate.metadata.get("pending_approval")
        if isinstance(pending, dict):
            retryable_pending = dict(pending)
            retryable_pending["status"] = "waiting"
            retryable_pending.pop("decision", None)
            candidate.metadata["pending_approval"] = retryable_pending
        candidate.status = "waiting"
        candidate.loop_state = "wait"
        self._set_resolution_metadata(
            candidate,
            phase="decision_persistence_failed",
            recoverable=True,
            error=reason,
        )
        await self._commit_state(candidate)
        return OperationResult(
            name=self.operation_name,
            status="error",
            payload={
                "thread_id": self.thread_id,
                "decision": "retryable",
                "message": reason,
                "error": reason,
            },
        )

    async def _persist_terminal_events(
        self,
        events: list[CoreEvent],
        *,
        status: str,
        decision: str,
        message: str,
    ) -> OperationResult:
        terminal_run_items = self.run_items_from_events(events)
        terminal_committed = False
        snapshot: dict[str, Any] | None = None

        def committed(value: dict[str, Any] | None) -> None:
            nonlocal terminal_committed, snapshot
            terminal_committed = True
            snapshot = value

        try:
            if self.persist_with_receipt is not None:
                snapshot = await self.persist_with_receipt(terminal_run_items, committed, False)
            else:
                snapshot = await self.persist_run_items(terminal_run_items)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not terminal_committed:
                return await self._terminal_persistence_failed(exc, message=message)
        if snapshot is None:
            snapshot = self.snapshot_from_events([self.decision_event, *events])
        return OperationResult(
            name=self.operation_name,
            status=status,
            payload={
                "thread_id": self.thread_id,
                "run_id": self.state.run_id,
                "decision": decision,
                "message": message,
                "run_items": [item.to_dict() for item in [*self.decision_run_items, *terminal_run_items]],
                "snapshot": snapshot,
            },
        )

    async def _terminal_persistence_failed(
        self,
        exc: BaseException | str,
        *,
        message: str,
    ) -> OperationResult:
        # Reached when the terminal record itself could not be written — in a
        # host-memory crash that is memory again, so this branch must stay
        # cheap (no deep copy of the whole state) and must not throw away why
        # the turn failed in the first place: the original reason is what the
        # user has to see.  The write failure is recorded alongside it.
        reason = _failure_reason(exc)
        original = ""
        previous = self.state.metadata.get("approval_resolution")
        if isinstance(previous, dict):
            original = str(previous.get("error") or "")
        candidate = copy.copy(self.state)
        self._clear_pending(candidate)
        self._set_resolution_metadata(
            candidate,
            phase="terminal_persistence_failed",
            recoverable=True,
            error=original or reason,
        )
        resolution = candidate.metadata.get("approval_resolution")
        if isinstance(resolution, dict):
            resolution["persist_error"] = reason
        failure_detail = _state_failure_detail(candidate)
        if failure_detail:
            candidate.metadata.update(failure_detail)
        await self._commit_state(candidate)
        return OperationResult(
            name=self.operation_name,
            status="error",
            payload={
                "thread_id": self.thread_id,
                "decision": "failed",
                "message": failure_detail.get("failure_message") or message or original or reason,
                "error": reason,
                "run_items": [item.to_dict() for item in self.decision_run_items],
                "snapshot": self.decision_snapshot or self.snapshot_from_events([self.decision_event]),
            },
        )

    async def _commit_state(
        self, candidate: RuntimeState, *, tool_history: ChatMessage | None = None,
        tool_results: list[ChatMessage] | None = None,
    ) -> None:
        pending = [*([tool_history] if tool_history is not None else []), *(tool_results or [])]
        try:
            await self._save_state_once(candidate, tool_results=pending)
        except RuntimeStateConflictError:
            latest = await self.state_store.get(self.state.session_id)
            if not self._owns_unchanged_approval(latest):
                raise
            assert latest is not None
            # Merge onto the winning state instead of wholesale-replacing its
            # metadata. Approval resolution only owns a small set of keys
            # (pending_approval / pending_waiting_request / approval_resolution)
            # plus status/loop_state; re-applying just those preserves any
            # unrelated metadata a concurrent writer may have set.
            for key in _APPROVAL_OWNED_METADATA_KEYS:
                if key in candidate.metadata:
                    latest.metadata[key] = deepcopy(candidate.metadata[key])
                else:
                    latest.metadata.pop(key, None)
            latest.status = candidate.status
            latest.loop_state = candidate.loop_state
            candidate = latest
            await self._save_state_once(candidate, tool_results=pending)
        self.state = candidate

    def _owns_unchanged_approval(self, latest: RuntimeState | None) -> bool:
        if (
            latest is None or latest.session_id != self.state.session_id
            or not self.state.run_id or latest.run_id != self.state.run_id
            or latest.status != self.state.status or latest.loop_state != self.state.loop_state
            or not self.request_id
        ):
            return False
        for key in _APPROVAL_OWNED_METADATA_KEYS:
            if latest.metadata.get(key) != self.state.metadata.get(key):
                return False
        pending = latest.metadata.get("pending_approval")
        if isinstance(pending, dict):
            call = pending.get("tool_call")
            legacy_id = call.get("id") if isinstance(call, dict) else ""
            return str(pending.get("request_id") or legacy_id or "") == self.request_id
        resolution = latest.metadata.get("approval_resolution")
        return isinstance(resolution, dict) and resolution.get("request_id") == self.request_id

    async def _save_state_once(self, state: RuntimeState, *, tool_results: list[ChatMessage]) -> None:
        messages: list[dict[str, Any]] = []
        if tool_results:
            turn = str(state.metadata.get("turn_id") or state.run_id or "").strip()
            if not state.run_id or not turn:
                raise RuntimeError("approval result has no stable run and turn identity")
            old = state.metadata.get("approval_history_receipt")
            scope = (state.run_id, turn)
            ids = (
                {item for item in old.get("call_ids", []) if isinstance(item, str)}
                if isinstance(old, dict) and (old.get("run_id"), old.get("turn_id")) == scope
                and isinstance(old.get("call_ids"), list) else set()
            )
            for result in tool_results:
                call_id = str(result.tool_call_id or "").strip()
                if not call_id:
                    raise ValueError("approval history result must name its tool call")
                if call_id in ids:
                    continue
                ids.add(call_id)
                message = result.to_dict()
                metadata = dict(message.get("metadata") or {})
                metadata.setdefault(MESSAGE_ADDED_AT_STEP, int(state.turn_count))
                message["metadata"] = metadata
                messages.append(message)
            state.metadata["approval_history_receipt"] = {
                "run_id": scope[0], "turn_id": scope[1], "call_ids": sorted(ids),
            }
        save_checkpoint = getattr(self.state_store, "save_approval_checkpoint", None)
        if callable(save_checkpoint):
            await save_checkpoint(state, messages)
            return
        if messages:
            raise RuntimeError("this runtime store cannot atomically save approval results")
        await self.state_store.save(state)

    def _set_resolution_metadata(
        self,
        state: RuntimeState,
        *,
        phase: str,
        recoverable: bool,
        error: str = "",
    ) -> None:
        state.metadata["approval_resolution"] = {
            "request_id": self.request_id,
            "decision": self.decision,
            "phase": phase,
            "recoverable": recoverable,
            **({"error": error} if error else {}),
        }

    def _failed_tool_event(self, reason: str) -> CoreEvent:
        return CoreEvent(
            name="runtime.tool.finished",
            category="tool",
            payload={
                "tool_name": str(self.tool_call.get("name") or ""),
                "call_id": str(self.tool_call.get("id") or ""),
                "status": "failed",
                "content": "",
                "error": reason,
                "metadata": {"failure_reason": reason},
                **self._scope_payload("failed"),
            },
            session_id=self.thread_id,
            run_id=self.state.run_id,
            turn_id=self.answered_turn_id(),
            tags=["tool", "failed"],
        )

    def _require_durable_decision(self) -> None:
        if not self.decision_durable:
            raise RuntimeError("approval decision is not durable")

    def _failure_reason(self, exc: BaseException | str) -> str:
        """Why the turn failed, preferring the explanation the runtime recorded.

        A named failure (host memory exhaustion) carries text that says what
        happened and when the turn resumes; the bare exception name it came
        from is useless to the user.
        """
        recorded = _state_failure_detail(self.state).get("failure_message")
        if recorded:
            return recorded
        return _failure_reason(exc)

    @staticmethod
    def _clear_pending(state: RuntimeState) -> None:
        state.metadata.pop("pending_approval", None)
        state.metadata.pop("pending_waiting_request", None)


def _failure_reason(exc: BaseException | str) -> str:
    reason = str(exc).strip()
    return reason or type(exc).__name__


def _failure_decision(failure_origin: str, tool_event: CoreEvent | None) -> str:
    """The machine-readable end reason recorded on ``runtime.failed``.

    A failure caused by the user-approved tool's own outcome is named after
    that outcome (``approved_tool_failed`` / ``approved_tool_blocked``) so a
    reader can tell a tool result from an approval-layer failure.  Anything
    else stays ``approval_resolution_failed``.
    """
    if failure_origin != "tool_execution":
        return "approval_resolution_failed"
    status = ""
    payload = tool_event.payload if tool_event is not None else None
    if isinstance(payload, dict):
        status = str(payload.get("status") or "").strip().lower()
    return f"approved_tool_{status}" if status else "approved_tool_failed"


def _state_failure_detail(state: RuntimeState) -> dict[str, str]:
    """``failure_code`` / ``failure_message`` recorded on the state, if any."""
    metadata = state.metadata if isinstance(state.metadata, dict) else {}
    detail: dict[str, str] = {}
    for key in ("failure_code", "failure_message"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            detail[key] = value.strip()
    return detail


# Metadata keys owned by approval resolution. On a state-conflict retry,
# only these keys are re-applied onto the winning state so unrelated metadata
# written by a concurrent writer is preserved.
_APPROVAL_OWNED_METADATA_KEYS: tuple[str, ...] = (
    "pending_approval",
    "pending_waiting_request",
    "approval_resolution",
)


def _stable_event_id(thread_id: str, request_id: str, suffix: str) -> str:
    digest = hashlib.sha256(f"{thread_id}:{request_id}:{suffix}".encode("utf-8")).hexdigest()
    return digest[:32]


__all__ = ["ApprovalResolutionLifecycle"]
