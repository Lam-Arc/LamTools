"""Exercise the production ES module with a private controller and no desktop."""
from accept_routes import Routes, ROOT
from playwright.sync_api import sync_playwright, expect
from urllib.parse import urlsplit

def main():
    case = Routes("test_routes")
    case.setUp()
    methods = []
    nodes = []
    def rpc(name, params):
        name = name.removeprefix("easynet.")
        methods.append(name)
        if name == "system.inspect": return {"enabled": 0}
        if nodes and name=="status":
            status = case.call("status")
            status["proxy"]={"running":True,"config_saved":True}
            return status
        if nodes and name=="proxy.inspect":
            return {"proxies":{"Fixture":{"type":"Selector","all":nodes,"now":nodes[0]}}}
        if name == "ui.networkChanged": return {}
        if name == "interfaces": return {"interfaces":[]}
        if name in ("status", "accelerator.start", "accelerator.stop"):
            return case.call(name, **params)
        raise RuntimeError("隔离测试拒绝操作 " + name)
    try:
        with sync_playwright() as tool:
            browser = tool.chromium.launch(headless=True)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda err:errors.append(str(err)))
            page.set_default_timeout(4000)
            folder = ROOT / "controller/target/ui"
            def serve(route):
                path = urlsplit(route.request.url).path.rsplit("/",1)[-1]
                if path in ("index.html", "browser.mjs", "redesign.css"):
                    source = ROOT / "ui/src" if path.endswith(".css") else ROOT / "ui"
                    return route.fulfill(headers={"Access-Control-Allow-Origin": "null"},path=source/path, content_type={"html":"text/html","mjs":"text/javascript","css":"text/css"}[path.split(".")[-1]])
                if path in ("page.mjs","store.mjs"):
                    return route.fulfill(headers={"Access-Control-Allow-Origin": "null"},path=(folder if path=="page.mjs" else ROOT/"ui")/path,content_type="text/javascript")
                if path: return route.abort()
                route.fulfill(content_type="text/html", body="""<!doctype html><meta charset=utf-8><style>body{margin:0;font:14px 'Microsoft Yahei'}</style><div class="workspace-main"><div id="root" style="height:100vh"></div></div>""")
            page.route("**/*",serve)
            page.expose_function("rpc", rpc)
            page.goto("http://127.0.0.1/")
            page.evaluate("""async()=>{let {mount}=await import('/page.mjs');window.openTool=(pageId)=>{window.dispose?.();window.dispose=mount(document.querySelector('#root'),{pageId,rpc:window.rpc,visible:true,signal:new AbortController().signal})}; openTool()}""")
            def check():
                assert page.evaluate("document.body.scrollWidth<=innerWidth && document.querySelector('main').scrollWidth <= document.querySelector('main').clientWidth+1"),page.locator("body").inner_text()
            expect(page.locator("[data-home-download]")).to_be_visible()
            for width in (1240,375):
                page.set_viewport_size({"width":width,"height":760})
                for name in ("proxy","acceleration","overview","transfer","devices","diagnose"):
                    b = page.locator(f'[data-page="{name}"]')
                    b.focus()
                    b.press("Enter")
                    expect(b).to_have_attribute("aria-current","page")
                    if name=="proxy":
                        expect(page.locator("[data-proxy-connection]")).to_be_visible()
                        page.locator("[data-proxy-subscription]").get_by_role("button",name="添加订阅",exact=True).press("Enter")
                        expect(page.locator("[data-profile-import]")).to_be_visible()
                    expect(page.locator("main .download-files" if name=="transfer" else "main .nx2-page").first).to_be_visible()
                    expect(page.locator(".nx-page-enter-active,.nx-page-leave-active")).to_have_count(0)
                    check()
                    if name != "transfer":
                        page.screenshot(animations="disabled",path=folder/f"{name}-{width}.png")
                    if name=="acceleration":
                        switch=page.locator('[data-acceleration] input')
                        switch.press("Space")
                        expect(switch).to_be_checked(checked=width==1240)
                page.locator("[data-settings]").click()
                for name in ("network","connections","security","advanced"):
                    page.locator(f'[data-settings-section="{name}"]').click()
                    expect(page.locator(f'[data-easynet-section="{name}"]')).to_be_visible()
                    check()
                    page.screenshot(animations="disabled", path=folder/f"{name}-{width}.png")
            for name in ("proxy","acceleration","transfer"):
                page.evaluate("name=>openTool(name)",name)
                expect(page.locator("main .download-files" if name=="transfer" else "main .nx2-page").first).to_be_visible()
                check()
                page.screenshot(animations="disabled",path=folder/f"direct-{name}.png")
            # Exercise the shipped document and challenge/MessagePort bridge, including denied operations.
            page.evaluate("""() => {
              window.dispose()
              window.addEventListener("message",event=>{
                if (event.data.type!=="sunday:connect" || event.data.challenge!=="fixture") return
                const {port1,port2}=new MessageChannel()
                port1.onmessage=async ({data})=>{
                  try {port1.postMessage({id:data.id,result:await window.rpc(data.method,data.params)})}
                  catch (e){port1.postMessage({id:data.id,error:"隔离操作已拒绝"})}
                }
                event.source.postMessage({type:"sunday:connected",challenge:"fixture",pageId:"network",language:"zh-CN"},"*",[port2])
                window.fixturePort=port1
              })
              document.body.innerHTML='<iframe sandbox="allow-scripts allow-downloads" style="display:block;width:100%;height:100vh;border:0" src="/index.html#sunday=fixture"></iframe>'
            }""")
            frame=page.frame_locator("iframe")
            expect(frame.locator("[data-home-download]")).to_be_visible()
            frame.locator("[data-home-download] input").fill("https://fixture.invalid/test.bin")
            frame.locator("[data-home-download] input").press("Enter")
            expect(frame.get_by_role("alert")).to_contain_text("隔离操作已拒绝")
            expect(frame.locator("[data-home-download] input")).to_have_value("https://fixture.invalid/test.bin")
            page.evaluate("""()=>fixturePort.postMessage({type:'sunday:navigate',page:'acceleration'})""")
            expect(frame.locator("[data-acceleration-station]")).to_be_visible()
            frame.locator("[data-acceleration] input").press("Space")
            expect(frame.locator("[data-acceleration] input")).to_be_checked()
            frame.get_by_role("button",name="管理代理").press("Enter")
            expect(frame.locator("[data-proxy-connection]")).to_be_visible()
            for width in (375,1240):
                page.set_viewport_size({"width":width,"height":760})
                page.evaluate("""()=>fixturePort.postMessage({type:'sunday:state',theme:{'--theme-main-background':'#fafafa','--theme-main-text':'#172128','--theme-control-solid':'#13584a','--theme-control-text':'white'},visible:true,language:'zh-CN'})""")
                expect(frame.locator(".nx-app")).to_have_css("background-color","rgb(250, 250, 250)")
                expect(frame.locator(".nx-page-enter-active,.nx-page-leave-active")).to_have_count(0)
                page.screenshot(animations="disabled",path=folder/f"document-{width}.png")
            nodes.extend(f"Node {i}" for i in range(12))
            frame.get_by_role("button",name="刷新网络状态").click()
            search = frame.get_by_role("searchbox",name="搜索线路")
            search.fill("missing")
            expect(search).to_be_visible()
            expect(frame.get_by_text("没有匹配的线路")).to_be_visible()
            search.fill("Node 11")
            expect(frame.locator("[data-node]")).to_have_count(1)
            search.press("Escape")
            expect(frame.locator("[data-node]")).to_have_count(12)
            page.screenshot(animations="disabled", path=folder/"nodes.png")
            assert not errors,errors
            assert not set(methods)&{"system.apply","system.restore","proxy.start"},methods
            print("Passed", sorted(set(methods)))
            browser.close()
    finally:
        case.doCleanups()

if __name__ == "__main__": main()
