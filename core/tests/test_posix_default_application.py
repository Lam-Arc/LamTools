import pytest
from lamtools_core.attachment import window_foreground as wf


@pytest.mark.skipif(wf.IS_WINDOWS or wf.sys.platform == "darwin", reason="Linux opener integration")
@pytest.mark.parametrize("code", [0, 3])
def test_posix_launcher_exit_is_not_foreground(tmp_path, monkeypatch, code):
    script = tmp_path / "xdg-open"
    script.write_text(f"#!/bin/sh\nexit {code}\n")
    script.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    if code:
        with pytest.raises(OSError, match="xdg-open.*3"):
            wf.open_and_raise(str(tmp_path / "file.txt"))
    else:
        result = wf.open_and_raise(str(tmp_path / "file.txt"))
        assert result.outcome == "handed-off"
        assert not result.raised

@pytest.mark.skipif(wf.IS_WINDOWS or wf.sys.platform == "darwin", reason="Linux opener integration")
def test_posix_missing_launcher_reports_launcher_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(OSError, match="xdg-open") as exc:
        wf.open_and_raise(str(tmp_path / "file.txt"))
    assert not isinstance(exc.value, FileNotFoundError)

@pytest.mark.skipif(wf.IS_WINDOWS or wf.sys.platform == "darwin", reason="Linux opener integration")
def test_posix_long_lived_launcher_does_not_block(tmp_path, monkeypatch):
    import time
    script = tmp_path / "xdg-open"
    script.write_text("#!/bin/sh\n/bin/sleep 1\n")
    script.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    start = time.monotonic()
    result = wf.open_and_raise(str(tmp_path / "file.txt"))
    assert time.monotonic() - start < 0.8
    assert result.outcome == "handed-off"
    assert not result.raised
