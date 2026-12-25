import asyncio
import time
from types import SimpleNamespace

from lamtools_core.local_models import realtime_desktop as d


def test_only_plain_public_host_and_supported_browser_address():
    assert d.public_web_host("EXAMPLE.ORG") == "example.org"
    for bad in ["example.org/path", "https://a.org", "a.org@b.org", "a.org:88", "127.0.0.1", "example.local",
                "example.org?data=abc", " foo.org", "x.org\\bar", "a.org#id", "a..org"]:
        assert d.public_web_host(bad) is None
    assert d.browser_address_host("HTTPS://WWW.Example.ORG/something?not-needed=one") == "www.example.org"
    assert d.browser_address_host("https://alice:secret@example.org") is None


def test_browser_open_waits_for_painted_target_and_performs_one_native_action(monkeypatch):
    desk = d.NativeDesktop((0, 0, 1920, 1080))
    desk._require_owner = lambda: SimpleNamespace(user_took_over=lambda: False)
    def view(handle, host=None, doc=False, visible=b"x", seq=1):
        return d.View("", 896, 504, handle, "", visible, 0, browser_host=host, browser_document=doc, sample=SimpleNamespace(painted=handle==4, seq=seq))
    seen = iter([view(3, "bad.org", True), view(4, "www.sample.org", False),
                 view(4, "www.sample.org", True, seq=4), view(4, "www.sample.org", True, seq=5)])
    actions = []
    async def observe(live, **_):
        return next(seen)
    async def open_page(host, live):
        actions.append(host.host)
    desk.observe = observe
    desk.activate_public_webpage = open_page
    assert asyncio.run(desk.open_web_verified(d.public_web_target("sample.org"), lambda: True)) == ("verified", "已在浏览器打开「sample.org」。")
    assert actions == ["sample.org"]


def test_ordinary_public_non_ascii_page_is_verified_against_its_encoded_browser_address():
    target = d.public_web_target("http://example.org/课程?id=二#这章", require_scheme=True)
    assert target and target.page
    assert target.matches("example.org", "https://example.org/%e8%af%be%e7%a8%8b?id=%e4%ba%8c#%e8%bf%99%e7%ab%a0")
    assert not target.matches("example.org", "https://example.org/%e8%af%be%e7%a8%8b?id=3#%e8%bf%99%e7%ab%a0")


def test_slow_browser_returns_pending_without_waiting_fourteen_seconds():
    desk = d.NativeDesktop((0, 0, 1920, 1080))
    launches = []
    observations = []
    async def open_page(target, live):
        launches.append(target.host)
    async def observe(live, **_):
        observations.append(True)
        await asyncio.Event().wait()
    desk.activate_public_webpage = open_page
    desk.observe = observe
    start = time.monotonic()
    status, message = asyncio.run(desk.open_web_verified(d.public_web_target("sample.org"), lambda: True))
    assert time.monotonic() - start < 2.0
    assert launches == ["sample.org"]
    assert observations
    assert status == "pending"
    assert message
