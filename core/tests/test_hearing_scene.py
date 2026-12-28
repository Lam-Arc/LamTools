"""A separate profile for short, manually checked conversational examples."""

import importlib.util
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

# user:“我希望它能认出自然状态下的我”+(按真实录音中的时间段登记，不改变原声纹)
spec = importlib.util.spec_from_file_location(
    "hearing_scene", Path(__file__).parents[1] / "scripts" / "hearing_scene.py"
)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

HEADER = "start_ms,end_ms,role\n"


def fixture(tmp_path):
    path = tmp_path / "speech.wav"
    v = np.random.default_rng(46).integers(-2000, 2001, 16 * 16000, dtype="<i2")
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(v.tobytes())
    marks = tmp_path / "rows.csv"
    marks.write_text(
        HEADER
        + "".join(
            f"{i * 1400},{i * 1400 + 1200},{'user' if i % 2 == 0 else 'other'}\n"
            for i in range(10)
        ),
        encoding="utf-8-sig",
    )
    return path, marks, v


def test_cut_exactly_within_bounds(tmp_path):
    path, marks, v = fixture(tmp_path)
    parts = app.clips(path, marks)
    for j, role in enumerate(("user", "other")):
        assert len(parts[role]) == 10
        for i in range(5):
            a = (2 * i + j) * 1400 * 16
            for k, n in enumerate((960, 1200)):
                np.testing.assert_array_equal(
                    parts[role][2 * i + k], v[a : a + n * 16].astype("f") / 32768
                )


@pytest.mark.parametrize(
    "text",
    [
        "0,900,other\n",
        HEADER + "0,1200,other\n1000,2200,user\n",
        HEADER + "0,500,other\n",
        HEADER + "0,2000,user,word\n",
        HEADER + "0,1200,both\n",
        HEADER + "-1,1000,user\n",
        HEADER + "0.5,1200,user\n",
        HEADER + "0,1200,user\n0,1200,user\n",
        HEADER + "15000,16001,user\n",
        HEADER + "0,70000,user\n",
        HEADER + "",
    ],
)
def test_bad_marks(tmp_path, text):
    p, m, _ = fixture(tmp_path)
    m.write_text(text, encoding="utf8")
    with pytest.raises(ValueError):
        app.clips(p, m)


def test_rejects_repeated_and_damaged_audio(tmp_path):
    p, m, v = fixture(tmp_path)
    v[22400:41600] = v[:19200]
    with wave.open(str(p), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(v.tobytes())
    with pytest.raises(ValueError, match="duplicate"):
        app.clips(p, m)
    p.write_bytes(p.read_bytes()[:10000])
    with pytest.raises(ValueError):
        app.clips(p, m)


def test_no_overwrite_or_nested_destination(tmp_path):
    src = tmp_path / "base"
    src.mkdir()
    sentinel = src / "trial0.dat"
    sentinel.write_bytes(b"keep")
    for dst in (src, tmp_path, src / "other"):
        with pytest.raises((ValueError, FileExistsError)):
            app.create(src, dst, tmp_path, tmp_path, tmp_path)
    assert sentinel.read_bytes() == b"keep"
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="repositories"):
        app.create(src, tmp_path / "out", tmp_path, tmp_path, tmp_path)


@pytest.mark.parametrize("broken", [False, True])
def test_all_or_nothing_and_only_known_files(tmp_path, monkeypatch, broken):
    src = tmp_path / "base"
    src.mkdir()
    (src / "private.txt").write_bytes(b"unrelated")
    for name in (
        "first.onnx",
        "dir/second.onnx",
        "read0.dat",
        "read1.dat",
        "trial0.dat",
        "trial1.dat",
        "range-v1.dat",
    ):
        file = src / name
        file.parent.mkdir(exist_ok=True)
        file.write_bytes(b"original")
    p, m, _ = fixture(tmp_path)
    dst = tmp_path / "candidate"
    anchor = np.array([1.0, 0.0])

    def tracker(api, path):
        if path != src and broken:
            raise ValueError("test profile")
        return SimpleNamespace(read=[anchor, anchor], range_banks=[True, True])

    monkeypatch.setattr(app, "Tracker", tracker)
    monkeypatch.setattr(app, "verified_runtime", lambda *_: None)
    monkeypatch.setattr(app, "SPEAKER_MODELS", ("first.onnx", "dir/second.onnx"))
    monkeypatch.setattr(app, "speaker_head", lambda *_: None)
    monkeypatch.setattr(app, "embed", lambda model, x: x[:2])
    monkeypatch.setattr(app, "_save", lambda p, data: p.write_bytes(b"new"))
    if broken:
        with pytest.raises(ValueError, match="test profile"):
            app.create(src, dst, tmp_path, p, m)
        assert not dst.exists()
    else:
        app.create(src, dst, tmp_path, p, m)
        assert (dst / "trial0.dat").read_bytes() == b"new"
        assert (dst / "read1.dat").read_bytes() == b"original"
        assert (dst / "range-v1.dat").read_bytes() == b"original"
        assert not (dst / "private.txt").exists()
    assert (src / "trial0.dat").read_bytes() == b"original"


@pytest.mark.parametrize("value", [0, 32767, -32768])
def test_silence_or_severe_clipping_does_not_train(tmp_path, value):
    p, m, v = fixture(tmp_path)
    v[:19200] = value
    with wave.open(str(p), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        f.writeframes(v.tobytes())
    with pytest.raises(ValueError, match="Silent or clipped"):
        app.clips(p, m)


def test_short_samples_and_minimum_count(tmp_path):
    p, m, _ = fixture(tmp_path)
    rows = [
        f"{i * 1400},{i * 1400 + 580},{'user' if i % 2 == 0 else 'other'}\n"
        for i in range(10)
    ]
    m.write_text(HEADER + "".join(rows[:-1]), encoding="utf8")
    with pytest.raises(ValueError, match="at least five"):
        app.clips(p, m)
    m.write_text(HEADER + "".join(rows), encoding="utf8")
    for role, data in app.clips(p, m).items():
        assert role in ("user", "other") and len(data) == 10
        assert len({v.tobytes() for v in data}) == 5
        assert all(v.shape == (9280,) for v in data)


def test_invalid_optional_bank_is_not_dropped(tmp_path, monkeypatch):
    src = tmp_path / "old"
    src.mkdir()
    (src / "range-v1.dat").write_bytes(b"invalid")
    monkeypatch.setattr(app, "verified_runtime", lambda *_: None)
    monkeypatch.setattr(app, "Tracker", lambda *_: SimpleNamespace(range_banks=None))
    p, m, _ = fixture(tmp_path)
    with pytest.raises(ValueError, match="range profile"):
        app.create(src, tmp_path / "out", tmp_path, p, m)
    assert not (tmp_path / "out").exists()
