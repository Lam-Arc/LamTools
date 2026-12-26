"""Native boundaries, recovery and receipt regressions without audio hardware."""

# user:“原生停顿是指 STT 发出的停顿信号”+(验证长发言、丢回执、同包重放、停机和无声纹)
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest
from lamtools_voice.hearing import Hearing, context_text, valid_hearing


class Engine:
    done = False
    text = "甲，乙。"
    closed = 0
    reads = 0

    def create_stream(self):
        return self

    def accept_waveform(self, *_):
        pass

    def input_finished(self):
        self.closed += 1
        assert self.closed == 1

    def is_ready(self, _):
        return False

    def is_endpoint(self, _):
        return self.done

    def get_result(self, _):
        self.reads += 1
        return SimpleNamespace(
            text=self.text,
            tokens=list(self.text),
            timestamps=[0.04 * i for i in range(len(self.text))],
            start_time=0,
        )

    def reset(self, _):
        self.text = ""
        self.done = False


def test_finished_stream_is_not_reused():
    e = Engine()
    h = Hearing(e, None, None)
    h.feed([0.0] * 2560, 16000)
    tail = h.finish_session()
    assert not tail["speech_events"] and tail["hearing"]["boundary"] == "stop"
    assert h.finish_session() == tail and e.closed == 1
    with pytest.raises(ValueError):
        h.feed([0.0], 16000)


def test_bad_first_packet_does_not_change_clock():
    h = Hearing(Engine(), None, None)
    with pytest.raises(ValueError):
        h.feed([0.0] * 100, 3000)
    assert h.total == 0
    h.feed([0.0] * 7680, 48000)
    with pytest.raises(ValueError):
        h.feed([0.0] * 2560, 16000)
    assert h.total == 7680
    assert h.finish_session()["hearing"]["end_ms"] == 160


@pytest.mark.parametrize("fault", ["feed", "snapshot"])
def test_profile_fault_degrades_to_unknown_not_transcript_loss(fault):
    class Profile:
        calls = 0

        def feed(self, _):
            self.calls += 1
            if fault == "feed":
                raise RuntimeError("provider unavailable")

        def snapshot(self, *_):
            raise ValueError("invalid profile")

    profile = Profile()
    e = Engine()
    h = Hearing(e, None, profile)
    for i in range(2):
        e.done = True
        e.text = "原话"
        r = h.feed([0.0] * 2560, 16000)
        assert r["turn_done"] == "原话"
        assert context_text("原话", r["hearing"]) == "【未确定】原话"
        assert r["speech_events"][0]["turn"] == i
    assert profile.calls == 1


def test_long_pause_free_speech_and_empty_endpoint():
    e = Engine()
    e.text = ""
    e.done = True
    h = Hearing(e, None, None)
    assert not h.feed([0.0] * 2560, 16000)["speech_events"]
    e.text = "是的，没错。" * 350
    for _ in range(400):
        assert not h.feed([0.01] * 2560, 16000)["speech_events"]
    e.done = True
    r = h.feed([0.01] * 2560, 16000)
    assert len(r["turn_done"]) == 2100
    assert [evt["kind"] for evt in r["speech_events"]] == ["stt_commit", "stt_turn_end"]
    assert r["hearing"]["end_ms"] == 64320
    assert not h.finish_session()["speech_events"]


def service_pair():
    from lamtools_core.local_models.realtime import Conversation, Realtime
    from lamtools_core.local_models.realtime_agent import RealtimeMainAgent

    agent = RealtimeMainAgent.__new__(RealtimeMainAgent)
    agent.run_id = ""
    agent.pending = {}
    service = Realtime.__new__(Realtime)
    s = Conversation(id="1" * 32, endpoint=None, main_agent=agent, screen=object())
    service.session = agent.session = s
    service.snapshot = lambda _: {}
    return service, agent


def packet(text="话😀", turn=0, seq=1):
    meta = {
        "start_ms": 1000 * turn,
        "end_ms": 1000 * (turn + 1),
        "boundary": "native_endpoint",
        "spans": [
            {
                "role": "other",
                "start_ms": 1000 * turn,
                "text": text,
                "confidence": "low",
            }
        ],
    }
    return {
        "id": "1" * 32,
        "action": "input",
        "seq": seq,
        "speaking": False,
        "text": text,
        "speechNode": {
            "turn": turn,
            "offset": len(text),
            "reason": "turn_end",
            "hearing": meta,
        },
    }


def test_same_request_replays_receipt_but_not_work():
    service, agent = service_pair()
    body = packet()
    send = lambda b: asyncio.run(service.dispatch(b))
    expected = {"turn": 0, "offset": 2}
    assert send(body)["speechReceipt"] == expected
    assert send(deepcopy(body))["speechReceipt"] == expected
    assert "speechReceipt" not in send(packet("另😀"))
    changed = deepcopy(body)
    changed["speechNode"]["hearing"]["spans"][0]["role"] = "user"
    assert "speechReceipt" not in send(changed)
    assert "speechReceipt" not in send(dict(body, speaking=True))
    assert len(agent.pending) == 1
    assert send(packet("继续", 1, 2))["speechReceipt"]["turn"] == 1
    assert "speechReceipt" not in send(body)
    assert len(agent.pending) == 2


def test_native_only_long_turn_and_legacy_limits():
    from fastapi import HTTPException

    service, agent = service_pair()
    payload = packet("测试长句" * 500)
    legacy = dict(payload)
    del legacy["speechNode"]
    with pytest.raises(HTTPException):
        asyncio.run(service.dispatch(legacy))
    ack = asyncio.run(service.dispatch(payload))
    assert ack["speechReceipt"]["offset"] == 2000
    assert len(agent.pending) == 1


def test_tail_invalid_span_and_corrupt_metadata_cannot_consume_turn():
    from fastapi import HTTPException

    service, agent = service_pair()
    for key, value in [("boundary", "stop"), ("end_ms", -1), ("spans", [])]:
        b = packet()
        b["speechNode"]["hearing"][key] = value
        with pytest.raises(HTTPException):
            asyncio.run(service.dispatch(b))
    assert not agent.pending
    assert asyncio.run(service.dispatch(packet()))["speechReceipt"]["turn"] == 0


def test_role_confidence_and_timestamps_are_consistent():
    b = packet()["speechNode"]["hearing"]
    assert valid_hearing(b, "话😀")
    b["spans"][0]["confidence"] = "unknown"
    assert not valid_hearing(b, "话😀")
    b["spans"][0].update(role="unknown", confidence="supported")
    assert not valid_hearing(b, "话😀")
    b["spans"][0].update(role="unknown", confidence="unknown", start_ms=True)
    assert not valid_hearing(b, "话😀")


# user:“需考虑‘实时’模式的延迟”+(预览不等声纹，提交前核对同一包，每次最多一个声纹任务)
def test_partial_preview_does_not_wait_for_voice_but_commit_does():
    from threading import Event

    from lamtools_voice.hearing_tracker import Tracker

    ready, release = Event(), Event()
    seen = []

    class Blocked(Tracker):
        def __init__(self):
            self.reset()

        def feed(self, x):
            ready.set()
            assert release.wait(3)
            seen.append(round(float(x[0]) * 10))
            self.points.append((len(seen) * 160, 0.6, 0.2))

    profile = Blocked()
    e = Engine()
    h = Hearing(e, None, profile)
    try:
        reply = h.feed([0.1] * 2560, 16000)
        assert ready.wait(3) and reply["text"] and not seen
        assert not reply["speech_events"]
    finally:
        release.set()
    e.done = True
    reply = h.feed([0.2] * 5120, 16000)
    assert seen == [1, 2, 2]
    assert reply["hearing"]["end_ms"] == 480
    assert reply["hearing"]["spans"][0]["role"] == "user"
    assert profile._pending is None


def test_speaker_failure_at_native_endpoint_and_reset_after_abandonment():
    from lamtools_voice.hearing_tracker import Tracker

    class Fault(Tracker):
        def __init__(self):
            self.reset()

        def feed(self, x):
            if x[0] < 0:
                raise RuntimeError("profile error")
            self.points.append((160, 0.6, 0.2))

    tracker = Fault()
    first = Hearing(Engine(), None, tracker)
    first.feed([-0.1] * 2560, 16000)
    second = Hearing(Engine(), None, tracker)
    second.feed([0.1] * 2560, 16000)
    assert second.finish_session()["hearing"]["spans"][0]["role"] == "user"
    e = Engine()
    e.done = True
    third = Hearing(e, None, tracker)
    reply = third.feed([-0.1] * 2560, 16000)
    assert reply["turn_done"] and reply["hearing"]["spans"][0]["role"] == "unknown"
    assert tracker._pending is None


def test_medium_windows_require_both_conversation_centers(monkeypatch):
    import numpy as np
    from lamtools_voice.hearing_tracker import Personal, Tracker

    tracker = Tracker.__new__(Tracker)
    tracker.reset()
    calls = []
    monkeypatch.setattr(tracker, "measure", lambda n, i: calls.append((n, i)))
    monkeypatch.setattr(
        Personal, "feed", lambda obj, x: setattr(obj, "clock", obj.clock + len(x))
    )
    packet = np.zeros(2560, dtype="f")
    for _ in range(9):
        tracker.feed(packet)
    assert tracker.medium == [(800, None)]
    assert (20480, 1) not in calls
    tracker.mem[1].centers.update({0: np.zeros(3), 1: np.ones(3)})
    tracker.feed(packet)
    tracker.feed(packet)
    assert calls.count((20480, 1)) == 1
