"""Continuous STT's immutable transcript protocol, through the desktop API."""
from __future__ import annotations

import base64
import asyncio
import json
import os
import threading
from pathlib import Path
import wave

import pytest

from lamtools_core.local_models import dictation as backend
from lamtools_voice.conversation_speech import ConversationSpeech
from lamtools_voice.dictation_journal import TranscriptJournal
from lamtools_voice.dictation_stability import StableTranscript


def test_stable_fragment_appears_while_user_is_still_speaking():
    stt = StableTranscript()
    assert stt.observe("发一条弹幕", 100) == ""
    assert stt.observe("发一条弹幕", 580) == "发一条弹幕"
    assert stt.observe("发一条弹幕，hel", 1060) == ""
    assert "hel" not in stt.observe("发一条弹幕，hello", 1540).lower()
    assert "hello" not in stt.observe("发一条弹幕，hello world。", 2020).lower()
    assert "hello world" in stt.observe("发一条弹幕，hello world。接下来说", 2500).lower()
    tail = stt.finish("发一条弹幕，hello world。接下来说")
    assert tail == "接下来说"
    assert stt.text == "发一条弹幕，hello world。接下来说"


def test_english_continuous_run_does_not_wait_for_end_of_turn_or_split_words():
    stt = StableTranscript()
    fragments = [
        stt.observe("the", 100),
        stt.observe("the ext", 580),
        stt.observe("the extra", 1060),
        stt.observe("the extraordinary", 1540),
        stt.observe("the extraordinary test ab", 2020),
        stt.observe("the extraordinary test absolutely", 2500),
        stt.finish("the extraordinary test absolutely worked"),
    ]
    assert any(fragments[:-1])
    assert "".join(fragments) == "the extraordinary test absolutely worked"
    for fragment in fragments:
        assert "ext" != fragment.strip()
        assert "ab" != fragment.strip()
    assert any("extraordinary" in f for f in fragments)


def test_decoder_revision_cannot_replace_an_already_emitted_fragment():
    stt = StableTranscript()
    assert stt.observe("打开必离必离", 100) == ""
    assert stt.observe("打开必离必离，然后", 580) == "打开必离必离"
    assert stt.observe("打开哔哩哔哩，然后做题", 1060) == ""
    assert stt.observe("打开哔哩哔哩，然后做题", 1540) == "，然后做题"
    assert stt.finish("打开哔哩哔哩，然后做题。") == "。"
    assert stt.text == "打开必离必离，然后做题。"


def test_fragments_flush_before_separate_turn_end_in_one_batch():
    class Result:
        text = "打开哔哩哔哩"

    class Stream:
        def accept_waveform(self, rate, samples): pass
        def input_finished(self): pass

    class Engine:
        def create_stream(self): return Stream()
        def is_ready(self, stream): return False
        def get_result(self, stream): return Result()

    class VAD:
        def is_speech(self, frame): return any(frame)
        def reset(self): pass

    session = ConversationSpeech(Engine(), VAD(), str)
    first = session.feed([.1] * 2560, 16_000)
    assert first["text"] == "打开哔哩哔哩"
    assert first["speech_events"] == []
    closed = session.finish_session()
    assert closed["text"] == "打开哔哩哔哩"
    assert closed["turn_done"] == ""
    assert closed["speech_events"] == [
        {"kind": "stt_commit", "turn": 0, "audio_ms": 160, "text": "打开哔哩哔哩"},
        {"kind": "stt_turn_end", "turn": 0, "audio_ms": 160, "reason": "stop"},
    ]


def test_journal_fsync_appends_and_never_reopens_an_existing_session(tmp_path, monkeypatch):
    calls = []
    real_sync = os.fsync

    def sync(fd):
        real_sync(fd)
        calls.append(fd)

    monkeypatch.setattr(os, "fsync", sync)
    parent = tmp_path / "transcripts"
    key = "1" * 32
    journal = TranscriptJournal(parent, key)
    assert journal.append([]) == []
    assert not parent.exists()
    fragment = {"kind": "stt_commit", "turn": 0, "audio_ms": 410, "text": "打开哔哩哔哩"}
    end = {"kind": "stt_turn_end", "turn": 0, "audio_ms": 3000, "reason": "pause"}
    one = journal.append([fragment])
    file = parent / (key + ".jsonl")
    before = file.read_bytes()
    journal._file.seek(0)  # The OS append flag must win over an accidental seek.
    two = journal.append([end])
    journal.close()
    assert len(calls) >= 2
    assert one == [{**fragment, "session": key, "seq": 0}]
    assert two == [{**end, "session": key, "seq": 1}]
    assert file.read_bytes().startswith(before)
    assert list(map(json.loads, file.read_text(encoding="utf-8").splitlines())) == one + two
    duplicate = TranscriptJournal(parent, key)
    with pytest.raises(FileExistsError):
        duplicate.append([fragment])
    assert list(map(json.loads, file.read_text(encoding="utf-8").splitlines())) == one + two


@pytest.mark.asyncio
async def test_desktop_bridge_publishes_immediately_and_normal_stop_flushes_the_partial_turn(
        tmp_path, monkeypatch):
    video_call_id = "2"*32
    microphone_id = "3"*32
    commit = {"kind": "stt_commit", "turn": 0, "audio_ms": 160, "text": "表格整理"}
    monkeypatch.setattr(backend.assets, "ready", lambda *_a, **_k: True)
    monkeypatch.setattr(backend.assets, "turn_ready", lambda *_a, **_k: True)
    dir_ = tmp_path / "transcripts"
    server = backend.Dictation(tmp_path / "models", transcript_root=dir_)

    def exchange(_pack, packet):
        if not server.turns:
            return "不写到硬盘的手动听写"
        events = [commit] if packet.startswith(b"A") else []
        return {"text": "表格整理", "turn_done": "", "speaking": True, "speech_events": events}

    monkeypatch.setattr(server, "_exchange", exchange)
    feed = {"kind": "feed", "id": video_call_id, "seq": 0, "rate": 16000, "pcm": "AAA="}
    await server.action({"kind": "begin", "id": video_call_id, "pack": "mixed", "turns": True})
    assert not dir_.exists()
    response = await server.action(feed)
    assert len(response["speech_events"]) == 1
    durable = dir_ / (video_call_id + ".jsonl")
    assert not durable.exists()
    with pytest.raises(ValueError, match="stale"):
        await server.action(feed)
    await server.action({"kind": "abort", "id": video_call_id})
    assert json.loads(durable.read_bytes()) == response["speech_events"][0]

    await server.action({"kind": "begin", "id": microphone_id, "pack": "mixed"})
    response = await server.action({**feed, "id": microphone_id})
    assert response == {"busy": False, "text": "不写到硬盘的手动听写"}
    assert not (dir_ / (microphone_id + ".jsonl")).exists()
    await server.close()


@pytest.mark.asyncio
async def test_pcm_batch_preserves_worker_packets_and_committed_offsets(tmp_path, monkeypatch):
    monkeypatch.setattr(backend.assets, "ready", lambda *_a, **_k: True)
    monkeypatch.setattr(backend.assets, "turn_ready", lambda *_a, **_k: True)
    key = "5"*32
    server = backend.Dictation(tmp_path/"models", transcript_root=tmp_path/"transcripts")
    packets = []
    writes = []
    durable = TranscriptJournal.append
    def record_write(self, events):
        writes.append(len(events))
        return durable(self, events)
    monkeypatch.setattr(TranscriptJournal,"append",record_write)
    def exchange(_, packet):
        if packet.startswith(backend.worker.AUDIO):
            packets.append(packet[5:])
            events = [{"kind":"stt_commit", "turn":0, "audio_ms":160*len(packets), "text":str(len(packets))}]
        else:
            events = []
        return {"text":"draft", "turn_done":"", "speaking":True, "speech_events":events}

    monkeypatch.setattr(server, "_exchange", exchange)
    await server.action({"kind":"begin", "id":key, "pack":"mixed", "turns":True})
    chunks = [b"\0\1\2\3", b"\4\5", b"\6\7\10\11"]
    feed = {"kind":"feed", "id":key, "seq":0, "rate":16000, "pcm":base64.b64encode(b"".join(chunks)).decode()}
    with pytest.raises(ValueError, match="invalid"):
        await server.action({**feed, "chunks":[2,2]})
    assert packets == []
    response = await server.action({**feed, "chunks":[2,1,2]})
    assert packets == chunks and server.seq == 1
    events = [reply["speech_events"][0] for reply in response["replies"]]
    assert [e["seq"] for e in events] == [0,1,2]
    assert [e["audio_ms"] for e in events] == [160,320,480]
    assert not writes  # per-PCM packet boundaries do not cause transcript writes
    await server.action({"kind":"abort","id":key})
    assert writes == [3]  # the partial turn is appended together on exit
    assert list(map(json.loads,(tmp_path/"transcripts"/(key+".jsonl")).read_text("utf-8").splitlines())) == events
    await server.close()


@pytest.mark.asyncio
async def test_write_failure_is_visible_but_does_not_end_recognition_or_drop_new_events(tmp_path, monkeypatch):
    monkeypatch.setattr(backend.assets, "ready", lambda *_a, **_k: True)
    monkeypatch.setattr(backend.assets, "turn_ready", lambda *_a, **_k: True)
    key = "4"*32
    server = backend.Dictation(tmp_path / "models", transcript_root=tmp_path / "transcripts")
    monkeypatch.setattr(server, "_exchange", lambda _pack, packet: {
        "text": "表格整理", "turn_done": "", "speaking": True, "speech_events": [
            {"kind": "stt_commit", "turn": 0, "audio_ms": 160, "text": "表格整理"},
            {"kind": "stt_turn_end", "turn": 0, "audio_ms": 320, "reason": "pause"},
        ] if packet.startswith(b"A") else [],
    })
    monkeypatch.setattr(TranscriptJournal, "append",
                        lambda *_a: (_ for _ in ()).throw(OSError("disk full")))
    assert not (await server.action({"kind": "begin", "id": key, "pack": "zh", "turns": True})).get("issue")
    feed = {"kind": "feed", "id": key, "seq": 0, "rate": 16000, "pcm": "AAA="}
    first = await server.action(feed)
    assert [event["seq"] for event in first["speech_events"]] == [0,1]
    await server.journal.task
    second = await server.action({**feed,"seq":1})
    assert second["transcript_issue"] == "transcript_disk"
    assert "issue" not in second and server.session == key
    assert [event["seq"] for event in second["speech_events"]] == [2,3]
    await server.close()


@pytest.mark.asyncio
async def test_real_file_flush_can_stall_without_stalling_the_next_live_message(tmp_path, monkeypatch):
    monkeypatch.setattr(backend.assets,"ready",lambda *_a,**_k:True)
    monkeypatch.setattr(backend.assets,"turn_ready",lambda *_a,**_k:True)
    key = "7"*32
    server = backend.Dictation(tmp_path/"models",transcript_root=tmp_path/"transcripts")
    waiting, release = threading.Event(), threading.Event()
    real_fsync = os.fsync
    flushes = []

    def paused_flush(fd):
        flushes.append(fd)
        waiting.set()
        assert release.wait(6)
        real_fsync(fd)

    monkeypatch.setattr(os,"fsync",paused_flush)
    seen = 0

    def exchange(_, packet):
        nonlocal seen
        if not packet.startswith(b"A"):
            return {"text":"","turn_done":"","speaking":False,"speech_events":[]}
        turn = 0 if seen < 4 else 1
        seen += 1
        events = [{"kind":"stt_commit","turn":turn,"audio_ms":seen*160,"text":str(seen)}]
        if seen == 4:
            events.append({"kind":"stt_turn_end","turn":0,"audio_ms":seen*160,"reason":"pause"})
        return {"text":str(seen),"turn_done":"","speaking":True,"speech_events":events}

    monkeypatch.setattr(server,"_exchange",exchange)
    feed = {"kind":"feed","id":key,"seq":0,"rate":16000,"pcm":"AAA="}
    await server.action({"kind":"begin","id":key,"pack":"mixed","turns":True})
    returned = []
    try:
        for n in range(3):
            returned += (await server.action({**feed,"seq":n}))["speech_events"]
        assert not waiting.is_set()  # no per-word fsync
        returned += (await server.action({**feed,"seq":3}))["speech_events"]
        assert await asyncio.to_thread(waiting.wait,2)
        next_message = await asyncio.wait_for(server.action({**feed,"seq":4}),1)
        returned += next_message["speech_events"]
        assert returned[-1]["text"] == "5" and server.session == key
        assert len(flushes)==1 and not release.is_set()
    finally:
        release.set()
        await server.action({"kind":"abort","id":key})
        await server.close()
    assert len(flushes)==2
    assert list(map(json.loads,(tmp_path/"transcripts"/(key+".jsonl")).read_text("utf8").splitlines()))==returned


@pytest.mark.asyncio
@pytest.mark.parametrize("pack", ["zh", "mixed"])
async def test_real_windows_voice_packs_emit_before_end_and_match_disk(tmp_path, pack):
    setting = os.environ.get("SUNDAY_STT_APPEND_FIXTURES")
    if not setting or not backend.supported():
        pytest.skip("Requires the real Windows voice packs and WAVs in SUNDAY_STT_APPEND_FIXTURES")
    root = Path(setting)
    # Existing offline clips from Windows audio QA. No physical microphone is simulated here.
    key = ("5" if pack == "zh" else "6") * 32
    server = backend.Dictation(root / "dictation", transcript_root=tmp_path / "voice")
    cursor = 0
    seen = []
    done = {}

    async def feed(chunk):
        nonlocal cursor
        result = await server.action({
            "kind": "feed", "id": key, "seq": cursor, "rate": 16_000,
            "pcm": base64.b64encode(chunk).decode("ascii"),
        })
        cursor += 1
        assert "issue" not in result
        for event in result["speech_events"]:
            if event["kind"] == "stt_turn_end":
                assert event["turn"] not in done
                done[event["turn"]] = result["turn_done"]
            seen.append(event)
        return result

    try:
        start = await server.action({"kind": "begin", "pack": pack, "id": key, "turns": True})
        assert not start.get("issue")
        for name in ("test_00.wav", "test_07.wav"):
            with wave.open(str(root / name), "rb") as f:
                assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (16000, 1, 2)
                while chunk := f.readframes(2560):
                    await feed(chunk)
            for _ in range(18):
                await feed(b"\0\0" * 2560)
        end = await server.action({"kind": "finish", "id": key, "seq": cursor})
        assert not end.get("issue")
        assert end["text"] == "" and end["speech_events"] == []
        await server.close()  # Published STT events are not disk receipts.
        log = tmp_path / "voice" / (key + ".jsonl")
        disk = list(map(json.loads, log.read_text(encoding="utf-8").splitlines()))
        assert disk == seen
        assert [e["seq"] for e in seen] == list(range(len(seen)))
        assert sorted(e["audio_ms"] for e in seen) == [e["audio_ms"] for e in seen]
        assert list(done) == [0, 1]
        for n, text in done.items():
            row = [e for e in seen if e["turn"] == n]
            assert row[-1]["kind"] == "stt_turn_end"
            assert row[0]["audio_ms"] < row[-1]["audio_ms"]
            assert "".join(e["text"] for e in row[:-1]) == text
        assert "会议" in done[0]
        assert "计算器" in done[1]
        if pack == "mixed":
            assert any("Python" in e.get("text", "") for e in seen if e["turn"] == 1)
        print(pack, [(e["kind"], e["turn"], e["audio_ms"]) for e in seen], log.stat().st_size, "disk bytes")
    finally:
        await server.close()
