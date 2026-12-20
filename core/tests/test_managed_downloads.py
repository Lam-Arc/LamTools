"""Managed-download estimates and guards share the actual native owners."""
import asyncio
from hashlib import sha256

import pytest

from lamtools_core.local_models import download_budget, dictation_assets, reading, voice_workshop
from lamtools_core.update import installer
from lamtools_voice.sunday_trained_voice import VOICE_ID


def test_budget_is_read_only_and_reuses_only_identity_bound_parts(tmp_path):
    blob = b"verified file"
    digest = sha256(blob).hexdigest()
    assert download_budget.pinned_remaining(tmp_path, digest, len(blob)) == len(blob)
    assert not tuple(tmp_path.iterdir())
    area = tmp_path / "download-parts-v1"
    area.mkdir()
    part = area / f"{digest}-{len(blob)}.part"
    part.write_bytes(blob[:4])
    assert download_budget.pinned_remaining(tmp_path, digest, len(blob)) == len(blob) - 4
    assert download_budget.pinned_remaining(tmp_path, "b" * 64, len(blob)) == len(blob)
    part.write_bytes(b"x" * len(blob))
    assert download_budget.pinned_remaining(tmp_path, digest, len(blob)) == len(blob)
    part.write_bytes(blob)
    assert download_budget.pinned_remaining(tmp_path, digest, len(blob)) == 0


def test_recognition_never_recounts_verified_installed_runtime(tmp_path, monkeypatch):
    items = dictation_assets.components(tmp_path, "mixed")
    *runtimes, pack = items
    assert dictation_assets.remaining_bytes(tmp_path, items) == sum(item.size for item, _ in items)
    monkeypatch.setattr(dictation_assets, "verified_installed", lambda folder, item: any(folder == path for _, path in runtimes))
    partial = tmp_path / "download-parts-v1" / f"{pack[0].digest}-{pack[0].size}.part"
    partial.parent.mkdir()
    partial.write_bytes(b"fixture prefix")
    assert dictation_assets.remaining_bytes(tmp_path, items) == pack[0].size - len(b"fixture prefix")


def test_update_cache_uses_exact_version_and_digest(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    monkeypatch.setattr(installer.sys, "platform", "win32")
    fixture, version = b"installer fixture", "0.4.3"
    size = len(fixture)
    name = f"Sunday_{version}_x64-setup.exe"
    digest = sha256(fixture).hexdigest()
    directory = tmp_path / digest
    directory.mkdir()
    (directory / name).write_bytes(b"x" * size)
    part = directory / f".{name}.{size}.part"
    part.write_bytes(fixture[:6])
    assert installer.missing_update_bytes(name, version, size, digest) == size - 6
    assert installer.missing_update_bytes(name, "0.4.4", size, digest) == size
    (directory / name).write_bytes(fixture)
    assert installer.missing_update_bytes(name, version, size, digest) == 0


@pytest.mark.asyncio
async def test_workshop_download_status_does_not_expose_voice_catalog_or_cancel_training(tmp_path, monkeypatch):
    service = voice_workshop.VoiceWorkshop(tmp_path)
    def forbidden():
        pytest.fail("Downloading must not read the voice catalog")
    monkeypatch.setattr(service, "_catalog", forbidden)
    monkeypatch.setattr(service, "_setup_status", lambda: {"state": "ready"})
    exercise = asyncio.Event()
    service._job = asyncio.create_task(exercise.wait())
    try:
        assert await service.action({"kind": "workshop_download_status"}) == {"setup": {"state": "ready"}, "busy": True}
        await service.action({"kind": "workshop_cancel_prepare"})
        assert not service._cancel and not service._job.cancelled()
    finally:
        exercise.set()
        await service._job


@pytest.mark.asyncio
async def test_tts_and_workshop_cannot_both_prepare_the_shared_model(tmp_path, monkeypatch):
    reader = reading.Reader(tmp_path)
    monkeypatch.setattr(reader.workshop, "preparing", lambda: True)
    assert await reader.action({"kind": "install", "pack": VOICE_ID}) == {"busy": False, "issue": "busy"}
    monkeypatch.setattr(reader, "_busy", lambda: True)
    assert await reader.action({"kind": "workshop_prepare"}) == {"busy": False, "issue": "busy"}
    assert await reader.action({"kind": "workshop_download_status"}) == {
        "setup": {"state": "waiting_for_playback"}, "busy": False,
    }
