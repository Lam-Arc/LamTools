"""Headless test of the built desktop surface, with only Tauri IPC mocked."""
import functools
import http.server
import os
from pathlib import Path
import threading

from playwright.sync_api import sync_playwright


dist = Path(os.environ["SUNDAY_DESKTOP_PLAY_DIST"])
assert (dist / "desktop-play.html").is_file()
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=dist)
with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 320, "height": 485})
    page.add_init_script("""
      const callbacks = new Map(), listeners = new Map();
      let n = 0;
      window.closedCount = 0;
      window.__TAURI_INTERNALS__ = {
        metadata: {currentWindow: {label:'desktop-play-surface'}},
        transformCallback(fn) { callbacks.set(++n,fn); return n },
        invoke(cmd,args) {
          if (cmd === 'plugin:event|listen') listeners.set(args.event,args.handler);
          if (cmd === 'plugin:window|close') window.closedCount++;
          return Promise.resolve(1);
        }
      };
      window.haveSceneListener = () => listeners.has('desktop-play://scene');
      window.sendScene = payload => callbacks.get(listeners.get('desktop-play://scene'))(
        {event:'desktop-play://scene',id:1,payload}
      );
    """)
    page.goto(f"http://127.0.0.1:{server.server_port}/desktop-play.html")
    page.wait_for_function("window.haveSceneListener()")
    page.evaluate("""window.sendScene({id:'a',spec:{title:'<img src=x>', cols:6, rows:12,
        tick_ms:1200,pieces:[{color:'#33c9ee',cells:[[0,0],[1,0],[2,0],[3,0]]}]}})""")
    assert page.locator("h1").inner_text() == "<img src=x>"
    assert page.locator("img").count() == 0
    assert page.evaluate("fetch('/desktop-play.html').then(()=>false,()=>true)")
    paint = lambda: page.locator("canvas").evaluate("n=>n.toDataURL()")
    first = paint()
    page.keyboard.press("ArrowLeft")
    assert paint() == first
    page.locator("canvas").click()
    page.keyboard.press("ArrowLeft")
    assert paint() != first
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Space")
    dropped = paint()
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    page.keyboard.press("ArrowRight")
    assert paint() == dropped
    page.keyboard.press("Escape")
    assert page.evaluate("window.closedCount") == 1
    browser.close()
    server.shutdown()
print("desktop surface built CSP, focus gating, rotation/drop and Esc intent passed")
