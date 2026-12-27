"""Revisions must finish once, before the first native event, or fall back."""

from types import SimpleNamespace

import pytest
from lamtools_voice.hearing import Hearing, valid_hearing


class Stream:
    text = "我正在整理资料"
    done = False

    def create_stream(self):
        return self

    def accept_waveform(self, *_):
        pass

    def is_ready(self, _):
        return False

    def get_result(self, _):
        return SimpleNamespace(
            text=self.text,
            tokens=list(self.text),
            timestamps=[0.32 + 0.18 * i for i in range(7)],
            start_time=0,
            ys_probs=[-2.0] * 7,
        )

    def is_endpoint(self, _):
        return self.done

    def input_finished(self):
        pass

    def reset(self, _):
        self.text = ""
        self.done = False


class Profile:
    def __init__(self, decoder):
        self.review_decoder = decoder

    def feed(self, _):
        pass

    def snapshot(self, begin, end):
        return [(t, "user") for t in range(begin, end, 160)]


@pytest.mark.parametrize("rate", [16000, 48000])
def test_preview_then_one_coherent_native_submission_and_no_stop_rewrite(rate):
    seen = []

    def decode(x):
        seen.append(len(x))
        return "我正在梳理资料"

    engine = Stream()
    session = Hearing(engine, None, Profile(decode))
    for _ in range(11):
        reply = session.feed([0.01] * round(0.16 * rate), rate)
        assert reply["text"] == "我正在整理资料" and not reply["speech_events"]
    assert not seen
    engine.done = True
    reply = session.feed([0.01] * round(0.16 * rate), rate)
    assert seen == [12 * 2560]
    assert reply["turn_done"] == reply["speech_events"][0]["text"] == "我正在梳理资料"
    assert valid_hearing(reply["hearing"], reply["turn_done"])
    assert (
        len(reply["speech_events"]) == 2
        and reply["speech_events"][1]["reason"] == "pause"
    )
    engine.text = "我正在整理资料"
    tail = session.finish_session()
    assert not tail["speech_events"] and tail["text"] == engine.text
    assert seen == [12 * 2560]


def test_disabled_review_and_runtime_failure_preserve_original():
    def broken(_):
        raise RuntimeError("test")

    for profile in [None, Profile(None), Profile(broken)]:
        engine = Stream()
        session = Hearing(engine, None, profile)
        for _ in range(10):
            session.feed([0.01] * 2560, 16000)
        engine.done = True
        r = session.feed([0.01] * 2560, 16000)
        assert r["turn_done"] == "我正在整理资料" and len(r["speech_events"]) == 2
        assert valid_hearing(r["hearing"], r["turn_done"])
