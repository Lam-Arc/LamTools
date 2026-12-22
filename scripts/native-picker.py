"""Physical Windows file dialogs on a disposable hosted Windows Explorer session."""
import argparse, ctypes, hashlib, json, os, re, struct, time, zipfile
from ctypes import wintypes
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright
from pywinauto import Desktop, keyboard

EXPECTED="12d37f830ae0ead78d422f27485d359e36cced1ba206650063a44de4741ff35e"
BASE="4b9a33a236908dd9435a42f7a396e38038329d053b704342a6413c08544c4fda"
def digest(data): return hashlib.sha256(data).hexdigest()
def sha(p):
    with p.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()

def sample(root,label,number):
    root.mkdir()
    a,s,m=[root/x for x in ("adapter.lora","speaker.spk","manifest.json")]
    a.write_bytes(struct.pack("<8s32sI",b"SNDLORA1",bytes.fromhex(BASE),1)+struct.pack("<IIIIIf",0,1,2048,1024,1,.125)+struct.pack("<f",.01*number)*2048+struct.pack("<f",.02)*1024)
    s.write_bytes(struct.pack("<f",.01*number)*2048)
    m.write_text(json.dumps({"version":2,"label":label,"base_sha256":BASE,"sha256":{a.name:sha(a),s.name:sha(s)}}),encoding="utf8")
    return a,s,m

u=ctypes.WinDLL("user32",use_last_error=True)
u.GetWindow.argtypes=[wintypes.HWND,wintypes.UINT]
u.GetWindow.restype=wintypes.HWND
u.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
u.GetWindowThreadProcessId.restype=wintypes.DWORD
def owned(hwnd,host):
    for _ in range(8):
        if not hwnd:break
        p=wintypes.DWORD()
        u.GetWindowThreadProcessId(hwnd,ctypes.byref(p))
        if p.value==host:return True
        hwnd=u.GetWindow(hwnd,4)
    return False
def candidates(host):
    return [w for w in Desktop(backend="uia").windows(visible_only=True) if w.class_name()=="#32770" and owned(w.handle,host)]
def wait_for(fn, label, seconds=35):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        result=fn()
        if result:return result
        time.sleep(.2)
    raise TimeoutError(label)

def choose(page,selector,host,selected,kind):
    before={w.handle for w in candidates(host)}
    page.locator(selector).filter(visible=True).first.click(timeout=15000)
    def dialog():
        nw=[w for w in candidates(host) if w.handle not in before]
        if len(nw)>1:raise RuntimeError("More than one new chooser belongs to the QA Host")
        return nw[0] if nw else None
    w=wait_for(dialog,"no real new Host-owned Windows "+kind+" chooser")
    caption=w.window_text()
    if not re.search("选择目录|select folder|choose folder|选择附件|open|文件",caption,re.I):
        raise RuntimeError("Unexpected Host modal title: "+caption)
    print("Native dialog",kind,caption,hex(w.handle),flush=True)
    controls=w.descendants(control_type="Edit")
    edits=[e for e in controls if e.element_info.automation_id in ("1148","FileNameControlHost","FileNameTextBox")]
    buttons=w.descendants(control_type="Button")
    choices=[button for button in buttons if button.element_info.automation_id=="1"]
    if len(choices)!=1:
        pat=r"(?i)^(select folder|选择文件夹|选择目录|确定|open|打开)(?:\s.*)?$"
        choices=[button for button in buttons if re.search(pat,button.window_text())]
    if len(choices)!=1:
        raise RuntimeError("Could not identify confirmation: "+repr([(b.element_info.automation_id,b.window_text()) for b in buttons]))
    button=choices[0]
    if edits and kind=="zip":
        edits[0].set_edit_text(str(selected))
    else:
        w.set_focus()
        keyboard.send_keys("^l",pause=.12)
        keyboard.send_keys(str(selected),with_spaces=True,pause=.005)
        keyboard.send_keys("{ENTER}",pause=.12)
        if kind=="zip":
            wait_for(lambda:not w.is_visible(),"ZIP address entry did not finish",12)
    if kind=="folder" or edits:
        # FileDialog accepts the known path or the current address. Verify
        # bytes after acceptance rather than trusting navigation/focus alone.
        button.invoke()
    wait_for(lambda:not any(x.handle==w.handle for x in candidates(host)),"native chooser did not close",15)
    return {"native_dialog_seen":True,"native_selection":True,"class":"#32770","caption":caption,
            "path_kind_correct":selected.is_dir() if kind=="folder" else selected.suffix==".zip"}

def inspect_storage(root,files,label):
    def find():
        for m in root.rglob("manifest.json"):
            try: doc=json.loads(m.read_text(encoding="utf8"))
            except (OSError,ValueError):continue
            if doc.get("label")!=label or m.parent.parent.name!="voices":continue
            here=m.parent
            if {p.name for p in here.iterdir()}!={"manifest.json","adapter.lora","speaker.spk"}:continue
            if all(sha(here/f.name)==sha(f) for f in files[:2]):
                return {"disk_verified":True,"catalog_id":here.name,"adapter_sha256":sha(here/"adapter.lora"),"speaker_sha256":sha(here/"speaker.spk")}
        return None
    return wait_for(find,"catalog artifact did not persist for "+label,20)

def fixture_main(port):
    def probe():
        try:
            with urlopen(f"http://127.0.0.1:{port}/json/list",timeout=2) as f: rows=json.load(f)
            return next((x["id"] for x in rows if x.get("type")=="page" and x.get("url") in
                ("http://tauri.localhost/","http://tauri.localhost/index.html","https://tauri.localhost/","https://tauri.localhost/index.html","tauri://localhost/","tauri://localhost/index.html")),None)
        except (OSError,ValueError):return None
    return wait_for(probe,"genuine packaged main WebView",85)

def workshop(page, initial=False):
    overlay=page.locator(".onboarding-overlay")
    skip=overlay.locator("[data-onboarding-direct],[data-onboarding-quick-start],[data-onboarding-skip]").filter(visible=True).first
    if initial:
        skip.wait_for(timeout=25000)
    if skip.is_visible():
        skip.click(timeout=15000)
        overlay.wait_for(state="detached",timeout=25000)
    gear=page.locator('button[aria-label="设置"]:not([inert] *),button[aria-label="Settings"]:not([inert] *),button[data-nav="settings"]:not([inert] *)').filter(visible=True).first
    menu=page.locator('[data-nav-section="speech"]:not([inert] *),[data-settings-section="speech"]:not([inert] *)').filter(visible=True).first
    if not menu.is_visible():
        gear.click(timeout=25000)
    menu.click(timeout=15000)
    page.locator("[data-voice-workshop-open]").click(timeout=15000)
    page.locator("[data-workshop-import-lora]").filter(visible=True).first.wait_for(timeout=15000)

def main():
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_ENVIRONMENT")=="github-hosted"
    ap=argparse.ArgumentParser();ap.add_argument("--port",type=int,required=True);ap.add_argument("--host",type=int,required=True);ap.add_argument("--root",type=Path,required=True);ap.add_argument("--data",type=Path,required=True);ap.add_argument("--out",type=Path,required=True);args=ap.parse_args()
    fixtures=args.root/"synthetic-payloads";fixtures.mkdir()
    folder=fixtures/"folder-tone";folder_parts=sample(folder,"Native Folder QA",1)
    zip_parts=sample(fixtures/"archive-source","Native ZIP QA",2)
    zip_path=fixtures/"dialog-voice.zip"
    with zipfile.ZipFile(zip_path,"w",compression=zipfile.ZIP_DEFLATED) as f:
        for x in zip_parts:f.write(x,x.name)
    result={"version":"0.4.5","installer_sha256":EXPECTED,"cases":{}}
    main_id=fixture_main(args.port)
    with sync_playwright() as pw:
        b=pw.chromium.connect_over_cdp(f"http://127.0.0.1:{args.port}",timeout=20000)
        pages=[p for context in b.contexts for p in context.pages]
        page=next(p for p in pages if p.context.new_cdp_session(p).send("Target.getTargetInfo")["targetInfo"]["targetId"]==main_id)
        page.set_default_timeout(15000)
        try:
            workshop(page, initial=True)
            default=page.evaluate("localStorage.getItem('sunday.reply-reader.v1')")
            cases=[("folder",folder,folder_parts,"Native Folder QA","[data-workshop-import-lora-folder]"),("zip",zip_path,zip_parts,"Native ZIP QA","[data-workshop-import-lora]")]
            for k,path,parts,label,selector in cases:
                print("Opening",k,flush=True)
                proof=choose(page,selector,args.host,path,k)
                page.locator("[data-lora-note]").filter(visible=True).wait_for(timeout=15000)
                page.get_by_text(label,exact=True).filter(visible=True).wait_for(timeout=15000)
                proof.update(inspect_storage(args.data,parts,label))
                result["cases"][k]=proof
                args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf8")
            page.screenshot(path=str(args.out.parent/"native-voice-after-import.png"))
            page.reload(wait_until="domcontentloaded",timeout=28000)
            workshop(page)
            for k,_,_,label,_ in cases:
                page.get_by_text(label,exact=True).filter(visible=True).wait_for(timeout=15000)
                result["cases"][k]["listed_after_reload"]=True
            assert page.evaluate("localStorage.getItem('sunday.reply-reader.v1')")==default
            result["default_voice_unchanged"]=True
            args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf8")
        except Exception:
            print("Fixture DOM",page.locator("body").inner_text(timeout=2500)[:1350],flush=True)
            try:page.screenshot(path=str(args.out.parent/"native-voice-failure.png"),timeout=3000)
            except Exception:pass
            raise
if __name__=="__main__":main()
