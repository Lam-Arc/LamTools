"""Production desktop assets + sandboxed package + real EasyNet, with isolated native status fixtures."""
import asyncio
import hashlib
import importlib
import json
import mimetypes
import socket
import tempfile
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright, expect

from accept_routes import ROOT
from lamtools_core.plugin_system.jsonc import load_jsonc_text

# user:“尤其是代理、加速和下载的关系”+(仅用回环文件，原生语音/更新接口不安装、不访问用户服务)
BUILD = Path(__file__).resolve().parents[3] / ".build"
PACKAGE = "lamtools_core.plugins.bundled.network-exploration"
BACKEND = importlib.import_module(PACKAGE + ".backend")
OPS = importlib.import_module(PACKAGE + ".ops")
SEED = """
if (window === top) {
  localStorage.setItem('lamtools.core.first-run.v1',JSON.stringify({version:1,dismissed:true}));
  localStorage.setItem('lamtools.update.autoCheck','false');
  window.nativeCalls=[];
  window.__TAURI_INTERNALS__={
    metadata:{currentWindow:{label:'main'},currentWebview:{label:'main',windowLabel:'main'}},
    transformCallback(fn){ const id=++this.id; window['_'+id]=fn;return id },id:0,
    unregisterCallback(id){delete window['_'+id]},convertFileSrc(){return '/fixture'},
    async invoke(cmd,args){
      if(cmd==='get_api_base')return location.origin;
      if(cmd==='get_app_info')return {name:'Sunday',version:'0.4.2'};
      if(cmd==='plugin:event|listen')return ++this.id;
      if(cmd==='native_dictation'||cmd==='native_read_aloud'){
        const kind=args.request.kind;
        nativeCalls.push([cmd,kind]);
        if(kind==='workshop_download_status')return {busy:true,setup:{state:'preparing',phase:'download',knownBytes:20000,currentBytes:7500,currentTotal:20000},voices:[]};
        if(kind!=='status')throw Error('native write denied');
        return {busy:true,phase:'download',progress:45,downloadReceivedBytes:45000,downloadTotalBytes:100000,ready:[],downloads:{mixed:100000},trained:{available:true,ready:false,bytes:100000}};
      }
      return null;
    }
  };
  window.__TAURI_EVENT_PLUGIN_INTERNALS__={unregisterListener(){}};
}
"""


async def run(folder):
    mimetypes.add_type("text/javascript", ".mjs")
    server = FastAPI()
    server.add_middleware(CORSMiddleware,allow_origins=["null"],allow_methods=["GET"])
    sample = folder / "sample.bin"
    sample.write_bytes(bytes(range(256))*32768)
    digest = hashlib.sha256(sample.read_bytes()).hexdigest()
    sock = socket.socket()
    sock.bind(("127.0.0.1",0))
    origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
    ctx = SimpleNamespace(app_data_dir=folder)
    runtime = BACKEND.NetworkRuntime(ctx)
    ctx.service = lambda key: runtime if key=="easynet" else None
    manifest = json.loads((ROOT/"plugin.json").read_bytes())
    allowed = {"easynet."+n for n in ("status","transfer.add","transfer.action","transfer.list",
               "transfer.verify","transfer.recover","interfaces","system.inspect")}
    declared = {r["name"] for r in load_jsonc_text(ROOT/"operations.json")["operations"]}
    assert allowed <= declared
    pages = [dict(p,plugin="easynet",version=manifest["version"],operations=sorted(allowed),
                  entry_url="/api/core/plugin-system/easynet/assets/ui/index.html") for p in manifest["ui"]["pages"]]
    calls = []
    errors = []
    server.mount("/api/core/plugin-system/easynet/assets/ui", StaticFiles(directory=ROOT/"ui"))

    @server.get("/sample.bin")
    async def get_file():
        return FileResponse(sample)

    @server.get("/api/core/{path:path}")
    async def dummy(path: str):
        return {"ok":True}

    @server.websocket("/api/core/app-server")
    async def ws(client:WebSocket):
        if client.headers.get("origin") != origin:
            await client.close(code=1008)
            return
        await client.accept()
        with suppress(WebSocketDisconnect):
            while True:
                msg=await client.receive_json()
                if "id" not in msg: continue
                name=msg.get("method","")
                params=msg.get("params") or {}
                result={}
                try:
                    if name in allowed:
                        if name=="easynet.interfaces": result={"interfaces":[]}
                        elif name=="easynet.system.inspect": result={"enabled":0}
                        else:
                            if name=="easynet.transfer.add":
                                assert params["url"]==origin+"/sample.bin"
                                assert not params.get("directory") and not params.get("headers")
                            result=await OPS.dispatch(SimpleNamespace(name=name,payload=params),context=ctx)
                            if name.startswith("easynet.transfer.") and name!="easynet.transfer.list":
                                calls.append((name,params.get("action"),params.get("gid") or result.get("gid")))
                    elif name=="plugin.system.ui": result={"pages":pages}
                    elif name=="plugin.system.list": result={"plugins":[{"name":"easynet","enabled":True}]}
                    elif name=="settings.get": result={"value":{"locale":"zh-CN"} if params.get("namespace")=="core.language" else {}}
                    elif name=="update.status": result=dict(ok=True,state="downloading",phase="download",received=45000,total=100000,version="0.4.3")
                    elif name in ("session.list","thread.list"): result={"items":[],"sessions":[],"threads":[]}
                    elif name=="config.read": result={"config":{}}
                    elif name.startswith(("update.","easynet.")): raise ValueError("unexpected request "+name)
                    await client.send_json({"jsonrpc":"2.0","id":msg["id"],"result":result})
                except WebSocketDisconnect:
                    return
                except Exception as exc:
                    errors.append(str(exc))
                    await client.send_json({"jsonrpc":"2.0","id":msg["id"],"error":{"code":-32000,"message":str(exc)}})

    server.mount("/",StaticFiles(directory=BUILD/"compiled",html=True))
    api=uvicorn.Server(uvicorn.Config(server,log_level="error",lifespan="off"))
    worker=asyncio.create_task(api.serve(sockets=[sock]))
    async with asyncio.timeout(8):
        while not api.started:
            if worker.done(): await worker
            await asyncio.sleep(.05)
    try:
        await runtime.start(ctx)
        await runtime.call("proxy.config",{"content":"mode: rule\nrules: ['MATCH,DIRECT']"})
        await runtime.call("proxy.start",{})
        async with async_playwright() as tool:
            browser=await tool.chromium.launch(headless=True)
            page=await browser.new_page(viewport={"width":1280,"height":930})
            page.set_default_timeout(14000)
            page.on("pageerror",lambda exc:errors.append(str(exc)))
            await page.add_init_script(SEED)
            await page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            try:
                await exercise(page,origin,runtime,calls,digest)
                assert not errors,errors
            except BaseException:
                print("failure",errors,calls,(await page.locator("body").inner_text())[:480])
                for frame in page.frames[1:]:
                    print(frame.url[:90],(await frame.locator("body").inner_text(timeout=1500))[:380])
                await page.screenshot(path=BUILD/"failed.png")
                raise
            finally:
                await browser.close()
    finally:
        api.should_exit=True
        await worker
        await runtime.stop()


async def exercise(page,origin,runtime,calls,digest):
    await page.goto(origin)
    await page.locator("[data-workspace-more]").first.click()
    await page.locator('[data-browser-menu-entry="easynet:transfer"]').first.click()
    shell=page.locator(".download-workbench:visible").first
    await expect(shell.locator("[data-download-id]")).to_have_count(4,timeout=12000)
    frame=shell.locator("iframe")
    await expect(frame).to_have_attribute("sandbox","allow-scripts allow-downloads")
    ui=frame.content_frame
    url=ui.locator("input[name=url]")
    await url.wait_for()
    rows = await shell.locator("[data-download-id]").evaluate_all(
        "rows=>rows.map(r=>[r.dataset.downloadId,r.dataset.stage])")
    assert rows == [[key, "download"] for key in ("recognition", "reading", "workshop", "update")]
    print("host", rows, flush=True)
    for width in (420,1280):
        await page.set_viewport_size({"width":width,"height":930})
        await expect(ui.locator("html")).to_have_class("download-document")
        await expect(ui.locator("[data-download-default]")).to_contain_text("downloads")
        await page.wait_for_timeout(400)
        for target in (shell,ui.locator("html")):
            assert await target.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        await page.screenshot(path=BUILD/f"host-{width}.png")
    await ui.get_by_text("更多选项",exact=True).click()
    await expect(frame).to_have_js_property("offsetHeight", await ui.locator("#app").evaluate("e=>Math.ceil(e.getBoundingClientRect().height)"))
    await frame.evaluate("e=>e.scrollIntoView({block:'end',behavior:'instant'})")
    await ui.locator("[data-transfer-route] button").click()
    await ui.get_by_text("当前代理",exact=True).last.click()
    await ui.locator("[data-transfer-speed] button").click()
    await ui.get_by_text("1 MB/s",exact=True).last.click()
    await url.fill(origin+"/sample.bin")
    await url.press("Enter")
    row=ui.locator("[data-task]").first
    await expect(row).to_have_attribute("data-stage","active",timeout=12000)
    gid=await row.get_attribute("data-task")
    assert (await runtime.call("transfer.list",{}))["tasks"][0]["route"]=="proxy"
    await runtime.call("proxy.stop",{})
    await expect(row).to_have_attribute("data-stage","paused",timeout=12000)
    assert await row.get_attribute("data-task")==gid
    await page.screenshot(path=BUILD/"host-paused.png")
    await runtime.call("proxy.start",{})
    await row.locator("[data-task-action=resume]").click()
    await expect(row).to_have_attribute("data-stage","active",timeout=10000)
    await ui.get_by_role("radio",name="已完成",exact=False).click()
    await expect(ui.locator(f'[data-task="{gid}"][data-stage=complete]')).to_be_visible(timeout=30000)
    file=runtime.data_dir/"downloads/sample.bin"
    assert hashlib.sha256(file.read_bytes()).hexdigest()==digest
    await ui.locator("[data-task-toggle]").first.click()
    await ui.get_by_text("校验文件",exact=True).click()
    await expect(ui.locator("body")).to_contain_text("文件校验值")
    await page.screenshot(path=BUILD/"host-verified.png")
    await ui.get_by_role("radio",name="进行中",exact=False).click()
    await url.fill(origin+"/sample.bin")
    await ui.get_by_placeholder("自动使用链接中的文件名").fill("cancel.bin")
    await ui.locator(".download-composer__line button").click()
    await row.locator("[data-task-action=cancel]").click()
    await expect(ui.locator("[data-task]")).to_have_count(0)
    assert len([r for r in calls if r[0]=="easynet.transfer.add"])==2
    assert [r[1] for r in calls if r[1]]==["resume","cancel"]
    assert [r[2] for r in calls[:3]] == [gid, gid, gid]
    assert calls[3][2] == calls[4][2] != gid
    assert not await page.evaluate("nativeCalls.some(([,kind])=>!kind.endsWith('status'))")
    print("PASS",calls,digest)


if __name__=="__main__":
    with tempfile.TemporaryDirectory(prefix="SundayCombined-") as scratch:
        asyncio.run(run(Path(scratch)))
