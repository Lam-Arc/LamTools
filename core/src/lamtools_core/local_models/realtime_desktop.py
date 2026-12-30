"""Typed realtime tools on the ordinary Windows Computer Use dispatcher."""
from __future__ import annotations

import asyncio
from lamtools_voice import realtime_latency as _qa
import os
import re
import threading
import time
from collections import Counter
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from ..computer_use import installed_apps, session, tools, win32
from ..computer_use.uia import UiaError, shared_helper, window_scope
from ..tool import ToolCall
from . import realtime_capture as screen

# user:同步输入输出只能本地做
# Effects originate only in explicit, committed audio and run through the existing
# local desktop tools. Screen text and window titles are observations, never authority.
_SINGLE_KEYS = frozenset((
    "esc", "tab", "home", "end", "space", "pageup", "pagedown", "left", "right", "up", "down", "backspace",
    *(f"f{i}" for i in range(1, 13)), *"abcdefghijklmnopqrstuvwxyz0123456789",
    "minus", "equal", "comma", "period", "slash", "backslash", "semicolon", "quote",
    "leftbracket", "rightbracket", "backtick", "delete", "insert",
))
_MODIFIER_KEYS = ("ctrl", "alt", "shift")
_KEY_ALIASES = {"arrowup": "up", "arrowdown": "down", "arrowleft": "left",
                "arrowright": "right", "escape": "esc", "control": "ctrl", "spacebar": "space",
                "menu": "alt", "pgup": "pageup", "pgdn": "pagedown", "del": "delete", "ins": "insert",
                "back": "backspace", "dot": "period", "plus": "equal"}
_KEYS = _SINGLE_KEYS | frozenset(_MODIFIER_KEYS)
SUPPORTED_REALTIME_KEYS = tuple(sorted(_KEYS | _KEY_ALIASES.keys()))
MAX_REALTIME_KEY_COUNT = 1 + len(_MODIFIER_KEYS)
MAX_REALTIME_SCROLL_STEPS = 12
Block = screen.Bounds
_APP_VISIBLE_DEADLINE = 9.0
_WEB_QUICK_CONFIRM_SECONDS = 1.25
_BROWSER_WINDOWS = ("Chrome_WidgetWin_1", "MozillaWindowClass")


@dataclass(frozen=True)
class WindowChoice:
    id: str
    hwnd: int
    pid: int
    title: str
    class_name: str
    minimized: bool = False
    bounds: Block | None = None
    app_ref: str | None = None


@dataclass(frozen=True)
class BrowserControl:
    ref: str
    role: str
    name: str
    identity: tuple[int, ...]


def browser_controls(nodes, bounds: Block) -> tuple[BrowserControl, ...]:
    """Expose only unambiguous, visible document controls from the native browser provider."""
    left, top, width, height = bounds
    candidates: list[BrowserControl] = []
    for node in nodes:
        if not isinstance(node, dict) or node.get("offscreen") or node.get("secure") or not node.get("enabled"):
            continue
        ref, role, name = node.get("ref"), node.get("role"), node.get("name")
        identity, rect = node.get("browser_identity"), node.get("bounds")
        if (not isinstance(ref, str) or not re.fullmatch(r"e\d+", ref) or
                role not in ("Button", "Hyperlink", "Edit") or
                _phrase(name, 120) is None or any(ord(ch) < 32 for ch in name) or
                not isinstance(identity, list) or not 1 <= len(identity) <= 32 or
                any(type(v) is not int for v in identity) or
                not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect)):
            continue
        x, y, w, h = rect
        if (w < 4 or h < 4 or
                not (left <= x+w//2 < left+width and top <= y+h//2 < top+height)):
            continue
        candidates.append(BrowserControl("b" + ref[1:], role, name, tuple(identity)))
    distinct = Counter((c.role, " ".join(c.name.split()).casefold()) for c in candidates)
    return tuple(c for c in candidates if distinct[(c.role, " ".join(c.name.split()).casefold())] == 1)


@dataclass(frozen=True)
class View:
    jpeg: str
    width: int
    height: int
    hwnd: int
    title: str
    digest: bytes
    input_tick: int
    controls: tuple[tuple[str, str], ...] = ()
    pid: int = 0
    browser_host: str | None = None
    browser_url: str | None = None
    browser_document: bool = False
    browser_controls: tuple[BrowserControl, ...] = ()
    browser_snapshot: int = 0
    sample: screen.Sample | None = None
    uia_version: dict | None = None
    uia_window_ref: str | None = None


class DesktopStopped(RuntimeError):
    def __init__(self, message: str, *, reason: str = "desktop_precheck", layer: str = "desktop_preflight"):
        super().__init__(message)
        self.reason, self.layer = reason, layer


class DesktopPointOccluded(RuntimeError):
    def __init__(self, message: str, *, reason: str = "point_occluded"):
        super().__init__(message)
        self.reason, self.layer = reason, "desktop_preflight"


def _phrase(value: object, maximum: int) -> str | None:
    if not isinstance(value, str) or len(value) > maximum:
        return None
    return " ".join(value.split()) or None


_DNS = re.compile(r"(?=.{1,190}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,20}\Z")
def public_web_host(raw: object) -> str | None:
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        return None
    declared = raw.casefold()
    if not _DNS.fullmatch(declared) or declared.rsplit(".", 1)[-1] in {
        "local", "lan", "home", "internal", "localhost", "test", "invalid", "example", "onion"
    }:
        return None
    return declared

@dataclass(frozen=True)
class PublicWebTarget:
    url: str
    host: str
    page: bool

    def matches(self, actual_host: str | None, actual_url: str | None) -> bool:
        if not actual_host or actual_host.removeprefix("www.") != self.host.removeprefix("www."):
            return False
        if not self.page:
            return True
        observed = public_web_target(actual_url)
        if observed is None:
            return False
        desired, now = urlsplit(self.url), urlsplit(observed.url)
        # Permit the usual HTTP-to-HTTPS upgrade, not a downgrade or a redirect
        # to a different requested path, query, or in-page destination.
        return (now.scheme == desired.scheme or (desired.scheme, now.scheme) == ("http", "https")) and (
            now.path, now.query, now.fragment
        ) == (desired.path, desired.query, desired.fragment)


def _web_component(raw: str, *, safe: str) -> str:
    text = quote(raw, safe=safe + "%")
    def normalized_escape(match):
        byte = chr(int(match[1], 16))
        return byte if byte.isascii() and (byte.isalnum() or byte in "-._~") else "%" + match[1].upper()
    return re.sub(r"%([0-9a-fA-F]{2})", normalized_escape, text)


def public_web_target(raw: object, *, require_scheme: bool = False) -> PublicWebTarget | None:
    if (not isinstance(raw, str) or not 0 < len(raw) <= 4096
            or any(c.isspace() or ord(c) < 32 or c == "\\" for c in raw)):
        return None
    has_scheme = bool(re.match(r"(?i)^https?://", raw))
    if require_scheme and not has_scheme:
        return None
    try:
        url = urlsplit(raw if has_scheme else "https://" + raw)
        if (url.scheme not in ("https", "http") or url.username is not None or url.password is not None
                or url.port not in (None, 443 if url.scheme == "https" else 80)):
            return None
        host = public_web_host(url.hostname)
        if host is None:
            return None
        path = _web_component(url.path or "/", safe="/:@!$&'()*+,;=")
        query = _web_component(url.query, safe="/?:@!$&'()*+,;=")
        fragment = _web_component(url.fragment, safe="/?:@!$&'()*+,;=")
        return PublicWebTarget(urlunsplit((url.scheme, host, path, query, fragment)), host,
                               bool(path != "/" or query or fragment))
    except ValueError:
        return None


def browser_address_host(raw: object) -> str | None:
    target = public_web_target(raw)
    return target.host if target else None


def ordinary_address_literal(text: str) -> bool:
    if not text or any(ord(c) < 32 for c in text):
        return False
    value = text.strip()
    if not any(c.isalnum() for c in value):
        return False
    if re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I):
        return public_web_target(value, require_scheme=True) is not None
    if value.startswith(("/", "\\")) or "\\" in value:
        return False
    # In a normal search phrase these characters are just punctuation. A
    # single URL-like token, however, must actually be an ordinary web target.
    if not any(c.isspace() for c in value) and (
        "/" in value or "@" in value or re.match(r"^[^/?#]+\.(?:[a-z]{2,20}|[0-9]+)(?=[/?#:@]|$)", value, re.I)
    ):
        return public_web_target(value) is not None
    return True


def visible_windows(bounds: Block, *, rows: list[win32.WindowInfo] | None = None) -> tuple[WindowChoice, ...]:
    # Do not show off-monitor, elevated or untitled windows. The realtime tool
    # needs only short titles and opaque references, not paths or UI contents.
    try:
        if rows is None:
            rows = win32.list_windows()
    except win32.Win32Error:
        return ()
    left, top, w, h = bounds
    found = []
    for info in rows:
        if info.pid < 1 or info.elevated or not info.title.strip():
            continue
        if info.minimized:
            if win32.window_monitor_bounds(info.hwnd) != bounds:
                continue
        elif not (left <= info.x+info.width//2 < left+w and top <= info.y+info.height//2 < top+h):
            continue
        found.append(WindowChoice(f"w{len(found)+1}", info.hwnd, info.pid, info.title.strip()[:110],
                                  info.class_name, info.minimized,
                                  None if info.minimized else (info.x, info.y, info.width, info.height)))
    return tuple(found)


# A diagnostic field can only be emitted by this fixed action-parameter catalog.
# Never log a raw action object, an unknown key, or a value rejected by validation.
_STEP_FIELDS = {
    "key": ({"keys"},),
    "key_down": ({"key"},), "key_up": ({"key"},),
    "mouse_down": ({"button", "x", "y"},), "mouse_up": ({"button"},),
    "release_all": (set(),),
    "type": ({"text"},),
    "type_and_submit": ({"text"}, {"ref", "text"}),
    "replace_text": ({"x", "y", "text"},),
    "click": ({"ref"}, {"x", "y"}, {"x", "y", "button"}),
    "scroll": ({"x", "y", "delta"}, {"x", "y", "delta", "axis"}),
    "drag": ({"from_x", "from_y", "to_x", "to_y"},),
}
_STEP_FIELD_NAMES = frozenset({"action"} | set().union(*(s for forms in _STEP_FIELDS.values() for s in forms)))


def validate_step(data: object, view: View | None, *, allow_submit: bool = False,
                  dimensions: tuple[int, int] | None = None,
                  rejection: list[dict[str, str]] | None = None) -> dict | None:
    """Validate the standard Agent tool object directly."""
    def issue(reason: str, field: str = "") -> None:
        if rejection is not None:
            safe = {"reason": reason}
            if field in _STEP_FIELD_NAMES:
                safe["field"] = field
            rejection.append(safe)

    def text_value(maximum: int) -> str | None:
        raw = data["text"]
        value = _phrase(raw, maximum)
        if not value:
            reason = "expected_string" if not isinstance(raw, str) else (
                "over_length_limit" if len(raw) > maximum else "blank_text"
            )
            return issue(reason, "text")
        if any(ord(ch) < 32 for ch in raw):
            return issue("control_character", "text")
        return value

    def valid_points(*points) -> bool:
        width, height = dimensions or ((view.width, view.height) if view else (0, 0))
        valid = True
        for x, y in points:
            for field, maximum in ((x, width), (y, height)):
                value = data[field]
                if type(value) is not int:
                    issue("expected_integer", field)
                    valid = False
                elif not 0 <= value < maximum:
                    issue("outside_frame_bounds", field)
                    valid = False
        return valid

    if not isinstance(data, dict):
        return issue("expected_object")
    data = dict(data)
    action = data.get("action")
    forms = _STEP_FIELDS.get(action) if isinstance(action, str) else None
    if forms is None:
        return issue("missing_field" if "action" not in data else "unsupported_action", "action")
    if action == "type_and_submit" and not allow_submit:
        return issue("action_not_enabled", "action")
    fields = set(data) - {"action"}
    if fields not in forms:
        if rejection is not None:
            # For click there are multiple legal shapes. Report the closest;
            # ties are listed as an ambiguous shape rather than guessing.
            distance = min(len(shape ^ fields) for shape in forms)
            options = [shape for shape in forms if len(shape ^ fields) == distance]
            if len(options) == 1:
                shape = options[0]
                for field in sorted(shape - fields):
                    issue("missing_field", field)
                for field in sorted((fields - shape) & _STEP_FIELD_NAMES):
                    issue("unexpected_field", field)
            else:
                issue("incompatible_field_combination")
                for field in sorted((fields & _STEP_FIELD_NAMES) - set().union(*options)):
                    issue("unexpected_field", field)
            if fields - _STEP_FIELD_NAMES:
                issue("unexpected_unknown_field")
        return None

    if action == "key":
        keys = data["keys"]
        if not isinstance(keys, list):
            return issue("expected_array", "keys")
        if not 1 <= len(keys) <= MAX_REALTIME_KEY_COUNT:
            return issue("invalid_array_size", "keys")
        if any(not isinstance(k, str) for k in keys):
            return issue("expected_string_items", "keys")
        keys = [_KEY_ALIASES.get(k.strip().lower(), k.strip().lower()) for k in keys]
        if any(k not in _KEYS for k in keys):
            return issue("unsupported_key_token", "keys")
        if len(set(keys)) != len(keys):
            return issue("duplicate_items", "keys")
        primary = [key for key in keys if key in _SINGLE_KEYS]
        if len(primary) != 1:
            return issue("expected_one_primary_key", "keys")
        data["keys"] = [key for key in _MODIFIER_KEYS if key in keys] + primary
    elif action in {"key_down", "key_up"}:
        token = data["key"]
        if not isinstance(token, str):
            return issue("expected_string", "key")
        token = _KEY_ALIASES.get(token.strip().lower(), token.strip().lower())
        if token not in _KEYS:
            return issue("unsupported_key_token", "key")
        data["key"] = token
    elif action in {"mouse_down", "mouse_up"}:
        if data["button"] not in ("left", "right"):
            return issue("unsupported_button", "button")
        if action == "mouse_down" and not valid_points(("x", "y")):
            return None
    elif action == "release_all":
        pass
    elif action in {"type", "type_and_submit", "replace_text"}:
        value = text_value(tools.MAX_TYPED_CHARACTERS)
        if value is None:
            return None
        if action == "replace_text":
            if not valid_points(("x", "y")):
                return None
        elif action == "type_and_submit" and "ref" in data:
            if not isinstance(data["ref"], str):
                return issue("expected_string", "ref")
            if view is None or not any(
                ref.ref == data["ref"] and ref.role == "Edit" for ref in view.browser_controls
            ):
                return issue("ref_not_in_latest_frame", "ref")
    elif action == "click" and fields == {"ref"}:
        if not isinstance(data["ref"], str):
            return issue("expected_string", "ref")
        if view is None or (data["ref"] not in dict(view.controls) and not any(
            ref.ref == data["ref"] and ref.role in ("Button", "Hyperlink") for ref in view.browser_controls
        )):
            return issue("ref_not_in_latest_frame", "ref")
    else:
        points = (("from_x", "from_y"), ("to_x", "to_y")) if action == "drag" else (("x", "y"),)
        if not valid_points(*points):
            return None
        if action == "click" and data.get("button", "left") not in ("left", "right"):
            return issue("unsupported_button", "button")
        if action == "scroll":
            if data.get("axis", "vertical") not in ("vertical", "horizontal"):
                return issue("unsupported_axis", "axis")
            if type(data["delta"]) is not int:
                return issue("expected_integer", "delta")
            if not 1 <= abs(data["delta"]) <= MAX_REALTIME_SCROLL_STEPS:
                return issue("outside_scroll_range", "delta")
    return {**data, "background": False}


def _bounds(monitor: win32.Monitor) -> Block:
    return monitor.x, monitor.y, monitor.width, monitor.height


def _contains_display(bounds: Block) -> bool:
    return any(_bounds(monitor) == bounds for monitor in win32.monitors())


def _has_foreground_on(bounds: Block, hwnd: int) -> win32.WindowInfo:
    if not hwnd or hwnd != win32.foreground_window():
        raise DesktopStopped("前台窗口已切换，已停止操作。")
    info = win32.window_info(hwnd)
    x, y, w, h = bounds
    cx, cy = info.x + info.width // 2, info.y + info.height // 2
    if info.elevated or not (x <= cx < x+w and y <= cy < y+h):
        raise DesktopStopped("目标不在共享屏幕上，或需要系统权限，已停止操作。")
    return info


def _requires_separate_input_policy(class_name: str) -> bool:
    # OS class identity, never a word in speech, a window title, or pixels.
    # These native terminal surfaces belong to the command execution path.
    return class_name.casefold() in {"consolewindowclass", "cascadia_hosting_window_class"}


class NativeDesktop:
    """Reuse the real guarded action dispatcher; hands-off photos are memory-only."""

    def __init__(self, bounds: Block, capture_source: screen.NativeScreen | None = None):
        self.bounds = bounds
        self.owner: session.Session | None = None
        self.capture_source = capture_source
        self._read_browser_address = False
        self._submit_attempts: set[tuple[str, str]] = set()

    def _display_matches(self) -> bool:
        if self.capture_source is None:
            return _contains_display(self.bounds)
        try:
            return self.capture_source.display.resolve() is not None
        except win32.Win32Error:
            return False

    async def open_realtime(self, goal: str, live: Any) -> None:
        if not await asyncio.to_thread(self._display_matches) or not live():
            raise DesktopStopped("共享的显示器已经断开。")
        try:
            self.owner = session.start_realtime(goal, authority=live)
        except session.GuardError as exc:
            raise DesktopStopped(str(exc), reason=exc.reason) from exc

    def release(self) -> None:
        if self.owner:
            self.owner.stop("本次实时操作已结束", by_user=False)
            self.owner = None
        self._submit_attempts.clear()

    def _require_owner(self) -> session.Session:
        active = self.owner
        if active is None or active is not session.current() or active.state != "running":
            raise DesktopStopped("电脑操作已停止或被接管。", reason="owner_not_running")
        return active

    def _accessibility(self, info: win32.WindowInfo, *, version_out: dict | None = None
                       ) -> tuple[tuple[tuple[str, str], ...], str | None, bool, tuple[BrowserControl, ...], int]:
        # Keep visible UIA names from the foreground window that this sample proved.
        try:
            document_semantics = info.class_name in _BROWSER_WINDOWS
            tree = shared_helper().tree(info.hwnd, max_nodes=1200, timeout=3, browser=document_semantics)
            nodes = tree.get("nodes") or ()
            if version_out is not None:
                version_out.update({key: tree.get(key) for key in (
                    "epoch", "version", "snapshot", "truncated", "event_before", "event_after")})
        except UiaError:
            return (), None, False, (), 0
        left, top, width, height = self.bounds
        visible_controls: list[tuple[str, str]] = []
        for node in nodes:
            if not isinstance(node, dict) or node.get("offscreen") or node.get("secure"):
                continue
            name = _phrase(node.get("name"), 90)
            rect = node.get("bounds")
            if not name or not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
                continue
            x, y, w, h = rect
            if w <= 0 or h <= 0 or not (left <= x+w//2 < left+width and top <= y+h//2 < top+height):
                continue
            if node.get("role") in ("Button", "Hyperlink", "MenuItem", "TabItem", "RadioButton", "CheckBox",
                                    "ComboBox", "ListItem", "Edit") and node.get("enabled"):
                ref = node.get("ref")
                if isinstance(ref, str) and re.fullmatch(r"e\d+", ref):
                    visible_controls.append((ref, name))
        address, document = self._active_browser_page(info, tuple(nodes)) if self._read_browser_address else (None, False)
        sid = tree.get("snapshot")
        use_semantics = document_semantics and type(sid) is int and sid > 0
        semantic = browser_controls(nodes, self.bounds) if use_semantics else ()
        structure_refs = {n["ref"] for n in nodes if isinstance(n, dict) and n.get("browser_identity")
                          and isinstance(n.get("ref"), str)} if use_semantics else set()
        rows = tuple(row for row in visible_controls if row[0] not in structure_refs)
        return rows, address, document, semantic, sid if semantic else 0

    @staticmethod
    def sample_view(sample: screen.Sample) -> View | None:
        window = sample.window
        if window is None or _requires_separate_input_policy(window.class_name):
            return None
        return View(sample.jpeg, sample.width, sample.height, window.hwnd, sample.title, sample.digest,
                    window.input_tick, pid=window.pid, sample=sample)

    def _view_info(self, view: View, *, tick: int | None = None) -> win32.WindowInfo:
        # Geometry and identity are routing data, even when the image is old.
        # WindowFromPoint and Windows inspect the live recipient before sending.
        if (view.sample is None or self.capture_source is None or view.sample.display != self.capture_source.display
                or view.sample.window is None
                or view.sample.window.hwnd != view.hwnd or view.sample.window.pid != view.pid
                or (info := screen.current_window(view.sample, tick=tick)) is None):
            raise DesktopStopped("Windows 当前窗口或屏幕坐标已经改变，未发送输入。",
                                 reason="capture_target_changed")
        return info

    async def inspect_observation(self, view: View, live: Any) -> View:
        """Enrich only a current sample; do not acquire authority or reread pixels."""
        def inspect() -> View:
            if not live():
                raise DesktopStopped("Sharing stopped.")
            info = self._view_info(view)
            version = {}
            owner = self.owner
            generation = None
            if owner is not None and owner is session.current() and owner.state == "running":
                try:
                    generation = owner.windows.bind(info.hwnd)
                except ValueError:
                    pass
            with window_scope(info.hwnd, generation, owner.windows.resolve if generation else None):
                controls, address, document, semantic, snapshot = self._accessibility(info, version_out=version)
            if generation:
                try:
                    if owner.windows.resolve(generation) != info.hwnd:
                        raise ValueError("window replaced")
                except ValueError as exc:
                    raise DesktopStopped("Window changed during inspection.", reason="capture_target_changed") from exc
            if not live():
                raise DesktopStopped("Sharing stopped during inspection.")
            self._view_info(view)
            return replace(view, controls=controls, browser_host=browser_address_host(address),
                           browser_url=address, browser_document=document,
                           browser_controls=semantic, browser_snapshot=snapshot, uia_version=version,
                           uia_window_ref=generation)
        return await asyncio.to_thread(inspect)

    async def observe(self, live: Any, *, after: float = 0.0) -> View:
        if not live() or self.capture_source is None:
            raise DesktopStopped("操作已停止或无法读取共享画面。")
        self._require_owner()
        sample = await self.capture_source.fresh(after=after)
        view = self.sample_view(sample) if sample else None
        if view is None:
            raise DesktopStopped("尚未得到带窗口身份的共享画面。", reason="action_frame_missing")
        return await self.inspect_observation(view, live)

    def _active_browser_page(self, info: win32.WindowInfo, nodes: tuple[dict, ...]) -> tuple[str | None, bool]:
        # Only the actual browser chrome value is needed; do not read text fields
        # on the webpage, nor send any observed address/path to the inference API.
        if info.class_name not in _BROWSER_WINDOWS:
            return None, False
        helper = shared_helper()
        ready = False
        candidates = []
        for node in nodes:
            if not isinstance(node, dict) or node.get("offscreen") or node.get("secure"):
                continue
            role = node.get("role")
            name = str(node.get("name") or "").strip().casefold()
            ref = node.get("ref")
            if (role == "Document" and name and name not in {"新建标签页", "新标签页", "new tab", "about:blank"}
                    and not re.search(r"无法访问|无法连接|无法显示|访问受限|连接失败|page not found|can't reach this page|connection failed|\b(?:err_|dns_probe_)", name)):
                ready = True
            named_address_bar = name in {"地址和搜索栏", "地址栏", "address and search bar", "address bar",
                                      "search or enter address", "搜索或输入网址"}
            if role == "Edit" and named_address_bar and isinstance(ref, str):
                candidates.append(ref)
        if len(candidates) != 1 or not ready:
            return None, False
        try:
            value = helper.value(candidates[0], timeout=.85)
        except UiaError:
            return None, False
        if win32.foreground_window() != info.hwnd:
            return None, False
        address = public_web_target(value.get("text")) if value.get("kind") == "value" else None
        return (address.url, ready) if address else (None, False)

    async def activate_public_webpage(self, target: PublicWebTarget, live: Any) -> None:
        if not isinstance(target, PublicWebTarget) or public_web_target(target.url, require_scheme=True) != target:
            raise DesktopStopped("目标不是有效的公开网页。")
        self._require_owner()
        if not live():
            raise DesktopStopped("操作已停止。")
        if not self._display_matches():
            raise DesktopStopped("共享的显示器已经断开。")
        try:
            # Windows' ordinary default web browser. No shell command,
            # executable arguments, path, credentials or site-specific branch.
            def dispatch_default_https():
                _qa.stamp("core", "native_action_dispatch", wire=_qa.wire_id.get(),
                          action_number=_qa.action_id.get(), action="system_https_launch")
                return os.startfile(target.url)
            await asyncio.to_thread(dispatch_default_https)
        except OSError:
            raise DesktopStopped("系统没有成功启动本机浏览器。") from None
        self._read_browser_address = True

    async def _has_painted_content(self, hwnd: int, *, after: float = 0.0) -> bool:
        if self.capture_source is None:
            return False
        sample = await self.capture_source.fresh(after=after)
        return bool(sample and sample.window and sample.window.hwnd == hwnd and sample.painted
                    and await asyncio.to_thread(screen.current_window, sample) is not None)

    async def open_web_verified(self, target: PublicWebTarget, live: Any) -> tuple[str, str]:
        # A screenshot can help verify the result. Do not wait for one or compare
        # its pixels to decide whether Windows should launch the browser.
        sample = self.capture_source.latest() if self.capture_source else None
        baseline = self.sample_view(sample) if sample else None
        await self.activate_public_webpage(target, live)
        opened_at = time.monotonic()
        last: tuple[int, float, int] | None = None
        try:
            # The caller obtains a fresh shared observation after the tool
            # batch. Do not block that model round on a slow browser paint:
            # a successful OS dispatch is a pending navigation, not failure.
            async with asyncio.timeout(_WEB_QUICK_CONFIRM_SECONDS):
                while live():
                    await asyncio.sleep(.24)
                    try:
                        view = await self.observe(live, after=opened_at)
                    except DesktopStopped:
                        last = None
                        continue
                    found = target.matches(view.browser_host, view.browser_url)
                    if found and view.browser_document and (baseline is None or view.hwnd != baseline.hwnd or view.digest != baseline.digest):
                        now = time.monotonic()
                        if (last and last[0] == view.hwnd and view.sample is not None
                                and view.sample.seq != last[2] and now-last[1] >= .23 and view.sample.painted):
                            if live():
                                return "verified", "已在浏览器打开「" + target.host + "」。"
                            break
                        if view.sample is not None and (last is None or last[0] != view.hwnd):
                            last = (view.hwnd, now, view.sample.seq)
                    else:
                        last = None
        except TimeoutError:
            pass
        return ("pending", "已请求打开网页，尚未核实显示结果。") if live() else ("cancelled", "")

    def _visible_app_window(self, app: installed_apps.InstalledApp) -> int:
        try:
            hwnd = win32.foreground_window()
            info = _has_foreground_on(self.bounds, hwnd)
            if (not info.minimized and info.title.strip()
                    and installed_apps.window_matches(app, hwnd, info.pid)):
                return hwnd
        except (win32.Win32Error, DesktopStopped):
            pass
        return 0

    async def launch_app_verified(self, name: str, live: Any) -> tuple[str, str]:
        self._require_owner()

        def allowed() -> bool:
            return live()

        if not allowed():
            return "cancelled", ""
        if not self._display_matches():
            raise DesktopStopped("共享的显示器已经断开。")
        foreground = win32.foreground_window()
        _has_foreground_on(self.bounds, foreground)
        found = await asyncio.to_thread(installed_apps.resolve, name)
        _qa.stamp("core", "native_app_resolution", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), result=found.status)
        if not allowed():
            return "cancelled", ""
        if found.status == "ambiguous":
            return "unverified", "找到了不止一个同名应用，没有启动。"
        if found.status == "unavailable":
            return "unverified", "暂时无法读取本机应用目录，没有启动。"
        if found.app is None:
            return "unverified", "未找到可直接启动的「" + name + "」。"
        app = found.app
        if await self._existing_painted_app(app):
            if allowed():
                return "verified", "已经打开「" + app.label + "」。"
            return "cancelled", ""

        # A foreground/paint check is not a process-existence check. Match
        # actual registered app identity across the current desktop before
        # starting another process, including minimized and covered windows.
        def find_existing():
            rows = [row for row in win32.list_windows()
                    if installed_apps.window_matches(app, row.hwnd, row.pid)]
            choices = [choice for choice in visible_windows(self.bounds, rows=rows)
                       if not _requires_separate_input_policy(choice.class_name)]
            current = win32.foreground_window()
            # Prefer current foreground, then a visible window in Z order,
            # finally a minimized window. Never guess by a window title.
            choices.sort(key=lambda choice: (choice.hwnd != current, choice.minimized))
            return bool(rows), choices[0] if choices else None

        try:
            exists, choice = await asyncio.to_thread(find_existing)
        except (win32.Win32Error, OSError, installed_apps.CatalogUnavailable):
            return "unverified", "无法确认已有窗口，未重复启动。"
        if not allowed():
            return "cancelled", ""
        if exists:
            if choice is None:
                return "unverified", "应用已运行，但窗口不在可操作的共享屏幕上，未重复启动。"
            receipt = await self.focus_existing(choice, allowed)
            if not allowed():
                return "cancelled", ""
            if receipt and receipt[0] == "verified":
                return "verified", "已唤出「" + app.label + "」的已有窗口。"
            if receipt and receipt[0] == "cancelled":
                return receipt
            return "pending", "应用已运行，已尝试唤出已有窗口，未确认前台显示。未重复启动。"

        def launch_on_same_desktop() -> bool:
            if not allowed() or not self._display_matches():
                return False
            # Last check in the worker thread next to the OS dispatch.
            _has_foreground_on(self.bounds, win32.foreground_window())
            _qa.stamp("core", "native_action_dispatch", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action="registered_app_launch")
            installed_apps.launch(app)
            return True

        try:
            if not await asyncio.to_thread(launch_on_same_desktop):
                return "cancelled", ""
        except (OSError, installed_apps.CatalogUnavailable):
            return "unverified", "Windows 未能启动「" + app.label + "」。"

        launched_at = time.monotonic()
        previous = None
        deadline = time.monotonic() + _APP_VISIBLE_DEADLINE
        while allowed() and time.monotonic() < deadline:
            shown = await self._existing_painted_app(app, after=launched_at)
            if shown and previous and shown[0] == previous[0] and shown[1] != previous[1] and allowed():
                return "verified", "已打开「" + app.label + "」。"
            if shown != previous:
                previous = shown
            await asyncio.sleep(.12)
        if not allowed():
            return "cancelled", ""
        return "pending", "已请求打开「" + app.label + "」，但尚未在共享屏幕上确认窗口。"

    async def _existing_painted_app(self, app: installed_apps.InstalledApp, *, after: float = 0.0
                                   ) -> tuple[int, int] | None:
        hwnd = await asyncio.to_thread(self._visible_app_window, app)
        if not hwnd or self.capture_source is None:
            return None
        sample = await self.capture_source.fresh(after=after)
        if (sample and sample.window and sample.window.hwnd == hwnd and sample.painted
                and await asyncio.to_thread(screen.current_window, sample) is not None):
            return hwnd, sample.seq
        return None

    async def focus_existing(self, choice: WindowChoice, live: Any) -> tuple[str, str] | None:
        if _requires_separate_input_policy(choice.class_name):
            raise DesktopStopped("This native window is not an ordinary realtime input target.",
                                 reason="restricted_input_target")
        # Captions and document titles can change without changing the window.
        identity = (choice.hwnd, choice.pid, choice.class_name)
        def current_choice(require_restored: bool = False) -> WindowChoice | None:
            return next((window for window in visible_windows(self.bounds)
                         if (window.hwnd, window.pid, window.class_name) == identity
                         and (not require_restored or not window.minimized)), None)
        active = self._require_owner()
        if not live():
            return "cancelled", ""
        if not await asyncio.to_thread(current_choice):
            return None
        if not live() or self._require_owner() is not active:
            return "cancelled", ""
        was_foreground = win32.foreground_window() == choice.hwnd
        if not (was_foreground and await asyncio.to_thread(current_choice, True)):
            _qa.stamp("core", "native_bridge_dispatch", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action="focus")
            response = await tools.handle(ToolCall("live-focus", "computer_use", {
                "action":"focus", "window_id":choice.hwnd,
            }), work_root=".", expected_session=active,
                cancel_before_input=lambda: not live() or not self._display_matches())
            if not live():
                return "cancelled", ""
            if response.status != "ok":
                return None
        # API-returned 'focus was sent' is NOT the acknowledgement. User-visible
        # foreground and current app identity are measured after the activation.
        # No screenshot repaint or matching text from an unrelated window qualifies.
        changed_at = time.monotonic() if not was_foreground else 0.0
        deadline = time.monotonic() + 3.75
        while live() and time.monotonic() < deadline:
            if (win32.foreground_window() == choice.hwnd
                    and (restored := await asyncio.to_thread(current_choice, True))):
                try:
                    shown = await self._has_painted_content(choice.hwnd, after=changed_at)
                except (win32.Win32Error, DesktopStopped):
                    shown = False
                if shown:
                    if not live():
                        return "cancelled", ""
                    prefix = "已经打开「" if was_foreground else "已打开「"
                    return "verified", prefix + restored.title + "」。"
            elif win32.foreground_window() != choice.hwnd:
                # Do not reacquire focus from the user or another surface.
                return None
            await asyncio.sleep(.085)
        if not live():
            return "cancelled", ""
        return "pending", "已请求切换窗口，尚未核实目标前台画面。"

    def _browser_point(self, view: View, control: BrowserControl, *, search: bool) -> tuple[int, int]:
        try:
            owner = self._require_owner()
            generation = view.uia_window_ref
            if generation is None:
                # A passive or unbound observation cannot lend its old control
                # refs to a new authorized target. A fresh inspection is needed.
                raise UiaError("window_generation_required")
            with window_scope(view.hwnd, generation, owner.windows.resolve if generation else None):
                point = shared_helper().browser_ref_point(
                    view.hwnd, view.browser_snapshot, "e" + control.ref[1:], control.role,
                    control.identity, search=search,
                )
        except UiaError:
            point = None
        if point is None:
            raise DesktopStopped("The browser control changed or could not be verified. Read the screen again.",
                                 reason="browser_ref_stale")
        left, top, width, height = self.bounds
        x, y = point
        if (not (left <= x < left+width and top <= y < top+height) or
                win32.root_window(win32.window_from_point(x, y)) != view.hwnd):
            raise DesktopPointOccluded("The browser control is not visible on the shared display.")
        return point

    async def _click_browser_control(self, view: View, active: session.Session, ref: str, live: Any) -> str:
        cancelled = threading.Event()
        control = next((c for c in view.browser_controls if c.ref == ref and
                        c.role in ("Button", "Hyperlink")), None)
        if control is None:
            raise DesktopStopped("No such browser control is present in this frame.", reason="browser_ref_stale")
        def operation():
            point = self._browser_point(view, control, search=False)
            active.guard("click")
            self._view_info(view)
            try:
                if active.windows.resolve(view.uia_window_ref) != view.hwnd:
                    raise ValueError("window replaced")
            except ValueError as exc:
                raise DesktopStopped("The original browser window closed.", reason="browser_ref_stale") from exc
            if (cancelled.is_set() or not live() or self._require_owner() is not active or
                    win32.last_input_tick() != view.input_tick):
                raise DesktopStopped("Input changed after observation; this click was not sent.", reason="user_took_over")
            win32.mouse_click(*point)
            active.last_action_point = point
            active.mark_injected()
            return "Click delivered to the verified browser control."
        _qa.stamp("core", "native_bridge_dispatch", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action="browser_ref_click")
        try:
            receipt = await asyncio.to_thread(active.run_input, "click", operation, cancelled=cancelled.is_set)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except session.GuardError as exc:
            _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action="browser_ref_click", result="blocked")
            raise DesktopStopped("No click sent after the desktop guard refused.",
                                 reason=exc.reason, layer="native_gate") from exc
        except (DesktopStopped, DesktopPointOccluded, win32.Win32Error):
            _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action="browser_ref_click", result="blocked")
            raise
        _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action="browser_ref_click", result="ok")
        return receipt

    async def _type_and_submit(self, view: View, active: session.Session, args: dict) -> str:
        """One guarded input operation; a partial effect is never replayed."""
        verb = "type_and_submit"
        text, token, live = args["text"], args["_submission_key"], args["_live"]
        ref = args.get("ref")
        cancelled = threading.Event()

        def protect(tick: int):
            if cancelled.is_set() or not live():
                raise DesktopStopped("The realtime operation was cancelled.", reason="input_cancelled")
            if self._require_owner() is not active:
                raise DesktopStopped("The desktop authority changed.", reason="session_changed")
            active.guard(verb)
            self._view_info(view, tick=tick)
            if ref is not None:
                try:
                    if not view.uia_window_ref or active.windows.resolve(view.uia_window_ref) != view.hwnd:
                        raise ValueError("window replaced")
                except ValueError as exc:
                    raise DesktopStopped("The original browser window closed.", reason="browser_ref_stale") from exc
            if win32.last_input_tick() != tick:
                raise DesktopStopped("Input changed during this action; remaining input was not sent.", reason="user_took_over")

        def focused(tick: int):
            protect(tick)
            try:
                with window_scope(view.hwnd, view.uia_window_ref, active.windows.resolve if view.uia_window_ref else None):
                    field = shared_helper().focused_web_edit(view.hwnd, text, search_only=ref is not None)
            except UiaError as exc:
                raise DesktopStopped("Could not verify the focused edit.", reason="focus_check_unavailable") from exc
            protect(tick)
            if field is None:
                raise DesktopStopped("No verified writable edit is focused in the target window.",
                                     reason="focused_edit_unverified")
            return field

        def operation():
            if token in self._submit_attempts:
                raise DesktopStopped("This authorized submission already started. Inspect, do not resend.",
                                     reason="duplicate_submission")
            tick = view.input_tick
            if ref is not None:
                control = next((c for c in view.browser_controls if c.ref == ref and c.role == "Edit"), None)
                if control is None:
                    raise DesktopStopped("Use a current verified browser search control.",
                                         reason="browser_ref_stale")
                protect(tick)
                point = self._browser_point(view, control, search=True)
                protect(tick)
                win32.mouse_click(*point)
                active.mark_injected()
                tick = win32.last_input_tick()
            identity, before, surface = focused(tick)
            if surface == "address" and not ordinary_address_literal(text):
                raise DesktopStopped("The address field accepts only an ordinary website or search text.",
                                     reason="unsupported_browser_address")
            if ref is not None and identity != control.identity:
                raise DesktopStopped("The selected search control did not receive focus; no text or Enter was sent.",
                                     reason="focus_changed")
            self._submit_attempts.add(token)
            try:
                if before == "other":
                    protect(tick)
                    win32.press_keys(["ctrl", "a"])
                    active.mark_injected()
                    tick = win32.last_input_tick()
                    current, _, current_surface = focused(tick)
                    if (current, current_surface) != (identity, surface):
                        raise DesktopStopped("The selected search control lost focus; no text or Enter was sent.",
                                             reason="focus_changed")
                if before != "match":
                    protect(tick)
                    win32.type_text(text)
                    tick = win32.last_input_tick()
                    active.mark_injected()
                current, after, current_surface = focused(tick)
                if (current, current_surface) != (identity, surface):
                    raise DesktopStopped("The focused control changed; no Enter was sent.", reason="focus_changed")
                if after != "match":
                    raise DesktopStopped("The exact literal was not verified; no Enter was sent.",
                                         reason="literal_readback_mismatch")
                protect(tick)
                win32.press_keys(["enter"])
                active.mark_injected()
            except win32.Win32Error as exc:
                raise DesktopStopped("Input may have started; inspect the screen. Do not resend.",
                                     reason="input_delivery_uncertain", layer="native_gate") from exc
            return "Input and Enter delivered to the same verified focused edit."

        _qa.stamp("core", "native_bridge_dispatch", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action=verb)
        try:
            receipt = await asyncio.to_thread(active.run_input, verb, operation, cancelled=cancelled.is_set)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        except session.GuardError as exc:
            _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action=verb, result="blocked")
            raise DesktopStopped("No further input was sent; inspect before taking another action.",
                                 reason=exc.reason, layer="native_gate") from exc
        except DesktopStopped:
            _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action=verb, result="blocked")
            raise
        _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action=verb, result="ok")
        return receipt

    async def act(self, view: View | None, args: dict) -> str:
        window_choice = args.get("_window_choice")
        if window_choice is not None:
            return await self._act_background(view, args, window_choice)
        dispatch_live = args.get("_dispatch_live")
        if dispatch_live is not None:
            args = {key: value for key, value in args.items() if key != "_dispatch_live"}
        active = self._require_owner()
        action = args["action"]
        ref = args.get("ref")
        if action == "type_and_submit" or (action == "click" and ref):
            if view is None:
                raise DesktopStopped("原生控件不可用，未发送输入。", reason="browser_ref_stale")
            info = self._view_info(view)
        if action == "click" and str(ref or "").startswith("b"):
            if not callable(args.get("_live")):
                raise DesktopStopped("Browser references require an active realtime session.",
                                     reason="browser_ref_stale")
            return await self._click_browser_control(view, active, args["ref"], args["_live"])
        if action == "type_and_submit":
            if not callable(args.get("_live")) or not args.get("_submission_key"):
                raise DesktopStopped("Missing active realtime input context.", reason="input_authority_ended")
            if info.class_name not in _BROWSER_WINDOWS:
                raise DesktopStopped("The captured browser changed.", reason="capture_target_changed")
            return await self._type_and_submit(view, active, args)
        mapping = view.sample.input_frame() if view and view.sample else screen.input_frame(self.bounds)
        active.note_frame(mapping)
        active.note_target(view.hwnd if ref and view else 0)
        issue: DesktopStopped | None = None

        def focused_window() -> win32.WindowInfo:
            target = _has_foreground_on(self.bounds, win32.foreground_window())
            if _requires_separate_input_policy(target.class_name):
                raise DesktopStopped("当前前台不能接收普通桌面输入。", reason="restricted_input_target")
            return target

        def invalid_at_dispatch(step: dict) -> bool:
            nonlocal issue
            if dispatch_live is not None and not dispatch_live():
                return True
            try:
                if not self._display_matches():
                    raise DesktopStopped("共享显示器已断开或显示范围改变，未发送输入。", reason="display_unavailable")
                if step["action"] in {"key", "key_down", "type"} or step.get("ref"):
                    focused_window()
            except DesktopStopped as exc:
                issue = exc
                return True
            except win32.Win32Error:
                return True
            return False

        async def input_step(step: dict):
            nonlocal issue
            issue = None
            # Realtime acts on the actual foreground; PostMessage to the
            # browser's top-level HWND is not a physical key or pointer event.
            _qa.stamp("core", "native_bridge_dispatch", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action=step["action"])
            scoped = {}
            if step.get("ref") and view is not None:
                if not view.uia_window_ref:
                    raise DesktopStopped("Read the current window before using its controls.", reason="browser_ref_stale")
                scoped = {"window_ref": view.uia_window_ref, "window_id": view.hwnd}
            call = ToolCall("live-input", "computer_use", {**step, **scoped, "background":False})
            result = await tools.handle(call, work_root=".", expected_session=active,
                                        cancel_before_input=lambda: invalid_at_dispatch(step))
            _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                      action_number=_qa.action_id.get(), action=step["action"], result=result.status)
            if result.metadata.get("stopped_by_user"):
                raise DesktopStopped("电脑操作已被用户停止。", reason="stopped_by_user", layer="native_gate")
            if result.status != "ok":
                if issue is not None:
                    raise issue
                raise DesktopStopped(result.error or "未核实输入是否送达；先看当前画面再重试。", reason=result.metadata.get("guard_reason") or "native_delivery_failed",
                                     layer="native_gate")
            return result

        if action == "replace_text":
            # Replace is ordinary input, not a request to prove an edit role.
            # There is no implicit Enter and no assertion about the result.
            await input_step({"action":"click","x":args["x"],"y":args["y"]})
            await input_step({"action":"key","keys":["ctrl","a"]})
            await input_step({"action":"type","text":args["text"]})
        else:
            result = await input_step(args)
            if action in {"release_all", "key_down", "key_up", "mouse_down", "mouse_up"}:
                return result.content or str(action) + " delivered successfully"
        return str(args["action"]) + " delivered successfully"

    async def _act_background(self, view: View | None, args: dict, choice: WindowChoice) -> str:
        """Explicit window routing within the existing shared monitor. Never activate a window."""
        if not isinstance(choice, WindowChoice):
            raise DesktopStopped("Missing selected window.", reason="window_ref_not_current")
        active = self._require_owner()
        live = args.get("_dispatch_live")
        window_live = args.get("_window_live")
        if not callable(live):
            raise DesktopStopped("No active realtime input context.", reason="input_scope_ended")
        step = {k: v for k, v in args.items() if not k.startswith("_")}
        action = step["action"]
        if action not in {"click", "type", "key", "scroll", "drag", "key_down", "key_up", "mouse_down", "mouse_up"} or step.get("ref"):
            raise DesktopStopped("Use an ordinary coordinate or keyboard action for this window.",
                                 reason="invalid_action_parameters")
        mapping = view.sample.input_frame() if view and view.sample else screen.input_frame(self.bounds)
        active.note_frame(mapping)
        problem: DesktopStopped | None = None

        def cancelled() -> bool:
            nonlocal problem
            if not live() or self._require_owner() is not active or (window_live is not None and not window_live()):
                return True
            try:
                if not self._display_matches():
                    raise DesktopStopped("共享显示器已断开。", reason="display_unavailable")
                info = win32.window_info(choice.hwnd)
                if (info.pid != choice.pid or info.class_name != choice.class_name or info.elevated
                        or info.minimized or _requires_separate_input_policy(info.class_name)):
                    raise DesktopStopped("目标窗口不再处于本次共享范围。", reason="window_ref_not_current")
                left, top, width, height = self.bounds
                if not (left <= info.x + info.width // 2 < left + width and
                        top <= info.y + info.height // 2 < top + height):
                    raise DesktopStopped("目标窗口已移出共享屏幕。", reason="window_ref_not_current")
                # Mouse points refer to the shared screen, not to hidden pixels.
                points = (("from_x", "from_y"), ("to_x", "to_y")) if action == "drag" else (
                    (("x", "y"),) if action in {"click", "scroll", "mouse_down"} else ())
                for a, b in points:
                    x, y = mapping.to_screen(step[a], step[b])
                    if not (left <= x < left + width and top <= y < top + height and
                            info.x <= x < info.x + info.width and info.y <= y < info.y + info.height):
                        raise DesktopStopped("坐标不在所选窗口及共享屏幕内。", reason="invalid_action_parameters")
            except DesktopStopped as exc:
                problem = exc
                return True
            except win32.Win32Error as exc:
                problem = DesktopStopped(str(exc), reason="window_ref_not_current")
                return True
            return False

        # Realtime aliases are scoped to the shared-screen projection. The
        # dispatcher has its own session-local objects and per-window keyboard
        # target history. Bind the exact already-selected HWND there; never
        # reinterpret shared-screen pixels as window-local pixels.
        try:
            if cancelled():
                raise problem or DesktopStopped("The selected realtime window changed.")
            native_ref = await asyncio.to_thread(active.windows.bind, choice.hwnd)
            active.remember_frame(native_ref, mapping)
        except (ValueError, RuntimeError, win32.Win32Error) as exc:
            if isinstance(exc, DesktopStopped):
                raise
            raise DesktopStopped(str(exc), reason="window_ref_not_current") from exc
        step.update(background=True, window_id=choice.hwnd, window_ref=native_ref)
        _qa.stamp("core", "native_bridge_dispatch", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action=action)
        result = await tools.handle(ToolCall("live-window-input", "computer_use", step),
                                    work_root=".", expected_session=active, cancel_before_input=cancelled)
        _qa.stamp("core", "native_bridge_return", wire=_qa.wire_id.get(),
                  action_number=_qa.action_id.get(), action=action, result=result.status)
        if result.metadata.get("stopped_by_user"):
            raise DesktopStopped("电脑操作已被用户停止。", reason="stopped_by_user", layer="native_gate")
        if result.status != "ok":
            if problem is not None:
                raise problem
            raise DesktopStopped(result.error or "后台输入未能投递。", reason="native_delivery_failed",
                                 layer="native_gate")
        receipt = result.metadata.get("input_receipt") or {}
        # The ordinary dispatcher may have verified a scroll position or a value.
        # Do not downgrade an observed control result to mere message delivery.
        return result.content if receipt.get("delivery") == "verified" else result.content + "（后台投递成功；应用反馈尚未确认）"
