"""Resume the Windows installer against a fixture. No real updater is started."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import sys
import threading

import pytest

from lamtools_core.update import installer


NAME = "Sunday_0.4.2_x64-setup.exe"
VERSION = "0.4.2"
BODY = b"fixture installer" * 20_000
SIZE = len(BODY)
DIGEST = hashlib.sha256(BODY).hexdigest()


@pytest.fixture
def origin(monkeypatch, tmp_path):
    if sys.platform != "win32":
        pytest.skip("Windows update lock")
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    requests = []
    modes = []
    installer._CANCEL.clear()
    class Source(BaseHTTPRequestHandler):
        def do_GET(self):
            value = self.headers.get("Range")
            requests.append(value)
            offset = int(value.split("=", 1)[1][:-1]) if value else 0
            mode = modes.pop(0) if modes else "valid"
            if mode == "disconnect":
                self.close_connection = True
                return
            result = BODY[offset:]
            if mode == "ignore":
                offset, result = 0, BODY
            self.send_response(206 if offset else 200)
            if offset:
                end = SIZE - 2 if mode == "wrong-range" else SIZE - 1
                self.send_header("Content-Range", f"bytes {offset}-{end}/{SIZE}")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            if mode == "cut":
                self.wfile.write(result[:131072])
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
                self.close_connection = True
            elif mode == "wrong-range":
                return
            else:
                self.wfile.write(result)
        def log_message(self, *args):
            pass
    with ThreadingHTTPServer(("127.0.0.1", 0), Source) as server:
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests, modes, tmp_path
        finally:
            server.shutdown()
            installer._CANCEL.clear()


def request(url, version=VERSION, digest=DIGEST):
    name = f"Sunday_{version}_x64-setup.exe"
    return installer.download_update(f"{url}/{name}", digest, expected_size=SIZE, target_version=version)


def partial(tmp_path, version=VERSION, digest=DIGEST):
    return tmp_path / digest / f".Sunday_{version}_x64-setup.exe.{SIZE}.part"


def test_disconnect_retains_prefix_and_next_click_resumes(origin):
    url, seen, modes, directory = origin
    modes[:] = ["cut", "disconnect"]
    with pytest.raises(installer.UpdateInstallError, match="保留进度"):
        request(url)
    cached = partial(directory)
    assert cached.read_bytes() == BODY[:131072]
    assert not (cached.parent / NAME).exists()
    result = request(url)
    assert seen == [None, "bytes=131072-", "bytes=131072-"]
    assert result["bytes"] == SIZE and result["sha256"] == DIGEST
    assert (cached.parent / NAME).read_bytes() == BODY and not cached.exists()
    assert request(url) == result  # Reverify the already complete final bytes.
    assert len(seen) == 3


@pytest.mark.parametrize("mode,expected_ranges", [
    ("ignore", ["bytes=1234-"]),
    ("wrong-range", ["bytes=1234-", None]),
])
def test_restarts_safely_when_range_is_ignored_or_wrong(origin, mode, expected_ranges):
    url, seen, modes, directory = origin
    cached = partial(directory)
    cached.parent.mkdir()
    cached.write_bytes(BODY[:1234])
    modes.append(mode)
    assert request(url)["sha256"] == DIGEST
    assert seen == expected_ranges
    assert (cached.parent / NAME).read_bytes() == BODY


def test_other_versions_and_digests_never_share_prefix(origin):
    url, seen, modes, directory = origin
    foreign = [partial(directory, "0.4.1"), partial(directory, digest="a" * 64)]
    for candidate in foreign:
        candidate.parent.mkdir(exist_ok=True)
        candidate.write_bytes(b"do not reuse")
    assert request(url)["sha256"] == DIGEST
    assert seen == [None]
    assert all(item.read_bytes() == b"do not reuse" for item in foreign)


def test_wrong_digest_cannot_publish_or_install_fixture(origin):
    url, seen, modes, directory = origin
    incorrect = "0" * 64
    with pytest.raises(installer.UpdateInstallError, match="摘要不一致"):
        request(url, digest=incorrect)
    assert not (directory / incorrect / NAME).exists()
    assert not partial(directory, digest=incorrect).exists()


def test_another_core_cannot_write_the_same_partial(origin):
    url, seen, modes, directory = origin
    file = partial(directory)
    file.parent.mkdir()
    with installer._exclusive_partial(file):
        with pytest.raises(installer.UpdateInstallError, match="另一个 Sunday"):
            request(url)
    assert seen == []


def test_rpc_repeated_click_joins_one_daemon_transfer(origin, monkeypatch):
    import asyncio
    from lamtools_core.update import operations

    url, seen, modes, directory = origin
    started, release = threading.Event(), threading.Event()
    original = installer.download_update

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(installer, "download_update", delayed)
    monkeypatch.setattr(installer, "_PROGRESS", {**installer.progress_snapshot(), "state": "idle"})
    manifest_reads = []
    def manifest():
        manifest_reads.append(True)
        return {"status": "update_available", "sha256": DIGEST, "download_url": f"{url}/{NAME}",
                "size": SIZE, "file_name": NAME, "latest_version": VERSION}
    monkeypatch.setattr(operations, "check_update", manifest)
    catalog = operations.build_update_operation_catalog()

    async def run():
        try:
            # Check once just as the production settings/downloads UI does. Only
            # the offer displayed to the user may start a new transfer.
            not_offered = await catalog.execute("update.download", {})
            assert not_offered.payload == {"ok": False, "reason": "offer_expired"}
            assert manifest_reads == [] and seen == []
            offer = await catalog.execute("update.check", {})
            assert offer.payload["latest_version"] == VERSION and offer.payload["sha256"] == DIGEST
            first = await catalog.execute("update.download", {"offer_id": offer.payload["offer_id"]})
            assert first.payload["state"] == "downloading" and first.payload["version"] == VERSION
            assert await asyncio.to_thread(started.wait, 2)
            second = await catalog.execute("update.download", {})
            assert second.payload["state"] == "downloading"
            adopted = await catalog.execute("update.status", {})
            assert adopted.payload["version"] == VERSION and len(manifest_reads) == 1
            assert seen == []
        finally:
            release.set()
        for _ in range(100):
            status = await catalog.execute("update.status", {})
            if status.payload["state"] == "verified":
                assert seen == [None] and (directory / DIGEST / NAME).read_bytes() == BODY
                return
            await asyncio.sleep(.03)
        pytest.fail("background transfer did not complete")

    asyncio.run(run())
