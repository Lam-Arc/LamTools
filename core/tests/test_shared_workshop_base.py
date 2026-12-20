from pathlib import Path
import json
import math
import struct
from types import SimpleNamespace

import pytest

from lamtools_voice import shared_base_adapter as a
from lamtools_core.local_models import studio_speech as studio
from lamtools_core.local_models import voice_workshop as workshop


def record():
    factors_a = [float(i % 8 - 4) / 8 for i in range(64)]
    factors_b = [1., 2., -1., .5]
    return (8, 0, 32, 2, 2, 1.5, struct.pack("<64f", *factors_a), struct.pack("<4f", *factors_b))


def test_compact_training_artifact_layout_parity(tmp_path):
    file = tmp_path / a.ADAPTER
    item = record()
    assert a.write(file, [item]) == {(8, 0)}
    raw = file.read_bytes()
    assert len(raw) == 44 + 24 + (2 * 32 + 2 * 2) * 4
    assert a.HEADER.unpack_from(raw) == (a.MAGIC, bytes.fromhex(a.BASE_SHA256), 1)
    parsed = a.RECORD.unpack_from(raw, a.HEADER.size)
    assert parsed == item[:6]
    wa = struct.unpack_from("<64f", raw, 68)
    wb = struct.unpack_from("<4f", raw, 68 + 256)
    for out in range(2):
        for x in range(32):
            base = 0.5 * (x - 16)
            merged = base + 1.5 * (wa[x] * wb[out * 2] + wa[x + 32] * wb[out * 2 + 1])
            dense_delta = ((x % 8 - 4) / 8) * (wb[out * 2] + wb[out * 2 + 1]) * 1.5
            assert struct.pack("<e", merged) == struct.pack("<e", base + dense_delta)


def test_compact_format_rejects_wrong_header_truncation_nan(tmp_path):
    file = tmp_path / a.ADAPTER
    a.write(file, [record()])
    raw = file.read_bytes()
    for damaged in (b"bad!" + raw[4:], raw[:-1], raw + b"0", raw[:68] + struct.pack("<f", math.nan) + raw[72:]):
        file.write_bytes(damaged)
        with pytest.raises(ValueError, match="format"):
            a.read(file)
    file.write_bytes(raw)
    with pytest.raises(ValueError, match="format"):
        a.read(file, base_digest="00" * 32)
    with pytest.raises(ValueError, match="format"):
        a.write(tmp_path / "duplicate", [record(), record()])


def test_workshop_v2_registry_requires_production_playback_and_refuses_corruption(tmp_path, monkeypatch):
    v = workshop.VoiceWorkshop(tmp_path)
    voice = "user_" + "2" * 32
    folder = v.voices / voice
    folder.mkdir(parents=True)
    a.write(folder / a.ADAPTER, [record()])
    (folder / a.SPEAKER).write_bytes(bytes(8192))
    (folder / "training.json").write_text('{"baseline_holdout_loss":1,"selected_holdout_loss":1}', encoding="ascii")
    workshop._result(folder, "Example", compact=True)
    assert workshop._manifest(folder)["version"] == 2
    assert not (folder / "talker.gguf").exists()
    monkeypatch.setattr(v, "_shared_playback", lambda: None)
    assert v.voice_config(voice) is None
    monkeypatch.setattr(v, "_shared_playback", lambda: {
        "model": tmp_path / "shared-base", "binary": tmp_path / "native",
        "codec": tmp_path / "codec", "free_mib": 5120,
    })
    configured = v.voice_config(voice)
    assert configured["model"] == tmp_path / "shared-base"
    assert configured["backend"] == "shared-base-v1"
    assert "free_mib" not in configured
    (folder / a.SPEAKER).write_bytes(bytes(8191) + b"\x01")
    assert v.voice_config(voice) is None


def test_studio_reuses_live_worker_only_for_same_pins_and_fails_closed(tmp_path, monkeypatch):
    calls = []
    class Worker:
        def __init__(self, pack, style, rate, config):
            self.shared_key = studio._shared_key(config)
            calls.append(("open", config["speaker"]))
            self.config = config

        def switch_shared_voice(self, config):
            calls.append(("switch", config["speaker"]))
            self.config = config

        def take(self, text):
            assert json.loads(studio._shared_command(self.config, text))["text"] == text
            calls.append(("render", self.config["speaker"]))
            if text == "fail":
                raise ValueError("engine")
            return b"pcm", True

        def close(self):
            calls.append(("close", self.config["speaker"]))

    monkeypatch.setattr(studio, "_Talker", Worker)
    s = studio.Studio(tmp_path)
    monkeypatch.setattr(s, "_arm", lambda: None)
    base = {"backend":"shared-base-v1", "binary": "worker.exe", "model": "base", "codec": "codec"}
    def voice(i):
        return SimpleNamespace(voice=i, voice_config={**base, "speaker": i, "adapter": i + ".lora",
                                "config_key": (i*64, i*64)}, rate=1, cancelled=False)
    c = SimpleNamespace(style="auto", text='{"speaker":"untrusted"}\nnot a command')
    assert s.render(voice("a"), c) == (b"pcm", True)
    assert s.render(voice("b"), c) == (b"pcm", True)
    assert calls == [("open", "a"), ("render", "a"), ("switch", "b"), ("render", "b")]
    with pytest.raises(ValueError, match="engine"):
        s.render(voice("b"), SimpleNamespace(style="auto", text="fail"))
    assert calls[-1] == ("close", "b")
    assert s.render(voice("a"), c) == (b"pcm", True)
    assert calls[-2:] == [("open", "a"), ("render", "a")]
