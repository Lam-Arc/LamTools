# user:“原生停顿是指 STT 发出的停顿信号”+(标点和换人不提交，结束不伪装成停顿)
from types import SimpleNamespace

import numpy as np
from lamtools_voice.hearing import Hearing, echo_remove, valid_hearing


class Engine:
    done = False
    text = "你好。继续"

    def create_stream(self):
        return self

    def accept_waveform(self, *a):
        pass

    def input_finished(self):
        pass

    def is_ready(self, s):
        return False

    def is_endpoint(self, s):
        return self.done

    def reset(self, s):
        self.done = False
        self.text = ""

    def get_result(self, s):
        return SimpleNamespace(
            text=self.text,
            tokens=list(self.text),
            timestamps=[0.1, 0.2, 0.3, 0.8, 1.0],
            start_time=0,
        )


class Identity:
    def feed(self, x):
        pass

    def snapshot(self, a, b):
        return [
            (0, "user"),
            (160, "user"),
            (320, "user"),
            (480, "other"),
            (640, "other"),
            (800, "other"),
        ]


def test_native_only():
    e = Engine()
    s = Hearing(e, None, Identity())
    for i in range(7):
        r = s.feed([0.01] * 2560, 16000)
        assert not r["turn_done"] and not r["speech_events"]
    e.done = True
    r = s.feed([0.0] * 2560, 16000)
    assert r["turn_done"] == "你好。继续"
    assert [v["kind"] for v in r["speech_events"]] == ["stt_commit", "stt_turn_end"]
    assert valid_hearing(r["hearing"], r["turn_done"])
    assert [v["role"] for v in r["hearing"]["spans"]] == ["user", "other"]
    assert r["hearing"]["end_ms"] == 1280
    assert not s.finish_session()["speech_events"]


def test_stop_not_pause_and_missing_profile():
    s = Hearing(Engine(), None, None)
    s.feed([0.1] * 7680, 48000)
    r = s.finish_session()
    assert r["text"] and not r["turn_done"] and not r["speech_events"]
    assert r["hearing"]["boundary"] == "stop"
    assert r["hearing"]["spans"][0]["role"] == "unknown"
    assert not valid_hearing(r["hearing"], "wrong")


def test_echo_double_talk():
    rng = np.random.default_rng(10)
    ref = rng.normal(0, 0.1, 2560)
    voice = rng.normal(0, 0.035, 2560)
    echo = 0.7 * np.r_[np.zeros(120), ref[:-120]]
    assert np.std(echo_remove(echo, ref)) < 0.001
    assert np.std(echo_remove(voice + echo, ref) - voice) < 0.004
    assert np.allclose(echo_remove(voice, np.zeros_like(voice)), voice)


# user:“准确识别目标对象语音”+(身份与原文绑定，不能篡改原文或把尾句作为停顿送入实时会话)
def test_context():
    from lamtools_voice.hearing import context_text

    e = Engine()
    e.done = True
    r = Hearing(e, None, Identity()).feed([0.01] * 20480, 16000)
    context = context_text(r["turn_done"], r["hearing"])
    assert (
        "用户" in context
        and "其他人" in context
        and "你好" in context
        and "继续" in context
    )
    import pytest

    with pytest.raises(ValueError):
        context_text("修改", r["hearing"])
    r["hearing"]["boundary"] = "stop"
    with pytest.raises(ValueError):
        context_text(r["turn_done"], r["hearing"])


def test_48khz_tracking():
    class Probe(Identity):
        n = 0

        def feed(self, x):
            self.n += len(x)

    p = Probe()
    s = Hearing(Engine(), None, p)
    for _ in range(3):
        s.feed([0.1] * 2560, 48000)
    assert p.n == 2560


def test_real_worker_endpoint():
    import inspect

    from lamtools_voice import dictation_worker as worker

    assert "endpoint" in inspect.signature(worker.recognizer).parameters


# user:“多人聊天”+(一段原生发言一次入队，回执仍按未标注原文计算)
def test_dispatch_speakers():
    import asyncio

    from lamtools_core.local_models.realtime import Realtime
    from lamtools_core.local_models.realtime_agent import RealtimeMainAgent

    service = Realtime.__new__(Realtime)
    agent = RealtimeMainAgent.__new__(RealtimeMainAgent)
    session = SimpleNamespace(
        id="a" * 32,
        seq=0,
        aligned_turn=-1,
        aligned_offset=0,
        aligned_ended=False,
        aligned_seen=set(),
        main_agent=agent,
        error="",
        telemetry={},
        screen=object(),
        wake=asyncio.Event(),
    )
    agent.pending = {}
    agent.run_id = ""
    agent.session = session
    service.session = session
    service.snapshot = lambda s: {}
    e = Engine()
    e.done = True
    r = Hearing(e, None, Identity()).feed([0.01] * 20480, 16000)
    body = {
        "id": session.id,
        "action": "input",
        "seq": 1,
        "text": r["turn_done"],
        "speaking": False,
        "speechNode": {
            "turn": 0,
            "offset": 5,
            "reason": "turn_end",
            "hearing": r["hearing"],
        },
    }
    out = asyncio.run(service.dispatch(body))
    assert out["speechReceipt"] == {"turn": 0, "offset": 5}
    asyncio.run(service.dispatch(body))
    assert len(agent.pending) == 1
    text = next(iter(agent.pending.values())).text
    assert "用户" in text and "其他人" in text


# user:“需考虑‘实时’模式的延迟”+(已知播放参考跨越音频包，持续播放时允许本人同时插话)
def test_reference_history():
    from lamtools_voice.hearing import PlaybackReference

    rng = np.random.default_rng(75)
    ref = rng.normal(0, 0.2, 2560 * 10)
    voice = rng.normal(0, 0.04, len(ref))
    echo = 0.45 * np.r_[np.zeros(3400), ref[:-3400]]
    cancel = PlaybackReference()
    result = np.concatenate(
        [
            cancel.process(m, r)
            for m, r in zip(np.split(echo + voice, 10), np.split(ref, 10))
        ]
    )
    assert np.std(result[5120:] - voice[5120:]) < 0.003
    assert len(result) == len(ref)


def test_fallback_non_chinese():
    e = Engine()
    e.done = True
    e.text = "open B station"
    r = Hearing(e, None, Identity()).feed([0.0] * 2560, 16000)
    assert valid_hearing(r["hearing"], e.text or r["turn_done"])
    assert r["hearing"]["spans"][0]["role"] == "unknown"
