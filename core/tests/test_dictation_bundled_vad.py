
"""Windows' bundled VAD is usable without installing the optional ASR pack."""
import asyncio
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import dictation
from lamtools_core.local_models import dictation_assets
from lamtools_voice import dictation_files as files, dictation_worker as worker


SOURCE_ASSET = Path(files.__file__).parent / "silero_vad" / "silero_vad.onnx"


def _frozen(monkeypatch, root, *, valid=True):
    package = root / "lamtools_voice" / "silero_vad"
    package.mkdir(parents=True)
    asset = package / "silero_vad.onnx"
    asset.write_bytes(SOURCE_ASSET.read_bytes() if valid else bytes(files.SILERO_VAD.size))
    monkeypatch.setattr(files, "sys", SimpleNamespace(platform="win32", frozen=True, _MEIPASS=root))
    return asset


def test_clean_status_does_not_install_or_conflate_asr(tmp_path, monkeypatch):
    bundle = _frozen(monkeypatch, tmp_path / "frozen")
    cache = tmp_path / "cache"
    d = dictation.Dictation(cache)

    async def no_fetch(*_args, **_kwargs):
        raise AssertionError("a validated bundled asset is not fetched")

    monkeypatch.setattr(dictation_assets, "_fetch", no_fetch)
    async def check():
        before = await d.action({"kind": "status"})
        assert before["turns_ready"] and before["turns_download"] == 0
        assert before["ready"] == [] and before["downloads"]["mixed"] > 0
        # VAD is not an ASR engine.
        with pytest.raises(ValueError, match="^missing$"):
            await d.action({"kind": "begin", "id": "1" * 32, "pack": "mixed", "turns": True})
        await dictation_assets.install(cache, "turns", lambda *_: None)

    asyncio.run(check())
    assert files.turn_model(cache) == bundle
    assert not cache.exists()


def test_upgrade_prefers_good_cache_and_rejects_same_size_damage(tmp_path, monkeypatch):
    bundle = _frozen(monkeypatch, tmp_path / "frozen")
    cache = tmp_path / "cache"
    cached = cache / "turn-v1" / bundle.name
    cached.parent.mkdir(parents=True)
    cached.write_bytes(bundle.read_bytes())
    stamp = cached.stat().st_mtime_ns
    assert files.turn_model(cache) == cached
    assert cached.stat().st_mtime_ns == stamp
    cached.write_bytes(bytes(files.SILERO_VAD.size))
    assert files.turn_model(cache) == bundle
    assert cached.read_bytes() == bytes(files.SILERO_VAD.size)
    bundle.write_bytes(bytes(files.SILERO_VAD.size))
    result = asyncio.run(dictation.Dictation(cache).action({"kind": "status"}))
    assert result["turns_ready"] is False and result["turns_download"] == files.SILERO_VAD.size


def test_other_platform_ignores_the_windows_bundle(tmp_path, monkeypatch):
    _frozen(monkeypatch, tmp_path / "frozen")
    monkeypatch.setattr(files.sys, "platform", "linux")
    assert files.turn_model(tmp_path / "cache") is None


def test_worker_initializes_vad_with_verified_frozen_path(tmp_path, monkeypatch):
    bundle = _frozen(monkeypatch, tmp_path / "frozen")
    cache = tmp_path / "cache"
    captured = []
    class Vad:
        @staticmethod
        def create(config):
            captured.append(config.silero_vad.model)
            return "vad"
    marshal = lambda *a, **kw: SimpleNamespace(**kw)
    api = SimpleNamespace(
        OnlineTransducerModelConfig=marshal, OnlineRecognizerConfig=marshal,
        FeatureExtractorConfig=marshal, OnlineModelConfig=marshal,
        ProviderConfig=marshal, EndpointConfig=marshal, OnlineRecognizer=marshal,
        VadModelConfig=marshal, SileroVadModelConfig=marshal, VadModel=Vad)
    dummy_loader = SimpleNamespace(exec_module=lambda x: None)
    # Only substitute the separately downloaded ASR library; use real VAD bytes.
    monkeypatch.setattr(worker.assets, "ready", lambda *_, **__: True)
    monkeypatch.setattr(worker.os, "add_dll_directory", lambda *_: nullcontext())
    monkeypatch.setattr(worker.importlib.util, "spec_from_file_location",
                        lambda *a, **kw: SimpleNamespace(loader=dummy_loader))
    monkeypatch.setattr(worker.importlib.util, "module_from_spec", lambda *a: api)
    _, vad = worker.recognizer(cache, "mixed", turns=True)
    assert vad == "vad" and captured == [str(bundle)]
    assert files._matches(Path(captured[0]), files.SILERO_VAD)
