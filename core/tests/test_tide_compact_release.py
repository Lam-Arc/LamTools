"""Offline first-release checks; never fetch a large model in a synthetic test."""
# (只允许已知 Compact v3 的本地文件，保留原件，绝不按路径执行程序。)
from pathlib import Path
import asyncio
import dataclasses
import hashlib
import struct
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


def strata_fixture(path: Path, payload: bytes = b"custom weights", *, legacy=False) -> Path:
    # Small container with the same table layouts accepted by the pinned reader.
    table = 0x10 if legacy else 0x20
    image = bytearray(4096)
    struct.pack_into("<8sIHH", image, 0, b"STRATA\x00\x01", 1, 0, 6)
    for i in range(6):
        offset = len(image)
        data = payload + bytes([i]) if i != 2 else b""
        image.extend(data)
        struct.pack_into("<QQ32sIIQ", image, table + 64 * i, offset, len(data), hashlib.sha256(data).digest(), i, 0, 0)
    path.write_bytes(image)
    return path


def test_import_rejects_non_local_truncated_and_bad_bytes(tmp_path):
    assert tide.MODEL.digest.startswith("8719b8")
    f = strata_fixture(tmp_path / "model renamed.strata")
    assert f.stat().st_size != tide.MODEL.size
    assert tide.import_path(str(f)) == f
    assert tide.import_path(str(strata_fixture(tmp_path / "legacy.STRATA", legacy=True))).name == "legacy.STRATA"
    for bad in (str(f.with_suffix(".gguf")), str(tmp_path / "../model.strata"), str(f) + ":alternate",
                r"\\fake\share\Compact.strata", "", r"\\?\C:\Compact.strata"):
        with pytest.raises(ValueError):
            tide.import_path(bad)
    image = f.read_bytes()
    f.write_bytes(image[:-1])
    with pytest.raises(ValueError, match="分区"):
        tide.import_path(str(f))
    f.write_bytes(b"GGUF" + b"\0" * 242)
    with pytest.raises(ValueError):
        tide.import_path(str(f))


def test_custom_identity_changes_with_content_not_name_or_path(tmp_path):
    a = strata_fixture(tmp_path / "社区模型.strata")
    b = strata_fixture(tmp_path / "renamed.STRATA")
    x = asyncio.run(tide.identify_import(a, lambda *_: None))
    y = asyncio.run(tide.identify_import(b, lambda *_: None))
    assert not x.is_official
    assert x.name == "社区模型"
    assert x.ref == y.ref and x.model_id == y.model_id and tide.tide_model_id(x.model_id)
    assert x.ref != tide.REF and x.model_id != tide.MODEL_ID
    assert x.digest == hashlib.sha256(a.read_bytes()).hexdigest()
    # Source path is embedded in derived GGUF, so relocated files rederive but
    # retain their registered model/ref and existing conversation bindings.
    folder = tide.prepared_folder(tmp_path, a, x)
    assert x.digest in folder.parts and folder != tide.prepared_folder(tmp_path, b, y)
    strata_fixture(a, b"other custom   ")
    with pytest.raises(ValueError, match="修改"):
        x.check_unchanged()
    z = asyncio.run(tide.identify_import(a, lambda *_: None))
    assert z.ref != x.ref and z.model_id != x.model_id
    assert folder != tide.prepared_folder(tmp_path, a, z)


def test_local_import_reuses_matching_ple_tokenizer_and_does_not_download_main(tmp_path, monkeypatch):
    original = strata_fixture(tmp_path / "custom.strata")
    cache = tmp_path / "known_cache"; target = tmp_path / "weights"
    selected = []
    small = []
    for model in (tide.PLE, *tide.TOKENIZER):
        content = model.filename.encode()
        replacement = dataclasses.replace(model, size=len(content), digest=hashlib.sha256(content).hexdigest())
        small.append(replacement)
        existing = tide.destination(cache / tide.REF, replacement)
        existing.parent.mkdir(exist_ok=True, parents=True)
        existing.write_bytes(content)
        selected.append(existing)
    monkeypatch.setattr(tide, "PLE", small[0]); monkeypatch.setattr(tide, "TOKENIZER", tuple(small[1:]))
    def not_used(*args, **kwargs):
        raise AssertionError("A local .strata and cached companion files require no download")
    monkeypatch.setattr(tide.hf_download, "Sources", not_used)
    monkeypatch.setattr(tide.hf_download, "acquire", not_used)
    paths = tide.candidates(target, tide.import_path(str(original)), (cache,))
    assert tide.MODEL.filename not in paths
    assert tide.missing_bytes(paths) == 0
    result = asyncio.run(tide.acquire_models(target, original, lambda *_:None, companion_roots=(cache,)))
    assert result == (original, selected[0], selected[1:])


def test_official_automatic_download_does_not_accept_custom_bytes(tmp_path, monkeypatch):
    target = tmp_path / "weights"
    pinned = tide.destination(target / tide.REF, tide.MODEL)
    pinned.parent.mkdir(exist_ok=True, parents=True)
    strata_fixture(pinned)
    monkeypatch.setattr(tide, "MODEL", dataclasses.replace(tide.MODEL, size=pinned.stat().st_size))
    with pytest.raises(ValueError):
        asyncio.run(tide.acquire_models(target, None, lambda *_:None))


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
