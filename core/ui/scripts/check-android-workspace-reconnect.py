"""Production Android renderer regression: recovering a paired workspace.

Usage: python scripts/check-android-workspace-reconnect.py <android-vite-dist>
Requires Playwright Chromium. Only the local synthetic native bridge is used.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import runpy
import sys

from playwright.sync_api import expect, sync_playwright

base = runpy.run_path(str(Path(__file__).with_name("check-android-tablet.py")))["VIEWER_NATIVE"]
base = base.replace("return { view: 'connected', connected: true, peer: 'fixture-pc' };", """
return { view: sessionStorage.getItem('qa-ready') ? 'connected' : 'degraded',
 connected: true, peer: sessionStorage.getItem('qa-peer') || 'fixture-pc' };
""")
assert "qa-peer" in base

def fixture(*, ticket=True, ready=False, stale=True):
    options = f"const qaTicket={str(ticket).lower()},qaReady={str(ready).lower()},qaStale={str(stale).lower()};"
    return base.replace(
        "localStorage.setItem('lamtools.core.first-run.v1'",
        options + """
        const ticket = 'sunday1:' + btoa(JSON.stringify({id:'fixture-pc'}));
        if (!sessionStorage.getItem('qa-initialized')) {
          sessionStorage.setItem('qa-initialized','1');
          if (qaTicket) {
            localStorage.setItem('sunday.p2p.ticket',ticket);
            localStorage.setItem('sunday.p2p.resume',ticket);
          }
          if (qaReady) sessionStorage.setItem('qa-ready','1');
          if (qaStale) sessionStorage.setItem('sunday.p2p.switched','fixture-pc');
        }
        sessionStorage.setItem('qa-loads',String(Number(sessionStorage.getItem('qa-loads') || 0)+1));
        window.notifyReady = (peer, notify=true) => {
          sessionStorage.setItem('qa-peer',peer);
          sessionStorage.setItem('qa-ready','1');
          if (notify) for (let i=0;i<3;i++)
            for (const cb of events.get('p2p-progress') ?? [])
              callbacks.get(cb)?.({payload:{phase:'connected'}});
        };
        localStorage.setItem('lamtools.core.first-run.v1'""",
    )

def active(page):
    return page.evaluate("localStorage.getItem('sunday.p2p.active')")

def loads(page):
    return page.evaluate("Number(sessionStorage.getItem('qa-loads'))")

def painted(page):
    expect(page.locator('#boot-screen')).to_have_count(0, timeout=15_000)

def wait_remote(page):
    page.wait_for_function("localStorage.getItem('sunday.p2p.active')==='fixture-pc'", timeout=12_000)
    painted(page)
    assert loads(page) == 2, "one local boot and exactly one reload"

def main():
    root = Path(sys.argv[1]).resolve()
    entry = next((name for name in ("index-android.html","index.html") if (root/name).is_file()), None)
    assert entry
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    with ThreadingHTTPServer(("127.0.0.1",0),partial(Quiet,directory=str(root))) as server:
        Thread(target=server.serve_forever,daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/{entry}"
        try:
            with sync_playwright() as p, p.chromium.launch(headless=True) as browser:
                def boot(**options):
                    ctx=browser.new_context(viewport={"width":390,"height":844},
                        is_mobile=True,has_touch=True,locale="zh-CN")
                    ctx.add_init_script(fixture(**options))
                    page=ctx.new_page()
                    page.goto(url)
                    painted(page)
                    return ctx,page
                with boot()[0] as ctx:
                    page=ctx.pages[0]
                    assert active(page)=="local"
                    page.evaluate("window.notifyReady('other-pc')")
                    page.wait_for_timeout(850)
                    assert active(page)=="local" and loads(page)==1
                    page.evaluate("window.notifyReady('fixture-pc')")
                    wait_remote(page)
                    print("PASS stale switch marker, wrong peer ignored, exact recovery and repeated signals reload once")
                with boot()[0] as ctx:
                    page=ctx.pages[0]
                    assert active(page)=="local"
                    page.evaluate("window.notifyReady('fixture-pc',false)")
                    wait_remote(page)
                    print("PASS periodic recovery without a native progress notification")
                with boot(ready=True)[0] as ctx:
                    page=ctx.pages[0]
                    assert active(page)=="fixture-pc" and loads(page)==1
                    page.evaluate("window.notifyReady('fixture-pc')")
                    page.wait_for_timeout(850)
                    assert loads(page)==1
                    print("PASS already-connected paired boot does not reload")
                with boot(ticket=False,ready=True)[0] as ctx:
                    page=ctx.pages[0]
                    assert active(page)=="local" and loads(page)==1
                    page.evaluate("window.notifyReady('fixture-pc')")
                    page.wait_for_timeout(850)
                    assert active(page)=="local" and loads(page)==1
                    print("PASS unpaired native status never selects a remote workspace")
        finally:
            server.shutdown()

if __name__ == "__main__":
    main()
