"""Enrollment uses source clips only in memory and never replaces an existing profile."""

import numpy as np
import pytest
from lamtools_voice import hearing_profile as profile


def test_rejects_silence_clipping_and_copies():
    for v in (0.0, 1.0):
        with pytest.raises(ValueError):
            profile.windows(np.full(160000, v, "f"))
    frames = profile.windows(np.full(160000, 0.1, "f"))
    assert all(x.shape == (20480,) for x in frames)
    with pytest.raises(ValueError):
        profile.fit([np.ones(4)] * 10, [np.ones(4)] * 12)


def test_contrast_works_with_uneven_support():
    positive = np.array([[0.9, 0.1], [0.8, 0.2], [1.0, 0.0]] * 3)
    negative = np.array([[0.1, 0.9], [0.2, 0.8], [0.0, 1.0]] * 10)
    params = profile.fit(positive, negative)
    assert np.all(positive @ params["axis"] > params["bias"])
    assert np.all(negative @ params["axis"] < params["bias"])
    assert np.isclose(np.linalg.norm(params["owner"]), 1)
    with pytest.raises(ValueError):
        profile.fit(positive * float("nan"), negative)


def test_existing_profile_not_touched(tmp_path):
    dst = tmp_path / "enrolled"
    dst.mkdir()
    file = dst / "trial0.dat"
    file.write_bytes(b"prior profile")
    with pytest.raises(FileExistsError):
        profile.create(dst, tmp_path, tmp_path, [], [])
    assert file.read_bytes() == b"prior profile"


def test_duplicate_reference_rejected_before_extraction(tmp_path):
    import wave

    recordings = []
    for i in range(4):
        f = tmp_path / f"{i}.wav"
        with wave.open(str(f), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", ""))
            w.writeframes(np.full(160000, 0.15 * 32768, dtype="<i2").tobytes())
        recordings.append(f)
    with pytest.raises(ValueError, match="duplicate"):
        profile.create(
            tmp_path / "profile", tmp_path, tmp_path, recordings[:3], recordings[3:]
        )
    assert not (tmp_path / "profile").exists()


@pytest.mark.parametrize("fault", ["shape", "nan", "zero", "missing", "wrong-type"])
def test_inconsistent_profile_rejected_before_any_audio(monkeypatch, tmp_path, fault):
    from types import SimpleNamespace

    from lamtools_voice import hearing_tracker as tracking

    monkeypatch.setattr(tracking, "speaker_head", lambda *_: SimpleNamespace(dim=3))

    def load(path):
        center = np.array([1.0, 0.0, 0.0])
        if path.name.startswith("read"):
            return {"center": center}
        params = {"owner": center, "axis": center, "bias": np.asarray(0.0)}
        if fault == "shape":
            params["axis"] = np.ones(4)
        if fault == "nan":
            params["bias"] = np.asarray(np.nan)
        if fault == "zero":
            params["owner"] = np.zeros(3)
        if fault == "missing":
            del params["axis"]
        if fault == "wrong-type":
            params["axis"] = np.asarray(["x", "y", "z"])
        return params

    monkeypatch.setattr(tracking, "protected_load", load)
    with pytest.raises(ValueError):
        tracking.Tracker(None, tmp_path)


def test_corrupt_or_empty_profile_is_an_input_error(monkeypatch, tmp_path):
    from io import BytesIO

    from lamtools_voice import hearing_tracker as tracking

    monkeypatch.setattr(tracking, "protect", lambda data, unlock: data)
    path = tmp_path / "invalid.dat"
    empty = BytesIO()
    np.savez(empty)
    for value in (b"not an archive", empty.getvalue(), bytes([80, 75, 3, 4])):
        path.write_bytes(value)
        with pytest.raises(ValueError):
            tracking.protected_load(path)


def test_runtime_is_held_across_collection_and_profile_to_recognizer(
    monkeypatch, tmp_path
):
    # user:“需要它时随时接得上”+(原生结果类型不能随回收消失，同进程注册后听写也不重复注册)
    import gc
    import weakref
    from contextlib import nullcontext
    from types import ModuleType, SimpleNamespace

    from lamtools_voice import dictation_worker as worker

    checks, loaded = [], []
    monkeypatch.setattr(worker, "_runtime_api", None, raising=False)
    monkeypatch.setattr(
        worker.assets,
        "ready",
        lambda root, pack: checks.append(pack) or pack != "invalid",
    )
    monkeypatch.setattr(
        worker.os, "add_dll_directory", lambda _: nullcontext(), raising=False
    )
    loader = SimpleNamespace(exec_module=lambda mod: loaded.append(mod.__name__))
    monkeypatch.setattr(
        worker.importlib.util,
        "spec_from_file_location",
        lambda *_: SimpleNamespace(loader=loader),
    )
    monkeypatch.setattr(
        worker.importlib.util, "module_from_spec", lambda _: ModuleType("_sherpa_onnx")
    )

    first = weakref.ref(worker.verified_runtime(tmp_path, "mixed"))
    gc.collect()
    assert first() is not None
    assert worker.verified_runtime(tmp_path, "zh") is first()
    with pytest.raises(ValueError, match="integrity"):
        worker.verified_runtime(tmp_path, "invalid")
    assert checks == ["mixed", "zh", "invalid"]
    assert loaded == ["_sherpa_onnx"]
