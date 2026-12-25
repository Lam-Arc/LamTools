import base64
import json
import os
import time
import wave

import pytest

from lamtools_core.local_models import dictation as backend
from lamtools_voice.conversation_speech import NATIVE_PUNCTUATION_SOURCE
from lamtools_voice.qa_input_capture import InputCapture


def test_arm_requires_explicit_dev_and_expires(tmp_path, monkeypatch):
    monkeypatch.setenv("SUNDAY_QA_INPUT_CAPTURE_DIRECTORY", str(tmp_path))
    monkeypatch.delenv("SUNDAY_QA_DEV_REALTIME", raising=False)
    arm = tmp_path / "record-input.arm"
    arm.touch()
    assert InputCapture.armed("a"*32) is None
    monkeypatch.setenv("SUNDAY_QA_DEV_REALTIME", "1")
    past = time.time() - 901
    os.utime(arm, (past, past))
    assert InputCapture.armed("a"*32) is None
    arm.unlink()
    assert InputCapture.armed("a"*32) is None


@pytest.mark.asyncio
async def test_recording_across_realtime_stt_restarts_and_disarm(tmp_path, monkeypatch):
    capture = tmp_path / "capture"
    capture.mkdir()
    arm = capture / "record-input.arm"
    arm.touch()
    monkeypatch.setenv("SUNDAY_QA_INPUT_CAPTURE_DIRECTORY", str(capture))
    monkeypatch.setenv("SUNDAY_QA_DEV_REALTIME", "1")
    monkeypatch.setattr(backend.assets, "ready", lambda *a, **k: True)
    monkeypatch.setattr(backend.assets, "turn_ready", lambda *a, **k: True)
    d = backend.Dictation(tmp_path / "models", transcript_root=tmp_path / "transcripts")
    monkeypatch.setattr(d, "_exchange", lambda *_: {"text":"","speech_events":[]})
    async def begin(key, realtime=True):
        message = {"kind":"begin","id":key,"pack":"mixed","turns":True}
        if realtime:
            message["boundarySource"] = NATIVE_PUNCTUATION_SOURCE
        await d.action(message)
    async def feed(key, seq, samples):
        await d.action({"kind":"feed","id":key,"seq":seq,"rate":16000,
                        "pcm":base64.b64encode(b"\x00\x00"*samples).decode(),
                        "chunks":[samples]})
    try:
        await begin("a"*32)
        await feed("a"*32, 0, 128)
        await d.action({"kind":"finish","id":"a"*32,"seq":1})
        assert arm.exists()
        await begin("b"*32)
        await feed("b"*32, 0, 320)
        await feed("b"*32, 1, 640)
        arm.unlink()
        await feed("b"*32, 2, 640)
        await d.action({"kind":"finish","id":"b"*32,"seq":3})
        await begin("c"*32)
        await feed("c"*32, 0, 640)
        await d.action({"kind":"finish","id":"c"*32,"seq":1})
        arm.touch()
        await begin("d"*32, realtime=False)
        await feed("d"*32, 0, 640)
        await d.action({"kind":"finish","id":"d"*32,"seq":1})
        files = sorted(capture.glob("*.wav"))
        assert len(files) == 2
        for path, expected in zip(files, [128, 960]):
            with wave.open(str(path)) as wav:
                assert wav.getnframes() == expected
            sidecar = path.with_name(path.stem + "-pcm.jsonl")
            rows = [json.loads(line) for line in sidecar.read_text().splitlines()]
            assert sum(row["sample_count"] for row in rows) == expected
            assert rows[0]["sample_offset"] == 0
    finally:
        await d.close()
