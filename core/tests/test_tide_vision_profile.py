from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lamtools_core.local_models import tide_compact as tide, tide_worker as worker
from lamtools_core.local_models.tide_service import reports_vision


def _profile(root, vision=None):
    args = (root / "tide.exe", root / "cuda", root / "model.gguf", root / "pack",
            root / "profile.bin", root / "ple.gguf", root, 30828)
    return tide.launch_profile(*args, vision=vision)


def _assets(root, monkeypatch):
    exe = root / "strata-vision.exe"
    exe.write_bytes(b"MZ fixture")
    mmproj = root / "projection.gguf"
    mmproj.write_bytes(b"GGUF fixture")
    monkeypatch.setattr(tide, "VISION_MMPROJ_SIZE", mmproj.stat().st_size)
    monkeypatch.setattr(worker, "VISION_MMPROJ_SIZE", mmproj.stat().st_size)
    monkeypatch.setattr(worker, "VISION_EXE_SHA", hashlib.sha256(exe.read_bytes()).hexdigest())
    monkeypatch.setattr(worker, "VISION_MMPROJ_SHA", hashlib.sha256(mmproj.read_bytes()).hexdigest())
    return exe, mmproj


def test_optional_vision_uses_explicit_paired_local_assets(tmp_path, monkeypatch):
    exe, mmproj = _assets(tmp_path, monkeypatch)
    assert tide.vision_from_env({}) is None
    for env in ({"SUNDAY_TIDE_VISION_EXE": str(exe)},
                {"SUNDAY_TIDE_VISION_MMPROJ": str(mmproj)},
                {"SUNDAY_TIDE_VISION_EXE": exe.name, "SUNDAY_TIDE_VISION_MMPROJ": str(mmproj)}):
        with pytest.raises(ValueError):
            tide.vision_from_env(env)
    assert tide.vision_from_env({"SUNDAY_TIDE_VISION_EXE": str(exe),
                                 "SUNDAY_TIDE_VISION_MMPROJ": str(mmproj)}) == tide.VisionAssets(exe, mmproj)


def test_profile_remains_text_by_default_and_vision_uses_the_same_trunk(tmp_path, monkeypatch):
    exe, mmproj = _assets(tmp_path, monkeypatch)
    old = _profile(tmp_path)
    assert "vision" not in old and "--vision" not in old["args"]
    new = _profile(tmp_path, tide.VisionAssets(exe, mmproj))
    assert new["args"] == old["args"] + ["--vision"]
    assert new["vision"] == {
        "exe": str(exe), "mmproj": str(mmproj), "model": str(tmp_path / "model.gguf"),
        "gpu": True, "max_tokens": 288,
    }
    assert new["model_name"] == old["model_name"]
    assert new["port"] == old["port"]


def test_worker_allows_only_the_pinned_visual_role_and_exact_args(tmp_path, monkeypatch):
    exe, mmproj = _assets(tmp_path, monkeypatch)
    (tmp_path / "model.gguf").write_bytes(b"GGUF trunk")
    (tmp_path / "tide.exe").write_bytes(b"MZ tide")
    cfg = _profile(tmp_path, tide.VisionAssets(exe, mmproj))
    vision_args = worker.verified_vision_args(cfg)
    base = list(vision_args)
    gpu = base[:-2] + ["--gpu"] + base[-2:]
    assert worker.spawn_kind("vision", gpu, tmp_path / "tide.exe", vision_args) == "vision"
    assert worker.spawn_kind("vision", base, tmp_path / "tide.exe", vision_args) == "vision"
    assert worker.spawn_kind("engine", [str(tmp_path / "tide.exe"), "--serve"],
                             tmp_path / "tide.exe", vision_args) == "engine"
    for role, input_args, config in [
        ("vision", base, None),
        ("vision", [str(tmp_path / "other.exe"), *gpu[1:]], vision_args),
        ("vision", [*gpu, "--model", str(tmp_path / "other.gguf")], vision_args),
        ("engine", gpu, vision_args),
        ("helper", [str(tmp_path / "tide.exe"), "--serve"], vision_args),
    ]:
        with pytest.raises(ValueError):
            worker.spawn_kind(role, input_args, tmp_path / "tide.exe", config)
    mmproj.write_bytes(b"GGUF tamper!")
    with pytest.raises(ValueError, match="Tide vision assets"):
        worker.verified_vision_args(cfg)


def test_only_the_selected_runtime_model_can_report_vision():
    matching = {"id": tide.MODEL_ID, "architecture": {"input_modalities": ["text", "image"]}}
    assert reports_vision(matching)
    assert not reports_vision({**matching, "id": "different-model"})
    assert not reports_vision({**matching, "architecture": {"input_modalities": ["text"]}})
    assert not reports_vision({**matching, "architecture": {"input_modalities": "no image support"}})
    assert not reports_vision(None)


def test_worker_matches_staging_manifest():
    core = Path(__file__).resolve().parents[1]
    manifest = (core / "desktop" / "installer" / "stage-tide-compact.ps1").read_text(encoding="utf-8")
    assert tide.worker_script().resolve() == Path(worker.__file__).resolve()
    assert f"$workerHash = '{tide.WORKER_SHA.upper()}'" in manifest
