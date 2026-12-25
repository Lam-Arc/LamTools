"""Non-interactive Windows background-input acceptance.

This script never switches desktops or issues real mouse/keyboard input. A new
desktop, separate process and temporary Chromium profile ensure no user window
or regular browser profile is touched. The page uses local event telemetry only
as an independent witness; all input comes from the normal computer_use handler.
The JSON report distinguishes receipt, observed effect and unavailable evidence.
Run with Python 3.14 and the Core project's dependencies.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes as C
from ctypes import wintypes as W
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import uuid

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

DESKTOP_ACCESS = 0x01FF
UOI_NAME = 2
WM_CLOSE = 0x10
BROWSER_TITLE = "Sunday Window Input QA"
TEXT_MARKER = "Sunday-window-qa-42"
HTML = """<!DOCTYPE html><meta charset=utf-8>
<title>Sunday Window Input QA</title>
<style>
html,body{margin:0;min-width:1500px;min-height:1600px;background:#fff;color:#121212;font:16px Arial}
#button{position:absolute;left:80px;top:44px;width:148px;height:52px;border:0;background:#ff00c8;color:#000}
#edit{position:absolute;left:300px;top:44px;width:260px;height:52px;box-sizing:border-box;border:0;background:#00e3ff;color:#000;font:14px Arial}
#pane{position:absolute;left:80px;top:150px;width:440px;height:300px;overflow:scroll;background:#32df00}
#inner{width:1550px;height:1300px;background:repeating-linear-gradient(45deg,#32df00 0 18px,#2cd600 18px 36px)}
#mark{position:sticky;left:0;top:0;width:80px;height:60px;background:#32df00}
</style>
<button id=button>QA click</button><input id=edit aria-label="QA text">
<div id=pane aria-label="QA scroll"><div id=inner><div id=mark></div></div></div>
<script>
let clicks=0, wheels=[];
const b=document.getElementById('button'),e=document.getElementById('edit'),p=document.getElementById('pane');
function report(){
 fetch('/report',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
  clicks,text:e.value,left:p.scrollLeft,top:p.scrollTop,outerX:scrollX,outerY:scrollY,
  focused:document.activeElement?.id||'',dpr:devicePixelRatio,wheels:wheels.slice(-8)
 }),keepalive:true}).catch(()=>{});
}
b.addEventListener('click',()=>{clicks++;report()});
e.addEventListener('input',report);
p.addEventListener('scroll',report);
window.addEventListener('scroll',report);
document.addEventListener('focusin',report);
p.addEventListener('wheel',ev=>{wheels.push([ev.deltaX,ev.deltaY]);report()},{passive:true});
window.addEventListener('load',report);
setInterval(report,500);
</script>"""


def declare(dll, name, restype, *args):
    f = getattr(dll, name)
    f.restype = restype
    f.argtypes = args
    return f


def api():
    u = C.WinDLL("user32", use_last_error=True)
    k = C.WinDLL("kernel32", use_last_error=True)
    declare(u, "GetThreadDesktop", W.HANDLE, W.DWORD)
    declare(k, "GetCurrentThreadId", W.DWORD)
    declare(u, "GetProcessWindowStation", W.HANDLE)
    declare(u, "GetUserObjectInformationW", W.BOOL, W.HANDLE, C.c_int, C.c_void_p,
            W.DWORD, C.POINTER(W.DWORD))
    declare(u, "OpenInputDesktop", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
    declare(u, "CreateDesktopW", W.HANDLE, W.LPCWSTR, W.LPCWSTR, C.c_void_p,
            W.DWORD, W.DWORD, C.c_void_p)
    declare(u, "CloseDesktop", W.BOOL, W.HANDLE)
    return u, k


def object_name(user32, handle):
    if not handle:
        raise C.WinError(C.get_last_error())
    buf = C.create_unicode_buffer(512)
    needed = W.DWORD()
    if not user32.GetUserObjectInformationW(handle, UOI_NAME, buf, C.sizeof(buf), C.byref(needed)):
        raise C.WinError(C.get_last_error())
    return buf.value


def verify_isolation(expected):
    u, k = api()
    own = object_name(u, u.GetThreadDesktop(k.GetCurrentThreadId()))
    input_desktop = u.OpenInputDesktop(0, False, 0x0001)
    try:
        active = object_name(u, input_desktop)
    finally:
        if input_desktop:
            u.CloseDesktop(input_desktop)
    if own != expected or own == active or not own.startswith("SundayQA-"):
        raise RuntimeError("Refusing to run outside the newly created non-input desktop")
    return {"test_desktop": own, "input_desktop_distinct": True}


def isolate_process_lifetime():
    """Keep the browser process tree in the test process's own kill-on-close job."""
    size_t = C.c_size_t
    class Basic(C.Structure):
        _fields_ = [("process_time", C.c_longlong), ("job_time", C.c_longlong),
                    ("flags", W.DWORD), ("min_working", size_t), ("max_working", size_t),
                    ("active_limit", W.DWORD), ("affinity", size_t),
                    ("priority", W.DWORD), ("scheduling", W.DWORD)]
    class Io(C.Structure):
        _fields_ = [(name, C.c_ulonglong) for name in
                    ("read_ops","write_ops","other_ops","read_bytes","write_bytes","other_bytes")]
    class Limits(C.Structure):
        _fields_ = [("basic",Basic),("io",Io),("process_memory",size_t),
                    ("job_memory",size_t),("peak_process",size_t),("peak_job",size_t)]
    _, k = api()
    declare(k, "CreateJobObjectW", W.HANDLE, C.c_void_p, W.LPCWSTR)
    declare(k, "SetInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD)
    declare(k, "AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
    declare(k, "GetCurrentProcess", W.HANDLE)
    declare(k, "CloseHandle", W.BOOL, W.HANDLE)
    job = k.CreateJobObjectW(None, None)
    if not job:
        raise C.WinError(C.get_last_error())
    limits = Limits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if (not k.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits))
            or not k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        error = C.get_last_error()
        k.CloseHandle(job)
        raise OSError(error, "Could not contain the QA process tree; browser not started")
    # Deliberately hold through process exit. The handle is non-inheritable;
    # Windows closes it at worker exit, including on timeout/crash.
    return job


class DesktopProcess:
    """CreateProcessW with an explicit lpDesktop (subprocess.STARTUPINFO omits it)."""
    def __init__(self, argv, desktop_path):
        class Startup(C.Structure):
            _fields_ = [("cb",W.DWORD),("reserved",W.LPWSTR),("desktop",W.LPWSTR),
                        ("title",W.LPWSTR),("x",W.DWORD),("y",W.DWORD),("xsize",W.DWORD),
                        ("ysize",W.DWORD),("xchars",W.DWORD),("ychars",W.DWORD),
                        ("fill",W.DWORD),("flags",W.DWORD),("show",W.WORD),("reserved2",W.WORD),
                        ("reserved_bytes",C.c_void_p),("stdin",W.HANDLE),("stdout",W.HANDLE),("stderr",W.HANDLE)]
        class ProcInfo(C.Structure):
            _fields_ = [("process",W.HANDLE),("thread",W.HANDLE),("pid",W.DWORD),("tid",W.DWORD)]
        _, self.k = api()
        k = self.k
        declare(k,"CreateProcessW",W.BOOL,W.LPCWSTR,W.LPWSTR,C.c_void_p,C.c_void_p,
                W.BOOL,W.DWORD,C.c_void_p,W.LPCWSTR,C.POINTER(Startup),C.POINTER(ProcInfo))
        declare(k,"WaitForSingleObject",W.DWORD,W.HANDLE,W.DWORD)
        declare(k,"GetExitCodeProcess",W.BOOL,W.HANDLE,C.POINTER(W.DWORD))
        declare(k,"TerminateProcess",W.BOOL,W.HANDLE,W.UINT)
        declare(k,"CloseHandle",W.BOOL,W.HANDLE)
        startup = Startup()
        startup.cb = C.sizeof(startup)
        startup.desktop = desktop_path
        process = ProcInfo()
        command = C.create_unicode_buffer(subprocess.list2cmdline(argv))
        if not k.CreateProcessW(argv[0],command,None,None,False,0x08000000,None,None,
                                C.byref(startup),C.byref(process)):
            raise C.WinError(C.get_last_error())
        k.CloseHandle(process.thread)
        self.process = process.process
        self.pid = process.pid

    def wait(self, timeout):
        result = self.k.WaitForSingleObject(self.process,round(timeout*1000))
        if result==258:
            raise subprocess.TimeoutExpired(str(self.pid),timeout)
        if result!=0:
            raise C.WinError(C.get_last_error())
        code=W.DWORD()
        if not self.k.GetExitCodeProcess(self.process,C.byref(code)):
            raise C.WinError(C.get_last_error())
        return code.value

    def terminate(self):
        if not self.k.TerminateProcess(self.process,1):
            raise C.WinError(C.get_last_error())

    def close(self):
        self.k.CloseHandle(self.process)


class InputDesktopWitness:
    """Read-only comparison on the caller's desktop; never persist positions or HWNDs."""
    def __init__(self):
        self.u, self.k = api()
        declare(self.u,"GetCursorPos",W.BOOL,C.POINTER(W.POINT))
        declare(self.u,"GetForegroundWindow",W.HWND)
        self.first = {}
        self.counts = {"cursor":0,"foreground":0}
        self.same = {"cursor":True,"foreground":True}
        self.last = {}
        self.desktop_checks = 0

    def sample(self):
        u,k=self.u,self.k
        handle=u.OpenInputDesktop(0,False,0x0001)
        try:
            if not handle or object_name(u,handle)!=object_name(u,u.GetThreadDesktop(k.GetCurrentThreadId())):
                return
        except OSError:
            return
        finally:
            if handle:
                u.CloseDesktop(handle)
        self.desktop_checks += 1
        point=W.POINT()
        values={}
        if u.GetCursorPos(C.byref(point)):
            values["cursor"]=(point.x,point.y)
        foreground=u.GetForegroundWindow()
        if foreground:
            values["foreground"]=int(foreground)
        for key,value in values.items():
            if key not in self.first:
                self.first[key]=value
            self.counts[key]+=1
            self.same[key] &= value==self.first[key]
            self.last[key]=value

    def report(self):
        return {
            "confirmed_input_desktop_samples":self.desktop_checks,
            "valid_samples":self.counts,
            "unchanged_all_samples":{key:self.same[key] if self.counts[key]>=2 else None for key in self.same},
            "same_first_and_last":{key:self.first[key]==self.last[key] if self.counts[key]>=2 else None for key in self.same},
            "scope":"Read-only sampling, approximately 500ms; changes may originate with the user, not attributed. Separate-desktop test, not same-desktop foreground acceptance.",
        }


def spawn_worker(root):
    u, _ = api()
    name = "SundayQA-" + uuid.uuid4().hex[:12]
    station = object_name(u, u.GetProcessWindowStation())
    desk = u.CreateDesktopW(name, None, None, 0, DESKTOP_ACCESS, None)
    if not desk:
        raise C.WinError(C.get_last_error())
    proc = None
    witness = InputDesktopWitness()
    witness.sample()
    try:
        desktop_path = station + "\\" + name
        proc = DesktopProcess([sys.executable, str(Path(__file__).resolve()),
                               "--worker", name, "--desktop-path", desktop_path,
                               "--output-dir", str(root)], desktop_path)
        deadline = time.monotonic()+65
        while time.monotonic()<deadline:
            try:
                return proc.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                witness.sample()
        proc.terminate()
        proc.wait(timeout=10)
        return 1
    finally:
        witness.sample()
        observation = witness.report()
        (root / "input-desktop-observation.json").write_text(json.dumps(observation, indent=2), encoding="utf-8")
        if proc:
            proc.close()
        u.CloseDesktop(desk)


class Telemetry:
    def __init__(self):
        self.latest = {}
        self.lock = threading.Lock()

    def start(self):
        owner = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/":
                    self.send_error(404)
                    return
                body = HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.path != "/report":
                    self.send_error(404)
                    return
                value = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 16384)))
                with owner.lock:
                    owner.latest = value
                self.send_response(204)
                self.end_headers()

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_port}/"

    def read(self):
        with self.lock:
            return dict(self.latest)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def browser_exe():
    roots = (Path(os.environ["ProgramFiles(x86)"]), Path(os.environ["ProgramFiles"]))
    choices = [p for folder in roots for p in (
        folder / "Microsoft/Edge/Application/msedge.exe",
        folder / "Google/Chrome/Application/chrome.exe",
    )]
    return next((p for p in choices if p.is_file()), None)


def marker(path, rgb):
    """Locate the test fixture's visible color in the actual tool screenshot."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    # Avoid guessing coordinates if PrintWindow captured an empty/foreign image.
    # This test-only marker search is NOT an input gate in the product.
    colors = im.load()
    rows = []
    for y in range(0, im.height, 2):
        for x in range(0, im.width, 2):
            if colors[x, y] == rgb:
                rows.append((x, y))
    if len(rows) < 100:
        raise RuntimeError(f"fixture marker {rgb} absent from captured window")
    xs = [x for x, _ in rows]
    ys = [y for _, y in rows]
    return ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)


def native_wheel_witness():
    """Measure real messages to a known child HWND, without OS input injection."""
    import tkinter as tk
    from lamtools_core.computer_use import win32

    wnd = tk.Tk()
    wnd.title("Sunday native wheel witness")
    wnd.geometry("400x300+370+210")
    target = tk.Frame(wnd, background="#32df00", width=210, height=180)
    target.place(x=75, y=54)
    wnd.update()
    hwnd = int(target.winfo_id())
    root_hwnd = win32.root_window(hwnd)
    sx, sy = win32.client_to_screen(hwnd, 33, 35)
    user32 = win32.user32
    declare(user32, "SetWindowLongPtrW", C.c_void_p, W.HWND, C.c_int, C.c_void_p)
    declare(user32, "CallWindowProcW", C.c_ssize_t, C.c_void_p, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    WNDPROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    observed = []
    old = None

    @WNDPROC
    def subclass(h, message, wp, lp):
        if message in (0x20A, 0x20E):
            observed.append({"message":int(message),
                             "x":C.c_int16(lp & 0xffff).value,
                             "y":C.c_int16((lp >> 16) & 0xffff).value,
                             "delta":C.c_int16((wp >> 16) & 0xffff).value,
                             "keys":wp & 0xffff})
            return 0
        return user32.CallWindowProcW(old,h,message,wp,lp)

    try:
        old = user32.SetWindowLongPtrW(hwnd,-4,C.cast(subclass,C.c_void_p))
        if not old:
            raise OSError(C.get_last_error(),"Could not attach fixture-only message witness")
        win32.background_scroll(root_hwnd,sx,sy,-2,axis="vertical")
        win32.background_scroll(root_hwnd,sx,sy,2,axis="horizontal")
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(observed)<2:
            wnd.update()
            time.sleep(.03)
    finally:
        if old:
            user32.SetWindowLongPtrW(hwnd,-4,old)
        wnd.destroy()
    return {"expected_screen_position":[sx,sy],"observed":observed,"delivery_passed":
            observed==[{"message":0x20A,"x":sx,"y":sy,"delta":-240,"keys":0},
                       {"message":0x20E,"x":sx,"y":sy,"delta":240,"keys":0}]}


def editor_fixture(root, expected):
    """Independent native blank editor: a real GUI message pump, not the Core worker."""
    verify_isolation(expected)
    import tkinter as tk
    from lamtools_core.computer_use import win32
    editor = tk.Tk()
    editor.title("Sunday QA blank editor")
    editor.geometry("240x100+30+20")
    field = tk.Text(editor)
    field.pack(fill="both", expand=True)
    editor.update_idletasks()
    hwnd = win32.root_window(int(editor.winfo_id()))
    def write_state():
        path = root / "editor-state.json"
        temporary = root / "editor-state.tmp"
        temporary.write_text(json.dumps({"hwnd":hwnd, "text":field.get("1.0","end-1c")}), encoding="utf-8")
        try:
            temporary.replace(path)
        except OSError:
            pass
        editor.after(150,write_state)
    write_state()
    editor.mainloop()
    return 0


def editor_state(root):
    try:
        return json.loads((root / "editor-state.json").read_text(encoding="utf-8"))
    except (ValueError,OSError):
        return {}


async def worker(root, expected, desktop_path):
    report = {"checks": {}, "actions": [], "unavailable": []}
    try:
        report.update(verify_isolation(expected))
        job = isolate_process_lifetime()
        from lamtools_core.computer_use import tools, win32
        from lamtools_core.tool import ToolCall
        try:
            report["native_wheel_witness"] = native_wheel_witness()
        except Exception as exc:
            report["native_wheel_witness"] = {"failure":str(exc)}
        report["checks"]["native_wheel_delivery"] = bool(report["native_wheel_witness"].get("delivery_passed"))
        browser = browser_exe()
        if browser is None:
            raise RuntimeError("No installed native Edge/Chrome")
        telemetry = Telemetry()
        url = telemetry.start()
        # Use only fixture data; never load any of the user's regular browser profile.
        cmd = [str(browser), "--user-data-dir=" + str(root / "browser-profile"), "--no-first-run",
               "--no-default-browser-check", "--disable-background-mode", "--disable-extensions",
               "--disable-background-networking", "--disable-default-apps",
               "--window-position=310,180", "--window-size=1000,720", "--new-window", url]
        editor_process = DesktopProcess([sys.executable,str(Path(__file__).resolve()),
                                         "--blank-editor",expected,"--output-dir",str(root)], desktop_path)
        editor_deadline = time.monotonic()+8
        while not editor_state(root) and time.monotonic()<editor_deadline:
            await asyncio.sleep(.1)
        blank = editor_state(root)
        if not blank:
            editor_process.terminate()
            editor_process.wait(5)
            editor_process.close()
            raise RuntimeError("Independent editor did not create a native window")
        blank_hwnd = int(blank["hwnd"])
        print("Launching external Chromium on isolated desktop", flush=True)
        proc = DesktopProcess(cmd, desktop_path)
        print("External browser process started", flush=True)
        hwnd = 0
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                # EnumWindows is scoped to the worker's isolated desktop.
                windows = win32.list_windows()
                report["last_window_classes"] = sorted({w.class_name for w in windows})
                target = next((w for w in windows
                               if BROWSER_TITLE in w.title and w.class_name == "Chrome_WidgetWin_1"), None)
                if target and telemetry.read():
                    hwnd = target.hwnd
                    print("Chromium title and local page telemetry confirmed", flush=True)
                    break
                await asyncio.sleep(.25)
            if not hwnd:
                raise RuntimeError("External Chromium did not produce a rendered test window on the non-input desktop")
            report["target"] = {"hwnd": hwnd, "pid": target.pid, "type": target.class_name,
                                "bounds": [target.x,target.y,target.width,target.height]}
            report["checks"]["off_origin"] = target.x != 0 and target.y != 0

            # No forced activation: check whether the editor actually is foreground.
            before_fg = win32.foreground_window()
            report["editor_foreground"] = before_fg == blank_hwnd
            try:
                before_cursor = win32.cursor_position()
            except win32.Win32Error:
                before_cursor = None

            async def call(action, **kwargs):
                verify_isolation(expected)
                print("Calling ordinary tool:", action, flush=True)
                r = await tools.handle(ToolCall(id=f"window-qa-{len(report['actions'])}",
                                         name="computer_use",
                                         arguments={"action":action, **kwargs}), work_root=root)
                report["actions"].append({"action":action, "status":r.status,
                                          "content":r.content[:500], "error":r.error})
                return r

            await call("start", goal="Test isolated Chromium background input", max_steps=12)
            try:
                snapshot = await call("snapshot", window_id=hwnd, include_tree=False)
                shot = await call("screenshot", target="window", window_id=hwnd)
                if snapshot.status != "ok" or shot.status != "ok":
                    raise RuntimeError("Normal tool observation path failed")
                path = root / shot.metadata["path"]
                button = marker(path, (255,0,200))
                edit = marker(path, (0,227,255))
                pane = marker(path, (50,223,0))
                report["screen_points"] = {"button":button,"edit":edit,"pane":pane}
                report["initial"] = telemetry.read()
                await call("click", x=button[0], y=button[1], background=True)
                await asyncio.sleep(.35)
                await call("click", x=edit[0], y=edit[1], background=True)
                await call("type", text=TEXT_MARKER, background=True)
                await call("scroll", x=pane[0], y=pane[1], delta=-3, axis="vertical", background=True)
                await asyncio.sleep(.7)
                report["after_vertical"] = telemetry.read()
                await call("scroll", x=pane[0], y=pane[1], delta=3, axis="horizontal", background=True)
                await asyncio.sleep(1.2)
                report["final"] = facts = telemetry.read()
                report["checks"].update({
                    "click_observed":facts.get("clicks")==1,
                    "input_observed":facts.get("text")==TEXT_MARKER,
                    "vertical_in_pane":report["after_vertical"].get("top",0)>0,
                    "horizontal_in_pane":facts.get("left",0)>0,
                    "outer_still":(facts.get("outerX"),facts.get("outerY"))==(0,0),
                    "blank_editor_unchanged":editor_state(root).get("text")=="",
                })
                # Semantic operations are a separate capability: do not infer
                # availability from the pixel route or force a provider to expose refs.
                tree = await call("snapshot", window_id=hwnd, include_tree=True, max_nodes=500)
                refs = {}
                for line in tree.content.splitlines():
                    for kind,label in (("Button","QA click"),("Edit","QA text")):
                        if f'{kind} "{label}"' in line and line.startswith("e"):
                            refs[kind] = line.split()[0]
                semantic = {"refs_found":sorted(refs),
                            "tree_nodes":tree.metadata.get("tree_nodes",0),
                            "tree_error":tree.metadata.get("tree_error")}
                report["semantic"] = semantic
                if "Edit" in refs:
                    semantic_marker = "Sunday-uia-value-43"
                    result = await call("type",window_id=hwnd,ref=refs["Edit"],
                                        mode="set_value",text=semantic_marker,background=True)
                    await asyncio.sleep(.6)
                    semantic["type"] = {"status":result.status,"observed":
                                        telemetry.read().get("text")==semantic_marker,"error":result.error,
                                        "reported":result.content}
                else:
                    semantic["type"] = {"status":"unavailable","reason":"Fixture Edit ref not exposed"}
                if "Button" in refs:
                    count_before = telemetry.read().get("clicks")
                    result = await call("click",window_id=hwnd,ref=refs["Button"],background=True)
                    await asyncio.sleep(.6)
                    semantic["click"] = {"status":result.status,"observed":
                                         telemetry.read().get("clicks")==count_before+1 if isinstance(count_before,int) else False,
                                         "error":result.error,"reported":result.content}
                else:
                    semantic["click"] = {"status":"unavailable","reason":"Fixture Button ref not exposed"}
                if report["editor_foreground"]:
                    report["checks"]["foreground_unchanged"] = win32.foreground_window()==blank_hwnd
                else:
                    report["unavailable"].append("Blank editor was not foreground on the isolated non-input desktop")
                if before_cursor is not None:
                    try:
                        report["checks"]["isolated_cursor_unchanged"] = win32.cursor_position()==before_cursor
                    except win32.Win32Error:
                        report["unavailable"].append("Cursor not readable after input")
                else:
                    report["unavailable"].append("Cursor unavailable on the isolated non-input desktop")
            finally:
                await call("stop")
        finally:
            # Close only known fixture windows on the test desktop.
            verify_isolation(expected)
            if hwnd:
                win32.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            win32.user32.PostMessageW(blank_hwnd, WM_CLOSE, 0, 0)
            try:
                editor_process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                editor_process.terminate()
                editor_process.wait(timeout=5)
            editor_process.close()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=5)
            proc.close()
            telemetry.close()
    except Exception as exc:
        report["failure"] = str(exc)
    finally:
        report["passed"] = bool(report["checks"]) and all(report["checks"].values()) and not report.get("failure")
        report["full_desktop_acceptance"] = bool(report["passed"] and not report["unavailable"] and report.get("editor_foreground"))
        (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--worker")
    parser.add_argument("--blank-editor")
    parser.add_argument("--desktop-path")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows only")
    if args.blank_editor:
        return editor_fixture(args.output_dir,args.blank_editor)
    if args.worker:
        from contextlib import redirect_stdout, redirect_stderr
        with (args.output_dir / "worker.log").open("w", encoding="utf-8") as log, redirect_stdout(log), redirect_stderr(log):
            import faulthandler
            faulthandler.dump_traceback_later(15, repeat=True, file=log)
            try:
                return asyncio.run(worker(args.output_dir, args.worker, args.desktop_path))
            finally:
                faulthandler.cancel_dump_traceback_later()
    root = args.output_dir or Path(tempfile.mkdtemp(prefix="sunday-window-qa-"))
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        parser.error("Use a new, empty output directory for each run")
    print(f"Evidence: {root}", flush=True)
    code = spawn_worker(root)
    if (root / "report.json").is_file():
        report = json.loads((root / "report.json").read_text(encoding="utf-8"))
        report["input_desktop_readonly"] = json.loads((root / "input-desktop-observation.json").read_text(encoding="utf-8"))
        (root / "report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        # Windows console code pages may not represent all accessibility names.
        print(json.dumps(report, ensure_ascii=True, indent=2))
    else:
        print("Worker did not produce a report. See worker.log; no acceptance claim.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
