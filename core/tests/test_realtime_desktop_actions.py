from dataclasses import replace

import pytest

from lamtools_core.local_models.realtime_desktop import Turn, View, parse_goal, parse_step, run_turn


def test_duration_label_omits_counters_but_keeps_episode_and_rejects_promotions():
    from lamtools_core.local_models.realtime_desktop import media_link_title
    assert media_link_title('Calculus lesson 1 558.2万 2.2万 28:37:29') == 'Calculus lesson 1'
    assert media_link_title('Calculus lesson 1 28:37') == 'Calculus lesson 1'
    assert media_link_title('Premium training – View details') is None
    assert media_link_title('Sponsored: Calculus sample 00:18') is None
    assert media_link_title('广告：入门 00:30') is None
    assert media_link_title('A broadcast starts 03:95') is None


def test_first_actual_media_ignores_separate_promotion_above_results(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    monkeypatch.setattr(desktop, 'card_pixels', lambda *_: b'picture')
    stock = desktop.View('dummy', 896, 504, 9, 'calculus – Search', b'x', 10,
                         media_links=(desktop.MediaLink('Promoted sample', (47,246,213,345)),
                            desktop.MediaLink('Second lesson', (208,387,359,471)),
                            desktop.MediaLink('Results lesson 1', (47,386,198,469)),
                            desktop.MediaLink('Sponsored sidebar', (715,387,862,480)),))
    card = desktop.native_first_media(stock, 'calculus')
    assert (card.title, card.x, card.y, card.thumbnail) == ('Results lesson 1', 122, 427, b'picture')
    assert desktop.native_first_media(stock, 'geometry') is None
    assert desktop.native_first_media(replace(stock, media_links=(stock.media_links[0],)), 'calculus') is None
    assert desktop.native_first_media(replace(stock, title='start screen'), 'calculus') is None


def test_exact_read_only_clause_retains_followup_and_never_guesses_unfinished_search():
    from lamtools_core.local_models.realtime_desktop import exact_read_only_clause as intent
    assert intent("我还在说，搜索高等", True, False) is None
    assert intent("他想搜索高等数学。", False, False) is None
    assert intent("搜索高等数学，别搜了。", False, False) is None
    assert intent("请打开搜索结果里的第一个视频。", False, False) is None
    separate = intent("先聊点别的。搜索高等数学， 请打开搜索结果里的第一个视频。", True, False)
    assert separate == (Turn("搜索高等数学", operation="search", query_text="高等数学"), "请打开搜索结果里的第一个视频。")
    assert intent(separate[1], True, True) == (Turn(separate[1][:-1], operation="first_video"), "")


def test_language_planner_does_not_strip_the_receipt_operation():
    from lamtools_core.local_models.realtime_desktop import parse_desktop_turn
    emitted = 'ACT {"goal":"在当前应用搜索高等数学","evidence":"现在在当前应用搜索高等数学"}'
    plan = parse_desktop_turn(emitted, "嗯，现在在当前应用搜索高等数学。", False)
    assert plan.operation == "search" and plan.query_text == "高等数学"
    emitted = 'ACT {"goal":"播放刚才查询后显示的第一个视频","evidence":"请打开搜索结果里的第一个视频"}'
    assert parse_desktop_turn(emitted, "请打开搜索结果里的第一个视频。", True).operation == "first_video"
    emitted = 'ACT {"goal":"打开计算器","evidence":"请打开计算器"}'
    assert parse_desktop_turn(emitted, "请打开计算器，我继续说。", False).app_name == "计算器"


@pytest.mark.asyncio
async def test_a_start_menu_search_hit_never_counts_as_the_application_opening():
    base = View('desktop', 800, 450, 3, 'Desktop', b'a', 10)
    menu = replace(base, hwnd=4, title='Windows Search', digest=b'b', facts=('ListItem:Calculator',))
    ready = replace(base, hwnd=5, title='Calculator', digest=b'c')
    views = iter((base, menu, menu, ready, ready))
    async def observe(_): return next(views)
    actions = []
    async def act(view, action):
        actions.append((view.hwnd, action['keys']))
        return 'key delivered'
    results = iter(('DONE {"result":"Open","evidence":"ListItem:Calculator"}',
                    'STEP {"action":"key","keys":["enter"]}'))
    async def infer(*_): return next(results)
    status, answer = await run_turn(Turn('open Calculator', operation='open_named', app_name='Calculator'),
                                    observe, act, infer, lambda: True)
    assert status == 'verified' and 'Calculator' in answer
    assert actions == [(3,['win']), (4,['enter'])]


@pytest.mark.asyncio
@pytest.mark.parametrize('native_readback', [True, False])
async def test_search_requires_two_results_frames_after_literal_and_real_submit(native_readback):
    from lamtools_core.local_models.realtime_desktop import SEARCH_RECEIPT
    base = View("initial", 800, 450, 1, "Native test", b"i", 1)
    frames = iter((base, replace(base, digest=b"field", jpeg="field"),
                   replace(base, digest=b"loading", jpeg="loading"),
                   replace(base, digest=b"results", jpeg="results one"),
                   replace(base, digest=b"results", jpeg="results two")))
    actions, titles = [], []
    async def observe(_): return next(frames)
    async def act(view, action):
        actions.append(action['action'])
        if action['action']=='replace_text':
            return ("verified editable field contains the requested literal text" if native_readback else "field not verified")
        return "native key delivered"
    async def infer(prompt, content, _):
        if prompt != SEARCH_RECEIPT:
            if content[1]['image_url']['url'].endswith('field'):
                return 'STEP {"action":"key","keys":["enter"]}'
            return 'STEP {"action":"replace_text","x":3,"y":5,"text":"algebra"}'
        if content[1]['image_url']['url'].endswith('loading'):
            return 'WAIT'
        if content[1]['image_url']['url'].endswith('one'):
            return 'RESULTS {"query":"algebra","title":"Intro to Algebra","x":212,"y":250}'
        return 'RESULTS {"query":"algebra","title":"Linear Algebra Lesson 1","x":220,"y":242}'
    outcome, reply = await run_turn(Turn("search for algebra", operation="search"), observe, act, infer, lambda: True, titles.append)
    assert outcome == 'verified' and 'algebra' in reply
    assert actions == ['replace_text','key'] and [card.title for card in titles] == ['Linear Algebra Lesson 1']


@pytest.mark.asyncio
async def test_first_video_uses_fresh_stable_card_and_rejects_moved_card():
    from lamtools_core.local_models.realtime_desktop import ResultCard, SEARCH_RECEIPT
    view = View('search', 800, 450, 3, 'Native search', b'a', 10)
    previous = ResultCard('Lesson 1', 155, 212, 3, 800, 450, 'algebra')
    async def observe(_): return view
    async def infer(prompt, *_):
        assert prompt == SEARCH_RECEIPT
        return 'RESULTS {"query":"algebra","title":"Different card","x":455,"y":211}'
    async def act(*_): pytest.fail('A substituted result must not be clicked')
    outcome, _ = await run_turn(Turn('play the first video', operation='first_video', first_result=previous),
                                observe, act, infer, lambda: True)
    assert outcome == 'unverified'


def test_real_card_pixels_can_anchor_a_known_point_but_not_moved_content():
    import base64
    import io
    from PIL import Image, ImageDraw
    from lamtools_core.local_models.realtime_desktop import search_receipt, same_card_pixels
    def frame(x):
        raster=Image.new('RGB',(800,450),'white')
        d=ImageDraw.Draw(raster)
        d.rectangle((x-62,172,x+62,240),fill=(240,20,70))
        d.rectangle((x-48,192,x+48,213),fill=(70,30,210))
        d.line((x-50,225,x+50,178),fill=(20,210,50),width=10)
        b=io.BytesIO(); raster.save(b,format='JPEG')
        return View(base64.b64encode(b.getvalue()).decode(),800,450,3,'Native search',b'a',10)
    a=frame(155)
    valid, card=search_receipt('RESULTS {"query":"algebra","title":"Lecture","x":155,"y":212}','algebra',a)
    assert valid and card and same_card_pixels(card,a)
    assert not same_card_pixels(card,frame(350))


@pytest.mark.asyncio
async def test_search_click_uses_exact_dictated_literal_only_after_scope_validation():
    from lamtools_core.local_models.realtime_desktop import SEARCH_RECEIPT
    base = View('initial', 800, 450, 3, 'Native search', b'a', 10)
    views = iter((base, replace(base, digest=b'field'), replace(base, digest=b'results'), replace(base, digest=b'results')))
    effects = []
    async def observe(_): return next(views)
    async def act(view, step):
        effects.append(step)
        if step['action'] == 'replace_text':
            return 'verified editable field contains the requested literal text'
        return 'key delivered'
    async def infer(prompt, *_):
        if prompt == SEARCH_RECEIPT:
            return 'RESULTS {"query":"algebra","title":"Lesson 1","x":155,"y":212}'
        return 'STEP {"action":"click","x":53,"y":42}'
    outcome, _ = await run_turn(Turn('search for algebra', operation='search', query_text='algebra'),
                                observe, act, infer, lambda: True)
    assert outcome == 'verified'
    assert effects == [{"action":"replace_text", "x":53, "y":42, "text":"algebra", "background":False, "native_search":True},
                       {"action":"key","keys":["enter"],"background":False}]


def test_search_verifier_rejects_wrong_query_and_out_of_range_point():
    from lamtools_core.local_models.realtime_desktop import search_receipt
    image = View('search', 800, 450, 3, 'Native search', b'a', 10)
    line = 'RESULTS {"query":"algebra","title":"Lesson 1","x":800,"y":211}'
    assert search_receipt(line, 'algebra', image) == (False, None)
    assert search_receipt(line.replace('800', '100'), 'calculus', image) == (False, None)


@pytest.mark.asyncio
async def test_search_suggestion_is_not_accepted_by_the_general_visual_receipt():
    from lamtools_core.local_models.realtime_desktop import SEARCH_RECEIPT
    home = View('home',800,450,3,'Native search',b'a',10)
    suggestions = replace(home,jpeg='suggestions',digest=b'b')
    views = iter((home,*([suggestions]*6)))
    async def observe(_): return next(views)
    calls = []
    async def act(view, step): calls.append(step); return 'click delivered; no visible native search field was found near that point'
    replies = iter(('STEP {"action":"click","x":18,"y":22}',
                    'VISUAL_DONE {"kind":"search","anchor":"algebra","position":null}',
                    'BLOCKED {"reason":"Search not complete"}'))
    async def infer(prompt, *_):
        return 'WAIT' if prompt==SEARCH_RECEIPT else next(replies)
    outcome, _ = await run_turn(Turn('search for algebra',operation='search',query_text='algebra'),
                                observe, act, infer, lambda: True)
    assert outcome == 'blocked' and len(calls)==1


@pytest.mark.asyncio
async def test_search_click_is_relocated_only_to_a_scoped_os_edit_center(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as d
    from types import SimpleNamespace
    view = View('pixels',800,450,10,'Native search',b'a',50)
    desktop = d.NativeDesktop((0,0,800,450))
    desktop.frame = d.capture.Frame(b'',800,450,800,450,0,0)
    desktop.goal = 'search for algebra'
    owner = SimpleNamespace(note_frame=lambda _:None, note_target=lambda _:None, user_took_over=lambda:False)
    monkeypatch.setattr(desktop,'_require_owner',lambda:owner)
    monkeypatch.setattr(d,'_has_foreground_on',lambda *args:None)
    monkeypatch.setattr(d.win32,'last_input_tick',lambda:50)
    monkeypatch.setattr(d.win32,'root_window',lambda window:window)
    monkeypatch.setattr(d.win32,'window_from_point',lambda x,y: 10 if (x,y)==(220,35) else 55)
    writes=[]
    def set_edit(hwnd,x,y,text,**kw):
        writes.append((hwnd,x,y,text))
        return 'verified'
    h = SimpleNamespace(set_edit_value=set_edit,locate_search_edit=lambda *args:(220,35))
    monkeypatch.setattr(d,'shared_helper',lambda:h)
    clicks=[]
    async def physical(call,**kw):
        clicks.append(call.arguments)
        return SimpleNamespace(status='ok',metadata={})
    monkeypatch.setattr(d.tools,'handle',physical)
    proof = await desktop.act(view, {'action':'replace_text','x':120,'y':17,'text':'algebra','native_search':True})
    assert proof.startswith('verified editable field')
    assert writes == [(10,220,35,'algebra')]
    assert clicks == [{'action':'click','x':220,'y':35,'background':False}]


@pytest.mark.asyncio
async def test_first_video_waits_through_a_blank_window_for_native_advancing_time():
    import asyncio
    from lamtools_core.local_models.realtime_desktop import ResultCard, SEARCH_RECEIPT
    view = View('search', 800, 450, 3, 'Native search', b'a', 10)
    card = ResultCard('Linear Algebra Lesson 1', 155, 212, 3, 800, 450, 'algebra')
    loading = replace(view, jpeg='black', hwnd=4, title='Loading', digest=b'b')
    ready = replace(loading, jpeg='first media frame', title=card.title, digest=b'c',
                    facts=('Text:00:03','Text:/','Text:29:50'), controls=(('e2','播放/暂停'),))
    advanced = replace(ready, jpeg='next media frame', digest=b'd', facts=('Text:00:04','Text:/','Text:29:50'))
    observations = iter((view, loading, ready, advanced))
    effects = []
    async def observe(_): return next(observations)
    async def act(v, action): effects.append((v.hwnd, action)); return 'click delivered'
    async def infer(prompt, *_):
        assert prompt == SEARCH_RECEIPT
        return 'RESULTS {"query":"algebra","title":"Linear Algebra Lesson 1","x":157,"y":212}'
    outcome, reply = await run_turn(Turn('play the first video', operation='first_video', expected_title=card.title, first_result=card),
                                    observe, act, infer, lambda: True)
    assert outcome == 'verified' and card.title in reply
    assert effects == [(3,{"action":"click","x":157,"y":212,"background":False})]


def test_media_times_without_a_native_player_do_not_establish_playback():
    from lamtools_core.local_models.realtime_desktop import media_clock
    image = View('search', 800, 450, 3, 'Native search', b'a', 10, ('Text:00:14','Text:/','Text:02:52'))
    assert media_clock(image) is None
    assert media_clock(replace(image, controls=(('e3','暂停'),))) == (14,172)


def test_intent_must_be_grounded_in_committed_speech_and_steps_fit_the_frame():
    assert parse_goal('ACT {"goal":"Open Calculator","evidence":"Open Calculator"}',
                      "Please Open Calculator while I keep talking") == "Open Calculator"
    assert parse_goal('ACT {"goal":"Open Settings","evidence":"Open Settings"}',
                      "I was thinking aloud") is None
    view = View("test pixels", 800, 450, 1, "Before", b"x", 1)
    assert parse_step('STEP {"action":"click","x":801,"y":2}', view) is None
    assert parse_step('STEP {"action":"click","x":800,"y":2}', view) is None
    assert parse_step('STEP {"action":"shell","text":"calc"}', view) is None
    assert parse_step('STEP {"action":"click","ref":"e44"}', view) is None
    assert parse_step('STEP {"action":"click","ref":"e44"}', replace(view, controls=(("e44", "Voice"),)))["ref"] == "e44"
    assert parse_step('STEP {"action":"key","keys":["win","r"]}', view) is None
    assert parse_step('STEP {"action":"click","x":29,"y":20}', view) == {
        "action": "click", "x": 29, "y": 20, "background": False,
    }
    assert parse_step('STEP {"action":"click","x":29,"y":20,"button":"right"}', view)["button"] == "right"
    assert parse_step('STEP {"action":"drag","from_x":20,"from_y":30,"to_x":801,"to_y":30}', view) is None
    assert parse_step('STEP {"action":"drag","from_x":20,"from_y":30,"to_x":41,"to_y":31}', view)["action"] == "drag"



@pytest.mark.asyncio
async def test_tool_delivery_is_not_completion_and_screen_change_is_required():
    first = View("frame before", 800, 450, 1, "Desktop", b"a", 1)
    after = replace(first, jpeg="frame after", title="Calculator", digest=b"b", facts=("window:Calculator",))
    steps = []
    views = iter((first, replace(first, jpeg="unrelated repaint", digest=b"n"), after))
    outputs = iter(('STEP {"action":"key","keys":["win"]}',
                    'DONE {"result":"Opened.","evidence":"window:Calculator"}',
                    'DONE {"result":"Opened.","evidence":"window:Calculator"}'))

    async def observe(_):
        return next(views)

    async def act(view, step):
        steps.append((view.jpeg, step))
        return "key delivered"

    async def model(_prompt, content, _limit):
        assert content[1]["image_url"]["url"].endswith(expected.pop(0))
        return next(outputs)

    expected = ["frame before", "unrelated repaint", "frame after"]
    assert await run_turn(Turn("Open Calculator"), observe, act, model, lambda: True) == ("verified", "Opened.")
    assert len(steps) == 1


@pytest.mark.asyncio
async def test_exit_during_inference_never_delivers_input():
    live = True

    async def observe(_):
        return View("pixels", 800, 450, 1, "Desktop", b"a", 1)

    async def act(*_):
        pytest.fail("a stopped desktop lease must not send input")

    async def model(*_):
        nonlocal live
        live = False
        return 'STEP {"action":"key","keys":["win"]}'

    assert await run_turn(Turn("Open Calculator"), observe, act, model, lambda: live) == ("cancelled", "")



def test_overlay_keeps_exact_frame_size_and_blends_instead_of_replacing_pixels():
    from PIL import Image
    from lamtools_core.local_models.realtime_desktop import coordinate_grid

    frame = Image.new("RGB", (800, 450), (0, 0, 0))
    out = coordinate_grid(frame)
    assert out.size == frame.size
    assert frame.getpixel((200, 234)) == (0, 0, 0)
    assert 0 < out.getpixel((200, 234))[2] < 255
    assert out.getpixel((205, 234)) == (0, 0, 0)


def test_fast_focus_requires_quoted_command_and_a_current_window_choice():
    from lamtools_core.local_models.realtime_desktop import WindowChoice, parse_focus

    options = (WindowChoice("w1", 73, 12, "Calculator", "ApplicationFrameWindow"),)
    wording = 'WINDOW {"goal":"open Calculator","target":"w1","evidence":"open Calculator"}'
    assert parse_focus(wording, "Please open Calculator, then I'll continue", options) == Turn("open Calculator", options[0])
    assert parse_focus(wording, "I mentioned Calculator, but did not ask you to do anything", options) is None
    assert parse_focus(wording, "Please open Calculator", ()) is None
    rejected = 'WINDOW {"goal":"open Calculator","target":"w1","evidence":"don’t open Calculator"}'
    assert parse_focus(rejected, "Please don’t open Calculator", options) is None
    assert parse_focus(wording.replace("w1", "w2"), "Please open Calculator", options) is None


@pytest.mark.asyncio
async def test_focus_needs_real_foreground_not_a_success_return(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    from lamtools_core.computer_use.win32 import WindowInfo

    candidate = desktop.WindowChoice("w1", 45, 71, "Calculator", "Test")
    this = desktop.NativeDesktop((0, 0, 1440, 800))
    live_window = WindowInfo(45, "Calculator", "Test", 71, 25, 30, 200, 300, 0, False, False)
    other_window = replace(live_window, hwnd=47, pid=81, title="Other app")
    third = replace(live_window, hwnd=34, title="Elevated", elevated=True)
    same_display = [live_window, other_window, third]
    foreground = 47
    effective = False
    called = []
    monkeypatch.setattr(desktop.win32, "list_windows", lambda: same_display)
    monkeypatch.setattr(desktop.win32, "foreground_window", lambda: foreground)
    owner = type("TestOwner", (), {"user_took_over": lambda self: False})()
    monkeypatch.setattr(this, "_require_owner", lambda: owner)
    monkeypatch.setattr(this, "_has_painted_content", lambda _: True)

    async def input(call, **_):
        nonlocal foreground
        called.append(call.arguments)
        if effective:
            foreground = 45
        return type("Receipt", (), {"status": "ok"})()

    monkeypatch.setattr(desktop.tools, "handle", input)
    assert [r.title for r in desktop.visible_windows(this.bounds)] == ["Calculator", "Other app"]
    assert await this.focus_existing(candidate, lambda: True) is None
    effective = True
    assert await this.focus_existing(candidate, lambda: True) == ("verified", "已打开「Calculator」。")
    assert called == [{"action": "focus", "window_id": 45}]*2
    # A new process reusing the handle is not the app seen by the model.
    same_display[:] = [replace(live_window, pid=88), other_window]
    assert await this.focus_existing(candidate, lambda: True) is None
    assert len(called) == 2
    assert await this.focus_existing(candidate, lambda: False) == ("cancelled", "")


@pytest.mark.asyncio
async def test_minimized_window_on_shared_monitor_must_really_restore(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    from lamtools_core.computer_use.win32 import WindowInfo

    box = (0, 0, 1920, 1080)
    target = WindowInfo(45, "Actual main window", "App", 71, -32000, -32000, 199, 34, 0, True, False)
    unrelated = replace(target, hwnd=48, pid=83, title="Minimized off the shared screen")
    rows = [target, unrelated]
    monkeypatch.setattr(desktop.win32, "list_windows", lambda: rows)
    monkeypatch.setattr(
        desktop.win32, "window_monitor_bounds",
        lambda handle: box if handle == target.hwnd else (1920, 0, 1920, 1080),
    )
    monkeypatch.setattr(desktop.win32, "foreground_window", lambda: target.hwnd)
    owner = type("TestOwner", (), {"user_took_over": lambda self: False})()
    native = desktop.NativeDesktop(box)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    monkeypatch.setattr(native, "_has_painted_content", lambda _: True)
    windows = desktop.visible_windows(box)
    assert [(w.hwnd, w.minimized) for w in windows] == [(target.hwnd, True)]
    restore = False
    calls = []

    async def input(call, **_):
        calls.append(call.arguments)
        if restore:
            rows[0] = replace(target, x=20, y=10, width=700, height=600, minimized=False)
        return type("Receipt", (), {"status": "ok"})()

    monkeypatch.setattr(desktop.tools, "handle", input)
    assert (await native.focus_existing(windows[0], lambda: True))[0] == "unverified"
    restore = True
    assert (await native.focus_existing(windows[0], lambda: True))[0] == "verified"
    assert calls == [{"action": "focus", "window_id": 45}] * 2


@pytest.mark.asyncio
@pytest.mark.parametrize("disposition,expected", [
    ("verified", ["click"]), ("keyboard", ["click", "key", "type"]),
    ("blocked", ["click"]), ("missing", ["click"]), ("uncertain", ["click"]),
])
async def test_replace_text_uses_native_click_and_only_types_into_confirmed_edit(monkeypatch, disposition, expected):
    from lamtools_core.local_models import realtime_desktop as d
    from types import SimpleNamespace

    view = View("pixels", 800, 450, 10, "Desktop", b"a", 50)
    native = d.NativeDesktop((0, 0, 800, 450))
    native.frame = d.capture.Frame(b"", 800, 450, 800, 450, 0, 0)
    native.goal = "Search higher mathematics"
    owner = SimpleNamespace(note_frame=lambda _: None, note_target=lambda _: None, user_took_over=lambda: False)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    monkeypatch.setattr(d, "_has_foreground_on", lambda a, b: None)
    monkeypatch.setattr(d.win32, "last_input_tick", lambda: 50)
    monkeypatch.setattr(d.win32, "window_from_point", lambda *p: 10)
    monkeypatch.setattr(d.win32, "root_window", lambda w: w)
    writes = []
    def set_edit_value(hwnd, x, y, text, **_):
        writes.append((hwnd, x, y, text))
        return disposition
    helper = SimpleNamespace(set_edit_value=set_edit_value, locate_search_edit=lambda *_: None,
                             focused_search_edit=lambda hwnd: hwnd == 10)
    monkeypatch.setattr(d, "shared_helper", lambda: helper)
    calls = []

    async def tool(call, **_):
        calls.append(call.arguments)
        return SimpleNamespace(status="ok", metadata={})

    monkeypatch.setattr(d.tools, "handle", tool)
    command = 'STEP {"action":"replace_text","x":40,"y":40,"text":"higher mathematics"}'
    assert d.parse_step(command, view, "search algebra") is None
    action = d.parse_step(command, view, native.goal)
    assert action and action["action"] == "replace_text"
    result = await native.act(view, action)
    if disposition == "keyboard":
        normal_calls = calls[:]
        calls.clear()
        helper.focused_search_edit = lambda _: False
        with pytest.raises(d.DesktopPointOccluded,match="No in-page search edit"):
            await native.act(view,action)
        assert [c["action"] for c in calls] == ["click"]
        calls[:] = normal_calls
    assert writes == [(10, 40, 40, "higher mathematics")] * (2 if disposition == "keyboard" else 1)
    assert [c["action"] for c in calls] == expected
    if disposition == "verified":
        assert "NOT been submitted" in result
    elif disposition != "keyboard":
        assert "not verified" in result
    else:
        assert calls[-1]["text"] == "higher mathematics"
        assert calls[1]["keys"] == ["ctrl", "a"]


@pytest.mark.asyncio
async def test_foreground_overlay_never_receives_an_injected_stop_click(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as d
    view = View("pixels", 800, 450, 10, "Desktop", b"a", 50)
    native = d.NativeDesktop((0, 0, 800, 450))
    native.frame = d.capture.Frame(b"", 800, 450, 800, 450, 0, 0)
    monkeypatch.setattr(native, "_require_owner", lambda: object())
    monkeypatch.setattr(d, "_has_foreground_on", lambda a, b: None)
    monkeypatch.setattr(d.win32, "last_input_tick", lambda: 50)
    monkeypatch.setattr(d.win32, "window_from_point", lambda *p: 20)
    monkeypatch.setattr(d.win32, "root_window", lambda w: w)
    with pytest.raises(d.DesktopPointOccluded, match="indicator"):
        await native.act(view, {"action":"click","x":40,"y":40})


@pytest.mark.asyncio
@pytest.mark.parametrize("second_position,second_pixels,expected", [(4, b"c", "verified"), (2, b"c", "blocked"), (4, b"b", "blocked")])
async def test_visual_playback_needs_a_matching_advancing_real_view(second_position, second_pixels, expected):
    initial = View("pixels0", 800, 450, 1, "Desktop", b"a", 1)
    first = replace(initial, jpeg="pixels1", digest=b"b", hwnd=4)
    second = replace(first, jpeg="pixels2", digest=second_pixels)
    views = iter((initial, first, second, second))
    responses = iter((
        'STEP {"action":"click","x":15,"y":12}',
        'VISUAL_DONE {"kind":"playback","anchor":"Control Systems","position":2}',
        'VISUAL_DONE {"kind":"playback","anchor":"Control Systems","position":'+str(second_position)+'}',
        'BLOCKED {"reason":"could not confirm"}',
    ))

    async def observe(_):
        return next(views)

    async def act(*_):
        return "key delivered"

    async def model(*_):
        import asyncio
        item = next(responses)
        if '"position":4' in item:
            await asyncio.sleep(1.0)
        return item

    result = await run_turn(Turn("Play the first video"), observe, act, model, lambda: True)
    assert result[0] == expected


def test_visual_search_receipt_must_cite_the_grounded_query_not_a_suggestion():
    from lamtools_core.local_models.realtime_desktop import _visual_receipt
    assert _visual_receipt('VISUAL_DONE {"kind":"search","anchor":"mathematics","position":null}',
                           "search mathematics") == ("search", "mathematics", None)
    assert _visual_receipt('VISUAL_DONE {"kind":"search","anchor":"other","position":null}',
                           "search mathematics") is None


def test_exact_open_can_only_restore_one_named_existing_window():
    from lamtools_core.local_models.realtime_desktop import WindowChoice, exact_open
    main = WindowChoice("w1", 71, 34, "Paper Reader (Desktop)", "Test", True)
    admin = WindowChoice("w2", 72, 39, "Admin panel - Paper Reader", "Test")
    assert exact_open("please open Paper Reader, and then I will continue", (main, admin)).window == main
    assert exact_open("please open Paper Reader", (main, admin)).window == main
    assert exact_open("do not open Paper Reader", (main, admin)) is None
    assert exact_open('I said "open Paper Reader"', (main, admin)) is None
    assert exact_open("open Paper Reader?", (main, admin)) is None
    assert exact_open("open Paper Reader, don't do that", (main, admin)) is None
    assert exact_open("open Paper", (main, admin)) is None
    assert exact_open("open Paper Reader", (admin,)) is None
    assert exact_open("open Paper Reader", (main, replace(main, hwnd=81))) is None


@pytest.mark.asyncio
async def test_real_video_in_unnamed_native_wrapper_needs_matching_visible_media():
    import asyncio
    from lamtools_core.local_models.realtime_desktop import ResultCard, SEARCH_RECEIPT, PLAY_RECEIPT
    search = View('search', 800, 450, 3, 'Search', b'a', 10, pid=55)
    card = ResultCard('Linear Algebra Lesson 1', 155, 212, 3, 800, 450, 'algebra')
    wrapper = replace(search, hwnd=4, title='Generic Media Shell', digest=b'b')
    views = iter((search, replace(wrapper, hwnd=9, pid=888), wrapper, wrapper, wrapper))
    responses = iter((
        'RESULTS {"query":"algebra","title":"Linear Algebra Lesson 1","x":155,"y":212}',
        'PLAYER {"title":"Other video","position":5,"duration":55,"pause":true,"area":[50,40,690,375]}',
        'PLAYER {"title":"Linear Algebra Lesson 1","position":2,"duration":55,"pause":true,"area":[50,40,690,375]}',
        'PLAYER {"title":"Linear Algebra Lesson 1","position":3,"duration":55,"pause":true,"area":[50,40,690,375]}',
    ))
    called = []
    async def observe(_):
        return next(views)
    async def model(prompt, *_):
        called.append(prompt)
        return next(responses)
    effects = []
    async def act(*args):
        effects.append(args)
        return 'click delivered'
    async with asyncio.timeout(6):
        outcome, message = await run_turn(Turn('play the first video', first_result=card),
                                          observe, act, model, lambda: True)
    assert outcome == 'verified' and card.title in message
    assert len(effects) == 1
    assert called == [SEARCH_RECEIPT, PLAY_RECEIPT, PLAY_RECEIPT, PLAY_RECEIPT]


def test_video_motion_fallback_needs_active_matching_player_and_interior_change():
    from lamtools_core.local_models.realtime_desktop import PlayerFrame, same_moving_player
    frame = PlayerFrame('Linear Algebra Lesson 1', None, None, True, (30,40,680,370),
                        bytes([90]*500 + [175]*500))
    similar = replace(frame, elapsed=None, sample=bytes([93]*500 + [173]*500))
    changed = replace(frame, pause=False, sample=bytes([155]*500 + [85]*500))
    assert not same_moving_player(frame, similar)
    assert same_moving_player(frame, changed)
    assert not same_moving_player(replace(frame, pause=False), changed)
    assert not same_moving_player(frame, replace(changed,title='Another media result'))
    assert not same_moving_player(frame, replace(changed,area=(55,40,680,370)))
    assert not same_moving_player(replace(frame, elapsed=2), replace(changed, elapsed=2))


def test_search_keyboard_stays_in_document_instead_of_address_bar():
    from lamtools_core.local_models.realtime_desktop import search_keyboard_policy
    assert search_keyboard_policy({"action":"key","keys":["ctrl","l"]}) == "not_document"
    assert search_keyboard_policy({"action":"key","keys":["alt","d"]}) == "not_document"
    assert search_keyboard_policy({"action":"key","keys":["ctrl","f"]}) == "not_document"
    assert search_keyboard_policy({"action":"type","text":"calculus"}) == "document_focus"
    assert search_keyboard_policy({"action":"key","keys":["ctrl","v"]}) == "document_focus"
    assert search_keyboard_policy({"action":"key","keys":["enter"]}) == "document_focus"
    assert search_keyboard_policy({"action":"key","keys":["escape"]}) == "ordinary"


def test_whiteboard_player_accepts_small_distributed_motion_but_not_single_overlay():
    from lamtools_core.local_models.realtime_desktop import PlayerFrame, same_moving_player
    base = bytearray([240] * 3840)
    player = PlayerFrame('Real lecture', None, None, False, (40,50,720,420), bytes(base))
    single = bytearray(base)
    for y in range(2,7):
        for x in range(3,12): single[y*80+x] = 30
    assert not same_moving_player(player, replace(player, sample=bytes(single)), require_pause=False)
    moved = bytearray(single)
    for y0,x0 in ((10,30),(19,45),(27,55)):
        for y in range(y0,y0+4):
            for x in range(x0,x0+5): moved[y*80+x] = 30
    assert same_moving_player(player, replace(player, sample=bytes(moved)), require_pause=False)
    assert not same_moving_player(player, replace(player, sample=bytes(moved)), require_pause=True)


def test_player_receipt_survives_small_title_transcription_and_keeps_video_identity():
    from lamtools_core.local_models.realtime_desktop import player_receipt
    view = View("missing-pixels", 896, 504, 1, "Generic media app", b"", 4)
    title = "Advanced Calculus Lesson 4 - Integration"
    template = 'PLAYER {"title":"%s","position":121,"duration":90,"pause":false,"area":[73,51,566,449]}'
    state, player = player_receipt(template % "Advanced Calculus Lession 4 - Integration", (title,), view)
    assert state == "dark_or_static" and player is not None and player.title == title
    assert player.elapsed is None and player.duration is None
    assert player_receipt(template % "Advanced Calculus Lession 5 - Integration", (title,), view) == ("different_title", None)
    assert player_receipt(template % "Advanced Calculus Lesson 4 - Differentiation", (title,), view) == ("different_title", None)
    assert player_receipt(template % "Advanced Calculus Lesson", (title,), view) == ("different_title", None)


@pytest.mark.asyncio
async def test_known_player_is_sampled_again_without_relocating_it_with_the_model():
    import base64, io
    from PIL import Image, ImageDraw
    from lamtools_core.local_models.realtime_desktop import ResultCard, SEARCH_RECEIPT, PLAY_RECEIPT, PLAY_CLOCK

    def frame(mark):
        image=Image.new('L',(800,450),240)
        draw=ImageDraw.Draw(image)
        draw.rectangle((220,90,330,160),fill=10)
        if mark >= 1: draw.rectangle((230,190,400,235),fill=45)
        if mark >= 2: draw.rectangle((420,250,580,300),fill=85)
        with io.BytesIO() as out:
            image.save(out,'PNG')
            return base64.b64encode(out.getvalue()).decode()

    search=View('search',800,450,3,'Search',b'a',10,pid=55)
    card=ResultCard('Linear Algebra Lesson 1',155,212,3,800,450,'algebra')
    player=replace(search, hwnd=4, title=card.title)
    views=iter([search,*[replace(player,jpeg=frame(n)) for n in (0,1,1,2,2,2)]])
    calls=[]
    async def observe(_): return next(views)
    async def act(*_): return 'click delivered'
    async def model(prompt,*_):
        calls.append(prompt)
        if prompt == SEARCH_RECEIPT:
            return 'RESULTS {"query":"algebra","title":"Linear Algebra Lesson 1","x":155,"y":212}'
        if prompt == PLAY_CLOCK: return "WAIT"
        assert calls.count(PLAY_RECEIPT) == 1
        return 'PLAYER {"title":"Linear Algebra Lesson 1","position":null,"duration":55,"pause":false,"area":[50,40,690,375]}'
    outcome,_=await run_turn(Turn('play the first video',first_result=card),observe,act,model,lambda:True)
    assert outcome == 'verified' and calls[:2] == [SEARCH_RECEIPT,PLAY_RECEIPT] and calls.count(PLAY_RECEIPT)==1


@pytest.mark.asyncio
async def test_search_rechecks_uncertain_native_write_without_reasking_model_and_tolerates_wait():
    from lamtools_core.local_models.realtime_desktop import OPERATE, SEARCH_RECEIPT
    search=View('view',800,450,3,'App',b'a',10,pid=55)
    current=iter([search,search,search,
                  replace(search,digest=b'b'),replace(search,digest=b'c'),replace(search,digest=b'd')])
    async def observe(_): return next(current)
    replies=iter(('STEP {"action":"replace_text","x":150,"y":40,"text":"algebra"}',
                  'RESULTS {"query":"algebra","title":"A lecture in algebra","x":140,"y":200}',
                  'WAIT',
                  'RESULTS {"query":"algebra","title":"A lecture in algebra","x":140,"y":200}'))
    commands=[]
    async def act(view, command):
        commands.append(command['action'])
        if len(commands)==1: return 'click delivered; field not verified as editable (uncertain), inspect before typing'
        if len(commands)==2: return 'verified editable field contains the requested literal text; it has NOT been submitted'
        return 'key delivered; verify the screen'
    prompts=[]
    async def model(prompt,*_):
        prompts.append(prompt)
        return next(replies)
    result,_=await run_turn(Turn('search algebra',operation='search',query_text='algebra'),observe,act,model,lambda:True)
    assert result == 'verified'
    assert prompts == [OPERATE,SEARCH_RECEIPT,SEARCH_RECEIPT,SEARCH_RECEIPT]
    assert commands == ['replace_text','replace_text','key']


@pytest.mark.asyncio
async def test_search_provider_timeout_uses_focused_readback_before_typing_and_submitting():
    from lamtools_core.local_models.realtime_desktop import OPERATE, SEARCH_FIELD, SEARCH_RECEIPT
    view = View("image",800,450,3,"App",b"a",11,pid=1)
    replies = iter((
        'STEP {"action":"replace_text","x":160,"y":40,"text":"calculus"}',
        'OBSERVE',
        'FIELD {"x":170,"y":40,"state":"visible","value":null}',
        'FIELD {"x":171,"y":40,"state":"focused","value":null}',
        'FIELD {"x":172,"y":40,"state":"focused","value":"calculus"}',
        'RESULTS {"query":"calculus","title":"First calculus lesson","x":160,"y":210}',
        'RESULTS {"query":"calculus","title":"First calculus lesson","x":160,"y":210}',
    ))
    actions=[]; prompts=[]
    async def observe(_):
        return replace(view,digest=b"b") if actions and actions[-1].get("keys")==["enter"] else view
    async def model(prompt,*_):
        prompts.append(prompt)
        return next(replies)
    async def act(_, action):
        actions.append(action)
        if action["action"]=="replace_text":
            return "field value not verified (provider timeout)"
        return "ordinary input delivered"
    result,_ = await run_turn(Turn("search calculus",operation="search",query_text="calculus"),
                              observe,act,model,lambda:True)
    assert result == "verified"
    assert prompts == [OPERATE]*2+[SEARCH_FIELD]*3+[SEARCH_RECEIPT]*2
    assert [a["action"] for a in actions] == ["replace_text"]*3+["click","key","type","key"]
    assert actions[-2]["text"] == "calculus" and actions[-1]["keys"] == ["enter"]


@pytest.mark.asyncio
async def test_unchanged_home_thumbnail_is_not_a_result_even_when_visual_model_claims_results():
    import base64, io
    from PIL import Image, ImageDraw
    from lamtools_core.local_models.realtime_desktop import SEARCH_RECEIPT
    def picture(dropdown):
        img=Image.new('RGB',(800,450),'white')
        draw=ImageDraw.Draw(img)
        for x in range(100,201,10):
            draw.rectangle((x,165,x+5,230),fill='black')
        if dropdown: draw.rectangle((400,20,600,130),fill='silver')
        with io.BytesIO() as out:
            img.save(out,'PNG')
            return base64.b64encode(out.getvalue()).decode()
    home=View(picture(False),800,450,3,'Test Explorer',b'home',10,pid=55)
    box=replace(home,jpeg=picture(True),digest=b'box')
    views=iter([home,box,home,home,home,home,home])
    async def observe(_): return next(views)
    async def act(_, action): return 'verified editable field contains the requested literal text; it has NOT been submitted' if action['action']=='replace_text' else 'key delivered; verify the screen'
    asks=iter(('STEP {"action":"replace_text","x":500,"y":40,"text":"algebra"}',
               'BLOCKED {"reason":"No real results yet"}'))
    async def model(prompt,*_):
        if prompt==SEARCH_RECEIPT:
            return 'RESULTS {"query":"algebra","title":"Unchanged Home Card","x":150,"y":200}'
        return next(asks)
    outcome,_=await run_turn(Turn('search for algebra',operation='search',query_text='algebra'),
                             observe,act,model,lambda:True,lambda *_: pytest.fail('Home is not a search result'))
    assert outcome=='blocked'
