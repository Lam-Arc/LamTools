import asyncio
import base64
import ctypes
import hashlib
import json
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import private_s2, studio_speech
from lamtools_core.local_models.reading import Reader
from lamtools_core.local_models.voice_workshop import VoiceWorkshop


def _fixture(tmp_path: Path, monkeypatch, ident="user_" + "a" * 32):
    if sys.platform != "win32":
        pytest.skip("private S2 catalog is Windows-only")
    voice_dir = tmp_path / "voice-workshop"
    voice_dir.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir()

    def asset(p, data):
        p.write_bytes(data)
        return {"path": str(p), "sha256": hashlib.sha256(data).hexdigest()}

    files = {
        "model": asset(tmp_path / "private.gguf", b"GGUF" + b"-" * 1024),
        "speaker": asset(tmp_path / "adult.spk", struct.pack("<2048f", *([.01] * 2048))),
        "codec": asset(tmp_path / "codec.gguf", b"GGUF-tokenizer"),
        "native": asset(tmp_path / "private.dll", b"d" * 2048),
    }
    library = asset(runtime / "ggml-cuda.dll", b"library")
    monkeypatch.setattr(private_s2.studio_assets, "CUDA", SimpleNamespace(
        members=[SimpleNamespace(filename="ggml-cuda.dll", digest=library["sha256"], size=7)]))
    monkeypatch.setattr(private_s2.studio_assets, "CODEC", SimpleNamespace(
        size=14, digest=files["codec"]["sha256"]))
    private = dict(version=1, id=ident, label="Private S2", runtime=str(runtime), files=files)
    (voice_dir / "private-s2.json").write_text(json.dumps(private), encoding="utf-8")
    return ident, files, runtime


def test_explicit_local_registry_checks_pin_and_blocks_altered_runtime(tmp_path, monkeypatch):
    ident, files, runtime = _fixture(tmp_path, monkeypatch)
    workshop = VoiceWorkshop(tmp_path)
    assert workshop._catalog() == [{"id": ident, "label": "Private S2"}]
    assert workshop.voice_config(ident)["backend"] == "private-s2"
    assert workshop.voice_config("user_" + "b" * 32) is None
    (runtime / "extra.dll").write_bytes(b"different")
    assert workshop.voice_config(ident) is None
    (runtime / "extra.dll").unlink()
    Path(files["speaker"]["path"]).write_bytes(b"N" * 8192)
    assert workshop.voice_config(ident) is None


def test_ctypes_callback_frames_are_real_int16_and_one_is_final():
    class FakeNative:
        @staticmethod
        def s2_say(context, text, speaker, count, seed, temp, sub, limit, chunk, first, emit, cancel, _):
            assert (text, count, seed, first) == (b"Hello.", 2048, 42, 3)
            assert not cancel(None)
            for value in (.125, -.125):
                buf = (ctypes.c_float * 1920)(*([value] * 1920))
                assert emit(buf, 1920, None)
            return 0

    records = []
    talker = private_s2._Native(FakeNative(), 3, None)
    talker.play(b"Hello.", SimpleNamespace(send_bytes=records.append))
    assert [x[:1] for x in records] == [b"+", b"="]
    assert struct.unpack("<h", records[0][1:3]) == (4096,)
    assert struct.unpack("<h", records[1][1:3]) == (-4096,)


def test_private_pcm_uses_real_reader_frame_contract_and_releases_on_finish(tmp_path, monkeypatch):
    ident, _, _ = _fixture(tmp_path, monkeypatch)
    lifecycle = []
    pcm = b"\x10\x00" * 1920

    class Talker:
        def __init__(self, config):
            assert config["backend"] == "private-s2"
            lifecycle.append("open")
            self.done = False

        def take(self, text):
            lifecycle.append("pcm")
            self.done = not self.done
            return pcm, not self.done

        def close(self):
            lifecycle.append("close")

    monkeypatch.setattr(studio_speech, "PrivateS2Talker", Talker)
    monkeypatch.setattr(studio_speech, "device_snapshot", lambda: {"vramFreeMiB": 6000})

    async def run():
        reader = Reader(tmp_path)
        key = "c" * 32
        try:
            start = await reader.action({"kind": "start", "id": key, "voice": ident, "rate": 1,
                                         "style": "auto", "text": "Hello from linked speech.", "offset": 0})
            assert start == {"busy": False, "total": 1}
            first = await reader.action({"kind": "next", "id": key, "seq": 0})
            assert lifecycle == ["open", "pcm"]
            assert first["continues"] and base64.b64decode(first["pcm"]) == pcm
            last = await reader.action({"kind": "next", "id": key, "seq": 1})
            assert not last["continues"] and last["sampleRate"] == 24000
            assert base64.b64decode(last["pcm"]).startswith(pcm)
            assert lifecycle == ["open", "pcm", "pcm", "close"]
            assert reader.studio._talker is None and reader.session is None
        finally:
            await reader.close()

    asyncio.run(run())


def test_low_memory_reports_memory_instead_of_silently_changing_voice(tmp_path, monkeypatch):
    ident, _, _ = _fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(studio_speech, "device_snapshot", lambda: {"vramFreeMiB": 2000})
    def fail(*_):
        pytest.fail("low-memory private and stock synth must not start")
    monkeypatch.setattr(studio_speech, "PrivateS2Talker", fail)
    monkeypatch.setattr(studio_speech, "_Talker", fail)

    async def go():
        r = Reader(tmp_path)
        key = "b" * 32
        try:
            assert (await r.action({"kind": "start", "id": key, "voice": ident, "rate": 1,
                                    "style": "auto", "text": "No fallback please.", "offset": 0}))["total"] == 1
            assert (await r.action({"kind": "next", "id": key, "seq": 0}))["issue"] == "memory"
        finally:
            await r.close()

    asyncio.run(go())
