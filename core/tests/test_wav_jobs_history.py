import pytest


@pytest.mark.parametrize("bad_record", ["[]", "null", "42", '"broken"', "{"])
def test_wav_history_malformed_record_does_not_block_startup(tmp_path, bad_record):
    import json
    from lamtools_core.local_models.wav_jobs import WavJobs

    async def desktop(_):
        raise AssertionError("restart must not generate audio")

    (tmp_path / "bad.json").write_text(bad_record)
    (tmp_path / "valid.json").write_text(json.dumps({"id": "valid", "status": "complete"}))
    jobs = WavJobs(desktop, history=tmp_path)
    assert [row["id"] for row in jobs.list()] == ["valid"]
    assert (tmp_path / "bad.json").read_text() == bad_record


def test_wav_history_only_writes_interrupted_jobs(tmp_path, monkeypatch):
    import json
    from lamtools_core.local_models import wav_jobs

    async def desktop(_):
        raise AssertionError("restart must not generate audio")

    for id_, status in (("finished", "complete"), ("failed", "failed"),
                        ("queued", "queued"), ("running", "running")):
        (tmp_path / (id_ + ".json")).write_text(json.dumps({"id": id_, "status": status}))
    written = []
    original = wav_jobs.atomic_write_text

    def write(path, value):
        written.append(path.stem)
        original(path, value)

    monkeypatch.setattr(wav_jobs, "atomic_write_text", write)
    jobs = wav_jobs.WavJobs(desktop, history=tmp_path)
    assert set(written) == {"queued", "running"}
    assert len(written) == 2
    assert jobs.get("finished")["status"] == "complete"
    assert jobs.get("failed")["status"] == "failed"
    assert jobs.get("queued")["status"] == "interrupted"
    assert jobs.get("running")["status"] == "interrupted"
    written.clear()
    restarted = wav_jobs.WavJobs(desktop, history=tmp_path)
    assert written == []
    assert {r["id"] for r in restarted.list()} == {"finished", "failed", "queued", "running"}


def test_wav_export_normalized_destination_reserved(tmp_path):
    import asyncio
    from lamtools_core.local_models.wav_jobs import WavJobs, WavRequest

    async def exercise():
        async def desktop(_):
            raise AssertionError("queued job should not run")
        jobs = WavJobs(desktop)
        sub = tmp_path / "sub"
        sub.mkdir()
        request = dict(text="Test", voice="test")
        first = jobs.submit(WavRequest(path=str(tmp_path / "out.wav"), **request))
        try:
            with pytest.raises(FileExistsError):
                jobs.submit(WavRequest(path=str(sub / ".." / "out.wav"), **request))
        finally:
            await jobs.close()
        assert jobs.get(first["id"])["status"] == "cancelled"

    asyncio.run(exercise())


def test_wav_shutdown_does_not_start_queued_synthesis(tmp_path):
    import asyncio
    from lamtools_core.local_models.wav_jobs import WavJobs, WavRequest

    async def exercise():
        starts = []
        active = asyncio.Event()

        async def desktop(body):
            req = body["request"]
            if req["kind"] == "export_start":
                starts.append(req["id"])
                active.set()
                return {"busy": False, "total": 1}
            if req["kind"] == "next":
                await asyncio.Event().wait()
            if req["kind"] == "stop":
                await asyncio.sleep(0)
                return {"busy": False}
            raise AssertionError(req)

        jobs = WavJobs(desktop, history=tmp_path / "history")
        first = jobs.submit(WavRequest(text="First", voice="test", path=str(tmp_path / "first.wav")))
        await asyncio.wait_for(active.wait(), 2)
        queued = [jobs.submit(WavRequest(text="Queued", voice="test", path=str(tmp_path / f"queued-{i}.wav"))) for i in range(3)]
        await asyncio.sleep(0)
        await asyncio.wait_for(jobs.close(), 2)
        assert starts == [first["id"]]
        assert all(jobs.get(row["id"])["status"] == "cancelled" for row in [first, *queued])
        assert not list(tmp_path.glob("*.wav"))
        assert not list(tmp_path.glob("*.partial"))
        assert not jobs.tasks
        with pytest.raises(ValueError, match="shutting down"):
            jobs.submit(WavRequest(text="Late", voice="test", path=str(tmp_path / "late.wav")))
        await jobs.close()
        restored = WavJobs(desktop, history=tmp_path / "history")
        assert all(row["status"] == "cancelled" for row in restored.list())

    asyncio.run(exercise())

@pytest.mark.parametrize("second_action", ["cancel", "disconnect", "close"])
def test_wav_cancellation_does_not_interrupt_reader_cleanup(tmp_path, second_action):
    import asyncio
    import json
    from lamtools_core.local_models.wav_jobs import WavJobs, WavRequest

    async def exercise():
        active = asyncio.Event()
        stopping = asyncio.Event()
        release = asyncio.Event()
        stopped = []
        async def desktop(body):
            req = body["request"]
            if req["kind"] == "export_start":
                active.set()
                return {"busy": False, "total": 1}
            if req["kind"] == "next":
                await asyncio.Future()
            if req["kind"] == "stop":
                stopping.set()
                await release.wait()
                stopped.append(req["id"])
                return {"busy": False}
            raise AssertionError(req)

        history = tmp_path / "history"
        jobs = WavJobs(desktop, history=history)
        row = jobs.submit(WavRequest(text="Test", voice="test", path=str(tmp_path / "out.wav")))
        await asyncio.wait_for(active.wait(), 2)
        first = asyncio.create_task(jobs.cancel(row["id"]))
        await asyncio.wait_for(stopping.wait(), 2)
        if second_action == "disconnect":
            first.cancel()
            second = first
        elif second_action == "close":
            second = asyncio.create_task(jobs.close())
        else:
            second = asyncio.create_task(jobs.cancel(row["id"]))
        try:
            await asyncio.sleep(.02)
            release.set()
            await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True), 2)
            assert stopped == [row["id"]]
            assert not jobs.tasks
            assert jobs.get(row["id"])["status"] == "cancelled"
            assert json.loads((history / (row["id"] + ".json")).read_text())["status"] == "cancelled"
            assert not list(tmp_path.glob("*.partial"))
        finally:
            release.set()
            await jobs.close()

    asyncio.run(exercise())

def test_wav_cancel_racing_success_preserves_completed_audio_and_cleanup(tmp_path):
    import asyncio
    import wave
    from lamtools_core.local_models.wav_jobs import WavJobs, WavRequest

    async def exercise():
        stopping = asyncio.Event()
        release = asyncio.Event()
        stopped = []
        async def desktop(body):
            req = body["request"]
            if req["kind"] == "export_start":
                return {"busy": False, "total": 1}
            if req["kind"] == "next":
                return {"busy": False, "sampleRate": 24000, "pcm": "AQACAA==", "finished": True}
            if req["kind"] == "stop":
                stopping.set()
                await release.wait()
                stopped.append(req["id"])
                return {"busy": False}
            raise AssertionError(req)

        jobs = WavJobs(desktop)
        path = tmp_path / "out.wav"
        row = jobs.submit(WavRequest(text="Test", voice="test", path=str(path)))
        await asyncio.wait_for(stopping.wait(), 2)
        cancellation = asyncio.create_task(jobs.cancel(row["id"]))
        await asyncio.sleep(.02)
        release.set()
        try:
            result = await asyncio.wait_for(cancellation, 2)
            assert result["status"] == "complete"
            assert stopped == [row["id"]]
            with wave.open(str(path), "rb") as wav:
                assert wav.getframerate() == 24000
                assert wav.readframes(2) == b"\x01\x00\x02\x00"
        finally:
            release.set()
            await jobs.close()

    asyncio.run(exercise())
