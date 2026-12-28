"""Offline mono comparison. Tests use a deterministic, identity-reconstruction graph."""

import importlib.util
import json
import wave
from pathlib import Path

import numpy as np
import pytest

# user:“几个人同时开口”+(始终保留同步原声，核对首包、尾包和换会话的时间)
spec = importlib.util.spec_from_file_location(
    "hearing_focus", Path(__file__).parents[1] / "scripts/hearing_focus.py"
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class Pass:
    def __init__(self):
        self.calls = []

    def enroll(self, z):
        assert z.shape == (48000,) and z.dtype == np.float32
        return {}

    def step(self, x, condition, memory):
        self.calls.append(int(memory[0][0, 0, 0]))
        assert len(x) in (2816, 2944)
        win = np.hanning(513)[:-1] ** 2
        frames = np.lib.stride_tricks.sliding_window_view(x, 512)[::128]
        return (-2 * frames * win).astype("f"), tuple(m + 1 for m in memory)


def voice():
    return np.full(48000, 0.1, "f")


def test_alignment_reset_and_future():
    model = Pass()
    engine = app.Focus(model, voice())
    x = np.random.default_rng(17).normal(0, 0.2, 4 * 2560).astype("f")

    def run(z):
        return np.concatenate([engine.feed(block) for block in np.split(z, 4)])

    y = run(x)
    assert model.calls == [0, 1, 2, 3]
    assert not y[:384].any()
    np.testing.assert_allclose(y[384:], x[:-384], atol=2e-6)
    engine.reset()
    x[2560:] = 0
    np.testing.assert_array_equal(run(x)[:2560], y[:2560])
    assert model.calls == [0, 1, 2, 3] * 2
    with pytest.raises(ValueError):
        engine.feed(x[:-1])
    with pytest.raises(ValueError):
        engine.feed(np.full(2560, np.nan))
    with pytest.raises(ValueError):
        engine.feed(np.zeros((2560, 1)))


def test_reference_is_a_whole_three_second_interval():
    z = np.r_[np.zeros(2560, "f"), voice(), np.zeros(2560, "f")]
    np.testing.assert_array_equal(app.reference(z), voice())
    for x in (voice()[:-1], np.zeros(48000), np.full(48000, np.nan), voice()[:, None]):
        with pytest.raises(ValueError):
            app.reference(x)
    loud_after_limit = np.r_[np.zeros(480000), voice()]
    with pytest.raises(ValueError):
        app.reference(loud_after_limit)


def save(path, a, rate=16000, channels=1):
    pcm = np.rint(a * 32768).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setparams((channels, 2, rate, 0, "NONE", ""))
        w.writeframes(pcm.tobytes())
    return pcm


def read(p):
    with wave.open(str(p), "rb") as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2")


@pytest.mark.parametrize(
    "n", [1, 127, 256, 384, 1001, 2175, 2176, 2177, 2559, 2560, 2561, 5120, 5371]
)
@pytest.mark.parametrize("trim", [False, True])
def test_matched_tracks_and_tail(tmp_path, n, trim):
    src = tmp_path / "voice.wav"
    ref = tmp_path / "solo.wav"
    out = tmp_path / "new"
    save(ref, voice())
    z = save(src, np.random.default_rng(221).normal(0, 0.15, n))
    app.convert(src, ref, out, Pass(), same_length=trim)
    expected = np.r_[np.zeros(384, "<i2"), z]
    if trim:
        expected = expected[:n]
    for name in ("original.wav", "focused.wav"):
        np.testing.assert_array_equal(read(out / name), expected)
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf8"))
    assert metrics["frames"] == len(expected) and metrics["delay_samples"] == 384
    assert metrics["input_packets"] == (n + 2559) // 2560
    assert not any(str(p) in str(metrics) for p in (src, ref))
    with pytest.raises(FileExistsError):
        app.convert(src, ref, out, Pass())
    np.testing.assert_array_equal(read(src), z)


def test_bad_inputs_no_output(tmp_path):
    src = tmp_path / "mix.wav"
    ref = tmp_path / "solo.wav"
    out = tmp_path / "new"
    save(ref, voice())
    for r, m in ((8000, 1), (48000, 1), (16000, 2)):
        save(src, voice(), r, m)
        with pytest.raises(ValueError):
            app.convert(src, ref, out, Pass())
        assert not out.exists()
    save(src, voice())
    with pytest.raises(ValueError):
        app.convert(src, src, out, Pass())
    src.write_bytes(src.read_bytes()[:-2])
    with pytest.raises(ValueError):
        app.convert(src, ref, out, Pass())
    assert not out.exists()
    save(src, voice())
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        app.convert(src, ref, out, Pass())
    assert not out.exists()


def test_model_errors_do_not_publish_a_partial_pair(tmp_path):
    src = tmp_path / "mix.wav"
    ref = tmp_path / "ref.wav"
    save(src, voice())
    save(ref, voice())

    class Bad(Pass):
        def step(self, *args):
            result = super().step(*args)
            if len(self.calls) == 2:
                result[0][0, 0] = np.nan
            return result

    with pytest.raises(ValueError):
        app.convert(src, ref, tmp_path / "broken", Bad())
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mix.wav", "ref.wav"]


def test_wrong_weights_fail_before_graph_creation(tmp_path):
    (tmp_path / "enroll.onnx").write_bytes(b"unexpected")
    (tmp_path / "chunk_int8.onnx").write_bytes(b"not a model")
    with pytest.raises(ValueError, match="digest"):
        app.Encoder(tmp_path)
