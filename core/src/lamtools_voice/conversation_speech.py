# user:“做好 stt 的实时落盘，与落盘信号，落盘项不能被二次修改，以及整段结束信号”+
# (解码草稿、稳定文字、回合结束是三个不同的事实；这里只描述它们，不执行动作。)
from __future__ import annotations

from math import isfinite
from unicodedata import category

from .dictation_stability import StableTranscript
from .dictation_turns import StreamVAD, TurnCompletion

# user:“或者依旧使用一个空格 停顿采用别的不可见标识，你自行选择”+
# (停顿走协议元数据；不改写稳定识别、不发结束信号。)
SHORT_PAUSE_MS = 320
NATIVE_PUNCTUATION_SOURCE = "stt_native_punctuation"
_MAX_ALIGNED_BREAKS = 32


def valid_short_pause(value: object) -> bool:
    return (isinstance(value, dict) and set(value) == {"turn", "audio_ms", "quiet_ms"}
            and all(type(v) is int and 0 <= v <= 2**53 - 1 for v in value.values())
            and SHORT_PAUSE_MS <= value["quiet_ms"] <= value["audio_ms"])


def valid_aligned_breaks(value: object, draft: str, *, native: bool = False) -> bool:
    if not isinstance(value, list) or len(value) > _MAX_ALIGNED_BREAKS:
        return False
    ids = set()
    for item in value:
        if (not isinstance(item, dict) or set(item) != {"turn", "audio_ms", "offset"}
                or not all(type(v) is int and 0 <= v <= 2**53 - 1 for v in item.values())
                or not 0 < item["offset"] < len(draft) + int(native)):
            return False
        key = item["turn"], item["audio_ms"]
        if key in ids:
            return False
        ids.add(key)
    return True


def _pause_candidate_offsets(draft: str, decoded: object, centres: list[int]) -> dict[int, int]:
    # A commit can lag the microphone by a syllable or more. Use matching
    # recognizer timestamps, not the current length of the committed prefix.
    tokens = getattr(decoded, "tokens", ())
    stamps = getattr(decoded, "timestamps", ())
    if not tokens or len(tokens) != len(stamps) or not all(map(isfinite, stamps)):
        return {}
    pieces = ["".join(c for c in token if not c.isspace()) for token in tokens]
    chars = [i for i, c in enumerate(draft) if not c.isspace()]
    if "".join(pieces) != "".join(draft[i] for i in chars):
        return {}
    voiced = None
    ends = []
    offset = 0
    for piece, stamp in zip(pieces, stamps):
        if piece and any(c.isalnum() for c in piece):
            ms = round(stamp * 1000)
            if voiced is not None and ms - voiced >= 384:
                ends.append((voiced, ms, offset))
            voiced = ms
        offset += len(piece)
    found = {}
    for centre in centres:
        eligible = [(abs(2 * centre - left - right), pos)
                    for left, right, pos in ends if left - 160 <= centre <= right + 160]
        if not eligible:
            continue
        _, pos = min(eligible)
        # Punctuation already on the left is kept there. Do not split a
        # single Latin word into subword tokens.
        if (0 < pos < len(chars) and category(draft[chars[pos]])[0] != "P"
                and not (chars[pos] == chars[pos - 1] + 1
                         and draft[chars[pos - 1]].isascii() and draft[chars[pos - 1]].isalnum()
                         and draft[chars[pos]].isascii() and draft[chars[pos]].isalnum())):
            found[centre] = chars[pos]
    return found


def pause_display_breaks(draft: str, decoded: object, centres: list[int]) -> list[int]:
    return sorted(set(_pause_candidate_offsets(draft, decoded, centres).values()))


from .realtime_latency import stamp as _latency


MARKS=",.;!?，。！？；、："

def _native_markers(native, clean):
 draft=clean(native.text)
 tokens=list(native.tokens); stamps=list(native.timestamps)
 norm=["".join(t.split()) for t in tokens]
 chars=[i for i,c in enumerate(draft) if not c.isspace()]
 if len(tokens)!=len(stamps) or "".join(norm)!="".join(draft[i] for i in chars):
  return []
 found=[]; i=0; alnum=False
 for s,t in zip(norm,stamps):
  for c in s:
   if c in MARKS and alnum and isfinite(t) and t>=0:
    end=chars[i]+1
    found.append((end,round(t*1000),c,draft[:end]))
   alnum=alnum or c.isalnum()
   i+=1
 return found


class ConversationSpeech:
    def __init__(self, engine, vad, clean, *, native_boundaries: bool = False):
        self.engine = engine
        self.vad = StreamVAD(vad)
        self.gate = TurnCompletion()
        self.clean = clean
        self.rate = 16_000
        self.samples = 0
        self.turn = 0
        self.native_boundaries = native_boundaries
        self._next()

    @property
    def audio_ms(self) -> int:
        """The input-audio clock, excluding ASR padding and compute latency."""
        return self.samples * 1000 // self.rate

    def _decode(self) -> tuple[str, bool, object]:
        changed = False
        while self.engine.is_ready(self.stream):
            self.engine.decode_stream(self.stream)
            changed = True
        result = self.engine.get_result(self.stream)
        return self.clean(result.text), changed, result

    def _next(self):
        self.stream = self.engine.create_stream()
        self.transcript = StableTranscript()
        self.gate.advance()
        self.idle_frames = 0
        self.short_pause_sent = False
        self.pause_refs: dict[int, int] = {}
        self.last_emitted_offsets: dict[int, int] = {}
        self.native_prediction_keys: set[tuple[int, str]] = set()
        self.native_sent_offsets: set[int] = set()
        self.stream_start_ms = self.audio_ms
        # Do not reset neural acoustic history on every short boundary.

    def _fragment(self, text: str) -> list[dict]:
        return ([{"kind": "stt_commit", "turn": self.turn, "audio_ms": self.audio_ms, "text": text}]
                if text else [])

    def _end(self, reason: str) -> tuple[str, list[dict]]:
        if not self.gate.ever_spoke:
            return "", []
        self.stream.accept_waveform(self.rate, [0.0] * self.rate)
        self.stream.input_finished()
        raw, _, _ = self._decode()
        events = self._fragment(self.transcript.finish(raw)) if raw else []
        text = self.transcript.text
        if text:
            events.append({"kind": "stt_turn_end", "turn": self.turn, "audio_ms": self.audio_ms, "reason": reason})
            _latency("stt", "stable_formed", turn=self.turn, pause_audio_ms=None,
                     formed_audio_ms=self.audio_ms, offset=len(text), reason="turn_end")
            self.turn += 1
        return text, events

    def feed(self, samples: list[float], rate: int) -> dict:
        self.samples += len(samples)
        self.rate = rate
        voiced = self.vad.push(samples, rate)
        for frame, power in voiced:
            self.gate.note(frame, power)
            if frame:
                self.short_pause_sent = False
        self.stream.accept_waveform(rate, samples)
        text, decoded, native = self._decode()
        done = ""
        events = []
        if self.gate.ready(text or self.transcript.text):
            done, events = self._end("pause")
            self._next()
            text = ""
        elif self.gate.empty_timeout and not self.transcript.text:
            # An acoustic trigger without decoded words is not a user turn.
            self._next()
            text = ""
        elif not self.gate.ever_spoke:
            self.idle_frames += len(samples)
            if self.idle_frames >= rate * 8:
                self._next()
            text = ""
        elif decoded and text:
            events = self._fragment(self.transcript.observe(text, self.audio_ms))
        result = {"text": text, "turn_done": done, "speaking": self.gate.speaking, "speech_events": events}
        if self.native_boundaries:
            # Early delivery uses punctuation emitted by the recognizer.
            # The microphone's acoustic turn end still flushes the unsent tail.
            if text:
                stable = self.transcript.text
                marks = []
                shown = []
                for offset, stamp, token, left in _native_markers(native, self.clean):
                    mark_ms = self.stream_start_ms + stamp
                    if mark_ms > self.audio_ms:
                        continue
                    if offset < len(text):
                        shown.append(offset)
                    key = (offset, left)
                    if key not in self.native_prediction_keys:
                        self.native_prediction_keys.add(key)
                        _latency("stt", "native_boundary_predicted", turn=self.turn,
                                 punctuation_audio_ms=mark_ms, offset=offset, predicted_audio_ms=self.audio_ms,
                                 reason="native_punctuation", token=token)
                    if (len(marks) >= _MAX_ALIGNED_BREAKS or offset in self.native_sent_offsets
                            or not stable.startswith(left)):
                        continue
                    marks.append({"turn": self.turn, "audio_ms": mark_ms, "offset": offset})
                    self.native_sent_offsets.add(offset)
                    _latency("stt", "stable_formed", turn=self.turn, punctuation_audio_ms=mark_ms,
                             formed_audio_ms=self.audio_ms, offset=offset, reason="native_punctuation",
                             origin=NATIVE_PUNCTUATION_SOURCE)
                if marks:
                    result["native_breaks"] = marks
                if shown:
                    result["display_breaks"] = sorted(set(shown[-_MAX_ALIGNED_BREAKS:]))
            return result
        if (not self.short_pause_sent and self.gate.quiet_ms >= SHORT_PAUSE_MS
                and self.transcript.text):
            self.short_pause_sent = True
            result["short_pause"] = {"turn": self.turn, "audio_ms": self.audio_ms,
                                     "quiet_ms": self.gate.quiet_ms}
            centre = self.audio_ms - self.stream_start_ms - self.gate.quiet_ms // 2
            self.pause_refs[self.audio_ms] = centre
            _latency("stt", "pause_detected", turn=self.turn, pause_audio_ms=self.audio_ms,
                     quiet_ms=self.gate.quiet_ms)
        if text and self.pause_refs:
            offsets = _pause_candidate_offsets(text, native, list(self.pause_refs.values()))
            recent = list(self.pause_refs.values())[-_MAX_ALIGNED_BREAKS:]
            if breaks := sorted({offsets[centre] for centre in recent if centre in offsets}):
                result["display_breaks"] = breaks
            # user:“这个七次节点就不错，按这套复测一下”+
            # (有明确声学停顿 ID，且确切前缀已经稳定，才给实时发送方；预览断点保持独立。)
            aligned = []
            stable = self.transcript.text
            for audio_ms, centre in self.pause_refs.items():
                if centre not in offsets:
                    continue
                prefix = text[:offsets[centre]].rstrip()
                offset = len(prefix)  # Unicode code points, not bytes or UTF-16.
                if not prefix or not stable.startswith(prefix) or self.last_emitted_offsets.get(audio_ms) == offset:
                    continue
                aligned.append({"turn": self.turn, "audio_ms": audio_ms, "offset": offset})
                self.last_emitted_offsets[audio_ms] = offset
                _latency("stt", "stable_formed", turn=self.turn, pause_audio_ms=audio_ms,
                         formed_audio_ms=self.audio_ms, offset=offset, reason="aligned_pause")
                if len(aligned) == _MAX_ALIGNED_BREAKS:
                    break
            if aligned:
                result["aligned_breaks"] = aligned
        return result

    def finish_session(self) -> dict:
        text, events = self._end("stop")
        # Preserve the composer contract: stop puts the remaining text in
        # "text", while natural stops return the immediate "turn_done" string.
        return {"text": text, "turn_done": "", "speaking": False, "speech_events": events}
