"""Native STT endpoint events shared by the desktop worker and local replay."""

# user:“原生停顿是指 STT 发出的停顿信号”+(时间只按真实输入推进，标点、静音计时和手动结束都不能触发发送)
from .dictation_turns import StreamVAD
from .dictation_worker import clean

SOURCE = "stt_native_endpoint"
ROLES = ("user", "other", "unknown")


# user:“需考虑‘实时’模式的延迟”+(仅使用已有的同步播放参考，保留最近400毫秒，不等待下一包)
class PlaybackReference:
    def __init__(self, rate=16000):
        import numpy as np

        self.history = np.zeros(round(rate * 0.4), dtype="f")
        self._reset_gain()

    def _reset_gain(self):
        self.lag = None
        self.cross = self.energy = 0.0

    def process(self, samples, reference):
        import numpy as np

        x, y = np.asarray(samples, dtype="f"), np.asarray(reference, dtype="f")
        if len(x) != len(y):
            self.history.fill(0)
            self._reset_gain()
            return x
        window = np.concatenate((self.history, y))
        self.history = window[-len(self.history) :].copy()
        if len(x) < 64 or not np.any(window):
            self._reset_gain()
            return x
        n = 1 << (len(window) + len(x) - 2).bit_length()
        corr = np.fft.irfft(np.fft.rfft(window, n) * np.fft.rfft(x, n).conj(), n)[
            : len(self.history) + 1
        ]
        energy = np.r_[0.0, np.cumsum(window * window, dtype="d")]
        power = energy[len(x) :] - energy[: -len(x)]
        score = corr**2 / np.maximum(power, 1e-8)
        start = int(np.argmax(score))
        # user:“需考虑‘实时’模式的延迟”+(只在延迟稳定时累积已到达的相关量，避免每包都拟合掉近端讲话)
        mic_energy = float(x @ x)
        lag = len(self.history) - start
        if power[start] < 1e-8 or mic_energy < 1e-8:
            self._reset_gain()
            return x
        cross = float(corr[start])
        energy_here = float(power[start])
        gain = cross / energy_here
        tracking = self.lag == lag and self.energy > 0
        if tracking:
            previous = self.cross / self.energy
            residual = max(0.0, mic_energy - cross * gain)
            uncertainty = (residual / (len(x) * energy_here)) ** 0.5
            # A clean gain change is real. Smooth only differences the near end can explain.
            tracking = abs(gain - previous) <= min(
                0.25 * abs(previous), 2.5 * uncertainty
            )
        if score[start] < (0.04 if tracking else 0.20) * mic_energy:
            self._reset_gain()
            return x
        if not tracking:
            self._reset_gain()
        self.lag = lag
        self.cross = 0.875 * self.cross + cross
        self.energy = 0.875 * self.energy + energy_here
        aligned = window[start : start + len(x)]
        return x - aligned * (self.cross / self.energy)


def echo_remove(samples, reference):
    return PlaybackReference().process(samples, reference)


def valid_hearing(value, text):
    if not isinstance(value, dict) or set(value) != {
        "start_ms",
        "end_ms",
        "boundary",
        "spans",
    }:
        return False
    a, b = value["start_ms"], value["end_ms"]
    spans = value["spans"]
    if (
        type(a) is not int
        or type(b) is not int
        or not 0 <= a <= b
        or value["boundary"] not in ("native_endpoint", "stop")
        or not isinstance(spans, list)
        or not 0 < len(spans) <= 256
    ):
        return False
    for s in spans:
        if (
            not isinstance(s, dict)
            or set(s) != {"role", "start_ms", "text", "confidence"}
            or s["role"] not in ROLES
            or type(s["start_ms"]) is not int
            or not a <= s["start_ms"] <= b
            or not isinstance(s["text"], str)
            or not s["text"]
            or s["confidence"] not in ("unknown", "low", "supported")
            or (s["role"] == "unknown") != (s["confidence"] == "unknown")
        ):
            return False
        a = s["start_ms"]
    return "".join(s["text"] for s in spans) == text


def describe(native, text, line, begin, end, stopping):
    # user:“区分出 ABC 身份”+(只区分本人和其他人，声纹一致程度不是校准后的概率)
    result = {
        "start_ms": begin,
        "end_ms": end,
        "boundary": "stop" if stopping else "native_endpoint",
        "spans": [],
    }
    fallback = [
        {"role": "unknown", "text": text, "start_ms": begin, "confidence": "unknown"}
    ]
    if line:
        from .hearing_tracker import tagging

        chunks = tagging(native, line, begin, end)
        cursor = 0
        for i, (stamp, role, token) in enumerate(chunks):
            left = cursor
            for ch in token.replace("▁", " "):
                if ch.isspace():
                    continue
                while cursor < len(text) and text[cursor].isspace():
                    cursor += 1
                if cursor >= len(text) or ch.casefold() != text[cursor].casefold():
                    return dict(result, spans=fallback)
                cursor += 1
            if i == len(chunks) - 1:
                cursor = len(text)
            if cursor == left:
                continue
            t = max(begin, min(end, stamp))
            limit = chunks[i + 1][0] if i + 1 < len(chunks) else end
            votes = [n for ms, n in line if t - 200 <= ms < limit - 200]
            confidence = (
                "unknown"
                if role == "unknown"
                else (
                    "supported"
                    if len(votes) >= 3 and votes.count(role) >= 0.75 * len(votes)
                    else "low"
                )
            )
            result["spans"].append(
                {
                    "role": role,
                    "text": text[left:cursor],
                    "start_ms": t,
                    "confidence": confidence,
                }
            )
    return result if valid_hearing(result, text) else dict(result, spans=fallback)


class Hearing:
    def __init__(self, engine, vad, tracker):
        self.engine = engine
        self.stream = engine.create_stream()
        self.vad = StreamVAD(vad)
        self.tracker = tracker
        if tracker is not None and hasattr(tracker, "reset"):
            tracker.reset()
        self.total = self.begin = self.turn = 0
        self.rate = 16000
        self.buffer = []
        self.playback = None
        self._tail = None

    def feed(self, samples, rate, reference=None):
        # user:“原生停顿是指 STT 发出的停顿信号”+(丢包或设备异常不应改变已收到音频的时钟)
        if self._tail is not None:
            raise ValueError("session finished")
        if type(rate) is not int or not 8000 <= rate <= 96000:
            raise ValueError("invalid rate")
        if self.total and rate != self.rate:
            raise ValueError("rate changed")
        self.rate = rate
        self.total += len(samples)
        if reference is not None:
            if self.playback is None:
                self.playback = PlaybackReference(rate)
            samples = self.playback.process(samples, reference).tolist()
        else:
            self.playback = None
        frames = self.vad.push(
            samples, rate, self.buffer.extend if self.tracker is not None else None
        )
        speaking = any(active for active, _ in frames)
        self.stream.accept_waveform(rate, samples)
        if self.tracker is not None:
            import numpy as np

            try:
                while len(self.buffer) >= 2560:
                    self.tracker.feed(np.asarray(self.buffer[:2560], dtype="f"))
                    del self.buffer[:2560]
            except (RuntimeError, ValueError, OSError, KeyError):
                # A failed embedding must not discard or replay audio already accepted by ASR.
                self.tracker = None
                self.buffer.clear()
        return self._read(False, speaking)

    def finish_session(self):
        if self._tail is not None:
            return self._tail
        self.stream.accept_waveform(self.rate, [0.0] * self.rate)
        self.stream.input_finished()
        self._tail = self._read(True, False)
        return self._tail

    def _read(self, stopping, speaking):
        while self.engine.is_ready(self.stream):
            self.engine.decode_stream(self.stream)
        native = self.engine.get_result(self.stream)
        text = clean(native.text)
        reply = {
            "text": text,
            "turn_done": "",
            "speaking": speaking,
            "speech_events": [],
        }
        if not stopping and not self.engine.is_endpoint(self.stream):
            return reply
        end = round(self.total * 1000 / self.rate)
        line = []
        if self.tracker is not None:
            try:
                line = self.tracker.snapshot(self.begin, end)
            except (RuntimeError, ValueError, OSError, KeyError):
                self.tracker = None
                self.buffer.clear()
        if text:
            reply["hearing"] = describe(native, text, line, self.begin, end, stopping)
            if not stopping:
                reply.update(
                    text="",
                    turn_done=text,
                    speaking=False,
                    speech_events=[
                        {
                            "kind": "stt_commit",
                            "turn": self.turn,
                            "audio_ms": end,
                            "text": text,
                        },
                        {
                            "kind": "stt_turn_end",
                            "turn": self.turn,
                            "audio_ms": end,
                            "reason": "pause",
                        },
                    ],
                )
                self.turn += 1
        if not stopping:
            self.engine.reset(self.stream)
        self.begin = end
        return reply


def context_text(text, information):
    # user:“无法区分是其他人说话还是用户说话”+(保留原始顺序和所有发言，不把声纹标签解释为指令)
    if information is None:
        return text
    if (
        not valid_hearing(information, text)
        or information["boundary"] != "native_endpoint"
    ):
        raise ValueError("invalid hearing")
    names = {"user": "用户", "other": "其他人", "unknown": "未确定"}
    return " ".join(
        "【"
        + names[s["role"]]
        + ("·低置信" if s["confidence"] == "low" else "")
        + "】"
        + s["text"]
        for s in information["spans"]
    )
