"""user:“好难听，不自然……按照她的声音调”+(让一句话有完整呼吸和语境，提前播放第一段，不能缺字、重复、串音)。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
from pathlib import Path
import struct

import pytest

from lamtools_core.local_models import reading_text, studio_assets, studio_speech
from lamtools_core.local_models.reading import Reader


ID = "0123456789abcdef0123456789abcdef"
TEXT = "好消息！你的新歌已经录好了。要不要一起听听？"


def test_delivery_is_continuous_and_no_unbounded_model_call():
    parts = reading_text.passages(TEXT)
    assert [p.text for p in parts] == [TEXT]
    assert parts[0].pause_ms == 0
    story = reading_text.passages("还记得吗？\n\n风来了！\n你看。")
    assert [p.pause_ms for p in story] == [440, 230, 0]
    text = ("现在我给你讲一个故事。" + "这个故事要从很久以前说起，后来发生了很多事。" * 30)
    parts = reading_text.passages(text)
    assert all(len(p.text) < 80 for p in parts)
    assert "".join(p.text for p in parts) == text
    parts = reading_text.passages("AI assistants should help you get things done. " * 150)
    assert all(len(p.text) <= 240 for p in parts)
    assert all("\n" not in p.text for p in reading_text.passages("你好\n世界\r再次见面。"))


def _header():
    return struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 0x7fffffff, b"WAVEfmt ", 16,
                       1, 1, 24000, 48000, 2, 16, b"data", 0x7fffffff)


@pytest.mark.parametrize("early", (True, False))
def test_pcm_and_metadata_can_cross_without_losing_samples(early):
    # The child streams WAV on stdout while the exact content length arrives
    # on stderr. The second pipe can overtake the tail of the first.
    data = b"\x00\x03" * 1920 * 15
    stream = studio_speech.FrameBuffer()
    if early:
        stream.accept(15)
    stream.accept(_header()[:13])
    assert stream.pop() is None
    stream.accept(_header()[13:] + data[:30001])
    pcm, final = stream.pop()
    assert pcm and not final and len(pcm) % 2 == 0
    if not early:
        stream.accept(15)
    stream.accept(data[30001:])
    tail, final = stream.pop()
    assert pcm + tail == data and final


def test_rejects_corrupt_header_and_impossible_lengths():
    for packet in [b"\x00" * 44, -1, 0, 1000000, _header() + (b"\x00" * 3_000_000)]:
        with pytest.raises(ValueError):
            studio_speech.FrameBuffer().accept(packet)


def test_pinned_binaries_are_not_an_extensible_dll_search_path(tmp_path):
    x = tmp_path / "voice.exe"
    x.write_bytes(b"safe")
    spec = studio_assets.Archive("https://example.com/", 4, "", (
        studio_assets.Member("voice.exe", 4, hashlib.sha256(b"safe").hexdigest()),))
    assert studio_assets.trusted_runtime(tmp_path, spec)
    (tmp_path / "ggml-x.dll").write_bytes(b"unknown")
    assert not studio_assets.trusted_runtime(tmp_path, spec)


@pytest.mark.asyncio
async def test_subchunks_keep_sequence_and_sentence_independent(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    results = iter([(b"\x01\x02" * 900, False), (b"\x03\x04" * 300, True)])
    monkeypatch.setattr(reader.studio, "render", lambda *args: next(results))
    start = await reader.action(dict(kind="start", id=ID, voice="star", style="auto", rate=1,
                                     offset=0, text=TEXT))
    assert start["total"] == 1
    first = await reader.action(dict(kind="next", id=ID, seq=0))
    assert first["continues"] and base64.b64decode(first["pcm"]) == b"\x01\x02" * 900
    assert (await reader.action(dict(kind="next", id=ID, seq=0)))["issue"] == "stale"
    last = await reader.action(dict(kind="next", id=ID, seq=1))
    assert not last["continues"] and base64.b64decode(last["pcm"]) == b"\x03\x04" * 300
    assert reader.session is None
    await reader.close()


@pytest.mark.asyncio
async def test_idle_after_part_of_a_line_never_restarts_the_same_text(tmp_path, monkeypatch):
    # An abandoned player must release the GPU. A long pause should continue
    # from the next unread packet, not restart mid-sentence.
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    sent = []

    class Talker:
        def __init__(self, *_):
            self.i = 0

        def take(self, text):
            self.i += 1
            sent.append(self.i)
            return bytes([self.i, 0]), self.i == 4

        def close(self):
            sent.append("closed")

    monkeypatch.setattr(studio_speech, "_Talker", Talker)
    await reader.action(dict(kind="start", id=ID, voice="star", style="auto", rate=1, offset=0, text=TEXT))
    first = await reader.action(dict(kind="next", id=ID, seq=0))
    assert first["continues"]
    reader.studio._idle(reader.studio._timer)
    for i in (1, 2, 3):
        msg = await reader.action(dict(kind="next", id=ID, seq=i))
        assert msg["continues"] is (i != 3)
        assert base64.b64decode(msg["pcm"]) == bytes([i+1, 0])
    assert sent == [1, 2, 3, 4, "closed"]
    assert reader.studio._talker is None
    await reader.close()


@pytest.mark.asyncio
async def test_stop_clears_subchunks_and_prevents_replay(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    closed = asyncio.Event()
    loop = asyncio.get_running_loop()

    class Talker:
        def __init__(self, *_):
            pass

        def take(self, text):
            return b'\x01\x00', False

        def close(self):
            loop.call_soon_threadsafe(closed.set)

    monkeypatch.setattr(studio_speech, "_Talker", Talker)
    await reader.action(dict(kind="start", id=ID, voice="star", style="auto", rate=1, offset=0, text=TEXT))
    await reader.action(dict(kind="next", id=ID, seq=0))
    await reader.action(dict(kind="stop", id=ID))
    await asyncio.wait_for(closed.wait(), timeout=2)
    assert (await reader.action(dict(kind="next", id=ID, seq=1)))["issue"] == "stale"
    await reader.close()

@pytest.mark.asyncio
async def test_workshop_voice_stream_uses_native_studio(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    voice = "user_" + ID
    config = {key: tmp_path / key for key in ("model", "speaker", "codec", "binary")}
    monkeypatch.setattr(reader.workshop, "voice_config", lambda value: config if value == voice else None)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: False)
    inputs = []

    def render(session, clause):
        inputs.append((session.voice, session.voice_config, clause.text))
        return b"\x00\x01", True

    monkeypatch.setattr(reader.studio, "render", render)
    start = await reader.action(dict(kind="stream_start", id=ID, voice=voice, style="auto", rate=1))
    assert start["total"] == 0
    assert (await reader.action(dict(kind="stream_append", id=ID, seq=0, text=TEXT)))["total"] == 1
    await reader.action(dict(kind="stream_finish", id=ID))
    assert (await reader.action(dict(kind="next", id=ID, seq=0)))["finished"]
    assert inputs == [(voice, config, TEXT)]
    assert (await reader.action(dict(kind="stream_start", id=ID, voice="user_" + "a" * 32,
                                     style="auto", rate=1)))["issue"] == "missing"
    await reader.close()


@pytest.mark.asyncio
async def test_training_releases_idle_studio_before_delegating(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    calls = []
    monkeypatch.setattr(reader.studio, "release_idle", lambda: calls.append("release") or True)

    async def action(req):
        calls.append(req["kind"])
        return {"busy": True}

    monkeypatch.setattr(reader.workshop, "action", action)
    assert (await reader.action({"kind": "workshop_start", "name": "Sample", "examples": []}))["busy"]
    assert calls == ["release", "workshop_start"]
    await reader.close()


def test_custom_talker_passes_embedding_not_style_prompt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    config = {key: tmp_path / key for key in ("model", "speaker", "codec", "binary")}
    pack = SimpleNamespace(backend="cuda")
    observed = []

    def popen(args, **options):
        observed.append((args, options))
        return SimpleNamespace(stdout=None, stderr=None)

    monkeypatch.setattr(studio_speech, "device_snapshot", lambda: {"vramFreeMiB": 10000})
    monkeypatch.setattr(studio_speech.subprocess, "Popen", popen)
    monkeypatch.setattr(studio_speech.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(studio_speech.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    studio_speech._Talker(pack, "auto", 1, config)
    args, options = observed[0]
    assert args[0] == str(config["binary"]) and options["cwd"] == config["binary"].parent
    assert args[args.index("--ref-spk") + 1] == str(config["speaker"])
    assert "--instruct" not in args
