"""Optional local second pass for uncertain words before a native commit."""

import hashlib
import math
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from pathlib import Path
from threading import Lock

import numpy as np

from .hearing_stop import STOP_ACTION

# user:“我希望它能认出自然状态下的我”+(只核实已注册人的低把握词，保留其他声音的原文和时序)
DIRECTORY = "hearing-review-v1"
# sherpa-onnx-paraformer-zh-2024-03-09, revision 906992d326ebf0c5171cde675aa0902be9e5bc6c.
_FILES = {
    "model.int8.onnx": (
        227330205,
        "90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c",
    ),
    "tokens.txt": (
        75354,
        "6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2",
    ),
}
MAX_MS = 6400
PREVIOUS_MS = 160


def load(api, assets):
    """Only an explicitly installed, pinned bundle enables this path."""
    root = Path(assets) / DIRECTORY
    try:
        for name, (size, digest) in _FILES.items():
            path = root / name
            if not path.is_file() or path.stat().st_size != size:
                return None
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    return None
        model = api.OfflineModelConfig(
            paraformer=api.OfflineParaformerModelConfig(str(root / "model.int8.onnx")),
            tokens=str(root / "tokens.txt"),
            num_threads=2,
            provider="cpu",
        )
        engine = api.OfflineRecognizer(
            api.OfflineRecognizerConfig(
                feat_config=api.FeatureExtractorConfig(), model_config=model
            )
        )
    except (OSError, ValueError, RuntimeError, AttributeError, TypeError, MemoryError):
        return None

    def decode(samples):
        stream = engine.create_stream()
        stream.accept_waveform(16000, samples.tolist())
        engine.decode_stream(stream)
        return stream.result.text

    return DeadlineDecoder(
        decode, ThreadPoolExecutor(max_workers=1, thread_name_prefix="hearing-review")
    )


class DeadlineDecoder:
    """At most one optional decode in flight. Late results never revise a turn."""

    def __init__(self, decode, pool, seconds=0.320):
        self.decode = decode
        self.pool = pool
        self.seconds = seconds
        self.pending = None
        self.lock = Lock()

    def __call__(self, pcm):
        with self.lock:
            if self.pending is not None and not self.pending.done():
                raise TimeoutError("Previous review still busy")
            self.pending = future = self.pool.submit(self.decode, pcm)
        return future.result(timeout=self.seconds)


def _han(c):
    return "\u3400" <= c <= "\u9fff"


def _plain(text):
    return "".join(c.casefold() for c in text if c.isalnum())


def _weak(native, text):
    # The native scores are token log probabilities, not calibrated speaker scores.
    tokens = native.tokens
    scores = getattr(native, "ys_probs", None)
    if scores is None or len(tokens) != len(scores) or len(tokens) > 256:
        return set()
    if _plain("".join(tokens)) != _plain(text):
        return set()
    marked = set()
    offset = 0
    window = deque(maxlen=3)
    for token, value in zip(tokens, scores):
        letters = _plain(token)
        if (
            len(letters) == 1
            and _han(letters)
            and math.isfinite(value)
            and -20 <= value <= 0
        ):
            window.append(value)
            if len(window) == 3 and sum(window) <= -3 * math.log(4):
                marked.update(
                    offset - 2 + index
                    for index, score in enumerate(window)
                    if score <= -math.log(2)
                )
        else:
            window.clear()
        offset += len(letters)
    return marked


def _patch(spans, marked, alternative):
    src = "".join(s["text"] for s in spans)
    a, b = _plain(src), _plain(alternative)
    if (
        not marked
        or min(len(a), len(b)) < 3
        or max(len(a), len(b)) > 256
        or min(len(a), len(b)) < 0.7 * max(len(a), len(b))
    ):
        return spans
    match = SequenceMatcher(None, a, b, autojunk=False)
    if match.ratio() < 0.35:
        return spans
    out = [s.copy() for s in spans]
    ix = [
        (i, j)
        for i, s in enumerate(spans)
        for j, c in enumerate(s["text"])
        if c.isalnum()
    ]
    if len(ix) != len(a):
        return spans
    # Walk backwards so earlier offsets still refer to the original text. Never
    # insert or remove a phrase, change numbers or touch another speaker.
    for op, i, j, u, v in reversed(match.get_opcodes()):
        if op != "replace" or not all(pos in marked for pos in range(i, j)):
            continue
        if (
            max(j - i, v - u) > 6
            or abs(j - i - (v - u)) > 1
            or not all(
                _han(c)
                and c not in "零一二三四五六七八九十百千万亿两幺不别勿禁没否未莫甭"
                for c in a[i:j] + b[u:v]
            )
        ):
            continue
        who, start = ix[i]
        last, end = ix[j - 1]
        if (
            who != last
            or end - start + 1 != j - i
            or out[who]["confidence"] != "supported"
            or out[who]["role"] != "user"
        ):
            continue
        text = out[who]["text"]
        out[who]["text"] = text[:start] + b[u:v] + text[end + 1 :]
    return out


def _tail(spans, native, line, begin, pcm):
    # user:“朋友插话时，它知道那是朋友”+(独立回应不能借用前一个人的身份，连续弱尾字只标低置信)
    if len(spans) != 2:
        return spans
    prev, last = spans
    if not (
        last["role"] == "unknown"
        and prev["confidence"] == "supported"
        and len(last["text"]) == 1
        and _han(last["text"])
        and last["text"] not in "嗯啊哦哎诶好对是行喂停不"
        and len(native.tokens) >= 5
        and len(native.timestamps) == len(native.tokens)
        and native.tokens[-1].strip() == last["text"]
        and native.tokens[-2].strip().isalnum()
        and not prev["text"].rstrip().endswith(("吗", "呢", "么", "吧", "嘛"))
    ):
        return spans
    ts = [round((native.start_time + t) * 1000) for t in native.timestamps[-2:]]
    if not 0 < ts[1] - ts[0] <= 400 or ts[1] != last["start_ms"]:
        return spans
    anchor = ts[1] - 200
    past = [(t, n) for t, n in line if max(begin, anchor - 960) <= t <= anchor + 80]
    voiced = [t for t, n in past if n == prev["role"]]
    if (
        len(voiced) < 3
        or not 0 <= anchor - voiced[-1] <= 400
        or any(n not in (prev["role"], "unknown") for t, n in past)
    ):
        return spans
    if not any(abs(t - anchor) <= 80 and n == "unknown" for t, n in past):
        return spans
    # The model's token time trails its acoustic anchor. If an opposing label
    # arrives in that interval, abstain unless the anchor is already silent.
    if any(
        anchor + 80 < t <= ts[1] + 80 and n not in ("unknown", prev["role"])
        for t, n in line
    ):
        a = (anchor - begin) * 16
        segment = pcm[max(0, a - 2560) : a + 2560] if a >= 0 else ()
        if len(segment) < 2560 or not np.max(np.abs(segment)) < 0.001:
            return spans
    return [prev, dict(last, role=prev["role"], confidence="low")]


class Review:
    """One bounded audio history per live stream. No work after a commit."""

    def __init__(self, decode):
        self.decode = decode
        self.enabled = decode is not None
        self.audio = deque(maxlen=(MAX_MS + PREVIOUS_MS) * 16)
        self.received = 0

    def accept(self, pcm):
        if self.enabled:
            self.audio.extend(pcm)
            self.received += len(pcm)

    def finalize(self, native, metadata, line, residual=()):
        if not self.enabled or metadata["boundary"] != "native_endpoint":
            return metadata
        try:
            start = metadata["start_ms"]
            end = metadata["end_ms"]
            total = self.received + len(residual)
            if not 0 < end - start <= MAX_MS or abs(end * 16 - total) > 8:
                return metadata
            n = total - max(0, start - PREVIOUS_MS) * 16
            if not 0 < n <= len(self.audio) + len(residual):
                return metadata
            original = metadata["spans"]
            if not original or not any(
                s["confidence"] == "supported" for s in original
            ):
                return metadata
            if any(s["role"] == "other" for s in original):
                return metadata
            # The streaming detector only emits complete 512-sample blocks.
            # Inspect the current unconsumed fraction without adding it twice.
            pcm = None

            def audio():
                nonlocal pcm
                if pcm is None:
                    buf = np.fromiter(self.audio, dtype=np.float32)
                    if len(residual):
                        buf = np.concatenate(
                            (buf, np.asarray(residual, dtype=np.float32))
                        )
                    pcm = buf[-n:]
                return pcm

            spans = original
            if len(original) == 2 and original[-1]["role"] == "unknown":
                spans = _tail(
                    original, native, line, start, audio()[-(end - start) * 16 :]
                )
            result = (
                dict(metadata, spans=spans)
                if spans is not metadata["spans"]
                else metadata
            )
            if any(s["role"] != "user" for s in spans):
                return result
            native_text = "".join(s["text"] for s in spans)
            if STOP_ACTION.fullmatch(native_text.strip()):
                return result
            marked = _weak(native, native_text)
            if not marked:
                return result
            candidate = self.decode(audio())
            if not isinstance(candidate, str) or not candidate or len(candidate) > 1024:
                return result
            updated = _patch(spans, marked, candidate)
            if STOP_ACTION.fullmatch("".join(s["text"] for s in updated).strip()):
                return result
            return dict(result, spans=updated)
        except (
            ValueError,
            KeyError,
            TypeError,
            IndexError,
            RuntimeError,
            OSError,
            AttributeError,
            OverflowError,
            MemoryError,
        ):
            # Preserve this native commit; avoid repeatedly invoking a broken decoder.
            self.enabled = False
            self.audio.clear()
            return metadata
