import asyncio
import dataclasses
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import runtime, tide_compact as tide, tide_service
from lamtools_core.local_models.job import OwnerStatus
from test_tide_compact_release import strata_fixture


@pytest.mark.parametrize("total,free", [(12288,11000),(8192,7400)])
def test_real_local_model_actions_keep_imports_separate_and_preserve_old_records(tmp_path, monkeypatch, total, free):
    root = tmp_path / "profile"
    picked = strata_fixture(tmp_path / "Selected Custom Compact.strata")
    first = picked.read_bytes()
    fake = tmp_path / "tide.exe"; fake.touch()
    control = tmp_path / "control"; control.mkdir()
    gpu = tide.Gpu(8, 9, total, free, "621.47")
    mem = lambda: {"ramFreeMiB":30000, "commitFreeMiB":32000}
    for target, name, callback in [
        (tide, "bundle_exe", lambda:fake),
        (tide, "bundle_check", lambda:fake),
        (tide, "worker_script", lambda:fake),
        (tide, "gpu_snapshot", lambda:gpu),
        (tide, "configured_vision", lambda *_:None),
        (runtime, "_space", lambda *_:25_000_000_000),
        (runtime, "memory_snapshot", mem),
        (tide_service, "memory_snapshot", mem),
        (runtime, "low_memory", lambda *_:False),
        (runtime, "check_port", lambda *_:None),
        (runtime, "_free_port", lambda port:port or 31877),
        (tide_service, "publish", lambda value:None),
    ]:
        monkeypatch.setattr(target,name,callback)

    async def refresh(self, **kw):
        self.tide_gpu = gpu
    async def engine(self, name):
        assert name == "strata"
        return control
    async def cuda(*args, **kwargs):
        return control, None
    async def discover(port, key):
        return [calls[-1]["model_name"]]
    monkeypatch.setattr(runtime.DesktopModels, "_refresh_device", refresh)
    monkeypatch.setattr(runtime.DesktopModels, "_engine", engine)
    monkeypatch.setattr(tide, "get_cuda", cuda)
    async def prepare_vision(*args, **kwargs):
        return tide.VisionAssets(control / "strata-vision.exe", control / "fixture-vision.gguf")
    async def live_vision(*args, **kwargs):
        pass
    monkeypatch.setattr(tide_service.TideDeployment, "_prepare_tide_vision", prepare_vision)
    monkeypatch.setattr(tide_service, "require_live_vision", live_vision)
    monkeypatch.setattr(tide, "vision_dependency_plan", lambda *_: [])
    monkeypatch.setattr(runtime, "discover", discover)

    calls = []
    failure = []
    class ProcessFixture:
        """Stub only the external conversion and serve boundary, not action/registry."""
        def __init__(self, cmd, *args):
            if "prepare" in cmd:
                req = json.loads(Path(cmd[-2]).read_text(encoding="utf-8"))
                cache = Path(req["target"]); cache.mkdir(parents=True,exist_ok=True)
                gguf = cache / "fixture.gguf"; gguf.write_bytes(b"test")
                pack = cache / "pack"; pack.mkdir(exist_ok=True)
                (pack / "tokenizer").mkdir(exist_ok=True)
                pr = pack / "profile"; pr.write_bytes(b"profile")
                Path(cmd[-1]).write_text(json.dumps({"gguf":str(gguf),"pack":str(pack),"profile":str(pr)}),encoding="utf-8")
                calls.append(req)
                self.process = SimpleNamespace(poll=lambda:0)
            else:
                calls.append(json.loads(Path(cmd[-3]).read_text(encoding="utf-8")))
                self.stderr = b"CUDA error: device refused fixture allocation" if failure else b""
                self.process = SimpleNamespace(poll=lambda:27 if failure else None)
        def owns(self, port):
            return port == 31877
        def owner_status(self, port):
            return OwnerStatus("owned", "job_member") if self.owns(port) else OwnerStatus("unknown", "owner_unverified")
        def close(self):
            pass
    monkeypatch.setattr(tide_service, "ModelJob", ProcessFixture)

    async def scenario():
        d=runtime.DesktopModels(root); d.enabled=True
        d.weights.mkdir(parents=True,exist_ok=True)
        vals=[]
        for asset in (tide.PLE, *tide.TOKENIZER):
            raw=asset.filename.encode()
            item=dataclasses.replace(asset,size=len(raw),digest=hashlib.sha256(raw).hexdigest())
            path=tide.destination(d.weights/tide.REF,item); path.parent.mkdir(exist_ok=True,parents=True); path.write_bytes(raw)
            vals.append(item)
        monkeypatch.setattr(tide,"PLE",vals[0]);monkeypatch.setattr(tide,"TOKENIZER",tuple(vals[1:]))
        def no_fetch(*a,**k):
            raise AssertionError("cached companions must be reused, not downloaded")
        monkeypatch.setattr(tide.hf_download,"acquire",no_fetch)

        status = await d.action({"action":"status"})
        assert status["tideCompact"]["available"] is (total >= 11776)
        assert status["tideCompact"]["canImport"] is True
        if total < 11776:
            with pytest.raises(ValueError, match="12 GB"):
                await d.action({"action":"tide_deploy"})
            assert not calls

        async def import_and_start(path):
            parsed = (await d.action({"action":"tide_import","path":str(path)}))["plan"]
            before = len(calls)
            assert parsed["tideImport"] and parsed["name"] == path.stem and parsed["bytes"] == path.stat().st_size
            assert not parsed["launchIssue"] and parsed["gb"] == 0 and (d.worker is None or d.worker.done())
            assert bool(any("显存估算" in w for w in parsed["warnings"])) is (total < 11776)
            assert len(calls) == before
            result = await d.action({"action":"deploy","ticket":parsed["ticket"]})
            assert result["busy"]
            return result

        await import_and_start(picked)
        await d.worker
        active = d._status()["active"]
        assert active is not None, d.error
        assert active["name"] == picked.stem and active["ref"] != tide.REF and active["custom"]
        assert active["model"] != tide.MODEL_ID and calls[1]["model_name"] == active["model"]
        args = calls[1]["args"]
        assert args[args.index("--prefill")+1] == ("512" if total < 11776 else "1024")
        assert args[args.index("--kv-resident")+1] == ("8192" if total < 11776 else "16384")
        assert args[args.index("--max-context")+1] == str(tide.CTX)
        assert args[args.index("--vram-reserve-mib")+1] == "2560" and "--mmap-experts" in args
        assert calls[0]["reuse_upstream"] is False
        assert calls[0]["main"] == str(picked)
        assert calls[0]["ple"].endswith(tide.PLE.filename)
        assert d.endpoint.model == active["model"]
        record = d._registry()[active["ref"]]
        assert record["strata_digest"] == hashlib.sha256(first).hexdigest()
        assert active["ref"] in d._registry() and tide.REF not in d._registry()

        await d.action({"action":"stop"})
        same = tmp_path / "Renamed same model.strata"
        same.write_bytes(first)
        await import_and_start(same)
        await d.worker
        assert d.active["ref"] == active["ref"] and d.active["model"] == active["model"]
        assert d.active["name"] == same.stem and len([k for k in d._registry() if k != tide_service.TIDE_VERIFICATION_REF]) == 1
        assert calls[0]["target"] != calls[2]["target"]
        await d.action({"action":"stop"})
        strata_fixture(same,b"replacement bytes")
        before = len(calls)
        await d.action({"action":"prepare","ref":active["ref"]})
        await d.worker
        assert not d.active and "内容已改变" in d.error and len(calls) == before

        await import_and_start(same)
        await d.worker
        assert d.active["ref"] != active["ref"] and d.active["model"] != active["model"]
        assert len([k for k in d._registry() if k != tide_service.TIDE_VERIFICATION_REF]) == 2
        await d.action({"action":"stop"})
        failure.append(True)
        await import_and_start(same)
        await d.worker
        assert d.active is None and "退出码 27" in d.error
        assert "CUDA error: device refused fixture allocation" in d.error
        if total < 11776:
            async def no_ada(self, **kwargs):
                self.tide_gpu = tide.Gpu(8,6,8192,7000,"621.47")
            monkeypatch.setattr(runtime.DesktopModels, "_refresh_device", no_ada)
            plan = (await d.action({"action":"tide_import","path":str(same)}))["plan"]
            assert plan["name"] == same.stem and "NVIDIA Ada" in plan["launchIssue"]
            before = len(calls)
            with pytest.raises(ValueError, match="NVIDIA Ada"):
                await d.action({"action":"deploy","ticket":plan["ticket"]})
            assert len(calls) == before
        await d.close()
    asyncio.run(scenario())
