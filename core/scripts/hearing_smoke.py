"""Send local PCM through the dictation process and a disconnected conversation queue."""

# user:“原生停顿是指 STT 发出的停顿信号”+(核实原生提交、重复投递与落盘，与真实工具隔离)
import argparse
import asyncio
import base64
import json
import os
import tempfile
import time
import uuid
import wave
from pathlib import Path
from types import SimpleNamespace

from lamtools_core.local_models.dictation import Dictation
from lamtools_core.local_models.realtime import Conversation, Realtime
from lamtools_core.local_models.realtime_agent import RealtimeMainAgent
from lamtools_voice.hearing import context_text


def queue(key):
    service = Realtime.__new__(Realtime)
    agent = RealtimeMainAgent.__new__(RealtimeMainAgent)
    service.session = agent.session = Conversation(
        id=key, endpoint=None, main_agent=agent, screen=object()
    )
    service.speech_stopped = lambda: False
    agent.pending = {}
    agent.run_id = ""
    agent.tools = SimpleNamespace(stop_input=lambda *_: None)
    return service, agent


async def verify_event(service, agent, key, response, turn):
    text = response["turn_done"]
    expected = context_text(text, response["hearing"])
    events = response["speech_events"]
    assert [e["kind"] for e in events] == ["stt_commit", "stt_turn_end"]
    assert [e["seq"] for e in events] == [turn * 2, turn * 2 + 1]
    assert all(e["turn"] == turn for e in events)
    assert events[0]["text"] == text and events[1]["reason"] == "pause"
    node = {
        "turn": turn,
        "offset": len(text),
        "reason": "turn_end",
        "hearing": response["hearing"],
    }
    body = {
        "id": key,
        "action": "input",
        "seq": turn + 1,
        "text": text,
        "speaking": False,
        "speechNode": node,
    }
    for _ in range(2):
        ack = await service.dispatch(body)
        assert ack["speechReceipt"] == {"turn": turn, "offset": len(text)}
    assert len(agent.pending) == turn + 1
    assert list(agent.pending.values())[-1].text == expected


async def run(opt):
    key = uuid.uuid4().hex
    service, agent = queue(key)
    if opt.profile_root:
        os.environ["LOCALAPPDATA"] = str(opt.profile_root.resolve())
    with tempfile.TemporaryDirectory() as tmp, wave.open(str(opt.wav), "rb") as src:
        d = Dictation(opt.assets.resolve(), transcript_root=Path(tmp))
        expected = []
        try:
            rate = src.getframerate()
            if (
                src.getsampwidth() != 2
                or src.getnchannels() != 1
                or rate not in (16000, 48000)
            ):
                raise ValueError("Expected mono 16-bit PCM at 16 or 48 kHz")
            reply = await d.action(
                {
                    "id": key,
                    "kind": "begin",
                    "pack": "mixed",
                    "turns": True,
                    "boundarySource": "stt_native_endpoint",
                }
            )
            assert (
                not reply.get("issue")
                and reply["boundarySource"] == "stt_native_endpoint"
            )
            seq = received = 0
            start = time.perf_counter()
            while raw := src.readframes(round(0.16 * rate)):
                received += len(raw) // 2
                if opt.real:
                    await asyncio.sleep(
                        max(0, start + received / rate - time.perf_counter())
                    )
                reply = await d.action(
                    {
                        "id": key,
                        "kind": "feed",
                        "seq": seq,
                        "rate": rate,
                        "pcm": base64.b64encode(raw).decode("ascii"),
                    }
                )
                assert not reply.get("issue") and not reply.get("transcript_issue")
                if reply["turn_done"]:
                    assert reply["hearing"]["end_ms"] == round(received * 1000 / rate)
                    await verify_event(service, agent, key, reply, len(agent.pending))
                    expected.extend(reply["speech_events"])
                else:
                    assert not reply["speech_events"]
                seq += 1
            tail = await d.action({"id": key, "kind": "finish", "seq": seq})
            assert (
                not tail.get("issue")
                and not tail["speech_events"]
                and not tail["turn_done"]
            )
            assert "hearing" not in tail or tail["hearing"]["boundary"] == "stop"
        finally:
            await d.close()
        journal = Path(tmp) / (key + ".jsonl")
        records = (
            journal.read_text(encoding="utf8").splitlines() if journal.exists() else []
        )
        assert [json.loads(line) for line in records] == expected
        print(
            f"packets={seq} native_commits={len(agent.pending)} journal_events={len(records)} tail={bool(tail['text'])}"
        )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Smoke checks require Python assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--profile-root", type=Path)
    parser.add_argument("--real", action="store_true")
    asyncio.run(run(parser.parse_args()))
