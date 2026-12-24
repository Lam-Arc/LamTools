from __future__ import annotations

import asyncio
from types import SimpleNamespace
from pathlib import Path
import pytest
from lamtools_core.local_models import library, runtime, online_catalog

def test_import_records_are_acquired_without_deployment_and_keep_same_reference(tmp_path, monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path / "app")
        p=tmp_path / "model.gguf"
        p.write_bytes(b"GGUF")
        monkeypatch.setattr(library, "artifact", lambda f: {"name":f.stem,"path":str(f),"engine":"llama","bytes":4,"configured":False,"acquisition":"imported"})
        first=await d.action({"action":"library_import","paths":[str(p)]})
        second=await d.action({"action":"library_import","paths":[str(p)]})
        assert first["imported"] == second["imported"]
        rows=(await d.action({"action":"library_status"}))["library"]
        assert len(rows)==1 and rows[0]["runtimeState"]=="unconfigured"
        assert d.active is None and d.worker is None
    asyncio.run(scenario())

def test_queue_exact_files_progress_and_controls(tmp_path, monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path)
        p="model.gguf"
        calls=[]
        state={}
        async def detail(*a):
            return {"provider":"huggingface","repo":"owner/repo","revision":"pinned","url":"https://huggingface.co/owner/repo","files":[{"path":p,"bytes":4,"sha256":None,"url":"https://huggingface.co/owner/repo/resolve/pinned/model.gguf"}]}
        monkeypatch.setattr(online_catalog,"detail",detail)
        monkeypatch.setattr(library,"artifact",lambda f:{"name":f.stem,"path":str(f),"engine":"llama","bytes":4,"configured":False,"acquisition":"imported"})
        async def call(method, payload):
            calls.append((method,payload))
            if method=="transfer.list": return {"tasks":list(state.values())}
            if method=="transfer.add":
                row={**payload,"gid":"one","status":"active","completedLength":"2","totalLength":"0"}
                state["one"]=row
                return row
            if method=="transfer.action":
                state[payload["gid"]]["status"]="paused"
                return {}
        d.download_call=call
        query={"action":"library_download","source":{"provider":"huggingface","repo":"owner/repo","revision":"pinned"},"files":[p],"primary":p}
        first=(await d.action(query))["download"]
        second=(await d.action(query))["download"]
        assert first["ref"]==second["ref"]
        assert sum(m=="transfer.add" for m,_ in calls)==1
        row=(await d.action({"action":"library_status"}))["library"][0]
        assert row["files"][0]["completedBytes"]==2 and row["files"][0]["totalBytes"]==4
        await d.action({"action":"library_transfer","ref":first["ref"],"gid":"one","operation":"pause"})
        assert calls[-1]==("transfer.action",{"gid":"one","action":"pause"})
        dest=Path(first["files"][0]["path"])
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(b"GGUF")
        state["one"]["status"]="complete"
        row=(await d.action({"action":"library_status"}))["library"][0]
        assert row["acquisition"]=="ready"
        assert row["files"][0]["status"]=="complete" and row["files"][0]["completedBytes"]==4
        # Subsequent polls must not regress an already completed download to "preparing".
        row=(await d.action({"action":"library_status"}))["library"][0]
        assert row["files"][0]["status"]=="complete"
    asyncio.run(scenario())

def test_remove_record_never_removes_shared_or_imported_files(tmp_path, monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path / "app")
        f=tmp_path/"model.gguf"; f.write_bytes(b"GGUF")
        monkeypatch.setattr(library,"artifact",lambda p:{"name":p.stem,"path":str(p),"engine":"llama","configured":False,"acquisition":"imported"})
        ref=(await d.action({"action":"library_import","paths":[str(f)]}))["imported"][0]
        await d.action({"action":"library_remove","ref":ref,"deleteFiles":False})
        assert f.exists() and not d._registry()
    asyncio.run(scenario())


def test_migration_preserves_reference_and_shared_companion(tmp_path,monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path/"app")
        old=tmp_path/"old";old.mkdir()
        dst=tmp_path/"new";dst.mkdir()
        main=old/"model.gguf";main.write_bytes(b"GGUF"+b"data"*10000)
        shared=old/"shared.gguf";shared.write_bytes(b"shared")
        library.persist(d,{"stable":{"name":"Model","ref":"stable","engine":"llama","configured":True,
            "path":str(main),"assetFiles":[{"path":str(main)},{"path":str(shared),"reused":True}]}})
        assert (await d.action({"action":"library_status"}))["library"][0]["ref"]=="stable"
        assert library.begin_move(d,"stable",str(dst))["moving"]
        await d.library_moves["stable"]["task"]
        assert d.library_moves["stable"]["state"]=="complete"
        assert d.library_moves["stable"]["completedBytes"]==(dst/"model.gguf").stat().st_size
        item=d._registry()["stable"]
        assert item["path"]==str(dst/"model.gguf") and not main.exists()
        assert shared.exists() and item["assetFiles"][1]["path"]==str(shared)
    asyncio.run(scenario())

def test_managed_port_switch_never_connects_occupant():
    import socket
    with socket.socket() as listener:
        listener.bind(("127.0.0.1",0))
        listener.listen()
        original=listener.getsockname()[1]
        assert runtime.managed_port(original)!=original
