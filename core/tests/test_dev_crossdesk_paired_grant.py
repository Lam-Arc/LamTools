"""Source-only, per-launch CrossDesk grants never mutate the real store."""
import hashlib
import json
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from lamtools_core.app import native_media_windows as windows
from lamtools_core.app.native_remote_desktop import create_router

A, B, C = "a" * 64, "b" * 64, "c" * 64
DEV = "SUNDAY_DEV_REMOTE_PAIR_STAMP"


def _store(file: Path, *, revoked=False, duplicate=False, enabled=False):
    def row(peer):
        return dict(id=peer, added_at=42, remote_control=enabled, remote_clipboard=False)

    raw = json.dumps(dict(devices=[row(A), row(A if duplicate else B)],
                          revoked=[dict(id=A)] if revoked else [])).encode()
    file.write_bytes(raw)
    return hashlib.sha256(A.encode() + b"\0" + raw).hexdigest()


@pytest.fixture
def paired(tmp_path, monkeypatch):
    file = tmp_path / "p2p-trust.json"
    monkeypatch.setenv(DEV, _store(file))
    monkeypatch.setenv("SUNDAY_NATIVE_MEDIA_TRUST_DIR", str(tmp_path))
    monkeypatch.setenv("SUNDAY_REMOTE_BACKEND", "crossdesk-original")
    monkeypatch.setenv("LAMTOOLS_DEV_BACKEND_PORT", "18830")
    monkeypatch.setattr(windows.sys, "platform", "win32")
    return file


def test_paired_dev_one_peer_only_through_real_router(paired):
    # user:“先通了再说”+(已指定的开发设备能走原始链路，不放开其他配对和剪贴板)。
    before = paired.read_bytes()
    host = windows.configured_host(minirtc=True)
    assert host and not host.clipboard.authorize(A)
    assert not windows._capability_reader(paired)(A)
    retired = []

    class Authority:
        def retire(self, peer, session):
            retired.append(peer)
            return True

    app = FastAPI()
    app.include_router(create_router("in-process-proof", supported=lambda: True,
                                     video_host=host, crossdesk_pairing=Authority()))
    with TestClient(app, client=("127.0.0.1", 40123)) as client:
        def request(peer, proof="in-process-proof", state=False):
            return client.request("GET" if state else "POST", "/native-remote-desktop/" +
                                  ("state" if state else "request"),
                                  headers={"X-Sunday-Remote-Bridge": proof, "X-Sunday-Remote-Peer": peer})
        for peer in (B, C):
            assert request(peer).status_code == 403
        assert request(A, proof="wrong").status_code == 403
        actual = request(A)
        assert actual.status_code == 200 and actual.json()["engine"] == "crossdesk"
        assert paired.read_bytes() == before
        _store(paired, revoked=True)
        assert request(A, state=True).json()["state"] == "ended"
        assert retired == [A]
        assert request(A).status_code == 403


@pytest.mark.parametrize("case", ["frozen", "wrong_backend", "no_dev", "no_grant", "forged",
                                  "revoked", "duplicate", "stale", "invalid_file"])
def test_dev_grant_is_not_a_default_or_packaged_grant(paired, monkeypatch, case):
    if case == "frozen":
        monkeypatch.setattr(windows.sys, "frozen", True, raising=False)
    elif case == "wrong_backend":
        monkeypatch.setenv("SUNDAY_REMOTE_BACKEND", "minirtc")
    elif case == "no_dev":
        monkeypatch.delenv("LAMTOOLS_DEV_BACKEND_PORT")
    elif case == "no_grant":
        monkeypatch.delenv(DEV)
    elif case == "forged":
        monkeypatch.setenv(DEV, "anything")
    elif case in ("revoked", "duplicate"):
        monkeypatch.setenv(DEV, _store(paired, **{case: True}))
    elif case == "stale":
        paired.write_bytes(paired.read_bytes().replace(b"42", b"43"))
    elif case == "invalid_file":
        paired.write_bytes(b"no")
    host = windows.configured_host(minirtc=True)
    assert host and not host.authorize_control(A)
    _store(paired, enabled=True)
    assert host.authorize_control(A)
    assert not host.clipboard.authorize(A)


def test_grant_consumed_once_and_expires_on_identical_store_replacement(paired):
    previous = paired.stat()
    before = paired.read_bytes()
    first = windows.configured_host(minirtc=True)
    assert first and first.authorize_control(A)
    assert DEV not in os.environ
    next_host = windows.configured_host(minirtc=True)
    assert next_host and not next_host.authorize_control(A)
    _store(paired, revoked=True)
    assert not first.authorize_control(A)
    paired.write_bytes(before)
    os.utime(paired, ns=(previous.st_atime_ns, previous.st_mtime_ns + 2_000_000_000))
    assert not first.authorize_control(A)
