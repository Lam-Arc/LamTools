"""User: “TTS 现在先不用继续推进情感，做流式 TTS”: input and PCM overlap."""
import asyncio

import pytest

from lamtools_core.local_models import studio_assets
from lamtools_core.local_models.reading import Reader


ID = "b" * 32


def request(kind, **kwargs):
    return {"kind": kind, "id": ID, **kwargs}


@pytest.mark.asyncio
async def test_reader_streams_pcm_before_the_final_text_is_known(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    rendered = []
    first_packets = iter([(b"\x10\x20", False), (b"\x30\x40", True)])

    def render(_session, clause):
        rendered.append(clause.text)
        if "第一句" in clause.text:
            return next(first_packets)
        return b"\x50\x60", True

    monkeypatch.setattr(reader.studio, "render", render)
    try:
        result = await reader.action(request("stream_start", voice="star", style="auto", rate=1))
        assert result == {"busy": False, "total": 0}
        assert (await reader.action(request("next", seq=0)))["waiting"]
        await reader.action(request("stream_append", seq=0, text="第一句已经能够朗读。"))

        first = await reader.action(request("next", seq=0))
        assert first["pcm"] and first["continues"]
        assert rendered == ["第一句已经能够朗读。"]
        assert reader.session and reader.session.source_open

        second = await reader.action(request("next", seq=1))
        assert second["pcm"] and not second["continues"]
        assert (await reader.action(request("next", seq=2)))["waiting"]
        assert (await reader.action(request("next", seq=2)))["waiting"], "waiting must not advance the cursor"

        assert (await reader.action(request("stream_append", seq=0, text="不能重复。")))["issue"] == "stale"
        assert (await reader.action(request("stream_append", seq=2, text="不能跳步。")))["issue"] == "stale"
        assert (await reader.action(request("stream_append", seq=1, text="这里是后续。")))["total"] == 2
        assert (await reader.action(request("stream_finish")))["total"] == 2
        assert (await reader.action(request("stream_append", seq=2, text="已经结束。")))["issue"] == "stale"
        last = await reader.action(request("next", seq=2))
        assert last["pcm"] and last["finished"]
        assert rendered == ["第一句已经能够朗读。", "第一句已经能够朗读。", "这里是后续。"]
        assert reader.session is None
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_reader_rejects_unsafe_input_and_finishes_an_empty_stream(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    try:
        await reader.action(request("stream_start", voice="star", style="auto", rate=1))
        for invalid in ("a" * 32769, "\ud800", {"bad": True}):
            assert (await reader.action(request("stream_append", seq=0, text=invalid)))["issue"] == "invalid"
        await reader.action(request("stream_finish"))
        result = await reader.action(request("next", seq=0))
        assert result["finished"] and "pcm" not in result
        assert reader.session is None
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_stop_rejects_late_appends_and_suppresses_an_inflight_packet(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    rendering = asyncio.Event()
    release = asyncio.Event()
    loop = asyncio.get_running_loop()

    def render(*_args):
        loop.call_soon_threadsafe(rendering.set)
        asyncio.run_coroutine_threadsafe(release.wait(), loop).result(timeout=5)
        return b"\x10\x20", False

    monkeypatch.setattr(reader.studio, "render", render)
    try:
        await reader.action(request("stream_start", voice="star", style="auto", rate=1))
        await reader.action(request("stream_append", seq=0, text="不应该串音。"))
        pending = asyncio.create_task(reader.action(request("next", seq=0)))
        await asyncio.wait_for(rendering.wait(), timeout=2)
        await reader.action(request("stop"))
        release.set()
        assert (await pending)["issue"] == "stale"
        assert (await reader.action(request("stream_append", seq=1, text="这是迟到的数据。")))["issue"] == "stale"
    finally:
        release.set()
        await reader.close()

@pytest.mark.asyncio
async def test_tagged_native_stream_marks_actual_pcm_clauses_and_preserves_all_replies(tmp_path, monkeypatch):
    reader = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)
    provided = []
    first_chunk = True

    def synth(_session, clause):
        nonlocal first_chunk
        provided.append(clause.text)
        if first_chunk:
            first_chunk = False
            return b"\\x01\\x00", False
        return b"\\x02\\x00", True

    monkeypatch.setattr(reader.studio, "render", synth)
    try:
        await reader.action(request("stream_start", voice="star", style="auto", rate=1))
        first = "realtime-" + "a" * 32
        second = "realtime-" + "b" * 32
        await reader.action(request("stream_append", seq=0, text="First sound", playbackId=first, replyEnded=True))
        await reader.action(request("stream_append", seq=1, text="Next sound", playbackId=second, replyEnded=True))
        one = await reader.action(request("next", seq=0))
        two = await reader.action(request("next", seq=1))
        three = await reader.action(request("next", seq=2))
        assert provided == ["First sound", "First sound", "Next sound"]
        assert one["speechCue"] == {"playbackId":first, "clause":0, "text":"First sound", "replyEnded":False}
        assert two["speechCue"] == {**one["speechCue"], "replyEnded":True}
        assert three["speechCue"] == {"playbackId":second, "clause":1, "text":"Next sound", "replyEnded":True}
        assert all(row["pcm"] and not row["finished"] for row in [one,two,three])

        # Keep the same synthesizer/session across more than the old input
        # budget, retiring only clauses already handed to the audio device.
        for n in range(2, 2010):
            row = await reader.action(request("stream_append", seq=n, text="Another whole sound",
                                              playbackId=second, replyEnded=True))
            assert row["total"] == n + 1
            pcm = await reader.action(request("next", seq=n + 1))
            assert pcm["speechCue"]["clause"] == n
        assert len(reader.session.clauses) == 1
    finally:
        await reader.close()
