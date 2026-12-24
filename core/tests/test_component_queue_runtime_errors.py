
import asyncio
from pathlib import Path
import pytest
from lamtools_core.local_models import assets
from lamtools_core.local_models.pinned_transfers import PinnedTransfers

def test_component_body_constructs_production_asset_client_with_timeout(tmp_path,monkeypatch):
    async def fake_publish(job,factory,allowed,report,**kwargs):
        # Use the original asset_client, not a fake accepting absent keyword arguments.
        async with factory() as client:
            assert client.timeout.connect is not None
        return job.destination,None
    monkeypatch.setattr(assets,"publish_pinned_body",fake_publish)
    result=asyncio.run(assets.component_body(tmp_path,"cpu")(lambda _:None))
    assert result.name=="llama-b13171-bin-win-cpu-x64.zip"

def test_unexpected_pinned_worker_error_is_reported_not_left_active(tmp_path):
    async def scenario():
        reports=[]
        async def call(method,payload):
            reports.append((method,payload));return {}
        async def bad(report):
            raise TypeError("fixture incorrect factory")
        worker=PinnedTransfers(call)
        await worker._worker({"gid":"g","generation":1,"directory":str(tmp_path),"filename":"model.bin","completedLength":"0","sha256":"x"},bad)
        assert any(method=="asset.report" and row["event"]=="error" and row["code"]=="internal" for method,row in reports)
    asyncio.run(scenario())
