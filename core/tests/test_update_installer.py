"""The in-app update path: download a verified artifact, then hand it over.

The rules under test are the ones that keep an installer away from bytes nobody
vouched for: https only, a digest is required, a mismatch discards the download,
and only a file this process verified can be run.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.server
import socketserver
import sys
import threading
from pathlib import Path

import pytest

from lamtools_core.update import installer
from lamtools_core.update.installer import UpdateInstallError, download_update, run_installer

BODY = b"sunday installer payload\n" * 4096
DIGEST = hashlib.sha256(BODY).hexdigest()


@pytest.fixture(autouse=True)
def clean_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolate the host's authoritative progress and handoff for this test."""
    state = {
        "state": "idle", "received": 0, "total": 0, "name": "", "sha256": "",
        "version": "", "path": "", "error": "", "route": "",
    }
    monkeypatch.setattr(installer, "_PROGRESS", state)
    monkeypatch.setattr(installer, "_CANCEL", threading.Event())
    monkeypatch.setattr(installer, "_INSTALL_HANDOFF", None)
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path / "updates"))


@pytest.fixture()
def artifact_server():
    """Serve one artifact over loopback http, which the https rule allows."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 — http.server's interface
            self.send_response(200)
            self.send_header("Content-Length", str(len(BODY)))
            self.end_headers()
            self.wfile.write(BODY)

        def log_message(self, *args):  # noqa: ARG002 — silence the test server
            return

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/Sunday_9.9.9_x64-setup.exe"
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_downloads_verifies_and_publishes(artifact_server: str) -> None:
    result = download_update(artifact_server, DIGEST)

    target = Path(result["path"])
    assert target.read_bytes() == BODY
    assert result["sha256"] == DIGEST
    assert result["bytes"] == len(BODY)
    # The transport primitive alone cannot authorize an install. Only the
    # Core-owned background worker publishes the verified handoff.
    assert not list(target.parent.glob("*.part"))
    assert installer.progress_snapshot()["state"] == "idle"
    with pytest.raises(UpdateInstallError, match="校验"):
        run_installer()


def test_a_digest_mismatch_discards_the_download(artifact_server: str) -> None:
    wrong = hashlib.sha256(b"a different installer").hexdigest()

    with pytest.raises(UpdateInstallError, match="摘要不一致"):
        download_update(artifact_server, wrong)

    directory = installer.download_dir()
    assert not [path for path in directory.rglob("*") if path.is_file()], "nothing may be published"
    assert installer.progress_snapshot()["state"] == "idle"


def test_refuses_a_digest_it_cannot_use(artifact_server: str) -> None:
    for broken in ("", "abc", "z" * 64):
        with pytest.raises(UpdateInstallError, match="sha256"):
            download_update(artifact_server, broken)


def test_refuses_plain_http_away_from_loopback() -> None:
    with pytest.raises(UpdateInstallError, match="https"):
        download_update("http://example.com/Sunday_9.9.9_x64-setup.exe", DIGEST)


def test_a_path_is_reduced_to_its_base_name(artifact_server: str) -> None:
    """A traversal attempt cannot escape the update directory: only the base lands."""
    result = download_update(artifact_server, DIGEST, file_name="../../etc/passwd")

    target = Path(result["path"])
    assert target.parent == installer.download_dir() / DIGEST
    assert target.name == "passwd"


def test_refuses_a_file_name_it_cannot_use(artifact_server: str) -> None:
    with pytest.raises(UpdateInstallError, match="文件名无效"):
        download_update(artifact_server, DIGEST, file_name="bad name!.exe")


def test_run_installer_refuses_a_path_it_did_not_verify(tmp_path: Path) -> None:
    stranger = tmp_path / "Sunday_9.9.9_x64-setup.exe"
    stranger.write_bytes(BODY)

    with pytest.raises(UpdateInstallError, match="校验"):
        run_installer(str(stranger))


def test_run_installer_refuses_when_nothing_was_downloaded() -> None:
    with pytest.raises(UpdateInstallError, match="校验"):
        run_installer()


def test_after_verified_handoff_tampered_file_is_rejected(artifact_server, monkeypatch):
    snapshot = _verified_download(artifact_server)
    Path(snapshot["path"]).write_bytes(b"!" * len(BODY))
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *_a, **_k: pytest.fail("tampered installer launched"))

    with pytest.raises(UpdateInstallError, match="发生变化"):
        run_installer()


class FakeSetup:
    """A spawned setup that keeps running outside any job unless told otherwise."""

    def __init__(self, exit_code: int | None = None) -> None:
        self.pid = 4321
        self._exit_code = exit_code
        self.terminated = False
        self.returncode = exit_code
        # 真实的 subprocess.Popen 没有 close()：假对象也不许有，否则"更新器调用了
        # 不存在的 close()"这种 bug 会被这层假实现挡住（曾经就挡住了）。

    def poll(self) -> int | None:
        return self._exit_code

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        self._exit_code = 1
        self.returncode = 1
        return 1


@pytest.fixture(autouse=True)
def fast_launch_confirmation(monkeypatch: pytest.MonkeyPatch):
    """The real wait is 1.5s of proving the setup survived; tests do not need it."""
    monkeypatch.setattr(installer, "LAUNCH_CONFIRM_SECONDS", 0.05)


def _verified_download(url: str) -> dict:
    installer.start_download(url, DIGEST)
    return _wait_for_state("verified")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_run_installer_launches_the_verified_file(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _verified_download(artifact_server)
    spawned: list[dict] = []
    fake = FakeSetup()
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: False)
    monkeypatch.setattr(
        installer.subprocess,
        "Popen",
        lambda argv, **kwargs: (spawned.append({"argv": argv, **kwargs}), fake)[1],
    )

    outcome = run_installer()

    expected_arguments = installer.installer_arguments(
        installer.download_dir() / "install-last.log",
        installer.download_dir() / "install-failure.txt",
    )
    assert spawned == [{
        "argv": [result["path"], *expected_arguments],
        "cwd": str(Path(result["path"]).parent),
        "creationflags": installer.INSTALLER_SPAWN_FLAGS & ~installer.CREATE_BREAKAWAY_FROM_JOB,
        "close_fds": True,
    }]
    # The app must exit: the installer replaces the files this process owns.
    assert outcome["quit"] is True
    assert "退出" in outcome["message"]
    assert run_installer() == outcome  # Repeat clicks reuse the verified live subprocess.
    assert len(spawned) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_the_in_app_install_runs_quietly_and_brings_the_app_back() -> None:
    """What the in-app update promises: no questions, no reboot prompt, app back.

    A silent install skips the [Run] entry that launches Sunday, so the setup is
    told explicitly to start it again — otherwise the update ends with the user
    staring at a closed window. The log travels with it because the app is gone
    while the installer works.
    """
    arguments = installer.installer_arguments(Path("C:/tmp/sunday-update/install-last.log"))

    assert "/SILENT" in arguments
    assert "/NORESTART" in arguments
    assert "/AUTORESTART=1" in arguments
    assert "/LOG=C:\\tmp\\sunday-update\\install-last.log" in arguments or \
        "/LOG=C:/tmp/sunday-update/install-last.log" in arguments


def test_the_launch_names_the_failure_report_it_wants_written() -> None:
    """A refusal has to leave its reason where the app can still read it.

    The setup writes process names, PIDs and files to this path; without it the
    reason only exists in a log nobody looks at.
    """
    arguments = installer.installer_arguments(
        Path("C:/tmp/sunday-update/install-last.log"),
        Path("C:/tmp/sunday-update/install-failure.txt"),
    )

    assert "/FAILREPORT=C:\\tmp\\sunday-update\\install-failure.txt" in arguments or \
        "/FAILREPORT=C:/tmp/sunday-update/install-failure.txt" in arguments


def test_a_cancelled_download_stops_and_leaves_nothing_behind(artifact_server, monkeypatch):
    from lamtools_core import distribution

    started, release = threading.Event(), threading.Event()
    original = distribution.download_file

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(distribution, "download_file", delayed)
    installer.start_download(artifact_server, DIGEST)
    try:
        assert started.wait(3)
        assert installer.cancel_download()["state"] == "downloading"
    finally:
        release.set()
    assert _wait_for_state("cancelled")["path"] == ""

    leftovers = [path for path in installer.download_dir().rglob("*") if path.is_file()]
    assert leftovers == [], f"a cancelled download left {leftovers} behind"


def test_the_worker_reports_a_cancel_as_cancelled_not_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    def cancelled(*_args: object, **_kwargs: object) -> None:
        raise installer.UpdateCancelled("下载已取消")

    monkeypatch.setattr(installer, "download_update", cancelled)

    installer._download_worker("https://example.com/x.exe", "a" * 64, "x.exe")

    assert installer.progress_snapshot()["state"] == "cancelled"


def test_cancelling_when_nothing_runs_is_a_no_op() -> None:
    """A card can be asked to cancel twice; the second ask must not become an error."""
    before = installer.progress_snapshot()

    assert installer.cancel_download() == before
    assert installer._CANCEL.is_set() is False
    assert installer.progress_snapshot()["state"] == "idle"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_run_installer_leaves_the_backend_job_so_the_installer_survives(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The desktop shell's job object kills its members when the app exits.

    Without the breakaway flag the installer would die at exactly the moment the
    app quits to let it work, so the flags are part of the contract, not a detail.
    """
    _verified_download(artifact_server)
    created = []
    def spawn(*args, **kwargs):
        created.append(kwargs["creationflags"])
        return FakeSetup()
    monkeypatch.setattr(installer.subprocess, "Popen", spawn)
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: pid == installer.os.getpid())

    assert run_installer()["quit"] is True
    assert len(created) == 1
    assert created[0] & installer.CREATE_BREAKAWAY_FROM_JOB
    assert created[0] & installer.DETACHED_PROCESS


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_a_setup_still_inside_a_job_is_refused_without_shell_handoff(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An updater tied to the app's job must not trigger app shutdown."""
    _verified_download(artifact_server)
    fake = FakeSetup()
    launched: list[str] = []
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: fake)
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: True)
    monkeypatch.setattr(installer.os, "startfile", lambda path, *a, **k: launched.append(path), raising=False)

    with pytest.raises(UpdateInstallError, match="继续运行"):
        run_installer()
    assert fake.terminated and launched == []
    assert installer._INSTALL_HANDOFF is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_a_setup_that_exits_at_once_keeps_the_app_running(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quitting for an installer that already died leaves no app and no update.

    A blocked executable, a refused command line or a broken artifact all show up
    as an immediate exit code; the app must stay up and say so instead of closing.
    """
    _verified_download(artifact_server)
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: FakeSetup(exit_code=5))
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: False)

    with pytest.raises(UpdateInstallError, match="退出码 5"):
        run_installer()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_the_launch_is_recorded_for_support(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app is gone while the setup works: this file is what is left to read."""
    import json

    result = _verified_download(artifact_server)
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: FakeSetup())
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: False)

    run_installer()

    record = json.loads((installer.download_dir() / "install-launch.json").read_text(encoding="utf-8"))
    assert record["installer"] == result["path"]
    assert record["process_id"] == 4321
    assert record["mode"] == "detached"
    assert record["log"].endswith("install-last.log")
    assert record["failure_report"].endswith("install-failure.txt")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_a_stale_failure_report_is_cleared_before_the_launch(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Yesterday's refusal must not be read as this attempt's verdict."""
    stale = installer.download_dir() / "install-failure.txt"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("old failure", encoding="utf-8")
    _verified_download(artifact_server)
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: FakeSetup())
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: False)

    run_installer()

    assert not stale.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_unconfirmed_launch_failure_does_not_use_shell_or_quit(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure is reported while Sunday stays running; no untracked setup."""
    result = _verified_download(artifact_server)
    launched: list[str] = []

    def refuse(*args, **kwargs):
        raise OSError(13, "permission denied")

    monkeypatch.setattr(installer.subprocess, "Popen", refuse)
    monkeypatch.setattr(installer.os, "startfile", lambda path, *a, **k: launched.append(path), raising=False)

    with pytest.raises(UpdateInstallError, match="permission denied") as caught:
        run_installer()
    assert result["path"] in str(caught.value)
    assert isinstance(caught.value.__cause__, PermissionError)
    assert installer.progress_snapshot()["state"] == "verified"
    assert launched == [] and installer._INSTALL_HANDOFF is None


def test_run_installer_reveals_without_quitting_elsewhere(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only Windows hands the update to something that replaces the running app.

    Elsewhere the verified file is revealed and the app stays up; `quit: False`
    is what keeps the UI from closing a window that has nothing to wait for.
    """
    result = _verified_download(artifact_server)
    revealed: list[Path] = []
    monkeypatch.setattr(installer.sys, "platform", "linux")
    monkeypatch.setattr(installer, "_reveal", lambda directory: revealed.append(directory))

    outcome = run_installer()

    assert revealed == [Path(result["path"]).parent]
    assert outcome["quit"] is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_an_installer_that_exited_at_once_reports_its_exit_code(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """user:“有用户提到「更新器那个 Popen.close()的bug」，查一下是否存在，修掉”+

    真实对象上根本没有 ``Popen.close()``。旧代码在"安装程序已经退出"时调用它，
    抛出的 AttributeError 会把"退出码 N"这条真正的报错顶掉。这里让一个真的、已经
    退出的 Popen 走完整条交接路径：必须看到退出码，而不是属性错误。
    """
    import subprocess

    _verified_download(artifact_server)
    exited = subprocess.Popen(
        [sys.executable, "-c", "raise SystemExit(5)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        exited.wait(timeout=120)
        assert not hasattr(exited, "close"), "Popen 没有 close()，这条断言是那个 bug 的根"
        monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: exited)
        monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: False)

        with pytest.raises(UpdateInstallError, match="退出码 5"):
            run_installer()
    finally:
        if exited.poll() is None:
            exited.kill()
            exited.wait(timeout=30)


def test_the_operations_are_registered() -> None:
    from lamtools_core.update.operations import build_update_operation_catalog

    catalog = build_update_operation_catalog()

    assert {"update.check", "update.download", "update.install"} <= set(catalog.list())


def test_internal_build_refuses_in_app_install(monkeypatch: pytest.MonkeyPatch) -> None:
    """user:“加”+(内部测试版只走 update-constant.ps1，应用内安装会被拒绝。)"""
    from lamtools_core.update import operations

    monkeypatch.setattr(operations, "is_prerelease_build", lambda: True)
    monkeypatch.setattr(operations, "prerelease_update_allowed", lambda: False)
    catalog = operations.build_update_operation_catalog()

    result = asyncio.run(catalog.execute("update.install", {}))

    assert result.payload["ok"] is False
    assert "update-constant.ps1" in result.payload["error"]


def test_update_download_refuses_when_the_manifest_has_no_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    from lamtools_core.update import operations

    monkeypatch.setattr(
        operations,
        "check_update",
        lambda: {"status": "update_available", "download_url": "https://example.com/x.exe"},
    )
    catalog = operations.build_update_operation_catalog()

    offer = asyncio.run(catalog.execute("update.check", {}))
    assert "offer_id" not in offer.payload
    result = asyncio.run(catalog.execute("update.download", {}))
    assert result.payload == {"ok": False, "reason": "offer_expired"}


def test_update_download_hands_back_the_running_transfer(monkeypatch: pytest.MonkeyPatch) -> None:
    """user:“再次点更新键后的卡片继承进度”+(已经在下载时直接把当前进度交回去)。

    重新点一次“更新”不能变成第二条传输，也不该为了拿地址和摘要再把清单读一遍：
    那一步要走网络，慢的时候“继承进度”会先卡住，清单暂时取不到时还会把正在跑的
    下载报成失败。
    """
    from lamtools_core.update import operations

    installer._set_progress(state="downloading", received=10, total=100, message="")
    checked: list[int] = []
    monkeypatch.setattr(operations, "check_update", lambda: checked.append(1) or {})

    catalog = operations.build_update_operation_catalog()
    result = asyncio.run(catalog.execute("update.download", {}))

    assert result.payload["ok"] is True
    assert result.payload["state"] == "downloading"
    assert result.payload["received"] == 10
    assert checked == [], "清单不该被再读一遍"


def _wait_for_state(expected: str, timeout_seconds: float = 15.0) -> dict:
    import time

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        snapshot = installer.progress_snapshot()
        if snapshot["state"] == expected:
            return snapshot
        if snapshot["state"] == "failed":
            raise AssertionError(f"download failed: {snapshot['error']}")
        time.sleep(0.02)
    raise AssertionError(f"download never reached {expected}: {installer.progress_snapshot()}")


def test_update_download_starts_and_reports_progress(
    monkeypatch: pytest.MonkeyPatch, artifact_server: str
) -> None:
    from lamtools_core.update import operations

    monkeypatch.setattr(
        operations,
        "check_update",
        lambda: {
            "status": "update_available",
            "latest_version": "9.9.9",
            "download_url": artifact_server,
            "sha256": DIGEST,
        },
    )
    catalog = operations.build_update_operation_catalog()

    prechecked = asyncio.run(catalog.execute("update.check", {}))
    # Publish a different offer after the first panel renders one. Its
    # explicit acceptance must still start the original verified source.
    monkeypatch.setattr(operations, "check_update", lambda: {
        "status": "update_available", "latest_version": "9.9.10",
        "download_url": "https://never-used.invalid/new.exe", "sha256": "1" * 64,
    })
    other = asyncio.run(catalog.execute("update.check", {}))
    assert prechecked.payload["offer_id"] != other.payload["offer_id"]
    # Caller metadata is deliberately forged; the ID only selects host state.
    started = asyncio.run(catalog.execute("update.download", {
        "offer_id": prechecked.payload["offer_id"],
        "url": "https://never-used.invalid/forged.exe", "sha256": "0" * 64,
        "file_name": "forged.exe",
    }))

    # The request returns at once: a long download must not hold the UI's call open.
    assert started.payload["ok"] is True
    assert started.payload["state"] == "downloading"

    verified = _wait_for_state("verified")
    assert started.payload["version"] == "9.9.9"
    assert verified["sha256"] == DIGEST
    assert Path(verified["path"]).read_bytes() == BODY

    status = asyncio.run(catalog.execute("update.status", {}))
    assert status.payload["state"] == "verified"
    assert "校验" in status.payload["message"]


def test_a_second_start_watches_instead_of_downloading_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reopening the panel while a download runs must not start another one."""
    started = threading.Event()
    release = threading.Event()
    calls: list[str] = []

    def fake_worker(url: str, sha256: str, file_name: str, fallback_url: str = "") -> None:  # noqa: ARG001
        calls.append(url)
        started.set()
        release.wait(timeout=5)

    monkeypatch.setattr(installer, "_download_worker", fake_worker)
    try:
        installer.start_download("https://example.com/a.exe", DIGEST)
        assert started.wait(timeout=5)
        again = installer.start_download("https://example.com/a.exe", DIGEST)
        assert again["state"] == "downloading"
        assert calls == ["https://example.com/a.exe"], "only one worker may run"
    finally:
        release.set()


def test_update_install_requires_a_verified_download(monkeypatch: pytest.MonkeyPatch) -> None:
    from lamtools_core.update import operations

    # This case is about the verified-download guard, not the internal-build
    # guard; pin a release build so the latter does not answer first.
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)
    catalog = operations.build_update_operation_catalog()

    refused = asyncio.run(catalog.execute("update.install", {}))

    assert refused.payload["ok"] is False
    assert "校验" in refused.payload["error"]


def test_expired_update_offer_does_not_start_or_fetch_new_manifest(monkeypatch):
    from lamtools_core.update import operations
    now = [5.0]
    monkeypatch.setattr(operations, "monotonic", lambda: now[0])
    monkeypatch.setattr(operations, "check_update", lambda: {
        "status": "update_available", "latest_version": "9.9.9",
        "sha256": DIGEST, "download_url": "https://never-used.invalid/fixture.exe",
    })
    catalog = operations.build_update_operation_catalog()
    offer = asyncio.run(catalog.execute("update.check", {}))
    now[0] += 15 * 60
    def unexpected(*args, **kwargs):
        pytest.fail("stale offer must not fetch or start anything")
    monkeypatch.setattr(operations, "check_update", unexpected)
    monkeypatch.setattr(operations, "start_download", unexpected)
    result = asyncio.run(catalog.execute("update.download", {"offer_id": offer.payload["offer_id"]}))
    assert result.payload == {"ok": False, "reason": "offer_expired"}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
def test_windows_install_retries_reuse_the_confirmed_setup_until_it_exits(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    setup = tmp_path / "setup.exe"
    setup.write_bytes(BODY)
    installer._set_progress(state="verified", path=str(setup), sha256=DIGEST)
    launches = []
    def launch(*args, **kwargs):
        process = FakeSetup()
        launches.append(process)
        return process

    monkeypatch.setattr(installer.subprocess, "Popen", launch)
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda _: False)
    assert run_installer(str(setup))["quit"] is True
    # The shell is still open after a failed quit; parallel retries must not
    # launch a second setup or clobber the original launch record.
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert all(x["quit"] for x in workers.map(run_installer, [str(setup), str(setup)]))
    assert len(launches) == 1

    other = tmp_path / "next.exe"
    other.write_bytes(BODY)
    installer._set_progress(state="verified", path=str(other), sha256=DIGEST)
    with pytest.raises(UpdateInstallError, match="另一个更新安装程序正在运行"):
        run_installer(str(other))
    assert len(launches) == 1
    launches[0]._exit_code = 1
    assert run_installer(str(other))["quit"] is True
    assert len(launches) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
@pytest.mark.parametrize("membership", [True, None])
def test_unconfirmed_setup_keeps_sunday_running(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch, membership: bool | None,
) -> None:
    # user:“不确定，这里你检修了吗？”+(没有确认安装器能独立运行时，安装请求不得让 Sunday 退出。)
    from lamtools_core.update import operations

    # Exercise the stable user flow; prerelease policy is covered separately.
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)

    _verified_download(artifact_server)
    fake = FakeSetup()
    launched: list[str] = []
    monkeypatch.setattr(installer.subprocess, "Popen", lambda *a, **k: fake)
    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: membership)
    monkeypatch.setattr(installer.os, "startfile", lambda path, *a, **k: launched.append(path), raising=False)

    result = asyncio.run(operations.build_update_operation_catalog().execute("update.install", {}))
    assert result.payload["ok"] is False
    assert result.payload.get("quit") is not True
    assert "安装程序" in result.payload["error"]
    assert fake.terminated
    assert not launched


@pytest.mark.skipif(sys.platform != "win32", reason="Windows is the platform with a single installer step")
@pytest.mark.parametrize("host_in_job", [False, True])
def test_install_handoff_uses_only_a_confirmed_process(
    artifact_server: str, monkeypatch: pytest.MonkeyPatch, host_in_job: bool,
) -> None:
    from lamtools_core.update import operations

    # Exercise the stable user flow; prerelease policy is covered separately.
    monkeypatch.setattr(operations, "is_prerelease_build", lambda: False)

    result = _verified_download(artifact_server)
    flags: list[int] = []

    def start(argv, *, creationflags, **kwargs):
        assert argv[0] == result["path"]
        flags.append(creationflags)
        if creationflags & installer.CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(13, "permission denied")
        return FakeSetup()

    monkeypatch.setattr(installer, "_process_is_in_a_job", lambda pid: host_in_job and pid == installer.os.getpid())
    monkeypatch.setattr(installer.subprocess, "Popen", start)
    outcome = asyncio.run(operations.build_update_operation_catalog().execute("update.install", {})).payload

    assert len(flags) == 1
    assert bool(flags[0] & installer.CREATE_BREAKAWAY_FROM_JOB) is host_in_job
    assert outcome["ok"] is (not host_in_job)
    assert bool(outcome.get("quit")) is (not host_in_job)
