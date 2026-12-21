"""Only the finished-stream grace changes when voice is idle."""
from __future__ import annotations

import json

import pytest

from lamtools_voice import dictation_worker as w
from lamtools_voice.conversation_speech import NATIVE_PUNCTUATION_SOURCE
from lamtools_core.local_models.dictation import Dictation
from lamtools_core.local_models import dictation_assets as assets


@pytest.mark.parametrize(("total_gib", "free_gib", "grace"), [(8, 3, 5), (32, .5, 5), (32, 7, 30), (None, None, 30)])
def test_warm_grace_reserves_memory_on_constrained_windows(monkeypatch, total_gib, free_gib, grace):
    memory = None if total_gib is None else (int(total_gib * 2**30), int(free_gib * 2**30))
    monkeypatch.setattr(w, "_physical_memory", lambda: memory, raising=False)
    assert w.finished_idle_seconds() == grace


@pytest.mark.parametrize("turns", [False, True])
def test_finished_stream_grace_does_not_shorten_active_listening(tmp_path, monkeypatch, turns):
    class Result:
        text = ""
    class Stream:
        def accept_waveform(self, *_): pass
        def input_finished(self): pass
    class Engine:
        def create_stream(self): return Stream()
        def is_ready(self, _): return False
        def get_result(self, _): return Result()
    class VAD:
        def reset(self): pass
    class Conversational:
        def __init__(self, *_, **kw): assert kw.get("native_boundaries")
        def finish_session(self): return {"speech_events": []}
    class Pipe:
        packets = [w.BEGIN, w.END, w.BEGIN, w.END]
        checks = []
        received = []
        def poll(self, timeout):
            self.checks.append(timeout)
            return bool(self.packets)
        def recv_bytes(self, _): return self.packets.pop(0)
        def send_bytes(self, result): self.received.append(result)
        def close(self): pass
    monkeypatch.setattr(w, "recognizer", lambda *_args, **_: (Engine(), VAD()) if turns else Engine())
    monkeypatch.setattr(w, "ConversationSpeech", Conversational)
    p = Pipe()
    w.run(p, tmp_path, "mixed", turns=turns, native_boundaries=turns, warm_idle_seconds=5)
    assert p.checks == [30, 30, 5, 30, 5]
    assert len(p.received) == 4
    if turns:
        assert all(isinstance(json.loads(r[1:]), dict) for r in p.received)
    else:
        assert p.received == [b"+"] * 4


@pytest.mark.parametrize(("pack_ok", "turns_ok", "issue"), [(False, True, "missing"), (True, False, "turns_missing")])
async def test_realtime_reports_missing_component_without_running_an_unverified_worker(tmp_path, monkeypatch, pack_ok, turns_ok, issue):
    d = Dictation(tmp_path)
    monkeypatch.setattr(assets, "ready", lambda *a, **kw: pack_ok and kw.get("quick"))
    monkeypatch.setattr(assets, "turn_ready", lambda *a, **kw: turns_ok and kw.get("quick"))
    assert await d.action({"kind":"begin", "id":"a"*32,"pack":"mixed","turns":True,
                           "boundarySource":NATIVE_PUNCTUATION_SOURCE}) == {"busy":False,"issue":issue}
    assert d.process is None and not d.session
    if not pack_ok:
        with pytest.raises(ValueError, match="missing"):
            await d.action({"kind":"begin","id":"b"*32,"pack":"mixed"})
