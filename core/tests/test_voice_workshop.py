"""Verify one-click training and import state without touching installed voices."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import voice_training_assets as assets
from lamtools_core.local_models import voice_workshop as workshop


def examples_at(tmp_path, count=10):
    data = []
    for index in range(count):
        p = tmp_path / f"sample-{index:02}.wav"
        p.write_bytes(bytes([index+1]) * 128)
        data.append({"path": str(p), "text": f"原始台词 {index+1}。"})
    return data


def test_examples_validation(tmp_path):
    rows = examples_at(tmp_path)
    assert len(workshop._examples(rows)) == 10
    with pytest.raises(ValueError, match="few_samples"):
        workshop._examples(rows[:9])
    with pytest.raises(ValueError, match="invalid"):
        workshop._examples([*rows[:-1], rows[0]])
    rows[-1]["path"] = str(Path(rows[-1]["path"]).relative_to(tmp_path))
    with pytest.raises(ValueError, match="invalid"):
        workshop._examples(rows)
    with pytest.raises(ValueError, match="invalid"):
        workshop._valid_name("坏\u0000名称")
    assert workshop._valid_name("  清楚的响声  ") == "清楚的响声"


def test_regular_win_python_and_abi3_wheels_only():
    assert assets._wheel_rank("hf_xet-1.4.2-cp37-abi3-win_amd64.whl") > 0
    assert assets._wheel_rank("numpy-2.4.4-cp314-cp314t-win_amd64.whl") == 0
    assert assets._wheel_rank("torch-2.9.1-cp314-cp314-win_amd64.whl") > 0
    assert assets._wheel_rank("numpy-2.4.4-cp314-cp314-manylinux_x86_64.whl") == 0


def test_voice_is_committed_only_after_preview(tmp_path, monkeypatch):
    originals = tmp_path / "originals"; originals.mkdir()
    rows = examples_at(originals)
    models = tmp_path / "models"
    service = workshop.VoiceWorkshop(models)
    called = []
    monkeypatch.setattr(workshop, "device_snapshot", lambda: {"gpu": "NVIDIA", "vramMiB": 12288, "vramFreeMiB": 10240})
    monkeypatch.setattr(workshop, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(workshop.shutil, "disk_usage", lambda p: SimpleNamespace(free=30_000_000_000))

    async def prepared(root, status, cancel):
        return {"codec": str(tmp_path/"codec.gguf"), "qwen_tts": str(tmp_path/"tts.exe")}

    async def train(runtime, manifest):
        assert json.loads(manifest.read_bytes())["examples"] == rows
        trained = manifest.parent / "trained"; trained.mkdir()
        (trained / "talker.gguf").write_bytes(b"GGUF" + bytes(32))
        (trained / "speaker.spk").write_bytes(bytes(8192))
        (trained / "training.json").write_text('{"baseline_holdout_loss": 3.0, "selected_holdout_loss": 1.8}')

    async def preview(runtime, trained, job):
        assert not service._catalog()
        called.append("previewed")

    monkeypatch.setattr(assets, "prepare", prepared)
    monkeypatch.setattr(service, "_worker", train)
    monkeypatch.setattr(service, "_preview", preview)

    async def run():
        request = {"kind": "workshop_start", "name": "离线音色", "examples": rows}
        assert (await service.action(request))["busy"]
        assert (await service.action(request))["issue"] == "busy"
        await service._job
        status = await service.action({"kind":"workshop_status"})
        assert not status["busy"] and not status["issue"]
        assert status["progress"] == 100 and called == ["previewed"]
        identity = status["previewVoice"]
        assert workshop._ID.fullmatch(identity)
        assert service.voice_config(identity)
        assert (await service.action({"kind":"workshop_apply","voice":identity}))["previewVoice"] == identity
        target = service.voices / identity / "talker.gguf"
        target.write_bytes(b"tampered!")
        assert not service.voice_config(identity)
        assert not list(service.root.glob("training-*"))
        assert len(list(originals.glob("*.wav"))) == 10
        await service.close()

    asyncio.run(run())


def test_async_asr_workflow_with_vetted_clip(tmp_path, monkeypatch):
    service=workshop.VoiceWorkshop(tmp_path)

    async def recognize(path):
        assert path == str(tmp_path/"recording.wav")
        await asyncio.sleep(.001)
        return {"busy":False,"transcript":"测试台词","segments":[{"start_ms":12,"end_ms":410,"text":"测试台词"}]}

    monkeypatch.setattr(service, "_transcribe", recognize)
    async def run():
        launch = await service.action({"kind":"workshop_transcribe", "path":str(tmp_path/"recording.wav")})
        key=launch["transcriptJob"]
        assert launch["busy"]
        assert (await service.action({"kind":"workshop_transcript","transcriptJob":key}))["busy"]
        assert (await service.action({"kind":"workshop_transcript","transcriptJob":"other"}))["issue"] == "invalid"
        await service._asr_jobs[key][0]
        result=await service.action({"kind":"workshop_transcript","transcriptJob":key})
        assert not result["busy"] and result["segments"][0]["text"] == result["transcript"]
        await service.close()
        assert not service._asr_jobs
    asyncio.run(run())
