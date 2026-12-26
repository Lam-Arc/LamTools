
"""Verify the completed-turn event through the same process boundary as the composer."""
# user:“假设要接入语音实时交互，这条消息什么时候 done 发出？”+(非空回合只返回一次，关闭不写录音)。
from __future__ import annotations

import base64
from hashlib import sha256
import os
from pathlib import Path
import wave

import pytest

from lamtools_core.local_models.dictation import Dictation, supported
from lamtools_core.local_models import dictation_assets as assets


async def test_turn_component_is_an_explicit_download(tmp_path, monkeypatch):
    import asyncio
    work = []
    started = asyncio.Event()
    async def fake(root, pack, notify, *, transfer=None):
        assert root == tmp_path
        work.append(pack)
        notify("verify", 17)
        started.set()
        await asyncio.Event().wait()

    # Exercise the missing-asset path even in a Windows source build with bundled VAD.
    monkeypatch.setattr('lamtools_voice.dictation_files._bundled_turn_model', lambda: None)
    monkeypatch.setattr(assets, 'install', fake)
    monkeypatch.setattr('lamtools_core.local_models.dictation.supported', lambda: True)
    v = Dictation(tmp_path)
    s = await v.action({"kind": "status"})
    assert s["turns_ready"] is False and s["turns_download"] == 643_854 and s["busy"] is False
    with pytest.raises(ValueError, match="missing"):
        await v.action({"kind": "begin", "id": "a"*32, "pack": "zh", "turns": True})
    with pytest.raises(ValueError, match="invalid"):
        await v.action({"kind": "install_turns", "path": str(tmp_path)})
    assert not work
    i = await v.action({"kind": "install_turns"})
    assert i["busy"] and i["pack"] == "turns"
    await asyncio.wait_for(started.wait(), 1)
    assert work == ["turns"]
    assert not list(tmp_path.iterdir())
    await v.close()


def test_raw_vad_model_is_checked_before_publishing(tmp_path):
    blob = b"test model bytes"
    target = tmp_path / "voice" / "model.onnx"
    file = tmp_path / "incoming"
    file.write_bytes(blob)
    m = assets.Member('model.onnx', len(blob), sha256(blob).hexdigest())
    a = assets.Archive('https://github.com/example/model.onnx', m.size, m.digest, (m,))
    assets.unpack(file, target.parent, a)
    assert target.read_bytes() == blob
    file.write_bytes(blob[:-1] + b'!')
    with pytest.raises(ValueError, match='integrity'):
        assets.unpack(file, target.parent, a)
    assert target.read_bytes() == blob


@pytest.mark.parametrize("pack", ["zh", "mixed"])
async def test_real_two_turns_do_not_duplicate_when_finished(pack, tmp_path):
    scratch = os.environ.get("SUNDAY_TURN_FIXTURES")
    if not scratch or not supported():
        pytest.skip("Requires the real Windows voice packs in SUNDAY_TURN_FIXTURES")
    s = Path(scratch)
    v = Dictation(s / "dictation", transcript_root=tmp_path / "transcripts")
    id = "1"*32
    seq = 0
    done = []
    prior = sorted((s / "dictation").rglob("*"))

    async def feed(chunk):
        nonlocal seq
        r = await v.action(dict(kind='feed', id=id, seq=seq, rate=16_000, pcm=base64.b64encode(chunk).decode()))
        seq += 1
        assert not r.get("issue"), r
        if r["turn_done"]:
            done.append(r["turn_done"])

    try:
        status = await v.action({"kind":"status"})
        assert status["turns_ready"] and pack in status["ready"]
        await v.action(dict(kind='begin', id=id, pack=pack, turns=True))
        # Fixed audio fixture includes an audible follow-up. No physical mic.
        for path in (s/'meeting.wav', s/'mandarin-clip.wav'):
            with wave.open(str(path),'rb') as f:
                assert (f.getframerate(), f.getsampwidth(), f.getnchannels()) == (16000,2,1)
                while chunk := f.readframes(2560):
                    await feed(chunk)
            for _ in range(19):await feed(b"\x00\x00"*2560)
        end = await v.action(dict(kind="finish", id=id, seq=seq))
        assert end["text"] == ""  # The last emitted turn cannot be repeated.
        assert len(done) == 2, done
        assert '会议' in done[0] and '中国' in done[1]
        assert sorted((s/'dictation').rglob('*')) == prior  # No saved audio or cache.
    finally:
        await v.close()


async def test_explicit_native_boundary_source_is_selected_for_the_worker_not_other_listeners(tmp_path, monkeypatch):
    from lamtools_voice.conversation_speech import NATIVE_PUNCTUATION_SOURCE
    from lamtools_voice.hearing import SOURCE as ENDPOINT

    monkeypatch.setattr(assets, "ready", lambda *a, **k: True)
    monkeypatch.setattr(assets, "turn_ready", lambda *a, **k: True)
    d = Dictation(tmp_path, transcript_root=tmp_path / "transcripts")
    modes = []

    def exchange(_pack, _packet):
        modes.append(d.native_boundaries)
        return {"text": "", "turn_done": "", "speaking": False, "speech_events": []}

    monkeypatch.setattr(d, "_exchange", exchange)
    try:
        # user:“原生停顿是指 STT 发出的停顿信号”+(默认报告原生端点，显式旧监听仍沿用旧协议)
        assert (await d.action({"kind": "status"}))["realtimeBoundarySource"] == ENDPOINT
        native = dict(kind="begin", id="c"*32, pack="mixed", turns=True, boundarySource=ENDPOINT)
        assert (await d.action(native))["boundarySource"] == ENDPOINT
        realtime = dict(kind="begin", id="a"*32, pack="mixed", turns=True,
                        boundarySource=NATIVE_PUNCTUATION_SOURCE)
        assert (await d.action(realtime))["boundarySource"] == NATIVE_PUNCTUATION_SOURCE
        ordinary = dict(kind="begin", id="b"*32, pack="mixed", turns=True)
        assert "boundarySource" not in await d.action(ordinary)
        assert modes == [ENDPOINT, True, False]
    finally:
        await d.close()
