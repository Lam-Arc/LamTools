"""The spatial comparison is offline and independent of the live hearing path."""

import importlib.util
import wave
from pathlib import Path

import numpy as np
import pytest

# user:“甚至几个人同时开口”+(检查同步多路录音的方向证据和单路对照，不启动录音)
spec = importlib.util.spec_from_file_location(
    "hearing_spatial", Path(__file__).parents[1] / "scripts" / "hearing_spatial.py"
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


def sources(channels):
    rng = np.random.default_rng(742)
    a, b = rng.normal(0, 0.06, (2, 16000 * 3))

    def array(x, step):
        return np.column_stack([np.roll(x, i * step) for i in range(channels)])

    return array(a, 2), array(b, -3)


def save(path, x, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setparams((x.shape[1], 2, rate, 0, "NONE", ""))
        w.writeframes(np.rint(32768 * x).astype("<i2").tobytes())


def load(path):
    with wave.open(str(path), "rb") as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 16000, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2")


@pytest.mark.parametrize("m", [2, 8])
def test_streaming_projection_and_reset(m):
    a, b = sources(m)
    ref = a[:16000]
    x = (a + b)[16000 : 16000 + 25600]
    f = app.SpatialFilter(ref, (a + b)[:16000])
    y = f.feed(x)
    tail = f.finish()
    assert len(tail) == 256 and not np.any(y[:256])
    z = np.concatenate([f.feed(block) for block in np.split(x, 10)] + [f.finish()])
    np.testing.assert_allclose(z, np.r_[y, tail], atol=1e-11)
    assert np.mean((z[256:] - a[16000:41600, 0]) ** 2) < np.mean(b[16000:41600, 0] ** 2)
    f.feed(x[:2560])
    f.reset()
    np.testing.assert_allclose(f.feed(x[:2560]), y[:2560], atol=1e-11)
    with pytest.raises(ValueError):
        f.feed(np.full((2560, m), np.nan))
    with pytest.raises(ValueError):
        f.feed(np.zeros((2560, 3)))
    with pytest.raises(ValueError):
        f.feed(np.zeros((2561, m)))


@pytest.mark.parametrize("n", [1, 255, 256, 2560, 2563, 5298])
@pytest.mark.parametrize("first", [False, True])
@pytest.mark.parametrize("keep", [False, True])
def test_same_clock_and_partial_input(tmp_path, n, first, keep):
    a, b = sources(2)
    src = tmp_path / "mix.wav"
    out = tmp_path / "result.wav"
    solo = tmp_path / "solo.wav"
    scene = tmp_path / "scene.wav"
    x = (a + b)[16000 : 16000 + n]
    save(src, x)
    save(solo, a[:16000])
    save(scene, (a + b)[:16000])
    app.convert(
        src, out, None if first else solo, None if first else scene, same_length=keep
    )
    y = load(out)
    assert len(y) == n + (0 if keep else 256)
    assert not y[:256].any()
    if first:
        np.testing.assert_array_equal(
            y[256:], np.rint(x[: max(len(y) - 256, 0), 0] * 32768).astype("<i2")
        )
    else:

        def pcm(v):
            return np.rint(v * 32768).astype("f") / 32768

        layer = app.SpatialFilter(pcm(a[:16000]), pcm((a + b)[:16000]))
        sm = layer.feed(np.pad(pcm(x), ((0, -n % 256), (0, 0))))
        expected = np.r_[sm, layer.finish()][: len(y)]
        np.testing.assert_array_equal(
            y, np.clip(np.rint(expected * 32768), -32768, 32767).astype("<i2")
        )


def test_reject_unsafe_or_mismatched_inputs(tmp_path):
    a, b = sources(2)
    src = tmp_path / "mix.wav"
    out = tmp_path / "result.wav"
    other = tmp_path / "other.wav"
    scene = tmp_path / "scene.wav"
    save(src, a + b)
    save(scene, b)
    for x, rate in [
        (a, 48000),
        (a[:, :1], 16000),
        (a * 0, 16000),
        (a[:20], 16000),
        (np.tile(a, (1, 4)), 16000),
    ]:
        save(other, x, rate)
        with pytest.raises(ValueError):
            app.convert(src, out, other, scene)
        assert not out.exists()
    save(other, a)
    with pytest.raises(ValueError):
        app.convert(src, out, src, scene)
    with pytest.raises(ValueError):
        app.convert(src, out, other, None)
    with pytest.raises(ValueError):
        app.convert(src, tmp_path / "result.mp3", other, scene)
    copy = src.read_bytes()
    with pytest.raises(FileExistsError):
        app.convert(src, src, other, scene)
    assert src.read_bytes() == copy
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError):
        app.convert(src, out, other, scene)
    assert not out.exists()


def test_truncated_file_leaves_no_output(tmp_path):
    a, b = sources(2)
    src = tmp_path / "mix.wav"
    out = tmp_path / "result.wav"
    save(src, a + b)
    src.write_bytes(src.read_bytes()[:-4])
    with pytest.raises(ValueError):
        app.convert(src, out, None, None)
    assert not out.exists()


@pytest.mark.parametrize("mode", ["copy", "dead", "inverse"])
def test_unusable_calibration_channels(mode):
    a, b = sources(2)
    a[:, 1] = a[:, 0] * {"copy": 1, "dead": 0, "inverse": -1}[mode]
    with pytest.raises(ValueError):
        app.SpatialFilter(a, b)
    with pytest.raises(ValueError):
        app.SpatialFilter(b, a)


def test_last_covariance_frame_and_packet_boundary():
    a, b = sources(8)
    x = np.tile(a, (2, 1))[: 257 * 256 + 1]
    np.testing.assert_allclose(app.spatial_shape(x), app.spatial_shape(x[:-1]))
    f = app.SpatialFilter(a, b)
    online = f.feed(a[:2560])
    f.reset()
    changed = np.vstack((a[:2560], b[:2560]))
    np.testing.assert_allclose(f.feed(changed)[:2560], online, atol=1e-11)
