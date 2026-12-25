import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import session
from lamtools_core.local_models import realtime_agent as main, realtime_desktop as desktop
from lamtools_core.tool import ToolCall


def view(tick=11):
    sample = SimpleNamespace(started_at=time.monotonic(), window=SimpleNamespace(class_name="Chrome_WidgetWin_1"))
    return desktop.View("", 896, 504, 104, "Shared browser", b"", tick, sample=sample)


def native_fixture(monkeypatch, fields, *, on_type=lambda a: None):
    owner = session.Session("a", "search for algebra", max_steps=12, deadline=time.monotonic()+60)
    adapter = desktop.NativeDesktop((0, 0, 1920, 1080))
    adapter.owner = owner
    monkeypatch.setattr(session, "current", lambda: owner)
    monkeypatch.setattr(adapter, "_view_info", lambda *_, **kw: SimpleNamespace(class_name="Editor"))
    monkeypatch.setattr(owner, "user_took_over", lambda: False)
    monkeypatch.setattr(owner, "mark_injected", lambda: None)
    seen, typed, keys = [], [], []
    tick = [11]
    after = iter(fields)

    def probe(hwnd, expected, *, search_only):
        seen.append((hwnd, expected, search_only))
        result = next(after)
        return (*result, "search") if result is not None else None

    def type_text(text):
        typed.append(text)
        tick[0] += 1
        on_type(owner)

    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(focused_web_edit=probe))
    monkeypatch.setattr(desktop.win32, "last_input_tick", lambda: tick[0])
    monkeypatch.setattr(desktop.win32, "type_text", type_text)
    monkeypatch.setattr(desktop.win32, "press_keys", lambda row: keys.append(row))
    return SimpleNamespace(adapter=adapter, owner=owner, seen=seen, typed=typed, keys=keys, tick=tick)


def action():
    return {"action": "type_and_submit", "text": "algebra", "_submission_key": ("tool", "frame"), "_live": lambda: True}


@pytest.mark.asyncio
async def test_one_operation_submits_same_verified_edit_and_never_replays(monkeypatch):
    f = native_fixture(monkeypatch, [((1, 2), "empty"), ((1, 2), "match")])
    result = await f.adapter._type_and_submit(view(), f.owner, action())
    assert result == "Input and Enter delivered to the same verified focused edit."
    assert f.keys == [["enter"]] and f.typed == ["algebra"]
    assert f.seen == [(104, "algebra", False)] * 2
    assert [(s.action, s.ok) for s in f.owner.steps] == [("type_and_submit", True)]
    with pytest.raises(desktop.DesktopStopped, match="already started"):
        await f.adapter._type_and_submit(view(tick=12), f.owner, action())
    assert f.keys == [["enter"]] and f.typed == ["algebra"]


@pytest.mark.asyncio
async def test_already_equal_field_is_not_typed_again(monkeypatch):
    f = native_fixture(monkeypatch, [((3,), "match"), ((3,), "match")])
    await f.adapter._type_and_submit(view(), f.owner, action())
    assert not f.typed and f.keys == [["enter"]]


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "reason", "partial"), [
    ([None], "focused_edit_unverified", False),
    ([((1,), "empty"), ((9,), "match")], "focus_changed", True),
    ([((1,), "empty"), ((1,), "other")], "literal_readback_mismatch", True),
    ([((1,), "empty"), None], "focused_edit_unverified", True),
])
async def test_ambiguous_focus_or_content_never_submits(monkeypatch, fields, reason, partial):
    f = native_fixture(monkeypatch, fields)
    with pytest.raises(desktop.DesktopStopped) as failure:
        await f.adapter._type_and_submit(view(), f.owner, action())
    assert failure.value.reason == reason
    assert bool(f.typed) == partial and f.keys == []
    if partial:
        with pytest.raises(desktop.DesktopStopped) as duplicate:
            await f.adapter._type_and_submit(view(12), f.owner, action())
        assert duplicate.value.reason == "duplicate_submission"
        assert f.typed == ["algebra"] and f.keys == []


@pytest.mark.asyncio
async def test_lease_expiry_between_typing_and_confirming_never_sends_enter(monkeypatch):
    def expire(s):
        s.deadline = time.monotonic()-1
    f = native_fixture(monkeypatch, [((1,), "empty")], on_type=expire)
    with pytest.raises(desktop.DesktopStopped) as e:
        await f.adapter._type_and_submit(view(), f.owner, action())
    assert e.value.reason == "session_deadline" and e.value.layer == "native_gate"
    assert f.typed == ["algebra"] and f.keys == []


@pytest.mark.asyncio
async def test_user_input_after_typing_stops_before_enter(monkeypatch):
    f = native_fixture(monkeypatch, [((1,), "empty"), ((1,), "match")])
    original = f.owner.mark_injected
    def change():
        original()
        f.tick[0] += 1
    monkeypatch.setattr(f.owner, "mark_injected", change)
    with pytest.raises(desktop.DesktopStopped) as e:
        await f.adapter._type_and_submit(view(), f.owner, action())
    assert e.value.reason == "user_took_over" and not f.keys



@pytest.mark.asyncio
@pytest.mark.parametrize(("literal", "rows", "denial"), [
    ("https://sample.org/lecture", [((1,), "empty", "address"), ((1,), "match", "address")], None),
    ("哔哩哔哩", [((2,), "empty", "address"), ((2,), "match", "address")], None),
    ("javascript:open()", [((1,), "empty", "address")], "unsupported_browser_address"),
    ("file:///tmp/sample", [((1,), "empty", "address")], "unsupported_browser_address"),
    ("高等数学", [None], "focused_edit_unverified"),
    ("高等数学", [((1,), "empty", "search"), ((1,), "match", "address")], "focus_changed"),
])
async def test_web_combination_never_replaces_unconfirmed_text_or_submits_an_ordinary_form(monkeypatch, literal, rows, denial):
    f = native_fixture(monkeypatch, [])
    read = iter(rows)
    def probe(hwnd, expected, *, search_only):
        assert (hwnd, expected, search_only) == (104, literal, False)
        return next(read)
    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(focused_web_edit=probe))
    args = {**action(), "text":literal}
    if denial:
        with pytest.raises(desktop.DesktopStopped) as failure:
            await f.adapter._type_and_submit(view(), f.owner, args)
        assert failure.value.reason == denial and not f.keys
        if denial != "focus_changed":
            assert not f.typed
    else:
        assert "same verified" in await f.adapter._type_and_submit(view(), f.owner, args)
        assert f.typed == [literal] and f.keys == [["enter"]]


def test_the_combined_input_requires_the_dedicated_browser_route():
    literal = {"action":"type_and_submit","text":"algebra"}
    assert desktop.validate_step(literal, view()) is None
    assert desktop.validate_step(literal, view(), allow_submit=True)["text"] == "algebra"


@pytest.mark.asyncio
async def test_realtime_entry_ignores_frame_labels_and_never_logs_text(monkeypatch):
    state = SimpleNamespace(monitor=(0,0,1920,1080), screen=None, error=None, frame=SimpleNamespace(captured_at=int(time.time()*1000)))
    rt = main._RealtimeTools(SimpleNamespace(session=state), state)
    rt.view, rt.view_id = view(), "real-frame"
    rt.append_user_messages([main._Message("voice", "search for algebra", {"turn":0})])
    actions, refusal = [], []
    async def act(v, step):
        if v is None:
            raise desktop.DesktopStopped("No focused browser observation.", reason="browser_ref_stale")
        actions.append((v, step))
        return "inspect next"
    rt.backend = SimpleNamespace(act=act)
    rt.backend_open = True
    monkeypatch.setattr(main._qa, "stamp", lambda layer, event, **kw:
                        refusal.append(kw) if event == "desktop_execution_issue" else None)
    token=main._qa.action_id.set(2)
    try:
        args={"action":"type_and_submit", "frame_id":"wrong", "text":"algebra", "evidence":"search for algebra"}
        assert (await rt._execute(ToolCall("1", "realtime_desktop", args))).status == "ok"
        assert len(actions)==1 and actions[0][1]["text"]=="algebra" and rt.view is None
        assert not refusal
        assert (await rt._execute(ToolCall("2", "realtime_desktop", args))).status == "failed"
        assert len(actions)==1 and refusal[-1]["reason"] == "browser_ref_stale"
        assert "algebra" not in json.dumps(refusal)
    finally:
        main._qa.action_id.reset(token)

@pytest.mark.parametrize(("action", "fields", "expected"), [
    ("replace_text", {"text": "private_literal"},
     [{"field": "x", "reason": "missing_field"}, {"field": "y", "reason": "missing_field"}]),
    ("replace_text", {"x": True, "y": -90210, "text": "private_literal"},
     [{"field": "x", "reason": "expected_integer"}, {"field": "y", "reason": "outside_frame_bounds"}]),
    ("replace_text", {"x": 2, "y": 2, "text": "private-other\nstring"},
     [{"field": "text", "reason": "control_character"}]),
    ("replace_text", {"x": 2, "y": 2, "text": "private_literal", "private-unknown-field": "private-value"},
     [{"reason": "unexpected_unknown_field"}]),
    ("key", {"text": "private-literal-not-a-key"},
     [{"field": "keys", "reason": "missing_field"}, {"field": "text", "reason": "unexpected_field"}]),
    ("key", {"keys": "private-key-token"},
     [{"field": "keys", "reason": "expected_array"}]),
    ("key", {"keys": ["private-key-token"]},
     [{"field": "keys", "reason": "unsupported_key_token"}]),
    ("key", {"keys": ["enter", {"private-unknown-field": "private-value"}]},
     [{"field": "keys", "reason": "expected_string_items"}]),
])
async def test_action_parameter_refusal_records_static_fields_and_codes_only(monkeypatch, action, fields, expected):
    state = SimpleNamespace(monitor=(0, 0, 1920, 1080), screen=None, error=None, frame=SimpleNamespace(captured_at=int(time.time()*1000)))
    rt = main._RealtimeTools(SimpleNamespace(session=state), state)
    rt.view, rt.view_id = view(), "private-frame"
    rt.append_user_messages([main._Message("voice", "search for private_literal", {"turn": 0})])
    actions, refusal = [], []

    async def act(*args):
        actions.append(args)

    rt.backend = SimpleNamespace(act=act)
    rt.backend_open = True
    monkeypatch.setattr(main._qa, "stamp", lambda layer, event, **kw: refusal.append(kw) if event == "desktop_refused" else None)
    token = main._qa.action_id.set(2)
    try:
        params = {"action": action, "frame_id": "private-frame", "evidence": "search for private_literal", **fields}
        result = await rt._execute(ToolCall("1", "realtime_desktop", params))
    finally:
        main._qa.action_id.reset(token)
    assert result.status == "blocked" and not actions
    assert refusal == [{"action": action, "wire": main._qa.wire_id.get(), "action_number": 2,
                        "refusal_layer": "realtime_agent", "reason": "invalid_action_parameters",
                        "parameter_issues": expected}]
    assert "private" not in json.dumps(refusal)
    assert "90210" not in json.dumps(refusal)


@pytest.mark.asyncio
@pytest.mark.parametrize(("surface", "text"), [("address","https://example.org/new-page"), ("search","线性代数")])
async def test_verified_browser_address_or_search_can_replace_existing_content(monkeypatch, surface, text):
    f = native_fixture(monkeypatch, [])
    fields = iter([((8,), "other", surface), ((8,), "other", surface), ((8,), "match", surface)])
    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(
        focused_web_edit=lambda *_a, **_k: next(fields)))
    args = {**action(), "text":text}
    await f.adapter._type_and_submit(view(), f.owner, args)
    assert f.typed == [text]
    assert f.keys == [["ctrl","a"],["enter"]]


@pytest.mark.asyncio
async def test_edit_identity_changed_during_existing_value_selection_never_types_or_submits(monkeypatch):
    f = native_fixture(monkeypatch, [])
    fields = iter([((8,), "other", "search"), ((9,), "other", "search")])
    monkeypatch.setattr(desktop, "shared_helper", lambda: SimpleNamespace(
        focused_web_edit=lambda *_a, **_k: next(fields)))
    with pytest.raises(desktop.DesktopStopped) as e:
        await f.adapter._type_and_submit(view(), f.owner, action())
    assert e.value.reason == "focus_changed"
    assert not f.typed and f.keys == [["ctrl","a"]]


def test_realtime_tool_documents_all_allowed_parameter_shapes():
    spec = main._DESKTOP['function']
    d = spec['description']
    for shape in ('launch_app(app_name)', 'open_website(url OR host)', 'focus(ref)',
                  'key(keys)', 'type(text)', 'type_and_submit(text OR text+ref)',
                  'replace_text(x,y,text)', 'click(ref OR x+y OR x+y+button)',
                  'drag(from_x,from_y,to_x,to_y)', 'scroll(x,y,delta)',
                  'app_windows(app_ref)', 'key_down(key)', 'key_up(key)',
                  'mouse_down(button,x,y)', 'mouse_up(button)', 'release_all()'):
        assert shape in d
    assert 'Enter is not a generic key' in d
    assert 'never key or replace_text' in spec['parameters']['properties']['ref']['description']
    assert 'frame_id' not in spec['parameters']['properties']
