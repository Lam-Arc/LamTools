import time
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import realtime_desktop as desktop
from lamtools_core.local_models.realtime_agent import _Message, _RealtimeTools
from lamtools_core.tool import ToolCall


def task(parts=(), *, browser=True):
    owner = SimpleNamespace(error=None, monitor=(0, 0, 896, 504), screen=None,
                            frame=SimpleNamespace(captured_at=round(time.time()*1000)))
    tools = _RealtimeTools(SimpleNamespace(session=owner), owner)
    window = SimpleNamespace(class_name="Chrome_WidgetWin_1" if browser else "OrdinaryEditor")
    sample = SimpleNamespace(started_at=time.monotonic(), window=window)
    tools.view = desktop.View("", 896, 504, 131, "Example", b"sample", 39, sample=sample)
    tools.view_id = "latest-frame"
    tools.append_user_messages([_Message(str(n), text, {"turn":turn}) for n,(turn,text) in enumerate(parts)])
    dispatched = []

    async def act(view, args):
        assert args["_live"]()
        dispatched.append((view.hwnd, args))
        return "received"

    async def open_web_verified(host, live):
        assert live()
        dispatched.append(("website", host.host))
        return "verified", "observed"

    tools.backend = SimpleNamespace(act=act, open_web_verified=open_web_verified)
    tools.backend_open = True
    return tools, dispatched


def tool(action, **args):
    return ToolCall("test", "realtime_desktop", {"action": action, **args})


@pytest.mark.asyncio
@pytest.mark.parametrize(("parts", "literal", "proof"), [
    ([(2,"在站内搜索高等数"),(3,"学")], "高等数学", None),
    ([(1,"把这串放进地址栏然后按回"),(2,"车")], "https://sample.org/", "进入目标页面"),
    ([(1,"搜索高等数"),(1,"学")], "高等数学", "上一轮要求：改去另一个网址"),
    ([(1,"在网页上找微积分课")], "高等数学", "Look up a calculus lecture"),
])
async def test_browser_submit_accepts_paraphrase_fragments_and_ignores_stale_evidence(parts, literal, proof):
    t, dispatched = task(parts)
    args = {"frame_id":"latest-frame", "text":literal}
    if proof is not None:
        args["evidence"] = proof
    result = await t.execute(tool("type_and_submit", **args))
    assert result.status == "ok"
    assert len(dispatched) == 1 and dispatched[0][1]["text"] == literal
    assert dispatched[0][1]["_submission_key"]
    assert "evidence" not in dispatched[0][1]


@pytest.mark.asyncio
async def test_evidence_does_not_restart_an_ended_task():
    t, dispatched = task()
    result = await t.execute(tool("type_and_submit", frame_id="old", text="高等数学", evidence="搜索高等数学"))
    assert result.status == "failed"
    assert not dispatched


@pytest.mark.asyncio
async def test_dedicated_http_navigation_needs_only_host_not_a_copied_clause():
    for extra in ({}, {"evidence": "open the target website from a prior request"}):
        t, dispatched = task([(4,"请在浏览器打开维基百科网站")])
        result = await t.execute(tool("open_website", host="wikipedia.org", **extra))
        assert result.status == "ok" and dispatched == [("website", "wikipedia.org")]
    t, dispatched = task([(2,"请在浏览器打开 wikipedia.org")])
    for host in ("javascript:alert", "127.0.0.1", "wikipedia.org@other.org"):
        assert (await t.execute(tool("open_website", host=host))).status == "blocked"
    assert not dispatched


@pytest.mark.asyncio
async def test_general_key_does_not_expand_the_separate_submit_action():
    t, dispatched = task([(1,"找一下网页结果")])
    assert (await t.execute(tool("key", frame_id="latest-frame", keys=["enter"]))).status == "blocked"
    assert not dispatched
