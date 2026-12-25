"""Loopback HTTP -> standard Agent -> desktop tools -> a private real Edge page."""
import asyncio
import base64
import io
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from PIL import Image

from lamtools_core.computer_use import session as sessions
from lamtools_core.local_models import binding, realtime_capture as capture, realtime_desktop as desktop
from lamtools_core.local_models.realtime import Realtime, create_realtime_router
from lamtools_core.local_models.realtime_agent import RealtimeMainAgent
from lamtools_core.runtime import RuntimeTaskRegistry


@pytest.mark.asyncio
@pytest.mark.parametrize("scene", ["unlabelled_web", "ordinary_editor", "optional_verified_search"])
async def test_real_edge_input_through_standard_realtime_path(scene, monkeypatch, fake_native_monitor):
    executable = os.environ.get("SUNDAY_CLEAN_TEST_EDGE")
    if not executable:
        pytest.skip("Set SUNDAY_CLEAN_TEST_EDGE for the real private Edge fixture")
    from playwright.async_api import async_playwright

    display = capture.Display("loopback-input-monitor", (-896, 80, 896, 504))
    bounds = display.bounds
    native = {"name":display.name, "bounds":list(bounds)}
    state = fake_native_monitor(display)
    web = scene != "ordinary_editor"
    verified = scene == "optional_verified_search"
    state.info.class_name = "Chrome_WidgetWin_1" if web else "OrdinaryEditor"
    monkeypatch.setattr(sessions, "_current", None)
    monkeypatch.setattr(capture.win32, "IS_WINDOWS", True)
    monkeypatch.setattr(capture.win32, "root_window", lambda hwnd: hwnd)
    monkeypatch.setattr(capture.win32, "window_from_point", lambda *_: state.info.hwnd)
    monkeypatch.setattr(capture.win32, "input_since", lambda *_: 0)
    monkeypatch.setattr(capture.win32, "cursor_position", lambda: (0,0))
    # No browser-control ref, searchbox role, or accessibility provider in the
    # standard routes. The verified convenience uses only the mapped focus probe.
    monkeypatch.setattr(desktop.NativeDesktop, "_accessibility", lambda *_, **kwargs: ((), None, False, (), 0))

    width,height = capture.frame_size(bounds[2],bounds[3])
    driver = await async_playwright().start()
    browser = await driver.chromium.launch(executable_path=executable, headless=True,
                                           args=["--disable-background-networking"])
    page = await browser.new_page(viewport={"width":width,"height":height})
    await page.route("**/*", lambda route: route.abort())
    if scene == "ordinary_editor":
        x,y,bx,by = 530,272,160,318
        spoken, literal, wanted = "把课堂笔记填上，再去掉末尾多出的字", "课堂纪要末", "课堂纪要"
        edit = '<textarea id="entry"></textarea>'
    elif verified:
        x,y,bx,by = 401,154,690,154
        spoken, literal, wanted = "在这页找微积分教程", "高等数学", "高等数学"
        edit = '<input id="entry" type="search" aria-label="站内搜索">'
    else:
        x,y,bx,by = 129,215,575,285
        spoken, literal, wanted = "在这个网页搜索一本教材", "高等数学", "高等数学"
        edit = '<input id="entry" type="text">'
    await page.set_content(f"""<style>
    body {{background:#18213b;color:white;font:18px sans-serif}} #entry {{position:absolute;left:{x-60}px;top:{y-15}px;width:120px;height:30px}}
    button {{position:absolute;left:{bx-48}px;top:{by-15}px;width:96px;height:30px}}
    </style><h1>Private desktop fixture</h1>{edit}<button id=commit>应用</button><output id=result></output>
    <script>window.submissions=0;window.operations=[];
    function apply(){{ submissions++;result.textContent=entry.value;document.body.style.background='#194638'; }}
    commit.onclick=apply;entry.addEventListener('keydown',e=>{{ operations.push(e.key);if(e.key==='Enter')apply();if(e.key==='F5'||e.key==='F11')e.preventDefault(); }});
    </script>""")
    assert await page.get_by_role("searchbox").count() == (1 if verified else 0)
    if verified:
        await page.locator('#entry').focus()

    async def screenshot():
        with Image.open(io.BytesIO(await page.screenshot(type="png"))) as image:
            return image.convert("RGB").tobytes("raw", "BGRX")

    pixels = await screenshot()
    effects = []
    loop = asyncio.get_running_loop()
    def dispatch(effect, *args):
        async def deliver():
            nonlocal pixels
            try:
                await effect(*args)
                state.tick += 1
                pixels = await screenshot()
            finally:
                effects.append((effect.__name__, args))
        asyncio.run_coroutine_threadsafe(deliver(), loop).result(timeout=5)

    async def click(sx,sy):
        await page.mouse.click((sx-bounds[0])*width/bounds[2], (sy-bounds[1])*height/bounds[3])
    async def text(value):
        await page.keyboard.insert_text(value)
    async def key(keys):
        assert len(keys) == 1
        await page.keyboard.press({"backspace":"Backspace", "enter":"Enter", "f5":"F5", "f11":"F11"}[keys[0]])
    monkeypatch.setattr(capture.win32,"sample_physical_display",lambda *_:pixels)
    monkeypatch.setattr(capture.win32,"mouse_click",lambda sx,sy,**_:dispatch(click,sx,sy))
    monkeypatch.setattr(capture.win32,"type_text",lambda s:dispatch(text,s))
    def press_keys(keys):
        dispatch(key, tuple(keys))
        return tuple(keys)
    monkeypatch.setattr(capture.win32,"press_keys",press_keys)
    def no_provider():
        pytest.fail("ordinary click/type/key asked the accessibility provider")
    if verified:
        async def read_edit(expected):
            assert await page.locator('#entry:focus').count() == 1
            value = await page.locator('#entry').input_value()
            return (6, 91), "empty" if not value else "match" if value==expected else "other", "search"
        def focused_web_edit(hwnd,expected,*,search_only):
            assert hwnd == state.info.hwnd and not search_only
            return asyncio.run_coroutine_threadsafe(read_edit(expected), loop).result(timeout=3)
        monkeypatch.setattr(desktop,"shared_helper",lambda:SimpleNamespace(focused_web_edit=focused_web_edit))
    else:
        monkeypatch.setattr(desktop,"shared_helper",no_provider)

    if verified:
        plan = [{"action":"type_and_submit","text":literal,"evidence":"stale unrelated wording"}]
    else:
        plan = [{"action":"click","x":x,"y":y}, {"action":"type","text":literal}]
        if not web:
            plan.extend({"action":"key","keys":[key]} for key in ("backspace", "f5", "f11"))
        plan.append({"action":"click","x":bx,"y":by})
    calls,captions = [],[]
    class Provider(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self,*_): pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            n = len(calls);calls.append(body)
            observation = body['messages'][-1]['content']
            lab = json.loads(observation[0]['text'].split('instruction). ',1)[1]); assert lab['actionable']
            bmp = base64.b64decode(observation[1]['image_url']['url'].split(',',1)[1]); assert len(bmp)>2000
            if n<len(plan):
                vals={"frame_id":lab['frame_id'],**plan[n]}
                delta={"tool_calls":[dict(index=0,id=f"op-{n}",type="function",function={
                    "name":"realtime_desktop","arguments":json.dumps(vals,ensure_ascii=False)})]}
                finish="tool_calls"
            else:
                delta,finish={"content":"操作已结束。"},"stop"
            out=('data: '+json.dumps({'choices':[dict(index=0,delta=delta,finish_reason=finish)]})+'\n\ndata: [DONE]\n\n').encode()
            self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',len(out))
            self.end_headers();self.wfile.write(out)
    provider = ThreadingHTTPServer(("127.0.0.1",0),Provider)
    thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
    endpoint=binding.LiveEndpoint('strata','test',f'http://127.0.0.1:{provider.server_port}/v1',"fixture-vision-model",'loopback',lambda:True)
    monkeypatch.setattr(binding,"_live",endpoint)
    registry=RuntimeTaskRegistry()
    service=Realtime(SimpleNamespace(endpoint=endpoint,active={"tide":True,"capability":"multimodal"}),
                     subtitle=captions.append,main_agent_factory=lambda rt,c:RealtimeMainAgent(rt,c,registry))
    app=FastAPI();app.include_router(create_realtime_router(service,native_token='local-test'),prefix='/api/core')
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen()
    uv=uvicorn.Server(uvicorn.Config(app,lifespan='off',log_level='error'))
    core=asyncio.create_task(uv.serve(sockets=[sock]))
    try:
        async with asyncio.timeout(6):
            while not uv.started: await asyncio.sleep(.01)
        async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{sock.getsockname()[1]}',trust_env=False) as client:
            sid='a'*32
            async def send(action,**args):
                return await client.post('/api/core/realtime',headers={'X-Sunday-Models':'local-test','Origin':'http://tauri.localhost'},
                                         json=dict(action=action,id=sid,**args))
            assert (await send('start',nativeDisplay=native)).status_code == 200
            async with asyncio.timeout(5):
                while service.session.screen.latest() is None:await asyncio.sleep(.01)
            res=await send('input',text=spoken,seq=1,speaking=False,speechNode=dict(turn=3,reason='turn_end',offset=len(spoken)))
            assert res.status_code == 200 and res.json()['speechReceipt']['offset']==len(spoken)
            async with asyncio.timeout(8):
                while not captions:await asyncio.sleep(.01)
            assert (await send('stop')).json()['state']=='stopped'
        assert await page.locator('#result').inner_text()==wanted
        assert await page.evaluate('window.submissions')==1
        assert [name for name,_ in effects] == (['text','key'] if verified else
                ['click','text','click'] if web else ['click','text','key','key','key','click'])
        if not web:
            assert await page.evaluate('window.operations') == ['Backspace', 'F5', 'F11']
        assert len(calls)==len(plan)+1
        receipts = [m.get('content') for m in calls[-1]['messages'] if m['role']=='tool']
        assert len(receipts) == len(plan) and all('输入回执' in str(content) for content in receipts), receipts
        print(f'{scene}: {len(calls)} loopback model requests; {len(effects)} input effects; {wanted}; no public requests')
    finally:
        await service.close();uv.should_exit=True;await core
        await asyncio.to_thread(provider.shutdown);provider.server_close();thread.join(1)
        await browser.close();await driver.stop()
