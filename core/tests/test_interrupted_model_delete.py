from pathlib import Path
import pytest
from lamtools_core.local_models import library, runtime

@pytest.mark.asyncio
@pytest.mark.parametrize("situation", ["removed", "error", "shared", "unadmitted", "reused", "queue_unknown", "active", "wrong_identity", "other_active", "other_retryable", "discard_failed", "changed_during_discard", "symlink"])
async def test_interrupted_model_delete(tmp_path, situation):
    d=runtime.DesktopModels(tmp_path/"app")
    model=d.weights/"online"/"huggingface"/"test"/"model"/"pinned"/"model.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"partial")
    control=model.with_name(model.name+".aria2")
    control.write_bytes(b"resume info")
    asset={"path":str(model), "gid":"one", "bytes":100, "sha256":None,"repositoryPath":model.name}
    row={"ref":"model","name":"Model","path":str(model),"engine":"llama","acquisition":"interrupted","configured":False,"assetFiles":[asset]}
    records={"model":row}
    task={"gid":"one","source":"model","filename":model.name,"directory":str(model.parent),"sha256":"","status":"removed"}
    tasks=[task]
    if situation=="error": task["status"]="error"
    if situation=="shared": records["other"]={"ref":"other","name":"Other","path":str(model),"engine":"llama","acquisition":"ready"}
    if situation=="unadmitted": asset["gid"]=None;tasks=[]
    if situation=="reused": asset["gid"]=None;asset["reused"]=True;tasks=[]
    if situation=="active": task["status"]="active"
    if situation=="wrong_identity": task["filename"]="wrong.gguf"
    if situation=="other_active": tasks.append(dict(task,gid="other",status="active",source="page"))
    if situation=="other_retryable": tasks.append(dict(task,gid="other",status="error"))
    if situation=="symlink":
        victim=tmp_path/"keep";victim.write_bytes(b"private");control.unlink();control.symlink_to(victim)
    library.persist(d,records)
    async def call(method,payload):
        if method=="transfer.action":
            assert payload["action"]=="discard_model" and payload["gid"]=="one"
            if situation=="discard_failed": return {"result":"unknown"}
            if situation=="changed_during_discard": model.write_bytes(b"new content")
            return {"discarded":payload["gid"]}
        assert method=="transfer.list"
        if situation=="queue_unknown": raise RuntimeError("offline")
        return {"tasks":tasks}
    d.download_call=call
    if situation in {"queue_unknown","active","wrong_identity","other_active","other_retryable","discard_failed","changed_during_discard","symlink"}:
        with pytest.raises((ValueError, RuntimeError)):
            await d.action({"action":"library_remove","ref":"model","deleteFiles":True})
        assert d._registry()==records
        assert model.exists() and control.exists()
    else:
        reply=await d.action({"action":"library_remove","ref":"model","deleteFiles":True})
        assert reply["removed"]=="model" and "model" not in d._registry()
        if situation in {"shared","unadmitted","reused"}:
            assert model.read_bytes()==b"partial"
            assert control.read_bytes()==b"resume info"
        else:
            assert not model.exists() and not control.exists()
            assert set(reply["deleted"])=={str(model),str(control)}
