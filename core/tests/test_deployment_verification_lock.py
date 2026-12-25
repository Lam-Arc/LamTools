import asyncio
import ctypes
import errno
import hashlib
import sys
from contextlib import contextmanager
from ctypes import wintypes
from threading import Timer

import pytest

from lamtools_core.local_models import assets, diagnostics, tide_compact
from lamtools_core.local_models.file_verification import Verification, verify_file


@contextmanager
def locked_windows_file(path, release_after=None):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = create(str(path), 0x80000000, 0, None, 3, 0, None)
    assert handle != ctypes.c_void_p(-1).value
    timer = None
    if release_after is not None:
        timer = Timer(release_after, kernel.CloseHandle, args=(handle,))
        timer.start()
    try:
        yield
    finally:
        if timer:
            timer.join()
        else:
            kernel.CloseHandle(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing semantics")
@pytest.mark.parametrize("operation", ["archive", "tide", "model"])
@pytest.mark.asyncio
async def test_verification_recovers_real_sharing_lock(tmp_path, operation):
    path = tmp_path / "fixture-private-file.bin"
    path.write_bytes(b"locked model fixture")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with locked_windows_file(path, .12):
        if operation == "archive":
            assert await asyncio.to_thread(assets._valid, path, digest)
        elif operation == "tide":
            assert await asyncio.to_thread(tide_compact.hash_file, path) == digest
        else:
            actual, _ = await verify_file(path, lambda *_: None, verification=Verification())
            assert actual == digest
    assert path.read_bytes() == b"locked model fixture"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing semantics")
def test_persistent_sharing_lock_is_not_bypassed_and_feedback_identifies_operation(tmp_path):
    path = tmp_path / "fixture-private-file.bin"
    path.write_bytes(b"fixture")
    with locked_windows_file(path):
        with pytest.raises(PermissionError) as failure:
            assets._valid(path, hashlib.sha256(b"fixture").hexdigest())
    error = failure.value
    assert error.errno == errno.EACCES
    result = diagnostics.startup_report(phase="verify", loading={"engine":"strata"}, device={}, error=error)
    assert "Operation:" in result and "assets._valid:" in result and "errno: 13" in result
    assert "fixture-private-file" not in result and str(tmp_path) not in result
    assert diagnostics.startup_error_message(error) != diagnostics.startup_error_message(RuntimeError())
    assert path.read_bytes() == b"fixture"

@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing semantics")
@pytest.mark.asyncio
async def test_actual_engine_entry_reuses_locked_verified_cache(tmp_path, monkeypatch):
    import zipfile
    from lamtools_core.local_models import runtime
    models = runtime.DesktopModels(tmp_path / "app")
    models.cache.mkdir(parents=True, exist_ok=True)
    archive = models.cache / "strata-fixture.zip"
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("python/python.exe", b"fixture executable")
        package.writestr("strata.py", b"fixture control")
    monkeypatch.setitem(runtime.ARCHIVES, "strata", ("https://example.invalid/strata-fixture.zip", hashlib.sha256(archive.read_bytes()).hexdigest(), archive.stat().st_size))
    try:
        with locked_windows_file(archive, .12):
            folder = await models._engine("strata", cached_only=True)
        assert (folder / "python/python.exe").read_bytes() == b"fixture executable"
        assert (folder / "strata.py").read_bytes() == b"fixture control"
        assert archive.is_file()
    finally:
        await models.close()
