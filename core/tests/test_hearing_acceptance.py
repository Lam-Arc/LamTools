"""Exercise the transport used by the file-only replay smoke check."""

import asyncio
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "hearing_smoke", Path(__file__).parents[1] / "scripts" / "hearing_smoke.py"
)
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def test_acceptance_probe_delivers_once_and_rejects_manual_tail():
    async def test():
        key = "a" * 32
        service, agent = smoke.queue(key)
        text = "停止"
        response = {
            "text": "",
            "turn_done": text,
            "speech_events": [
                {"seq": 0, "kind": "stt_commit", "turn": 0, "text": text},
                {"seq": 1, "kind": "stt_turn_end", "turn": 0, "reason": "pause"},
            ],
            "hearing": {
                "boundary": "native_endpoint",
                "start_ms": 0,
                "end_ms": 800,
                "spans": [
                    {"role": "user", "confidence": "low", "start_ms": 20, "text": text}
                ],
            },
        }
        await smoke.verify_event(service, agent, key, response, 0)
        assert len(agent.pending) == 1
        response["hearing"]["boundary"] = "stop"
        with pytest.raises(ValueError):
            await smoke.verify_event(service, agent, key, response, 0)

    asyncio.run(test())
