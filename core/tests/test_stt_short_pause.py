import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from lamtools_core.local_models import realtime as rt
from lamtools_voice.conversation_speech import ConversationSpeech, pause_display_breaks


class Engine:
    text = "打开浏览器"

    def create_stream(self):
        return SimpleNamespace(accept_waveform=lambda _rate, _samples: None, input_finished=lambda: None)

    def is_ready(self, _stream):
        return False

    def get_result(self, _stream):
        return SimpleNamespace(text=self.text)


class Vad:
    def is_speech(self, chunk):
        return any(chunk)


def test_short_pause_marks_stable_speech_without_mutating_it_or_ending_turn():
    engine = Engine()
    speech = ConversationSpeech(engine, Vad(), str)
    assert speech.transcript.observe(engine.text, 0) == ""
    assert speech.transcript.observe(engine.text, 400) == engine.text
    responses = []

    def feed(n, voice):
        for _ in range(n):
            responses.append(speech.feed([.1 if voice else 0.] * 512, 16_000))

    feed(20, True)
    feed(9, False)
    assert not any("short_pause" in r for r in responses)
    feed(1, False)
    assert responses[-1]["short_pause"] == {"turn": 0, "audio_ms": 960, "quiet_ms": 320}
    assert responses[-1]["turn_done"] == ""
    assert speech.transcript.text == "打开浏览器"
    feed(5, False)
    assert sum("short_pause" in r for r in responses) == 1

    engine.text = "打开浏览器搜索高等数学"
    feed(20, True)
    feed(10, False)
    assert responses[-1]["short_pause"]["turn"] == 0
    assert not any(r["turn_done"] for r in responses)
    feed(45, False)
    events = [event for r in responses for event in r["speech_events"]]
    assert "".join(e["text"] for e in events if e["kind"] == "stt_commit") == "搜索高等数学"
    assert [e["turn"] for e in events if e["kind"] == "stt_turn_end"] == [0]


def test_display_space_uses_aligned_tokens_not_a_lagging_commit_length():
    # Actual timestamps from the opening line of the cold-browser trial.
    first = SimpleNamespace(tokens=[" 哔", " 哩", " 哔"],
                            timestamps=[3.36, 3.48, 3.8])
    assert pause_display_breaks("哔哩哔", first, [4576]) == []
    later = SimpleNamespace(tokens=[" 哔", " 哩", " 哔", " 哩", " 网", " 站", " ，", " 然", " 后"],
                            timestamps=[3.36, 3.48, 3.8, 4.04, 4.36, 4.68, 5.32, 5.48, 5.68])
    assert pause_display_breaks("哔哩哔哩网站，然后", later, [4576]) == [7]
    assert pause_display_breaks("不同的字，无法对齐", later, [4576]) == []
    assert pause_display_breaks("hello", SimpleNamespace(tokens=["he", "llo"], timestamps=[1.1, 1.6]),
                                [1340]) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["local", "opencode-go"])
async def test_same_realtime_input_passes_pause_metadata_without_waiting_or_finishing(source, monkeypatch):
    service = rt.Realtime(SimpleNamespace(), subtitle=lambda _: pytest.fail("short pause activated a reply"))
    monkeypatch.setattr(service, "endpoint", lambda: object())
    monkeypatch.setattr(rt, "resolve_opencode_live", lambda _: rt.OpenCodeLiveEndpoint("stub"))
    monkeypatch.setattr(rt.desktop, "visible_windows", lambda _: ())
    service.external_provider = lambda: object()
    calls = []
    called = asyncio.Queue()

    async def query(_session, _system, content, _limit):
        payload = json.loads(content)
        calls.append(payload)
        called.put_nowait(payload)
        return "KEEP"

    service.query = query
    key = "4" * 32
    send = lambda action, **kw: service.dispatch(dict(action=action, id=key, **kw))
    pause = {"turn": 0, "audio_ms": 960, "quiet_ms": 320}
    try:
        started = await send("start", source=source, monitor=[0, 0, 1920, 1080])
        assert started["supportsShortPauses"] is True
        await send("input", seq=0, text="打开浏览器", speaking=True)
        first = await asyncio.wait_for(called.get(), 1)
        assert first["new_user_speech"] == "打开浏览器"
        assert "short_speech_pauses" not in first
        await send("input", seq=1, shortPauses=[pause])
        await asyncio.sleep(.03)
        assert len(calls) == 1
        assert (await send("status"))["speaking"] is True
        with pytest.raises(HTTPException):
            await send("input", seq=2, shortPauses=[{**pause, "quiet_ms": False}])
        await send("input", seq=2, text="搜索高等数学", speaking=True)
        second = await asyncio.wait_for(called.get(), 1)
        assert second["new_user_speech"] == "打开浏览器搜索高等数学"
        assert second["short_speech_pauses"] == [pause]
        await send("input", seq=3, text="再看看", speaking=True)
        third = await asyncio.wait_for(called.get(), 1)
        assert "short_speech_pauses" not in third
        assert not service.session.desktop_jobs
    finally:
        await service.close()
