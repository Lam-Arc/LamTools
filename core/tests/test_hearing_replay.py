"""File-only checks for the offline hearing CLI."""

import importlib.util
import wave
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "hearing_replay", Path(__file__).parents[1] / "scripts" / "hearing_replay.py"
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


@pytest.mark.parametrize("rate", [16000, 48000])
def test_pcm_duration_and_last_partial_packet(tmp_path, rate):
    f = tmp_path / "input.wav"
    with wave.open(str(f), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", ""))
        w.writeframes(bytes(2 * (round(rate * 0.32) + 1)))
    with wave.open(str(f), "rb") as w:
        assert [len(x) for x in app.wave_blocks(w)] == [round(rate * 0.16)] * 2 + [1]


def test_invalid_stereo_does_not_infer_speaker_from_channel(tmp_path):
    f = tmp_path / "stereo.wav"
    with wave.open(str(f), "wb") as w:
        w.setparams((2, 2, 16000, 0, "NONE", ""))
        w.writeframes(bytes(128))
    with wave.open(str(f), "rb") as w, pytest.raises(ValueError):
        list(app.wave_blocks(w))


def test_prints_only_audited_native_boundaries():
    assert app.display({"text": "draft", "turn_done": "", "speech_events": []}) is None
    r = {
        "text": "末句",
        "turn_done": "",
        "speech_events": [],
        "hearing": {
            "boundary": "stop",
            "start_ms": 0,
            "end_ms": 1000,
            "spans": [
                {"text": "末句", "start_ms": 10, "role": "user", "confidence": "low"}
            ],
        },
    }
    assert "||" not in app.display(r) and "低置信" in app.display(r)
    r.update(
        text="",
        turn_done="末句",
        speech_events=[
            {"kind": "stt_commit", "turn": 1, "text": "末句"},
            {"kind": "stt_turn_end", "reason": "pause", "turn": 1},
        ],
    )
    with pytest.raises(ValueError):
        app.display(r)
    r["hearing"]["boundary"] = "native_endpoint"
    assert app.display(r).endswith(" ||")
    r["speech_events"][1]["turn"] = 2
    with pytest.raises(ValueError):
        app.display(r)


def test_token_mismatch_and_conflict_are_local_failures():
    from types import SimpleNamespace

    from lamtools_voice.hearing import describe

    n = SimpleNamespace(
        text="不可拆",
        tokens=["不", "可", "拆"],
        timestamps=[0.2, 0.4, 0.6],
        start_time=0,
    )
    h = describe(
        n, "不可拆", [(0, "user"), (160, "user"), (320, "user")], 0, 700, False
    )
    assert h["spans"][0]["role"] == "user"
    n.tokens = ["不"]
    bad = describe(n, "不可拆", [(0, "user")], 0, 700, False)
    assert [(s["role"], s["text"]) for s in bad["spans"]] == [("unknown", "不可拆")]
