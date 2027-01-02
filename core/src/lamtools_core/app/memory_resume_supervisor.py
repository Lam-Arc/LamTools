"""Continue a turn that a host-memory interruption stopped.

Exit criteria for the product requirement「内存中断之后，内存恢复要可以续跑」:

* the interruption is recorded with the reason and the threshold
  (``runtime/memory_guard.py`` owns that text),
* the resume is armed durably, so closing the app while waiting does not lose
  it,
* once available memory is back above the threshold the same session gets a new
  turn that picks up where it stopped, visibly stating why it continued.

The loop also runs the terminal-state reconcile (``reconcile_terminal_turns``):
the two belong together because a memory interruption is exactly the failure
that can leave a session looking alive when it is not.

Nothing here guesses. It only resumes a thread whose own recorded state says
"memory exhaustion" and whose armed resume is still pending, never a turn that
merely went quiet — a legitimate 25-minute video generation looks identical to
a dead one from the outside.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from lamtools_core.runtime.memory_diagnostics import BackendMemoryDiagnostics

from lamtools_core.config.automation import (
    ASK_AUTO_CONTINUE_TIMEOUT_MINUTES,
    ASK_SKIP_GUIDANCE,
    ask_auto_continue_enabled,
)
from lamtools_core.runtime.member_wake import (
    clear_member_wake_autostart,
    mark_member_wake_autostart,
    member_wake_exhausted,
    member_wake_exhausted_message,
    member_wake_streak,
    note_member_wake,
)
from lamtools_core.runtime.memory_guard import (
    MEMORY_RESUME_KEY,
    available_memory_gb,
    clear_pending_memory_resume,
    mark_memory_resume_handled,
    memory_resume_attempts,
    memory_resume_budget_exhausted,
    memory_resume_enabled,
    memory_resume_resumes_spent,
    memory_resume_started_message,
    pending_memory_resume,
    resume_ready,
    resume_threshold_gb,
)

from .live_operations import (
    _save_runtime_state_with_retry,
    handle_turn_start_operation,
    reconcile_terminal_turns,
)

_logger = logging.getLogger(__name__)


#: Metadata key carrying the armed resume; also what the store finds threads by.
MEMORY_RESUME_METADATA_KEY = MEMORY_RESUME_KEY

DEFAULT_POLL_SECONDS = 15.0

#: Member completions that land within this window are delivered by ONE wake
#: turn, so four members finishing at once add one turn, not four (which would
#: mean four model calls, four snapshot writes, four revisions). It is the only
#: added latency: the continuation starts at most this long after the last
#: completion, and in the common case the member result is what the user is
#: waiting for, so one second is an acceptable coalescing window.
MEMBER_WAKE_COALESCE_SECONDS = 1.0

#: While a member result is pending and a turn is still running, re-check this
#: often so the continuation starts as soon as the turn releases. Only scheduled
#: when such a result is actually waiting, so it is not a standing poll.
MEMBER_WAKE_RECHECK_SECONDS = 0.5


def memory_resume_continuation_prompt(
    *,
    original_message: str,
    resumes_spent: int,
) -> str:
    """The message the continued turn starts from.

    Unlike the question-answer continuation this one must not look like fresh
    user input: it states plainly that the previous turn died of memory and that
    finished work must not be redone.
    """
    lines = [
        memory_resume_started_message(),
        "请从中断处继续完成同一个任务，已经完成的部分不要重做；若刚才的产物已经落盘，"
        "先确认结果再往下走。",
    ]
    if resumes_spent > 0:
        lines.append(f"这是第 {resumes_spent + 1} 次继续（此前已因内存不足中断 {resumes_spent} 次）。")
    original = (original_message or "").strip()
    if original:
        lines.append("")
        lines.append(f"原始任务：{original}")
    return "\n".join(lines)


class MemoryResumeSupervisor:
    """One loop: reconcile orphaned turns, continue what memory stopped, and
    wake a session whose members finished with nobody watching."""

    def __init__(
        self,
        *,
        context: Any,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        sub_agent_data_dir: str | Path | None = None,
    ) -> None:
        self._context = context
        self._poll_seconds = max(1.0, float(poll_seconds))
        # The same directory the sub-agent supervisors live in; when it is not
        # given (focused tests, hosts without members) the member-wake pass is
        # simply inert.
        self._sub_agent_data_dir = Path(sub_agent_data_dir) if sub_agent_data_dir else None
        self._task: asyncio.Task[Any] | None = None
        self._wake = asyncio.Event()
        self._stopping = False
        self._unsubscribe_member_events: Callable[[], None] | None = None
        # Debounce handle for coalescing member completions into one wake turn.
        self._coalesce_handle: asyncio.TimerHandle | None = None
        # user:“而且刚才为什么内存占用这么多，差不多 14g？”+(复用现有轮询留存进程内存证据，不增加后台线程)。
        self._memory_diagnostics = BackendMemoryDiagnostics()

    async def start(self) -> None:
        if self._task is not None:
            return
        # One tick before the loop: a process that restarts while a resume was
        # still armed must pick it back up instead of waiting for the tick.
        # Nothing is armed here — arming happens once, where the interruption is
        # recorded, and the token is single-use. An earlier design also "adopted"
        # any session that had *ever* been interrupted by memory, which armed
        # again on every start and would have continued the same session
        # forever.
        self._stopping = False
        await self._safe_tick()
        if self._stopping or self._task is not None:
            return
        self._task = asyncio.create_task(self._run(), name="memory-resume-supervisor")
        from lamtools_core.sub_agent_supervisor import set_member_event_notifier

        # A member completion wakes the loop at once instead of waiting for the
        # next tick; the notify is debounced so completions that land close
        # together become ONE turn.
        self._unsubscribe_member_events = set_member_event_notifier(self.notify_member_event)

    def notify_member_event(self) -> None:
        """Debounced wake hint from a member completion (event-driven)."""
        if self._stopping or self._context is None:
            return
        if self._coalesce_handle is not None:
            return  # a wake is already pending; it will pick this event up too
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._wake.set()
            return
        self._coalesce_handle = loop.call_later(MEMBER_WAKE_COALESCE_SECONDS, self._fire_coalesced)

    def _fire_coalesced(self) -> None:
        self._coalesce_handle = None
        self._wake.set()

    def _schedule_wake_recheck(self) -> None:
        """Re-check soon while a member result waits on a still-running turn.

        Bounded and targeted: only scheduled when a pending member result could
        not be delivered because a turn is active, so the continuation starts
        within a fraction of a second of that turn releasing, without polling
        forever.
        """
        if self._stopping:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.call_later(MEMBER_WAKE_RECHECK_SECONDS, self._wake.set)

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except BaseException:
                _logger.exception("[memory-resume] stop failed")
        unsubscribe, self._unsubscribe_member_events = self._unsubscribe_member_events, None
        if unsubscribe is not None:
            unsubscribe()
        if self._coalesce_handle is not None:
            self._coalesce_handle.cancel()
            self._coalesce_handle = None

    def wake(self) -> None:
        """Ask for an immediate tick (a turn just ended)."""
        self._wake.set()

    async def _run(self) -> None:
        while not self._stopping:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self._poll_seconds)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()
            if self._stopping:
                return
            await self._safe_tick()

    async def _safe_tick(self) -> None:
        self._memory_diagnostics.sample()
        try:
            await self.tick()
        except asyncio.CancelledError:
            raise
        except BaseException:
            # A watchdog that can crash the app is worse than no watchdog.
            _logger.exception("[memory-resume] tick failed")

    async def tick(self) -> int:
        """One pass: repair orphaned turns, resume what memory can afford, then
        wake a session whose finished members were never delivered."""
        if self._sub_agent_data_dir is not None:
            from .sub_agent_recovery import reconcile_sub_agent_state
            try:
                await reconcile_sub_agent_state(context=self._context, data_dir=self._sub_agent_data_dir)
            except Exception:
                _logger.exception("[member-reconcile] pass failed")
        try:
            await reconcile_terminal_turns(context=self._context)
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception("[memory-resume] reconcile failed")
        if self._stopping:
            return 0
        resumed = await self._resume_ready_threads()
        if self._stopping:
            return resumed
        try:
            resumed += await self._wake_member_threads()
        except asyncio.CancelledError:
            raise
        except BaseException:
            _logger.exception("[member-wake] pass failed")
        return resumed

    async def _wake_member_threads(self) -> int:
        """Start a turn for every idle session holding an undelivered finish.

        Unlike the memory resume this does not need the session to be open in
        the interface: the events are durable rows and the started turn is
        persisted, so a later open renders it. Returns how many sessions woke.
        """
        data_dir = self._sub_agent_data_dir
        if data_dir is None:
            return 0
        from lamtools_core.sub_agent_supervisor import (
            list_threads_with_pending_wakes,
            migrate_pending_member_events_to_wake,
        )

        database = data_dir / "sub_agents.sqlite3"
        # user:“若与信箱毫无关联，请将这条唤醒链路改为由信箱提供”+(一次性把存量
        # 未投递的生命周期事件迁成唤醒消息；迁移本身幂等。)
        try:
            migrate_pending_member_events_to_wake(database)
        except BaseException:
            _logger.exception("[member-wake] legacy event migration failed")
        thread_ids = list_threads_with_pending_wakes(database)
        if not thread_ids:
            return 0
        # user:“修”+(各会话唤醒互相独立，并发执行避免单个慢会话串行卡死其余会话与巡检)。
        return await _run_threads_concurrently(
            thread_ids, self._wake_member_thread, log_prefix="[member-wake] wake failed"
        )

    async def _wake_member_thread(self, thread_id: str) -> bool:
        context = self._context
        data_dir = self._sub_agent_data_dir
        if data_dir is None:
            return False
        # Guard 1/2: a live turn (the user's or a kernel's) owns this thread and
        # drains its own member events; never race it with an automatic wake.
        registry = context.runtime_task_registry
        if registry is not None and registry.is_running(thread_id):
            # A live turn owns this thread; the result waits for it to release,
            # and we re-check soon so the continuation is not delayed by a full
            # poll interval.
            self._schedule_wake_recheck()
            return False
        store = context.runtime_state_store
        if store is None or not thread_id:
            return False
        state = await store.get(thread_id)
        if state is None:
            return False
        # Guard 1: an explicit user stop wins. A cancelled turn is the durable
        # record of "the user stopped this on purpose"; the wake must not undo it.
        if (str(getattr(state, "status", "") or "") == "cancelled"
                and state.metadata.get("cancellation_reason") != "unexpected_shutdown"):
            _logger.info(
                "[member-wake] safely skipping user-cancelled thread_id=%s; "
                "member events remain unclaimed for a later user-owned turn",
                thread_id,
            )
            return False
        # Guard 1b: a paused session is waiting for the user, not for us. Its
        # member events stay queued and are delivered by the resumed turn, so an
        # automatic wake can never undo the pause the user just asked for.
        if str(getattr(state, "status", "") or "") == "paused":
            _logger.info(
                "[member-wake] session is paused thread_id=%s; "
                "member events queue for the resumed turn",
                thread_id,
            )
            return False
        # Guard 4: bounded consecutive automatic wakes.
        if member_wake_exhausted(state):
            _logger.warning(
                "[member-wake] budget spent after %d consecutive wakes thread_id=%s: %s",
                member_wake_streak(state),
                thread_id,
                member_wake_exhausted_message(),
            )
            return False

        from lamtools_core.sub_agent_supervisor import (
            peek_wake_messages,
            wake_messages_prompt,
        )

        database = data_dir / "sub_agents.sqlite3"
        # user:“消息需带tag，若带有唤醒tag，则将其唤醒”+(唤醒来源只剩信箱：
        # 任何带唤醒标记的未投递消息都值得一次回合。提问也在这里，不再是
        # “人类边界所以不唤醒”。)
        pending = peek_wake_messages(database, thread_id)
        if not pending:
            return False
        reportable = pending
        # Guard 2: a queued user message owns the next turn; do not race it.
        if await self._has_queued_user_item(thread_id):
            _logger.info("[member-wake] queued user message wins thread_id=%s", thread_id)
            return False

        # Guard 3: a turn already in flight owns the session. Writing the marker
        # first would bump the revision under that run and the store would have
        # to refuse its next checkpoint, killing a healthy turn.
        if await self._has_active_turn(thread_id):
            _logger.info("[member-wake] thread already running thread_id=%s", thread_id)
            return False

        # Tell the kernel this turn is ours BEFORE it starts, so its streak reset
        # does not wipe the counter we are enforcing (see runtime/member_wake.py).
        await _save_runtime_state_with_retry(store, thread_id, mutate=mark_member_wake_autostart)
        refused = await self._start_continuation(
            thread_id=thread_id,
            prompt=wake_messages_prompt(reportable),
            kind="member-wake",
            origin="member_wake",
        )
        if refused:
            # Nothing was claimed: the row stays pending and the next tick retries.
            await _save_runtime_state_with_retry(
                store, thread_id, mutate=clear_member_wake_autostart
            )
            _logger.warning(
                "[member-wake] could not continue thread_id=%s: %s", thread_id, refused
            )
            return False
        # Guard 5: claim only after the turn started. Both paths filter on
        # `delivered_at IS NULL`, so the kernel cannot deliver these twice.
        from lamtools_core.sub_agent_supervisor import (
            auto_release_unanswered,
            bump_wake_counts,
            mark_mailbox_wake_delivered,
        )

        claimed = [str(item.get("id") or "") for item in reportable]
        mark_mailbox_wake_delivered(database, thread_id, claimed)
        bump_wake_counts(database, thread_id, claimed)
        # user:“若有必要解决这个问题，再在tool描述中加一句就足够了”+(同一提问
        # 达到唤醒上限后自动放行，避免父代理读了不回导致子代理永久悬空。)
        released = auto_release_unanswered(database, thread_id)
        if released:
            _logger.warning(
                "[member-wake] released unanswered question(s) thread_id=%s names=%s",
                thread_id,
                released,
            )
        await _save_runtime_state_with_retry(store, thread_id, mutate=note_member_wake)
        latest = await store.get(thread_id)
        _logger.warning(
            "[member-wake] woke thread_id=%s for %d member event(s) (consecutive=%d)",
            thread_id,
            len(reportable),
            member_wake_streak(latest) if latest is not None else 0,
        )
        return True

    async def _has_active_turn(self, thread_id: str) -> bool:
        """Whether this thread already has a turn in flight.

        user:“绝不放宽旧 revision 写入限制，不能允许两个执行器同时修改同一工单”
        +(这条守卫必须排在一切写入之前。先写标记再问「线程忙不忙」，等于拿着一个过期的
        revision 去打正在跑的那一轮：守卫只能拒绝，而正在跑的回合就死在这里。
        后台的唤醒与续跑都属于「不该碰正在跑的会话」的那一类)。
        """
        persistence = getattr(self._context, "persistence", None)
        session_factory = getattr(self._context, "session_factory", None)
        lister = getattr(persistence, "list_active_thread_ids", None)
        if not callable(lister) or session_factory is None:
            return False
        try:
            async with session_factory() as db:
                active = await lister(db)
        except Exception:
            _logger.exception("[member-wake] active-turn read failed thread_id=%s", thread_id)
            return True
        return thread_id in set(active)

    async def _has_queued_user_item(self, thread_id: str) -> bool:
        persistence = getattr(self._context, "persistence", None)
        session_factory = getattr(self._context, "session_factory", None)
        if persistence is None or session_factory is None:
            return False
        try:
            async with session_factory() as db:
                snapshot = await persistence.load_metadata(db, thread_id)
        except Exception:
            _logger.exception("[member-wake] queue read failed thread_id=%s", thread_id)
            return True
        queue = snapshot.get("queue") if isinstance(snapshot, dict) else None
        if not isinstance(queue, list):
            return False
        return any(
            isinstance(item, dict)
            and str(item.get("status") or "") == "queued"
            and str(item.get("mode") or "next_turn") == "next_turn"
            for item in queue
        )

    async def _resume_ready_threads(self) -> int:
        context = self._context
        if not memory_resume_enabled():
            return 0
        store = context.runtime_state_store
        finder = getattr(store, "find_threads_with_metadata_key", None)
        if store is None or not callable(finder):
            return 0
        try:
            thread_ids = await finder(MEMORY_RESUME_METADATA_KEY)
        except Exception:
            _logger.exception("[memory-resume] could not list armed threads")
            return 0
        if not thread_ids:
            return 0
        if not resume_ready():
            _logger.info(
                "[memory-resume] %d thread(s) waiting for memory (available %s GB < %s GB)",
                len(thread_ids),
                available_memory_gb(),
                resume_threshold_gb(),
            )
            return 0
        return await _run_threads_concurrently(
            thread_ids, self._resume_thread, log_prefix="[memory-resume] resume failed"
        )

    async def _resume_thread(self, thread_id: str) -> bool:
        context = self._context
        store = context.runtime_state_store
        state = await store.get(thread_id)
        if state is None:
            return False
        pending = pending_memory_resume(state)
        interrupted = str(pending.get("turn_id") or "") if pending else ""
        if not interrupted or interrupted != str(state.run_id or "") or not pending:
            return False
        if memory_resume_budget_exhausted(state):
            # The interruption text already told the user this was the last
            # chance, so just disarm: nothing will resume, and leaving the
            # marker behind would make every later sweep retry forever.
            await _save_runtime_state_with_retry(
                store,
                thread_id,
                mutate=lambda current: _give_up(current, pending),
            )
            _logger.warning(
                "[memory-resume] giving up after %d interruption(s) thread_id=%s",
                memory_resume_attempts(state), thread_id,
            )
            return False
        registry = context.runtime_task_registry
        if registry is not None and registry.is_running(thread_id):
            # The user is already running something in this session; their turn
            # wins and the marker goes away in the kernel when that turn starts.
            return False
        if await self._has_active_turn(thread_id):
            # The in-process registry only knows live turns. A turn started by
            # another path (an arrange job running the kernel directly) is
            # invisible there, and writing the marker under it would break it.
            return False

        # Do not touch the taken-over runtime row. Only the kernel that
        # actually starts a new turn consumes the interruption marker.
        if await self._has_queued_user_item(thread_id):
            return False
        observed = await store.get(thread_id)
        if (
            observed is None or str(observed.run_id or "") != interrupted
            or pending_memory_resume(observed) != pending
            or (registry is not None and registry.is_running(thread_id))
        ):
            return False
        prompt = memory_resume_continuation_prompt(
            original_message=str(pending.get("original_message") or ""),
            resumes_spent=memory_resume_resumes_spent(observed),
        )
        token = hashlib.sha256(f"{interrupted}\0{pending.get('attempts', 0)}".encode()).hexdigest()[:24]
        refused = await self._start_continuation(
            thread_id=thread_id, prompt=prompt, kind="memory-resume", origin="memory_resume",
            client_message_id=f"{thread_id}:memory-resume:{token}",
        )
        if refused:
            _logger.warning(
                "[memory-resume] could not continue thread_id=%s: %s", thread_id, refused,
            )
            return False
        _logger.info("[memory-resume] start request accepted thread_id=%s", thread_id)
        return True


    async def _start_continuation(
        self, *, thread_id: str, prompt: str, kind: str = "memory-resume", origin: str | None = None,
        client_message_id: str = "",
    ) -> str:
        """Start the continuation turn; returns a refusal reason ("" on success)."""
        outcome = await handle_turn_start_operation(
            request_id=None,
            params={
                "thread_id": thread_id,
                "input": [{"type": "text", "text": prompt}],
                "client_message_id": client_message_id or f"{thread_id}:{kind}:{uuid.uuid4().hex[:12]}",
                # user:“修”+(后台续跑/成员唤醒不消费返回的 snapshot，显式关闭整库重装避免长会话卡顿)。
                "include_snapshot": False,
                **({"origin": origin} if origin else {}),
            },
            context=self._context,
        )
        response = getattr(outcome, "response", None)
        if isinstance(response, dict) and response.get("error"):
            failure = response.get("error")
            detail = failure.get("message") if isinstance(failure, dict) else failure
            return str(detail or "start refused")
        result = response.get("result") if isinstance(response, dict) else None
        if kind == "member-wake":
            events = result.get("events") if isinstance(result, dict) else None
            if not isinstance(events, list) or not any(
                isinstance(event, dict) and event.get("method") == "turn/accepted"
                for event in events
            ):
                return "missing durable turn receipt"
            # Admission can return a successful RPC containing an acceptance
            # and the immediate runtime-start failure. No model received the
            # mailbox report in that case; leave it pending for a fresh wake.
            for event in events:
                if not isinstance(event, dict) or event.get("method") != "core/runItem":
                    continue
                item = event.get("payload")
                detail = item.get("payload") if isinstance(item, dict) else None
                if isinstance(detail, dict) and detail.get("raw_end_reason") == "runtime_start_failed":
                    return str(detail.get("message") or "runtime start failed")
        if client_message_id and not (isinstance(result, dict) and result.get("events")):
            return "missing durable turn receipt"
        return ""


async def _run_threads_concurrently(
    thread_ids: list[str],
    worker: Any,
    *,
    log_prefix: str,
) -> int:
    """Run one per-thread pass concurrently with per-thread exception isolation."""

    async def _run_one(thread_id: str) -> int:
        try:
            return 1 if await worker(thread_id) else 0
        except asyncio.CancelledError:
            raise
        except BaseException:
            _logger.exception("%s thread_id=%s", log_prefix, thread_id)
            return 0

    if len(thread_ids) == 1:
        return await _run_one(thread_ids[0])
    counts = await asyncio.gather(*(_run_one(thread_id) for thread_id in thread_ids))
    return sum(counts)


def _give_up(state: Any, pending: dict[str, Any]) -> bool:
    """Disarm only the exact obsolete failure whose budget is exhausted."""
    interrupted = str(pending.get("turn_id") or "")
    if str(getattr(state, "run_id", "") or "") != interrupted or pending_memory_resume(state) != pending:
        return False
    clear_pending_memory_resume(state)
    mark_memory_resume_handled(state, interrupted)
    return True

__all__ = [
    "DEFAULT_POLL_SECONDS",
    "MEMORY_RESUME_METADATA_KEY",
    "MemoryResumeSupervisor",
    "memory_resume_continuation_prompt",
]
