"""Offline first-release checks; never fetch a large model in a synthetic test."""
# (只允许已知 Compact v3 的本地文件，保留原件，绝不按路径执行程序。)
from pathlib import Path
import dataclasses
import pytest

from lamtools_core.local_models import tide_compact as tide


def test_release_pin_and_hardware():
    assert tide.CTX == 262144
    assert tide.MODEL.filename.endswith("Compact-v3.strata")
    assert tide.MODEL.size == 15_262_613_504
    assert tide.PLE.size == 11_520_226_288
    pins = [tide.ENGINE_SHA, tide.WORKER_SHA, *((m.digest) for m in (tide.MODEL, tide.PLE, *tide.TOKENIZER)),
            *(digest for _, digest in tide.DLLS.values())]
    assert all(len(h) == 64 and h == h.lower() and len(bytes.fromhex(h)) == 32 for h in pins)
    assert tide.DLLS["cublasLt64_13.dll"][1] == "680561bdc5d8a8c921e9ae974e6b60a6608c9d9fca8c0fd125e9da08c5c33ff1"
    good = tide.Gpu(8, 9, 12282, 10045, "621.47")
    assert tide.supported(good)
    assert not tide.supported(dataclasses.replace(good, major=7, minor=5))
    assert not tide.supported(dataclasses.replace(good, total=8192, free=7400))
    assert not tide.supported(dataclasses.replace(good, driver="575.00"))
    assert tide.reason(dataclasses.replace(good, free=8300))


def test_import_rejects_non_local_and_bad_bytes(tmp_path, monkeypatch):
    assert tide.MODEL.digest.startswith("8719b8")
    file = tmp_path / "model renamed.strata"
    file.write_bytes(b"STRATA\x00\x01"+b"\x00"*238)
    pin=dataclasses.replace(tide.MODEL,size=file.stat().st_size)
    monkeypatch.setattr(tide,"MODEL",pin)
    assert tide.import_path(str(file)) == file
    # A format header and size are only CANDIDATE checks; the full SHA is checked
    # before invoking a converter or model runtime.
    assert not tide.matches(file,pin,read_full=True)
    assert file.read_bytes().startswith(b"STRATA")
    for bad in (str(file.with_suffix(".gguf")),str(tmp_path / "../model.strata"),str(file)+":alternate",
                r"\\fake\share\Compact.strata","", r"\\?\C:\Compact.strata"):
        with pytest.raises(ValueError):tide.import_path(bad)
    file.write_bytes(b"GGUF"+b"\0"*242)
    with pytest.raises(ValueError):tide.import_path(str(file))


def test_cache_plan_does_not_download_pinned_model_for_valid_drop(tmp_path,monkeypatch):
    original=tmp_path/"dropped.strata";original.write_bytes(b"STRATA\x00\x01"+b"\x00"*250)
    import hashlib
    pin=dataclasses.replace(tide.MODEL,size=original.stat().st_size,digest=hashlib.sha256(original.read_bytes()).hexdigest())
    monkeypatch.setattr(tide,"MODEL",pin)
    paths=tide.candidates(tmp_path/"weights",original)
    assert paths[pin.filename][0]==original
    original.unlink()
    with pytest.raises(ValueError):tide.candidates(tmp_path/"weights",original)


def test_config_constrains_engine_assets_and_context(tmp_path):
    out=tide.launch_profile(tmp_path/"verified-tide.exe",tmp_path/"verified-cuda",tmp_path/"model/Compact.gguf",
        tmp_path/"model/pack",tmp_path/"model/profile.bin",tmp_path/"model/ple.gguf",tmp_path,30828)
    assert out["exe"] == str(tmp_path/"verified-tide.exe")
    args=out["args"]; assert args[args.index("--max-context")+1]=="262144"
    assert args[args.index("--kv-resident")+1]=="16384"
    assert "--kv-grow" in args and "--mmap-experts" in args
    assert "--mtp" not in args and out["thinking"]=="off"
    assert out["lib_dirs"]==[str(tmp_path/"verified-cuda")]
    assert out["tokenizer"].endswith("tokenizer")


def test_tide_model_uses_existing_qwen_highest_thinking_adapter():
    from lamtools_core.llm import ChatMessage,LLMRequest
    from lamtools_core.llm.profiles import build_profiled_openai_request,load_adapter_profiles_from_dirs,resolve_adapter_profile_from_profiles
    profile_dir=Path(__file__).resolve().parents[1]/"config"/"llm_adapters"
    profiles=load_adapter_profiles_from_dirs([profile_dir])
    profile=resolve_adapter_profile_from_profiles(profiles,api_type="openai-compatible",
        base_url="http://127.0.0.1:30828/v1",provider_extra={"adapter_profile_id":"openai-compatible"},
        model_extra={"adapter_profile_id":"qwen"},model_id=tide.MODEL_ID)
    req=LLMRequest(model=tide.MODEL_ID,messages=[ChatMessage("user","你好")])
    q=build_profiled_openai_request(req,profile,thinking_enabled=True,reasoning_level="xhigh")["payload"]
    assert q["reasoning_effort"]=="xhigh" and q["enable_thinking"] is True and "thinking_budget" not in q


def test_valid_cached_cuda_does_not_fetch_archive(tmp_path, monkeypatch):
    import asyncio
    import hashlib

    cached = tide.old_cuda(tmp_path.resolve())
    cached.mkdir(parents=True)
    pins = {}
    for name in tide.DLLS:
        data = name.encode("ascii")
        (cached / name).write_bytes(data)
        pins[name] = len(data), hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(tide, "DLLS", pins)

    async def no_archive(*args, **kwargs):
        pytest.fail("a correctly pinned installed component must not redownload")

    monkeypatch.setattr(tide, "get_archive", no_archive)
    directory, temp = asyncio.run(tide.get_cuda(tmp_path.resolve(), tmp_path, lambda _: None))
    assert directory == cached and temp is None
