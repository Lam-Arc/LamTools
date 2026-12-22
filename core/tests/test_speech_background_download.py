"""Exercise response bytes plus job status, without a voice model or device."""
from __future__ import annotations

import asyncio
from hashlib import sha256

import httpx
import pytest

from lamtools_core.local_models import dictation, reading, speech_download as download
from lamtools_voice import sunday_trained_voice as trained


DATA = b"0123456789abcdef"
SHA = sha256(DATA).hexdigest()
URL = "https://example.test/model"


class Torn(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield DATA[:8]
        raise httpx.ReadError("lost network")


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def get(transport, path, report=lambda n: None):
    async with transport as session:
        await download.fetch_pinned(session, URL, path, len(DATA), SHA,
                                    lambda url: url.host == "example.test", report, chunk_size=4)


@pytest.mark.asyncio
async def test_interrupted_task_is_resumed_after_reopen(tmp_path):
    path = download.partial_file(tmp_path, SHA, len(DATA))
    failed_ranges = []

    def failing(req):
        failed_ranges.append(req.headers.get("Range"))
        return httpx.Response(200, stream=Torn()) if len(failed_ranges) == 1 else httpx.Response(503)

    with pytest.raises(ValueError, match="network"):
        await get(client(failing), path)
    assert path.read_bytes() == DATA[:8]
    assert failed_ranges == [None, "bytes=8-", "bytes=8-"]

    completed_ranges = []
    progress = []

    def recovered(req):
        completed_ranges.append(req.headers.get("Range"))
        return httpx.Response(206, headers={"Content-Range": "bytes 8-15/16"}, content=DATA[8:])

    await get(client(recovered), path, progress.append)
    assert completed_ranges == ["bytes=8-"] and progress[0] == 8 and progress[-1] == len(DATA)
    assert path.read_bytes() == DATA


@pytest.mark.asyncio
async def test_server_without_range_restarts_instead_of_appending(tmp_path):
    path = download.partial_file(tmp_path, SHA, len(DATA))
    path.write_bytes(b"junk")
    seen = []

    def whole(req):
        seen.append(req.headers.get("Range"))
        return httpx.Response(200, content=DATA)

    await get(client(whole), path)
    assert seen == ["bytes=4-"] and path.read_bytes() == DATA


@pytest.mark.asyncio
async def test_reject_wrong_total_and_restore_corrupt_partial(tmp_path):
    path = download.partial_file(tmp_path, SHA, len(DATA))
    assert path != download.partial_file(tmp_path, "0" * 64, len(DATA))
    path.write_bytes(b"bad-data")
    with pytest.raises(ValueError, match="integrity"):
        await get(client(lambda _: httpx.Response(
            206, headers={"Content-Range": "bytes 8-15/32"}, content=DATA[8:])), path)
    assert path.read_bytes() == b"bad-data"
    seen = []

    def valid(req):
        seen.append(req.headers.get("Range"))
        if req.headers.get("Range"):
            return httpx.Response(206, headers={"Content-Range": "bytes 8-15/16"}, content=DATA[8:])
        return httpx.Response(200, content=DATA)

    await get(client(valid), path)
    assert seen == ["bytes=8-", None] and path.read_bytes() == DATA


@pytest.mark.asyncio
async def test_wrong_full_digest_cannot_leave_installable_file(tmp_path):
    path = download.partial_file(tmp_path, SHA, len(DATA))
    with pytest.raises(ValueError, match="integrity"):
        await get(client(lambda _: httpx.Response(200, content=b"X" * len(DATA))), path)
    assert not path.exists()


@pytest.mark.asyncio
async def test_dictation_reopens_same_detached_job(tmp_path, monkeypatch):
    service = dictation.Dictation(tmp_path)
    monkeypatch.setattr(dictation, "supported", lambda: True)
    leave, started = asyncio.Event(), asyncio.Event()
    calls = []

    async def install(root, pack, report, *, transfer):
        calls.append(pack)
        started.set()
        report("download", 17)
        transfer(17_010, 100_000)
        await leave.wait()

    monkeypatch.setattr(dictation.assets, "install", install)
    try:
        result = await service.action({"kind": "install", "pack": "mixed"})
        assert result["busy"]
        await asyncio.wait_for(started.wait(), timeout=1)
        task = service.installing
        # A new caller reads status then clicks the download button again.
        assert (await service.action({"kind": "status"}))["progress"] == 17
        assert (await service.action({"kind": "install", "pack": "mixed"}))["progress"] == 17
        snapshot = await service.action({"kind": "status"})
        assert (snapshot["downloadReceivedBytes"], snapshot["downloadTotalBytes"]) == (17_010, 100_000)
        assert service.installing is task and calls == ["mixed"]
    finally:
        leave.set()
        if service.installing:
            await asyncio.wait_for(service.installing, timeout=1)
        await service.close()


@pytest.mark.asyncio
async def test_overlapping_reading_buttons_do_not_start_two_jobs(tmp_path, monkeypatch):
    service = reading.Reader(tmp_path)
    leave, entered = asyncio.Event(), asyncio.Event()
    requests = []

    monkeypatch.setattr(service.workshop, "trained_status", lambda _: {"available": True})
    monkeypatch.setattr(service.workshop, "trained_catalog", lambda **_: {trained.VOICE_ID: {"ready": False}})
    monkeypatch.setattr(service.studio, "status", lambda: {"ready": False, "bytes": len(DATA)})

    async def install(progress, voice_id, *, transfer):
        requests.append(voice_id)
        progress("model", 21)
        transfer(21_500, 100_000)
        entered.set()
        await leave.wait()

    monkeypatch.setattr(service.workshop, "install_trained", install)
    payload = {"kind": "install", "pack": trained.VOICE_ID}
    try:
        a, b = await asyncio.gather(service.action(payload), service.action(payload))
        assert a["busy"] and b["busy"]
        await asyncio.wait_for(entered.wait(), timeout=1)
        assert (await service.action({"kind": "status"}))["progress"] == 21
        snapshot = await service.action({"kind": "status"})
        assert (snapshot["downloadReceivedBytes"], snapshot["downloadTotalBytes"]) == (21_500, 100_000)
        assert requests == [trained.VOICE_ID]
    finally:
        leave.set()
        if service._job:
            await asyncio.wait_for(service._job, timeout=1)
        await service.close()
