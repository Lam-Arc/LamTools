"""Computer Use 任务状态、安全守卫与用户接管。

一次只允许一个任务在跑：两个任务抢鼠标没有任何意义，还会让状态互相覆盖。
每次动作前都要过 guard，它检查四件事：任务在跑、没超步数、没超时、用户没有
动过真实输入。用户一动，任务自动转 paused，控制权立刻回到人手上。

user:“查一下 computer use 功能怎么做”+(用户可随时接管、干预或恢复任务，
所以接管检测放在动作执行之前，而不是事后报告)。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Literal

from . import window_highlight
from . import win32, input_lifecycle, input_worker
from .capture import Frame
from .window_objects import WindowObjects

# 用户输入与注入之间留的余波窗口：注入完成后系统也会更新“最后输入时间”，
# 这个窗口内的更新算我们自己造成的。
_INJECT_TAIL_MS = 350
ACTIVE_STATES = frozenset({"running", "paused", "stopping"})
ControlPresentation = Literal["capsule", "cursor-only"]
# 光标偏离上一次注入位置超过这个距离，认定用户动了鼠标。
_CURSOR_TOLERANCE_PX = 10


class GuardError(RuntimeError):
    """动作被安全守卫拒绝。"""


    def __init__(self, message: str, *, reason: str = "guard_rejected"):
        super().__init__(message)
        self.reason = reason


class StoppedByUser(GuardError):
    """用户主动结束了任务。

    user:“只留一个结束，且结束并非结束回合，而是返回一个用户结束了你的computer use”+
    (这是用户的意思，不是执行出错，所以工具把这句话当正常结果交还给模型，
     模型可以接着说话、问下一步，而不是当成失败中断。)
    """


@dataclass
class Step:
    index: int
    action: str
    detail: str
    ok: bool
    at: float
    screenshot: str = ""
    error: str = ""


@dataclass
class Session:
    task_id: str
    goal: str
    owner_scope: str | None = field(default=None, kw_only=True, repr=False)
    windows: WindowObjects = field(default_factory=WindowObjects, repr=False, compare=False)
    # Only geometry is retained per selected window, never extra image copies.
    _window_frames: dict[str, Frame] = field(default_factory=dict, repr=False)
    _window_clicks: dict[str, tuple[tuple[int, int] | None, int]] = field(default_factory=dict, repr=False)
    presentation: ControlPresentation = field(default="capsule", kw_only=True)
    state: str = "running"  # running | paused | stopping | stopped | failed
    started_at: float = field(default_factory=time.monotonic)
    deadline: float = 0.0
    max_steps: int | None = 40
    _realtime_authority: Callable[[], bool] | None = field(default=None, repr=False, kw_only=True)
    _realtime_steps: int = 0
    steps: list[Step] = field(default_factory=list)
    pause_reason: str = ""
    stop_reason: str = ""
    stopped_by_user: bool = False
    last_error: str = ""
    last_frame: Frame | None = None
    last_action_point: tuple[int, int] | None = None
    # 后台投递的目标窗口；显式系统输入使用独立的前台校验。
    target_window: int = 0
    _presentation_window: int = field(default=0, repr=False)
    _outline_target: window_highlight.Target | None = field(default=None, repr=False)
    last_window_click: tuple[int, int] | None = None  # root HWND, receiving child HWND
    focus_before_window_click: int = 0
    _last_inject_tick: int = 0
    _last_cursor: tuple[int, int] | None = None
    _in_flight_input: int = 0
    _drain_to: str = "stopped"
    _input_gate: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _held_worker: input_worker.InputWorker | None = field(default=None, repr=False)
    held_inputs: input_lifecycle.Ledger = field(default_factory=input_lifecycle.Ledger, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- 状态 -------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        remaining = max(0.0, self.deadline - time.monotonic()) if self.deadline else 0.0
        # 覆盖层要画 Agent 光标，坐标转成相对虚拟桌面左上角，前端直接当 CSS 坐标用。
        cursor = None
        if self.last_action_point:
            try:
                vx, vy, _, _ = win32.virtual_screen()
                cursor = [self.last_action_point[0] - vx, self.last_action_point[1] - vy]
            except Exception:
                cursor = None
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "state": self.state,
            "steps": self._realtime_steps if self._realtime_authority is not None else len(self.steps),
            "max_steps": self.max_steps,
            "remaining_seconds": None if self._realtime_authority is not None else round(remaining, 1),
            "elapsed_seconds": round(time.monotonic() - self.started_at, 1),
            "pause_reason": self.pause_reason,
            "last_error": self.last_error,
            "cursor": cursor,
            "target_window": self.target_window,
            "held_inputs": self.held_inputs.snapshot(),
            "input_cleanup": self.held_inputs.last_cleanup,
            "last_action": (
                {
                    "action": self.steps[-1].action,
                    "detail": self.steps[-1].detail,
                    "ok": self.steps[-1].ok,
                }
                if self.steps
                else None
            ),
        }

    def record(self, action: str, detail: str, *, ok: bool, screenshot: str = "", error: str = "") -> None:
        with self._lock:
            if self._realtime_authority is not None:
                self._realtime_steps += 1
                if len(self.steps) >= 160:
                    del self.steps[:-159]
            self.steps.append(
                Step(
                    index=self._realtime_steps if self._realtime_authority is not None else len(self.steps) + 1,
                    action=action,
                    detail=detail,
                    ok=ok,
                    at=time.time(),
                    screenshot=screenshot,
                    error=error,
                )
            )
            if error:
                self.last_error = error

    def mark_injected(self) -> None:
        """注入之后调用：吸收输入余波并记住光标位置。"""
        time.sleep(_INJECT_TAIL_MS / 1000.0)
        with self._lock:
            self._last_inject_tick = win32.last_input_tick()
            try:
                self._last_cursor = win32.cursor_position()
            except Exception:
                self._last_cursor = None

    def input_in_flight(self) -> bool:
        with self._lock:
            return self._in_flight_input > 0

    def user_took_over(self) -> bool:
        """真实输入检测：注入余波之后又有输入，或者光标被挪走了。"""
        with self._lock:
            baseline_tick = self._last_inject_tick
            baseline_cursor = self._last_cursor
        if not baseline_tick:
            return False
        try:
            if win32.input_since(baseline_tick) > _INJECT_TAIL_MS:
                return True
            if baseline_cursor is not None:
                cx, cy = win32.cursor_position()
                if (
                    abs(cx - baseline_cursor[0]) > _CURSOR_TOLERANCE_PX
                    or abs(cy - baseline_cursor[1]) > _CURSOR_TOLERANCE_PX
                ):
                    return True
        except Exception:
            return False
        return False

    # -- 守卫 -------------------------------------------------------------

    def guard(self, action: str) -> None:
        with self._lock:
            state = self.state
            max_steps = self.max_steps
            deadline = self.deadline
            count = len(self.steps)
            goal = self.goal
        if state == "paused":
            raise GuardError(
                f"任务已暂停：{self.pause_reason or '用户接管'}。先调用 computer_use action=resume，"
                "或者向用户确认后再继续。",
                reason="session_paused",
            )
        if state in {"stopping", "stopped"}:
            # user:“结束并非结束回合，而是返回一个用户结束了你的computer use”+
            # (用户点的结束属于正常结果，直接告诉模型；模型自己 stop 的仍按终止处理。)
            if self.stopped_by_user:
                raise StoppedByUser(self.stop_reason or "用户从界面结束了本次电脑操作")
            raise GuardError("任务已结束，请重新 start 一个新任务。", reason="session_stopped")
        if state == "failed":
            raise GuardError(f"任务已失败：{self.last_error}。修好问题后重新 start。", reason="session_failed")
        if self._realtime_authority is not None:
            if not self._realtime_authority():
                self.stop("实时共享授权结束", by_user=False)
                raise GuardError("实时共享已停止。", reason="realtime_authority_ended")
            # Ordinary user input is not an explicit stop of realtime sharing.
            # Individual native operations still validate their live target.
        if max_steps is not None and count >= max_steps:
            self.fail(f"超过步数上限 {max_steps}，停在「{goal}」")
            raise GuardError(f"超过步数上限 {max_steps}，任务已结束。", reason="step_limit")
        if deadline and time.monotonic() > deadline:
            self.fail("超过时间上限")
            raise GuardError("超过时间上限，任务已结束。", reason="session_deadline")
        # user:“用户输入暂停这件事儿，到时候跟覆盖层的样式一块儿去做”+
        # (自动暂停先不接进守卫；user_took_over 保留给覆盖层和以后的接管交互用)。

    def run_input(
        self, action: str, operation: Callable[[], str], *, cancelled: Callable[[], bool] | None = None,
    ) -> str:
        # Only one worker may consume an input step. Guard again after waiting
        # for the previous action, not just when a tool enqueues it.
        with self._input_gate:
            if cancelled is not None and cancelled():
                raise GuardError("调用已取消，动作未执行", reason="input_cancelled")
            self.guard(action)
            with self._lock:
                running = self.state == "running"
                if running:
                    self._in_flight_input += 1
            if not running:
                self.guard(action)
                raise GuardError("桌面任务状态已变化，动作未执行", reason="session_changed")
            def interrupted():
                return (self.state != "running" or (cancelled is not None and cancelled())
                        or (self._realtime_authority is not None and not self._realtime_authority())
                        or (self.deadline and time.monotonic() > self.deadline))
            try:
                with input_lifecycle.action_scope(self.held_inputs, interrupted):
                    detail = operation()
                    if self.held_inputs.snapshot():
                        input_lifecycle.check_cancelled()
                self.record(action, detail, ok=True)
                return detail
            except BaseException:
                self._release_owned()
                raise
            finally:
                with self._lock:
                    self._in_flight_input -= 1
                    draining = self.state in {"stopping", "paused"}
                if draining:
                    self._release_owned()
                    with self._lock:
                        if self.state == "stopping":
                            self.state = self._drain_to
                self._close_idle_worker()

    def input_worker(self):
        """Lazily create an endpoint only when this owner needs a real hold."""
        if self._held_worker is None:
            self._held_worker = input_worker.InputWorker()
        return self._held_worker

    def _close_idle_worker(self):
        if self._held_worker is not None and not self.held_inputs.snapshot():
            endpoint = self._held_worker
            self._held_worker = None
            status = endpoint.close()
            if status != 0:
                self.last_error = "Input endpoint EOF cleanup outcome unavailable or failed."

    def _release_owned(self):
        if not self.held_inputs.snapshot():
            self._close_idle_worker()
            return []
        result = self.held_inputs.release_all()
        failed = [r for r in result if r["delivery"] == "failed"]
        if failed:
            self.last_error = "Input release failed; remaining holds are reported in held_inputs."
        self._close_idle_worker()
        return result

    def release_held_inputs(self):
        """Synchronous, serialized cleanup for exactly this Session owner."""
        with self._input_gate:
            return self._release_owned()

    def note_frame(self, frame: Frame) -> None:
        changed = False
        with self._lock:
            if self.state == "running":
                self.last_frame = frame
                self.target_window = frame.window_id
                # A read-only observation cannot light a new window. Leaving
                # the explicitly controlled surface clears its old border.
                if self._realtime_authority is None and self._presentation_window not in (0, frame.window_id):
                    self._presentation_window = 0
                    self._outline_target = None
                    changed = True
        if changed:
            window_highlight.wake(_current_outline)

    def remember_frame(self, window_ref: str, frame: Frame) -> None:
        with self._lock:
            if self.state == "running":
                self._window_frames[window_ref] = replace(frame, png=b"")

    def frame_for(self, window_ref: str | None) -> Frame | None:
        with self._lock:
            return self._window_frames.get(window_ref) if window_ref else self.last_frame

    def restore_window_input_target(self, ref: str, hwnd: int):
        # Caller holds _input_gate for the complete action.
        with self._lock:
            current = self.last_window_click
            previous = (current, self.focus_before_window_click) if current and current[0] == hwnd else (None, 0)
            self.last_window_click, self.focus_before_window_click = self._window_clicks.get(ref, previous)

    def remember_window_input_target(self, ref: str):
        with self._lock:
            if self.state == "running":
                self._window_clicks[ref] = self.last_window_click, self.focus_before_window_click

    def retire_windows(self) -> None:
        self.windows.close()
        with self._lock:
            self._window_frames.clear()
            self._window_clicks.clear()
        # Do not race a new session's observations: detach the old helper while
        # the global owner is still this lease, then retire that helper outside
        # the input and ownership locks. Never spawn PowerShell just to release.
        from .uia import detach_shared
        with _current_lock:
            old = detach_shared() if _current is self else None
        if old is not None:
            threading.Thread(target=old.close, name="sunday-uia-retire", daemon=True).start()

    def observation_helper(self, get_helper):
        """Acquire only the old owner's wrapper, never its successor's.

        Constructing this Python wrapper does not start a native process or
        wait for UIA. All provider work happens after releasing this lock.
        """
        with _current_lock:
            if _current is not self or self.state != "running":
                raise GuardError("本次窗口观察所属的桌面任务已结束。", reason="desktop_lease_changed")
            return get_helper()

    def present_target(self, hwnd: int) -> None:
        target = window_highlight.identify(hwnd)
        with self._lock:
            if self.state != "running" or (hwnd == self._presentation_window and target == self._outline_target):
                return
            self._presentation_window = hwnd
            self._outline_target = target
        window_highlight.wake(_current_outline)

    def window_scoped_presentation(self) -> bool:
        with self._lock:
            return self.state in ACTIVE_STATES and self._presentation_window != 0


    def note_target(self, hwnd: int) -> None:
        with self._lock:
            if self.state == "running":
                self.target_window = hwnd

    # -- 转移 -------------------------------------------------------------

    def pause(self, reason: str) -> None:
        with self._lock:
            if self.state == "running":
                self.state = "paused"
                self.pause_reason = reason
            idle = self._in_flight_input == 0
        if idle:
            self.release_held_inputs()

    def resume(self) -> None:
        with self._lock:
            if self.state != "paused":
                raise GuardError(f"当前状态是 {self.state}，不能恢复")
            self.state = "running"
            self.pause_reason = ""
            self._last_inject_tick = 0
            self._last_cursor = None

    def stop(self, reason: str = "用户要求结束", *, by_user: bool = True) -> None:
        with self._lock:
            if self.state not in {"running", "paused"}:
                return  # Duplicate stop (including retries) cannot change the first outcome.
            self.pause_reason = reason
            self.stop_reason = reason
            self.stopped_by_user = by_user
            self.state = "stopping"
            idle = self._in_flight_input == 0
        self.retire_windows()
        if idle:
            self.release_held_inputs()
            with self._lock:
                self.state = "stopped"

    def fail(self, reason: str) -> None:
        with self._lock:
            if self.state in {"stopping", "stopped"}:
                return
            self.last_error = reason
            self._drain_to = "failed"
            self.state = "stopping"
            idle = self._in_flight_input == 0
        self.retire_windows()
        if idle:
            self.release_held_inputs()
            with self._lock:
                self.state = "failed"


_current: Session | None = None
_current_lock = threading.Lock()


def current() -> Session | None:
    with _current_lock:
        return _current


def _current_outline() -> window_highlight.Target | None:
    active = current()
    if active is None:
        return None
    with active._lock:
        return active._outline_target if active.state == "running" else None


def start(
    goal: str, *, max_steps: int = 40, timeout_seconds: int = 600,
    presentation: ControlPresentation = "capsule", owner_scope: str | None = None,
) -> Session:
    global _current
    with _current_lock:
        if _current is not None and _current.held_inputs.snapshot() and _current.state not in ACTIVE_STATES:
            raise GuardError("Previous input owner has unresolved releases; retry release_all for that owner.",
                             reason="unresolved_input_release")
        if _current is not None and _current.state in ACTIVE_STATES:
            raise GuardError(
                f"已有任务在跑：{_current.task_id}（{_current.goal}）。先 stop 掉它再开新的。"
            )
        session = Session(
            task_id=uuid.uuid4().hex[:12],
            goal=goal.strip() or "未命名桌面任务",
            owner_scope=owner_scope,
            presentation=presentation,
            max_steps=max(1, min(int(max_steps), 200)),
            deadline=time.monotonic() + max(30, min(int(timeout_seconds), 3600)),
        )
        _current = session
        return session


def start_realtime(goal: str, *, authority: Callable[[], bool]) -> Session:
    """Owned only by the local realtime runtime, unavailable through tool JSON."""
    global _current
    with _current_lock:
        if not authority():
            raise GuardError("实时共享已停止。", reason="realtime_authority_ended")
        if _current is not None and _current.held_inputs.snapshot() and _current.state not in ACTIVE_STATES:
            raise GuardError("Previous input owner has unresolved releases; retry release_all for that owner.",
                             reason="unresolved_input_release")
        if _current is not None and _current.state in ACTIVE_STATES:
            raise GuardError("已有另一项电脑控制任务。", reason="desktop_already_owned")
        _current = Session(task_id=uuid.uuid4().hex[:12], goal=goal.strip() or "实时操作",
                           presentation="cursor-only", max_steps=None, deadline=0,
                           _realtime_authority=authority)
        return _current


def clear() -> None:
    global _current
    with _current_lock:
        active = _current
    if active is not None:
        active.stop("Session cleared", by_user=False)
        active.release_held_inputs()
    with _current_lock:
        if _current is active:
            _current = None


def shutdown() -> None:
    """Best-effort cleanup during orderly shutdown, not a hard-kill guarantee."""
    clear()
