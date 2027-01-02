"""Exercise library cleanup and native controller over actual JSON-line IPC."""
import asyncio
import json
import os
from pathlib import Path
import pytest
from lamtools_core.local_models import library, runtime

@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["removed", "error"])
async def test_actual_controller_discards_partial_download_and_cannot_recover(tmp_path, status):
    binary = os.environ.get("SUNDAY_NETWORK_CONTROLLER_TEST_BINARY")
    if not binary: pytest.skip("compiled native controller not configured")
    manager = runtime.DesktopModels(tmp_path/"app")
    model = manager.weights/"online"/"huggingface"/"test"/"model.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"part")
    sidecar = model.with_name(model.name+".aria2")
    sidecar.write_bytes(b"piece map")
    gid = "0123456789abcdef"
    download = {"gid":gid,"source":"model","directory":str(model.parent),"filename":model.name,
                "sha256":"","status":status,"errorCode":"6"}
    state = tmp_path/"controller"
    state.mkdir()
    (state/"state.json").write_text(json.dumps({"revision":0,"settings":{"sample_seconds":5,"mode":"local"},"downloads":[download]}))
    library.persist(manager, {"model":{"ref":"model","name":"Model","engine":"llama","path":str(model),
       "acquisition":"interrupted","configured":False,"assetFiles":[{"path":str(model),"gid":gid,"sha256":None,"bytes":100}]}})
    async def start():
        return await asyncio.create_subprocess_exec(binary,str(state),stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    async def rpc(method,payload):
        proc.stdin.write((json.dumps({"id":1,"method":method,"params":payload})+"\n").encode())
        await proc.stdin.drain()
        raw=await asyncio.wait_for(proc.stdout.readline(), 5)
        assert raw, "controller exited prematurely"
        reply=json.loads(raw)
        assert reply["id"]==1
        if "error" in reply: raise ValueError(reply["error"])
        return reply["result"]
    async def close():
        if proc.returncode is None:
            proc.stdin.close()
            try: await asyncio.wait_for(proc.wait(),5)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
    proc=await start()
    try:
        manager.download_call=rpc
        response=await manager.action({"action":"library_remove","ref":"model","deleteFiles":True})
        assert set(response["deleted"])=={str(model),str(sidecar)}
        assert not model.exists() and not sidecar.exists()
        assert "model" not in manager._registry()
    finally:
        await close()
    proc=await start()
    try:
        rows=await rpc("transfer.list",{})
        assert rows["tasks"][0]["discarded"] is True
        assert (await rpc("transfer.recover",{}))["recovered"]==0
        for action in ("retry","resume"):
            with pytest.raises(ValueError,match="不可恢复"):
                await rpc("transfer.action",{"gid":gid,"action":action})
        assert not model.exists() and not sidecar.exists()
    finally:
        await close()
