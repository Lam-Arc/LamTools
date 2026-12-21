import os
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from lamtools_core.library import everything

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows installer only")


@pytest.fixture
def bundled(tmp_path, monkeypatch):
    backend = tmp_path / "sunday-backend"
    package = backend / "everything"
    package.mkdir(parents=True)
    (package / "Everything-Setup.exe").touch()
    (package / "es.exe").touch()
    monkeypatch.setattr(everything.sys, "executable", str(backend / "sunday-core.exe"))
    provider = everything.EverythingProvider(data_dir=tmp_path / "profile")
    monkeypatch.setattr(provider, "_everything_install_path", lambda: "")
    return provider, package


def test_offline_setup_is_offered_with_bundled_cli(bundled, monkeypatch):
    provider, package = bundled
    assert provider.resolve_es_path() == str(package / "es.exe")
    monkeypatch.setattr(provider, "_run", lambda args, **_: CompletedProcess(args, 8, b"", b""))
    status = provider.status()
    assert status["state"] == "not_running"
    assert status["can_start"]
    assert "随附" in status["hint"]


def test_invalid_offline_setup_never_requests_elevation(bundled, monkeypatch):
    provider, package = bundled
    monkeypatch.setattr(everything.subprocess, "run", lambda *args, **kwargs: pytest.fail("unexpected setup launch"))
    with pytest.raises(everything.EverythingError, match="校验失败"):
        provider._install_bundled_engine(package / "Everything-Setup.exe")


@pytest.mark.parametrize("existing", ["running", "installed", "missing"])
def test_start_reuses_existing_or_runs_offline_setup(bundled, monkeypatch, existing):
    provider, package = bundled
    installed = ["C:/Program Files/Everything/Everything.exe" if existing != "missing" else ""]
    actions = []
    monkeypatch.setattr(provider, "_everything_install_path", lambda: installed[0])
    monkeypatch.setattr(provider, "_run", lambda args, **_: CompletedProcess(
        args, 0 if existing == "running" else 8, b"1.4.1.1032" if existing == "running" else b"", b"",
    ))
    monkeypatch.setattr(everything.subprocess, "Popen", lambda args, **_: actions.append(args))

    def install(setup: Path) -> None:
        actions.append(setup)
        installed[0] = "C:/Program Files/Everything/Everything.exe"

    monkeypatch.setattr(provider, "_install_bundled_engine", install)
    provider.start_engine()
    start = [installed[0], "-startup"]
    assert actions == {
        "running": [],
        "installed": [start],
        "missing": [package / "Everything-Setup.exe", start],
    }[existing]
