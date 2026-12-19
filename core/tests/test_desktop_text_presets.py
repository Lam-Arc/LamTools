"""Desktop text uses typed model tools, not low-level marks or executable markup."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.http.routes import create_core_router
from lamtools_core.overlay import text_presets
from lamtools_core.tool import ToolCall
from lamtools_core.tool import default_toolbox as toolbox


@pytest.mark.asyncio
async def test_tool_schema_to_loopback_state(monkeypatch, tmp_path):
    monkeypatch.setattr(toolbox, "windows_desktop_available", lambda: True)
    t = [100.0]
    monkeypatch.setattr(text_presets.time, "time", lambda: t[0])
    model = toolbox.build_core_toolbox(work_root=tmp_path, loaded_skill_roots=[], data_dir=tmp_path,
                                       approval_policy="require", permission_preset="ask")
    spec = {row["function"]["name"]: row["function"]["parameters"] for row in model.model_tools()}
    assert "desktop_overlay" not in spec
    fields = {"desktop_subtitle": {"text", "follow_id"}, "desktop_danmaku": {"lines"},
              "desktop_canvas": {"svg", "view_id", "interactive", "finish"}}
    for name, properties in fields.items():
        assert set(spec[name]["properties"]) == properties
        assert set(spec[name]["required"]) == properties  # strict adapter, optional ones are nullable
        assert spec[name]["additionalProperties"] is False
    assert set(spec["desktop_canvas"]["properties"]["finish"]["type"]) == {"boolean", "null"}
    assert any(spec.name == "desktop_overlay" for spec in model.tool_specs())
    store = text_presets.DesktopText()
    monkeypatch.setattr(text_presets, "TEXT_PRESETS", store)

    async def execute(name, **args):
        return await model.execute(ToolCall(id=name, name=name, arguments=args))
    subtitle = await execute("desktop_subtitle", text="潮声。我们朝前走。"*8)
    danmaku = await execute("desktop_danmaku", lines=["第"+str(n)+"条" for n in range(12)])
    canvas = await execute("desktop_canvas", svg="<g><rect x='10' y='20' width='40' height='60' fill='white'/><text x='12' y='25'>字</text></g>")
    assert subtitle.status == danmaku.status == canvas.status == "ok"
    assert (await execute("desktop_canvas", svg="<script>alert(1)</script>")).status == "failed"
    assert (await execute("desktop_subtitle", text="示例", ttl=100)).status != "ok"
    assert (await execute("desktop_danmaku", lines=[" "])).status != "ok"
    assert (await execute("desktop_danmaku", lines=["一句"], font="serif")).status != "ok"
    app=FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    local=TestClient(app, client=("127.0.0.1", 55123))
    remote=TestClient(app, client=("192.0.2.3", 55123))
    path="/api/core/overlay/presets"
    response=local.get(path)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert remote.get(path).status_code == 403
    assert local.post(path,json={"html":"<script>"}).status_code == 405
    state=response.json()
    pages=state["subtitle"]["pages"]
    assert len(pages)>1 and [p["ends_at"] for p in pages[:-1]] == [p["starts_at"] for p in pages[1:]]
    assert all(1 <= len(p["text"]) <= 54 for p in pages)
    items=state["danmaku"]["items"]
    assert [i["lane"] for i in items] == list(range(6))*2
    assert all(items[i+6]["starts_at"] > items[i]["ends_at"] for i in range(6))
    assert local.get("/api/core/overlay/state").json()["marks"] == []
    assert state["canvas"]["shapes"][0]["children"][1] == {"tag":"text","attrs":{"x":"12","y":"25"},"text":"字"}
    assert (await execute("desktop_canvas", svg="<circle cx='10' cy='10' r='4'/>")).status == "ok"
    new_state = local.get(path).json()
    assert new_state["canvas"]["id"] != state["canvas"]["id"]
    assert new_state["subtitle"] == state["subtitle"] and new_state["danmaku"] == state["danmaku"]
    t[0] = 105.0
    assert local.get(path).json()["canvas"] is not None
    t[0]=60+100
    assert local.get(path).json() == {"subtitle":None,"danmaku":None,"canvas":None}


def test_no_text_tools_for_nonwindows(monkeypatch):
    monkeypatch.setattr(toolbox, "windows_desktop_available", lambda: False)
    assert not {"desktop_subtitle", "desktop_danmaku", "desktop_canvas"} & {
        spec["function"]["name"] for spec in toolbox.core_model_tools()
    }


def test_text_keeps_literals_and_discards_control_characters():
    store=text_presets.DesktopText()
    store.subtitle("<b>文\u202e字</b>")
    assert store.snapshot()["subtitle"]["pages"][0]["text"] == "<b>文字</b>"
    with pytest.raises(ValueError):
        store.subtitle("\n".join(["过多行"]*15))


@pytest.mark.parametrize("svg", [
    "<rect onload='alert(1)'/>", "<foreignObject><div>HTML</div></foreignObject>",
    "<image href='https://example.invalid/'/>", "<path d='M0 0' fill='url(#a)'/>",
    "<g style='fill:red'/>", "<text font-family='url(https://example.invalid/f)'>x</text>",
    "<text font-family='x; position:fixed'>x</text>", "<text font-weight='url(x)'>x</text>", "<!DOCTYPE svg [<!ENTITY x 'a'>]><text>&x;</text>",
    "<svg xmlns='http://example.invalid'><text>x</text></svg>",
    "<rect width='1e500'/>", "<svg viewBox='0 0 100 200'><rect/></svg>",
])
def test_canvas_rejects_active_or_bad_content(svg):
    from lamtools_core.overlay.canvas import parse_svg
    with pytest.raises(ValueError):
        parse_svg(svg)

def test_canvas_preserves_common_safe_label_styles_used_by_agent():
    from lamtools_core.overlay.canvas import parse_svg

    [group, plain] = parse_svg(
        "<g font-family='Microsoft YaHei, sans-serif' font-size='22' font-weight='bold'>"
        "<text x='700' y='420' text-anchor='middle' dominant-baseline='middle'>Attention</text></g>"
        "<text x='123' y='456' font-family='Microsoft YaHei' font-weight='600' font-style='italic'>V</text>"
    )
    assert group["attrs"] == {"font-family": "Microsoft YaHei, sans-serif", "font-size": "22", "font-weight": "bold"}
    assert group["children"][0]["attrs"]["dominant-baseline"] == "middle"
    assert plain["attrs"]["font-weight"] == "600"


def test_subtitle_reading_windows_and_submission_order(monkeypatch):
    from lamtools_core.overlay import text_presets

    now = 100.0
    monkeypatch.setattr(text_presets.time, "time", lambda: now)
    store = text_presets.DesktopText()
    assert store.subtitle("短。") == {"pages": 1, "queued": False}
    now += .2
    assert store.subtitle("长" * 38) == {"pages": 1, "queued": True}
    assert store.subtitle("中" * 31 + "\n尾。") == {"pages": 2, "queued": True}
    pages = store.snapshot()["subtitle"]["pages"]
    assert [page["text"] for page in pages] == ["短。", "长" * 38, "中" * 31, "尾。"]
    assert [page["entrance"] for page in pages] == [True, True, True, False]
    assert pages[0]["starts_at"] == pytest.approx(100.85)
    assert [page["starts_at"] for page in pages[1:]] == [page["ends_at"] for page in pages[:-1]]
    assert [page["fade_at"] - page["full_at"] for page in pages] == pytest.approx([3.6, 7.9, 6.85, 3.6])
    assert [page["ends_at"] - page["fade_at"] for page in pages] == pytest.approx([.23] * 4)
    assert pages[1]["full_at"] - pages[1]["starts_at"] == pytest.approx(.52 + 38/35)
    assert pages[-1]["full_at"] - pages[-1]["starts_at"] == pytest.approx(.24)
    now = pages[0]["ends_at"]
    assert [page["text"] for page in store.snapshot()["subtitle"]["pages"]] == ["长" * 38, "中" * 31, "尾。"]
    now = pages[-1]["ends_at"]
    assert store.snapshot()["subtitle"] is None


def test_subtitle_queue_limit_does_not_overwrite_existing_pages(monkeypatch):
    from lamtools_core.overlay import text_presets

    monkeypatch.setattr(text_presets.time, "time", lambda: 100.0)
    store = text_presets.DesktopText()
    for _ in range(24):
        store.subtitle("短。")
    before = store.snapshot()["subtitle"]
    with pytest.raises(ValueError):
        store.subtitle("不能挤走已提交字幕")
    assert store.snapshot()["subtitle"] == before
    assert text_presets.subtitle_read_seconds("Please read this before continuing to the next active task.") > 5
