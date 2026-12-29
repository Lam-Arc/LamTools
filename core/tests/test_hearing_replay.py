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


def test_interrupt_is_deferred_until_the_current_audio_call_finishes():
    import signal

    previous = signal.getsignal(signal.SIGINT)
    with app.stop_on_interrupt() as stopped:
        assert not stopped()
        # Invoke the temporary handler directly. Do not signal any process.
        signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
        assert stopped()
    assert signal.getsignal(signal.SIGINT) == previous


def test_manual_end_surfaces_last_draft_without_submitting(
    monkeypatch, capsys, tmp_path
):
    import signal
    import sys

    f = tmp_path / "short.wav"
    with wave.open(str(f), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", ""))
        w.writeframes(bytes(2560 * 2 * 3))

    class Session:
        seen = 0
        closed = 0

        def feed(self, *_):
            self.seen += 1
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)
            return {"text": "未完成", "turn_done": "", "speech_events": []}

        def finish_session(self):
            self.closed += 1
            return {
                "text": "尾句",
                "turn_done": "",
                "speech_events": [],
                "hearing": {
                    "boundary": "stop",
                    "start_ms": 0,
                    "end_ms": 160,
                    "spans": [
                        {
                            "text": "尾句",
                            "role": "unknown",
                            "confidence": "unknown",
                            "start_ms": 0,
                        }
                    ],
                },
            }

    assert hasattr(app, "stop_on_interrupt")
    session = Session()

    def create_session(*_, multipath):
        assert not multipath
        return session

    monkeypatch.setattr(app, "Hearing", create_session)
    monkeypatch.setattr(app, "recognizer", lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(
        sys, "argv", ["replay", "--assets", str(tmp_path), "--wav", str(f)]
    )
    app.main()
    output = capsys.readouterr().out
    assert "尾句" in output and "||" not in output
    assert session.seen == session.closed == 1


def test_live_drafts_are_transient_and_never_write_to_pipes(monkeypatch):
    import io

    from lamtools_voice.hearing_console import DraftLine

    pipe = io.StringIO()
    with DraftLine(pipe) as draft:
        draft.update("不要写入输出")
    assert not pipe.getvalue()

    terminal = io.StringIO()
    monkeypatch.setattr(terminal, "isatty", lambda: True)
    with DraftLine(terminal) as draft:
        draft.update("在听")
        first = terminal.getvalue()
        assert "在听" in first and "||" not in first
        draft.update("在听")
        assert terminal.getvalue() == first
        draft.clear()
        after = terminal.getvalue()
        assert after.endswith("\r") and len(after) > len(first)
        draft.clear()
        assert terminal.getvalue() == after
    assert terminal.getvalue() == after


def test_draft_bounds_unicode_width_and_cleans_up_when_interrupted(monkeypatch):
    import io
    import os
    import shutil

    from lamtools_voice.hearing_console import DraftLine

    s = io.StringIO()
    monkeypatch.setattr(s, "isatty", lambda: True)
    monkeypatch.setattr(shutil, "get_terminal_size", lambda: os.terminal_size((32, 10)))
    with pytest.raises(RuntimeError), DraftLine(s) as draft:
        draft.update("不要保留开头" * 30 + "\n\x1b\t继续")
        assert "继续" in s.getvalue()
        assert "\x1b" not in s.getvalue() and "\n" not in s.getvalue()
        assert len(s.getvalue().strip()) <= 15
        raise RuntimeError("disconnect")
    assert s.getvalue().endswith("\r")


def test_optional_noise_reduction_stays_causal_and_leaves_partial_tail_intact(
    monkeypatch,
):
    import numpy as np

    monkeypatch.syspath_prepend(str(Path(app.__file__).parent))
    rng = np.random.default_rng(858)
    x = rng.normal(0, 0.02, 2560 * 25).astype("f")
    y = x.copy()
    cut = 2560 * 12 + 73
    y[cut:] *= 8

    def process(data):
        f = app.noise_filter(16000)
        return np.concatenate(
            [f(data[i : i + 2560]) for i in range(0, len(data), 2560)]
        )

    out = process(x)
    assert out.shape == x.shape and out.dtype == x.dtype
    np.testing.assert_array_equal(out[:cut], process(y)[:cut])
    np.testing.assert_array_equal(out, process(x))
    np.testing.assert_array_equal(out[:5120], x[:5120])
    assert np.mean(out[32000:] ** 2) < np.mean(x[32000:] ** 2)
    np.testing.assert_array_equal(process(x[:-1])[-2559:], x[-2560:-1])
    with pytest.raises(ValueError, match="16 kHz"):
        app.noise_filter(48000)
    bad = x[:2560].copy()
    bad[3] = np.nan
    with pytest.raises(ValueError):
        app.noise_filter(16000)(bad)


@pytest.mark.parametrize(
    "args",
    [
        ["--mic"],
        ["--wav", "unused.wav", "--reference", "ref.wav"],
    ],
)
def test_noise_option_is_limited_to_unmixed_file_trials(args, monkeypatch, capsys):
    import sys

    monkeypatch.setattr(
        sys, "argv", ["replay", "--assets", ".", "--steady-noise", *args]
    )
    monkeypatch.setattr(
        app, "recognizer", lambda *a, **kw: pytest.fail("model started")
    )
    with pytest.raises(SystemExit) as exc:
        app.main()
    assert exc.value.code == 2
    assert "--steady-noise requires" in capsys.readouterr().err


def test_check_replay_separates_loaded_and_used(capsys):
    from types import SimpleNamespace

    calls = []

    def decode(x):
        calls.append(x)
        return "试"

    session = SimpleNamespace(
        tracker=SimpleNamespace(range_banks=[object(), object()]),
        review=SimpleNamespace(enabled=True, decode=decode),
    )
    audit = app.EnhancementAudit(session)
    assert audit.ready(session)
    assert audit.summary(session) == "voice_range=on review=on review_calls=0"
    assert session.review.decode([1]) == "试"
    assert calls == [[1]]
    session.review.enabled = False
    assert not audit.ready(session)
    assert audit.summary(session) == "voice_range=on review=off review_calls=1"
    session.tracker = None
    assert audit.summary(session) == "voice_range=off review=off review_calls=1"
    assert not capsys.readouterr().out


def test_check_missing_enhancements_fails_before_reading_audio(
    monkeypatch, capsys, tmp_path
):
    from types import SimpleNamespace

    monkeypatch.setattr(app, "recognizer", lambda *a, **k: (None, None, None))
    monkeypatch.setattr(
        app, "Hearing", lambda *a, **k: SimpleNamespace(tracker=None, review=None)
    )
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "hearing_replay",
            "--assets",
            str(tmp_path),
            "--wav",
            str(tmp_path / "not-opened.wav"),
            "--require-enhancements",
            "--metrics-only",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        app.main()
    output = capsys.readouterr()
    assert caught.value.code == 2 and not output.out
    assert "voice_range=off review=off" in output.err
    assert "not-opened" not in output.err


def test_check_replay_refuses_mic_before_loading_models(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "hearing_replay",
            "--assets",
            str(tmp_path),
            "--mic",
            "--require-enhancements",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        app.main()
    assert caught.value.code == 2 and "requires --wav" in capsys.readouterr().err


def test_required_review_fails_if_decoder_drops_during_feed(
    monkeypatch, capsys, tmp_path
):
    from types import SimpleNamespace

    src = tmp_path / "silence.wav"
    with wave.open(str(src), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(bytes(5120))
    row = {"text": "", "speech_events": [], "turn_done": ""}
    session = SimpleNamespace(
        tracker=SimpleNamespace(range_banks=[object(), object()]),
        review=SimpleNamespace(enabled=True, decode=lambda audio: ""),
        finish_session=lambda: row,
    )

    def feed(block, rate, reference):
        session.review.decode(block)
        session.review.enabled = False
        return row

    session.feed = feed
    monkeypatch.setattr(
        app, "recognizer", lambda *a, **k: (None, None, session.tracker)
    )
    monkeypatch.setattr(app, "Hearing", lambda *a, **k: session)
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "hearing_replay",
            "--assets",
            str(tmp_path),
            "--wav",
            str(src),
            "--require-enhancements",
            "--metrics-only",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        app.main()
    cap = capsys.readouterr()
    assert caught.value.code == 2 and not cap.out
    assert "voice_range=on review=off review_calls=1" in cap.err


# user:“在我的真实录音中，核心识别效果没有任何变化”+(在两份录音档案对比中验证声纹跟踪一直有效)
@pytest.mark.parametrize("stage", ["initial", "feed", "finish", "ok", "empty"])
def test_require_profile_verifies_the_entire_input(
    stage, monkeypatch, capsys, tmp_path
):
    from types import SimpleNamespace

    src = tmp_path / "silence.wav"
    with wave.open(str(src), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(b"" if stage == "empty" else bytes(5120))
    tracker = None if stage == "initial" else object()
    called = []
    session = SimpleNamespace(tracker=tracker)

    def sample(where):
        called.append(where)
        if stage == where:
            session.tracker = None
        return {"text": "", "speech_events": [], "turn_done": ""}

    session.feed = lambda *args: sample("feed")
    session.finish_session = lambda: sample("finish")
    monkeypatch.setattr(
        app, "recognizer", lambda *args, **kwargs: (None, None, tracker)
    )
    monkeypatch.setattr(app, "Hearing", lambda *args, **kwargs: session)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "hearing_replay",
            "--assets",
            str(tmp_path),
            "--wav",
            str(src),
            "--profile-root",
            str(tmp_path),
            "--require-profile",
            "--metrics-only",
        ],
    )
    if stage == "ok":
        app.main()
        assert called == ["feed", "finish"]
        assert "packets=1" in capsys.readouterr().err
    else:
        with pytest.raises(SystemExit) as caught:
            app.main()
        out = capsys.readouterr()
        assert caught.value.code == 2 and not out.out
        assert "profile comparison" in out.err
        assert "packets=" not in out.err
        if stage == "initial":
            assert not called


@pytest.mark.parametrize(
    "extra",
    [
        ["--wav", "a.wav"],
        ["--no-profile", "--wav", "a.wav"],
        ["--mic", "--profile-root", "p"],
    ],
)
def test_require_profile_needs_wav_and_explicit_root(extra, monkeypatch, capsys):
    def never(*a, **k):
        pytest.fail(
            "invalid arguments must be checked before opening a device or model"
        )

    monkeypatch.setattr(app, "recognizer", never)
    monkeypatch.setattr(
        app.sys,
        "argv",
        ["hearing_replay", "--assets", "a", "--require-profile", *extra],
    )
    with pytest.raises(SystemExit) as caught:
        app.main()
    assert caught.value.code == 2
    assert "requires --wav and --profile-root" in capsys.readouterr().err


@pytest.mark.parametrize("failure", ["interrupted", "truncated"])
def test_profile_comparison_requires_full_wav(failure, monkeypatch, tmp_path, capsys):
    from contextlib import nullcontext
    from types import SimpleNamespace

    root = tmp_path / "test"
    src = tmp_path / "demo.wav"
    with wave.open(str(src), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(10240))
    if failure == "truncated":
        src.write_bytes(src.read_bytes()[:-5120])
    else:
        monkeypatch.setattr(app, "stop_on_interrupt", lambda: nullcontext(lambda: True))
    tracker = object()
    row = {"text": "", "speech_events": [], "turn_done": ""}
    instance = SimpleNamespace(
        tracker=tracker, feed=lambda *args: row, finish_session=lambda: row
    )
    monkeypatch.setattr(
        app, "recognizer", lambda *args, **kwargs: (None, None, tracker)
    )
    monkeypatch.setattr(app, "Hearing", lambda *args, **kwargs: instance)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(
        app.sys,
        "argv",
        [
            "hearing_replay",
            "--assets",
            str(tmp_path),
            "--wav",
            str(src),
            "--profile-root",
            str(root),
            "--require-profile",
            "--metrics-only",
        ],
    )
    with pytest.raises(SystemExit) as caught:
        app.main()
    assert caught.value.code == 2
    assert "Incomplete profile comparison" in capsys.readouterr().err
