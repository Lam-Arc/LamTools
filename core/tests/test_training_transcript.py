"""Offline audio-import transcription, without recording or starting training."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from typing import NamedTuple
import wave

import pytest

from lamtools_voice import training_transcript as stt


def make_wav(path, frames, *, rate=16_000, width=2, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        wav.writeframes(frames)


def test_pcm_formats_and_stereo_average():
    assert stt._mono(b"\x00\x80\xff\x7f", 2, 2) == pytest.approx([-1 / 65536])
    assert stt._mono(b"\x00\x80\xff", 1, 1) == pytest.approx([-1, 0, 127 / 128])
    assert stt._mono(b"\x00\x00\x80\xff\xff\x7f", 3, 1) == pytest.approx([-1, 1-2**-23])
    assert stt._mono(b"\x00\x00\x00\x80\x00\x00\x00\x40", 4, 1) == pytest.approx([-1, .5])


class _Result(NamedTuple):
    text: str


class _FakeStream:
    def __init__(self, text, cap):
        self.text, self.cap = text, cap
        self.frame_count = 0
        self.finished = False
        self.decoded = False

    def accept_waveform(self, rate, data):
        assert rate == 16000
        self.frame_count += len(data)
        self.decoded = False

    def input_finished(self):
        self.finished = True


class _FakeRecognizer:
    def __init__(self):
        self.segments = 0

    def create_stream(self):
        self.segments += 1
        first = self.segments == 1
        return _FakeStream("第一句。" if first else "There is a second line.", 3200 if first else 100_000)

    def is_ready(self, stream):
        return stream.frame_count > 0 and not stream.decoded

    def decode_stream(self, stream):
        stream.decoded = True

    def is_endpoint(self, stream):
        return stream.frame_count >= stream.cap

    def get_result(self, stream):
        return _Result(stream.text)


def test_joined_text_and_exact_audio_clock_exclude_tail_padding(tmp_path):
    source = tmp_path / "音频.wav"
    make_wav(source, b"\x00\x20" * 5600)
    before = source.read_bytes()
    result = stt._decode_wave(source, _FakeRecognizer())
    assert result == {
        "duration_ms": 350,
        "text": "第一句。There is a second line.",
        "clips": [
            {"start_ms": 0, "end_ms": 320, "text": "第一句。"},
            {"start_ms": 320, "end_ms": 350, "text": "There is a second line."},
        ],
    }
    assert list(tmp_path.iterdir()) == [source]
    assert source.read_bytes() == before


def test_rejects_empty_and_truncated_pcm(tmp_path):
    source = tmp_path / "静音.wav"
    make_wav(source, b"\x00\x00" * 3000)
    with pytest.raises(ValueError, match="no_speech"):
        stt._decode_wave(source, _FakeRecognizer())
    source.write_bytes(source.read_bytes()[:-3])
    with pytest.raises(ValueError, match="format"):
        stt._decode_wave(source, _FakeRecognizer())


def test_missing_assets_and_unreadable_audio_are_reportable_without_side_effect(tmp_path):
    wav = tmp_path / "audio.wav"
    make_wav(wav, b"\x00\x10" * 2560)
    with pytest.raises(ValueError, match="missing"):
        stt.transcribe_audio(wav, tmp_path / "no-models")
    with pytest.raises(ValueError, match="format"):
        stt.transcribe_audio(tmp_path / "unknown.wav", tmp_path / "no-models")
    with pytest.raises(ValueError, match="format"):
        stt.transcribe_audio("relative.wav", tmp_path)
    with pytest.raises(ValueError, match="invalid"):
        stt.transcribe_audio(wav, tmp_path, pack="not-a-pack")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["audio.wav"]


def test_two_imports_use_real_cpu_and_do_not_reload_native_module_in_parent():
    fixtures = os.environ.get("SUNDAY_STT_IMPORT_FIXTURES")
    if not fixtures or os.name != "nt":
        pytest.skip("Needs the Windows voice packs and PCM WAVs")
    root = Path(fixtures)
    one, two = root / "test_00.wav", root / "test_07.wav"
    before = one.read_bytes(), two.read_bytes()
    # Match the TTS route's asyncio.to_thread call rather than directly loading
    # Sherpa twice in the desktop backend process.
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(stt.transcribe_audio, one, root, pack="mixed").result()
        second = pool.submit(stt.transcribe_audio, two, root, pack="mixed").result()
    assert "会议" in first["text"] and "结论" in first["text"]
    assert "Python" in second["text"] and "计算器" in second["text"]
    for result, source in ((first, one), (second, two)):
        with wave.open(str(source), "rb") as wav:
            assert result["duration_ms"] == wav.getnframes() * 1000 // wav.getframerate()
        samples = result["clips"]
        assert 0 <= samples[0]["start_ms"] < samples[-1]["end_ms"] <= result["duration_ms"]
        assert all(a["end_ms"] <= b["start_ms"] for a, b in zip(samples, samples[1:]))
        assert all(row["text"] for row in samples)
    assert (one.read_bytes(), two.read_bytes()) == before
    print(first)
    print(second)


def test_a_single_longer_import_keeps_both_real_phrases(tmp_path):
    fixtures = os.environ.get("SUNDAY_STT_IMPORT_FIXTURES")
    if not fixtures or os.name != "nt":
        pytest.skip("Needs the Windows voice packs and PCM WAVs")
    root = Path(fixtures)
    def pcm(name):
        with wave.open(str(root / name), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
            return wav.readframes(wav.getnframes())
    source = tmp_path / "两句.wav"
    make_wav(source, pcm("test_00.wav") + b"\0\0" * 32_000 + pcm("test_07.wav"))
    result = stt.transcribe_audio(source, root)
    assert len(result["clips"]) == 2
    assert "结论" in result["clips"][0]["text"]
    assert "Python" in result["clips"][1]["text"]
    assert result["clips"][0]["end_ms"] <= result["clips"][1]["start_ms"]
    assert result["clips"][-1]["end_ms"] == result["duration_ms"]
