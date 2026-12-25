import asyncio
from types import SimpleNamespace
from lamtools_core.local_models import runtime

def test_retry_restores_model_and_clears_failed_operation(tmp_path, monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path)
        d.enabled=True
        d.loading={"name":"Local model","engine":"llama","context":32768}
        attempts=[]
        async def work():
            attempts.append(d.loading.copy())
            if len(attempts)==1: raise ValueError("test failure")
        d._schedule(work,"load")
        await d.worker
        assert d._status()["retryable"] and d.error=="test failure"
        await d.action({"action":"retry"})
        await d.worker
        assert len(attempts)==2 and attempts[0]==attempts[1]
        assert not d._status()["retryable"] and not d.error
    asyncio.run(scenario())

def test_pause_resume_act_on_exact_existing_queue_row_and_report_real_progress(tmp_path):
    async def scenario():
        d=runtime.DesktopModels(tmp_path)
        d.enabled=True
        row={"gid":"shared-1","filename":"PLE.gguf","status":"active","completedLength":"4000000","totalLength":"16000000","downloadSpeed":"3000000"}
        calls=[]
        async def call(method, payload):
            calls.append((method,payload))
            row["status"]="paused" if payload["action"]=="pause" else "active"
            return {}
        async def status(gid):
            assert gid=="shared-1"
            return row
        d.download_call=call
        d.pinned_transfer_manager=SimpleNamespace(status=status)
        d._record_transfer(row)
        paused=await d.action({"action":"pause_transfer","ref":"shared-1"})
        assert paused["transfer"]=={"gid":"shared-1","filename":"PLE.gguf","status":"paused","completedBytes":4000000,"totalBytes":16000000,"bytesPerSecond":3000000}
        resumed=await d.action({"action":"resume_transfer","ref":"shared-1"})
        assert resumed["transfer"]["status"]=="active"
        assert calls==[("transfer.action",{"gid":"shared-1","action":"pause"}),("transfer.action",{"gid":"shared-1","action":"resume"})]
    asyncio.run(scenario())


def test_tide_aggregate_includes_completed_missing_and_resumed_bytes_not_existing_files(tmp_path):
    d=runtime.DesktopModels(tmp_path)
    d.phase="hf_download"
    d.loading={"dependencies":[
        {"name":"existing.strata","bytes":150,"state":"imported"},
        {"name":"cached.json","bytes":4,"state":"verified"},
        {"name":"PLE.gguf","bytes":100,"state":"downloaded"},
        {"name":"next.json","bytes":20,"state":"missing"},
    ]}
    d._record_transfer({"gid":"g","filename":"next.json","status":"active","completedLength":5,"totalLength":20})
    assert d._model_asset_progress()=={"completedBytes":105,"totalBytes":120}
    d._record_transfer({"gid":"runtime","filename":"runtime.zip","status":"active","completedLength":20,"totalLength":80})
    assert d._model_asset_progress() is None

def test_cached_restart_and_explicit_switch_reuse_record_without_new_plan(tmp_path,monkeypatch):
    async def scenario():
        d=runtime.DesktopModels(tmp_path);d.enabled=True
        file=tmp_path / "fixture.gguf"
        file.write_bytes(b"GGUF" + (3).to_bytes(4,"little") + b"\0" * 248)
        cached={"engine":"llama","name":"Model","path":str(file),"backend":"cpu","requestedContext":32768}
        monkeypatch.setattr(d,"_registry",lambda:{"saved":cached})
        seen=[]
        async def import_mock(path,backend,requested,*,reference=None):
            assert reference=="saved"
            seen.append((path,backend,requested))
            d.plan={"name":"Model","engine":"llama","context":32768,"gb":0}
            d.spec={"ref":"saved"}
        async def deploy(spec,plan):
            seen.append((spec,plan))
        monkeypatch.setattr(d,"_import",import_mock)
        monkeypatch.setattr(d,"_deploy",deploy)
        ready=await d.action({"action":"start_saved","ref":"saved"})
        assert ready["busy"] and ready["plan"] is None
        await d.worker
        assert seen[0]==(str(file),"cpu",32768) and seen[1][0]=={"ref":"saved"}
        d.active={"name":"Other model","ref":"other"}
        switched=await d.action({"action":"switch_saved","ref":"saved"})
        assert switched["busy"] and switched["active"] is None
        await d.worker
        assert seen[2]==seen[0] and seen[3]==seen[1]
    asyncio.run(scenario())
