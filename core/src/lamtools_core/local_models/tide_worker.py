"""Private child executed with the verified Strata Control Python; not a public CLI."""
# (下载和校验由 Sunday 完成，本步骤只准备本地已验证的模型并托管。)
from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys

SETUP_SHA="d89b9c8b53f10b219df918d2fe543f247e1fa2dca939e67016d77bc1bcb6aa05"
SERVE_SHA="7891dddebf601bf0482287cc45eff7082e37ef1cb1a15c40a8c097e27857ed4b"
ENGINE_SHA="832fe5909c7da3be23bc439d02599d3cf2078050a2ea35cc9d53130b3cea49ec"
PORT_HOST="127.0.0.1"

def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def prepare(folder, req, out):
    setup=folder/"setup.py"
    if sha(setup)!=SETUP_SHA:raise ValueError("unexpected control preparation script")
    from strata_control import qwen4_family
    spec=importlib.util.spec_from_file_location("tide_pinned_control_setup",setup)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    # The portable client includes zstandard; no pip/network fallbacks.
    def offline_zstd():
        import zstandard
        return zstandard
    mod.qwen4_ensure_zstd=offline_zstd
    main=Path(req["main"]);ple=Path(req["ple"])
    target=Path(req["target"])
    tok={Path(p).name:Path(p) for p in req["tokenizers"]}
    if set(tok)!=set(qwen4_family.TOKENIZER_FILES):raise ValueError("unexpected tokenizer layout")
    # Reuse a locally prepared upstream view only when the registered absolute
    # source and its receipt still agree. All new writes target our own tree.
    old=qwen4_family.main_paths(main.parent,"Compact")
    mark=old["pack"]/".strata-q4s-pack-fixed"
    use_old=(main.parent==ple.parent and main.name=="Qwen4-35B-A3B-Compact.strata"
        and mod.qwen4_main_gguf_current(old["gguf"],main,ple) and mod.qwen4_fresh(mark,old["gguf"],main)
        and (old["pack"]/"native_experts.txt").is_file() and (old["pack"]/"tokenizer"/"vocab.json").is_file()
        and (old["pack"]/"dense.bin").is_file() and old["profile"].is_file())
    if use_old:
        paths=old
    else:
        paths=qwen4_family.main_paths(target,"Compact")
        target.mkdir(parents=True,exist_ok=True)
        x=mod.qwen4_main_prepare(paths,main,ple,tok,build="Compact",free_bytes=shutil.disk_usage(target).free)
        if not x["ok"]:raise ValueError("unable to prepare Compact for the main engine")
    keys=("gguf","pack","profile")
    assert all(paths[k].exists() for k in keys)
    resolved={k:str(paths[k].resolve(strict=True)) for k in keys}
    with out.open("x",encoding="utf-8") as f:json.dump(resolved,f)


def serve(folder, cfgfile, expected_path, port):
    from serve import server
    if sha(folder/"serve"/"server.py")!=SERVE_SHA:raise ValueError("unexpected Control server version")
    cfg=read(cfgfile)
    expected=expected_path.resolve(strict=True)
    if Path(cfg["exe"]).resolve(strict=True)!=expected or sha(expected)!=ENGINE_SHA or cfg.get("port")!=port:
        raise ValueError("unexpected worker executable or port")
    original=server.popen
    def spawn(role,args,*a,**kw):
        if not args or Path(args[0]).resolve(strict=True)!=expected or "--serve" not in args:
            raise ValueError("the Tide text server can only start its verified native worker")
        proc=original(role,args,*a,**kw)
        try:
            fn=ctypes.WinDLL("kernel32",use_last_error=True).SetProcessWorkingSetSizeEx
            fn.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_uint]
            if not fn(int(proc._handle),1<<20,11520<<20,4):raise ctypes.WinError(ctypes.get_last_error())
            return proc
        except BaseException:
            proc.terminate();proc.wait(timeout=10);raise
    server.popen=spawn
    return server.main(["--engine","strata","--config",str(cfgfile),"--host",PORT_HOST,"--port",str(port),
                        "--offline","--max-queue","3","--shutdown-timeout","5"])


if __name__=="__main__":
    verb,control,profile,*args=sys.argv[1:]
    directory=Path(control).resolve(strict=True)
    sys.path.insert(0,str(directory))
    if verb=="prepare" and len(args)==1:prepare(directory,read(Path(profile)),Path(args[0]))
    elif verb=="serve" and len(args)==2:raise SystemExit(serve(directory,Path(profile),Path(args[0]),int(args[1])))
    else:raise SystemExit("invalid runtime launch")
