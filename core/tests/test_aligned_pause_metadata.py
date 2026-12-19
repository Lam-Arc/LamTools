from __future__ import annotations

from types import SimpleNamespace
import pytest

from lamtools_core.local_models import dictation
from lamtools_voice.conversation_speech import ConversationSpeech, valid_aligned_breaks


class Engine:
    data = SimpleNamespace(text="开口", tokens=[" 开", " 口"], timestamps=[.12, .55])

    def create_stream(self):
        return SimpleNamespace(accept_waveform=lambda *_: None, input_finished=lambda: None)

    def is_ready(self, _):
        return False

    def get_result(self, _):
        return self.data


class Vad:
    def is_speech(self, chunk):
        return any(chunk)


def test_metadata_waits_for_immutable_prefix_then_remembers_same_pause_id():
    native = Engine()
    session = ConversationSpeech(native, Vad(), str)
    assert session.transcript.observe("开口", 0) == ""
    assert session.transcript.observe("开口", 400) == "开口"
    for _ in range(20):
        session.feed([.1] * 512, 16000)
    for _ in range(10):
        out = session.feed([0.] * 512, 16000)
    assert out["short_pause"] == {"turn": 0, "audio_ms": 960, "quiet_ms": 320}
    assert "aligned_breaks" not in out

    native.data = SimpleNamespace(text="开口，再说", tokens=[" 开", " 口", " ，", " 再", " 说"],
                                  timestamps=[.12, .55, .91, 1.18, 1.45])
    later = session.feed([.1] * 512, 16000)
    assert later["display_breaks"] == [3]
    assert "aligned_breaks" not in later
    assert session.transcript.observe(native.data.text, 1000) == ""
    assert session.transcript.observe(native.data.text, 1400) == "，再说"
    later = session.feed([.1] * 512, 16000)
    mark = {"turn": 0, "audio_ms": 960, "offset": 3}
    assert later["aligned_breaks"] == [mark]
    assert later["speech_events"] == [] and later["turn_done"] == ""
    assert "aligned_breaks" not in session.feed([.1] * 512, 16000)


@pytest.mark.parametrize("bad", [
    None, {"audio_ms": 960}, [{}], [{"turn": 0, "audio_ms": 960, "offset": False}],
    [{"turn": 0, "audio_ms": 960, "offset": 0}], [{"turn": 0, "audio_ms": 960, "offset": 12}],
    [{"turn": 0, "audio_ms": 960, "offset": 1, "extra": True}],
    [{"turn": 0, "audio_ms": 960, "offset": 1}, {"turn": 0, "audio_ms": 960, "offset": 2}],
])
def test_rejects_malformed_or_duplicate_metadata(bad):
    assert not valid_aligned_breaks(bad, "开口，再说")


def test_native_worker_bridge_accepts_metadata_while_old_reply_stays_compatible(tmp_path):
    service = dictation.Dictation(tmp_path)
    service.turns = True
    service.loaded = ("mixed", True)
    service.process = SimpleNamespace(is_alive=lambda: True)
    old = {"text": "开口，再说", "turn_done": "", "speaking": True, "speech_events": []}

    class Pipe:
        def send_bytes(self, _):
            pass

        def poll(self, _):
            return True

        def recv_bytes(self, _):
            import json
            return b"J" + json.dumps(payload).encode()

    service.pipe = Pipe()
    for payload in (old, {**old,"aligned_breaks":[{"turn": 0, "audio_ms": 960, "offset": 3}]}):
        assert service._transact("mixed", b"A") == payload
