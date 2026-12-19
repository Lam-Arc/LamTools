import asyncio
import json
from types import SimpleNamespace

from lamtools_core.local_models import realtime_desktop as d


def command(evidence, host):
    return "WEB " + json.dumps(dict(evidence=evidence, host=host), ensure_ascii=False)


def test_website_intent_uses_dedicated_browser_route_from_exact_words():
    user = "请用浏览器打开例子网站。下一步先等我说完。"
    line = command("请用浏览器打开例子网站", "sample.org")
    turn = d.parse_web_turn(line, user)
    assert turn is not None and turn.operation == "open_web" and turn.web_host == "sample.org"
    assert turn.window is None
    assert d.parse_web_turn(line, "请打开其他软件") is None
    partial = "请在浏览器打开样例"
    old_style = "ACT " + json.dumps(dict(goal="打开样例", evidence=partial), ensure_ascii=False)
    assert d.parse_desktop_turn(old_style, partial, False) is None
    assert d.parse_web_turn(command(partial, "sample.org"), partial).web_host == "sample.org"
    app = "打开 Microsoft Edge 浏览器"
    ordinary = "ACT " + json.dumps(dict(goal=app, evidence=app), ensure_ascii=False)
    turn = d.parse_desktop_turn(ordinary, app, False)
    assert turn.operation == "launch_app" and turn.app_name == "Microsoft Edge"
    assert turn.web_host is None


def test_only_plain_public_host_and_no_conflicting_dictated_hostname():
    evidence = "请在浏览器打开 sample.org。"
    assert d.parse_web_turn(command(evidence, "sample.org"), evidence)
    assert d.parse_web_turn(command(evidence, "different.org"), evidence) is None
    for bad in ["example.org/path", "https://a.org", "a.org@b.org", "a.org:88", "127.0.0.1", "example.local",
                "example.org?data=abc", " foo.org", "x.org\\bar", "a.org#id", "a..org"]:
        assert d.public_web_host(bad) is None
    assert d.browser_address_host("HTTPS://WWW.Example.ORG/something?not-needed=one") == "www.example.org"
    assert d.browser_address_host("https://alice:secret@example.org") is None


def test_refuses_guesses_negation_and_non_navigation():
    for text in ["不要在浏览器打开这个网站", "如何用浏览器访问例子网站？",
                 "在浏览器里搜索例子网站", "请打开例子网站", "在浏览器里登录例子网站",
                 "比如用浏览器打开例子网站", "浏览器也有很多网站"]:
        assert d.parse_web_turn(command(text, "sample.org"), text) is None


def test_browser_open_waits_for_painted_target_and_performs_one_native_action(monkeypatch):
    desk = d.NativeDesktop((0, 0, 1920, 1080))
    desk._require_owner = lambda: SimpleNamespace(user_took_over=lambda: False)
    def view(handle, host=None, doc=False, visible=b"x"):
        return d.View("", 896, 504, handle, "", visible, 0, browser_host=host, browser_document=doc)
    seen = iter([view(1), view(3, "bad.org", True), view(4, "www.sample.org", False),
                 view(4, "www.sample.org", True), view(4, "www.sample.org", True)])
    actions = []
    async def observe(live):
        return next(seen)
    async def open_page(previous, host, live):
        actions.append((previous.hwnd, host))
    desk.observe = observe
    desk.activate_public_webpage = open_page
    desk._has_painted_content = lambda hwnd: hwnd == 4
    assert asyncio.run(desk.open_web_verified("sample.org", lambda: True)) == ("verified", "已在浏览器打开「sample.org」。")
    assert actions == [(1, "sample.org")]
