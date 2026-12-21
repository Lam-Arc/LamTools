from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lamtools_core import distribution
from lamtools_core.update import installer


OFFICE_BYTES = 554_096_031


def test_office_sized_manifest_gets_a_bounded_download_and_publication(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    payload = b"verified fixture"
    digest = hashlib.sha256(payload).hexdigest()
    seen = {}

    def transport(url, target, **options):
        seen.update(options)
        target.write_bytes(payload)
        return {"bytes": OFFICE_BYTES}

    monkeypatch.setattr(distribution, "download_file", transport)
    result = installer.download_update(
        "https://example.invalid/office-x64.exe", digest, "office-x64.exe",
        expected_size=OFFICE_BYTES,
    )
    assert result["bytes"] == OFFICE_BYTES
    assert seen["max_bytes"] == OFFICE_BYTES
    assert seen["expected_sha256"] == digest
    # The verified artifact lives under its digest; two releases can use the same file name.
    artifact = tmp_path / digest / "office-x64.exe"
    assert Path(result["path"]) == artifact
    assert artifact.read_bytes() == payload


def test_declared_size_is_not_a_bypass_of_the_installer_transfer_ceiling(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    monkeypatch.setattr(distribution, "download_file", lambda *args, **options: pytest.fail("must not download"))
    with pytest.raises(installer.UpdateInstallError, match="大小"):
        installer.download_update(
            "https://example.invalid/office-x64.exe", "a" * 64, "office-x64.exe",
            expected_size=4 * 1024 ** 3,
        )


def test_size_mismatch_is_not_published_even_if_transport_returns(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))

    def transport(url, target, **options):
        target.write_bytes(b"short")
        return {"bytes": 5}

    monkeypatch.setattr(distribution, "download_file", transport)
    with pytest.raises(installer.UpdateInstallError, match="大小"):
        installer.download_update(
            "https://example.invalid/update.exe", "a" * 64, "update.exe", expected_size=6,
        )
    assert not list(tmp_path.rglob("update.exe"))
    assert not list(tmp_path.rglob("*.part"))
