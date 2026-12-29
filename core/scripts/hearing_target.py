"""Offline, file-based target-conditioned speech recognition on CPU.

The enrollment conditions transcription. It does not establish identity.
No microphone, network, background submission, or application integration.
"""

import argparse
import hashlib
import json
import re
import stat
import struct
import sys
import time
from functools import lru_cache
from pathlib import Path

TOKENS_SHA256 = "120321eb9b30b5f7f3b8d94fed1748f1eb9da634d123397cd8bdca7ddeb69d24"
SAMPLE_RATE = 16000
MAX_SAMPLES = SAMPLE_RATE * 40
MODEL_LIMIT = 512 * 1024 * 1024
WAV_LIMIT = 2 * 1024 * 1024
TOKEN_LIMIT = 1024 * 1024


def numpy():
    import numpy as np

    return np


def read_bounded(path, limit):
    p = Path(path)
    info = p.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("Expected a regular file within the size limit")
    with p.open("rb") as stream:
        data = stream.read(info.st_size + 1)
    if len(data) != info.st_size:
        raise ValueError("File changed while being read")
    return data


def load_model_bytes(path, sha256):
    if not isinstance(sha256, str) or re.fullmatch(r"[0-9a-fA-F]{64}", sha256) is None:
        raise ValueError("A 64-digit model SHA256 is required")
    data = read_bounded(path, MODEL_LIMIT)
    if hashlib.sha256(data).hexdigest() != sha256.lower():
        raise ValueError("Model SHA256 mismatch")
    return data


def load_tokens(path):
    data = read_bounded(path, TOKEN_LIMIT)
    if hashlib.sha256(data).hexdigest() != TOKENS_SHA256:
        raise ValueError("Token vocabulary SHA256 mismatch")

    def reject_constant(value):
        raise ValueError("Invalid JSON constant")

    tokens = json.loads(data.decode("utf-8"), parse_constant=reject_constant)
    if not isinstance(tokens, list) or len(tokens) != 8408:
        raise ValueError("Invalid token vocabulary")
    if not all(isinstance(t, str) and t for t in tokens):
        raise ValueError("Invalid token entries")
    return tokens


def read_wav(path):
    np = numpy()
    raw = read_bounded(path, WAV_LIMIT)
    if (
        len(raw) < 12
        or raw[:4] != b"RIFF"
        or raw[8:12] != b"WAVE"
        or struct.unpack_from("<I", raw, 4)[0] != len(raw) - 8
    ):
        raise ValueError("Invalid RIFF WAVE header")
    pos = 12
    fmt = None
    samples = None
    while pos < len(raw):
        if pos + 8 > len(raw):
            raise ValueError("Truncated WAV chunk header")
        kind = raw[pos : pos + 4]
        size = struct.unpack_from("<I", raw, pos + 4)[0]
        begin = pos + 8
        end = begin + size
        following = end + (size & 1)
        if following > len(raw):
            raise ValueError("Truncated WAV chunk")
        if kind == b"fmt ":
            if fmt is not None or size < 16:
                raise ValueError("Invalid WAV format chunk")
            tag, channels, rate, byte_rate, align, bits = struct.unpack_from(
                "<HHIIHH", raw, begin
            )
            if tag == 0xFFFE:
                pcm_guid = bytes.fromhex("0100000000001000800000aa00389b71")
                if (
                    size < 40
                    or struct.unpack_from("<H", raw, begin + 16)[0] < 22
                    or struct.unpack_from("<H", raw, begin + 18)[0] != 16
                    or raw[begin + 24 : begin + 40] != pcm_guid
                ):
                    raise ValueError("Expected PCM16 WAVE_FORMAT_EXTENSIBLE")
            elif tag != 1:
                raise ValueError("Expected PCM WAV")
            if (channels, rate, byte_rate, align, bits) != (
                1,
                SAMPLE_RATE,
                SAMPLE_RATE * 2,
                2,
                16,
            ):
                raise ValueError("Expected mono 16 kHz PCM16 WAV")
            fmt = True
        elif kind == b"data":
            if (
                fmt is None
                or samples is not None
                or size % 2
                or not 0 < size <= MAX_SAMPLES * 2
            ):
                raise ValueError("Invalid WAV data or duration")
            samples = raw[begin:end]
        pos = following
    if samples is None:
        raise ValueError("Missing WAV data")
    return np.frombuffer(samples, dtype="<i2").astype("f") / 32768.0


@lru_cache(maxsize=1)
def filter_constants():
    np = numpy()
    # Match the verified 512-point filterbank, excluding the Nyquist bin.
    hz = 16000 * np.arange(256, dtype="f") / 512.0

    def mel(x):
        return np.float32(1127.0) * np.log1p(x / np.float32(700.0))

    bins = mel(hz)
    edges = np.linspace(mel(np.float32(20)), mel(np.float32(8000)), 82, dtype="f")
    low, mid, high = edges[:-2], edges[1:-1], edges[2:]
    rises = (bins[:, None] - low) / (mid - low)
    falls = (high - bins[:, None]) / (high - mid)
    matrix = np.maximum(0.0, np.minimum(rises, falls)).astype("f")
    return matrix, (np.hanning(400) ** 0.85).astype("f")


def audio_array(signal):
    np = numpy()
    x = np.asarray(signal)
    if x.ndim != 1 or x.dtype.kind != "f" or len(x) > MAX_SAMPLES:
        raise ValueError("Expected mono floating point audio up to 40 seconds")
    with np.errstate(over="ignore", invalid="ignore"):
        x = x.astype("f", copy=False)
    if not np.isfinite(x).all():
        raise ValueError("Expected finite mono floating point audio")
    return x


def fbank(signal):
    np = numpy()
    x = audio_array(signal)
    if len(x) < 400:
        return np.empty((0, 80), dtype="f")
    matrix, window = filter_constants()
    frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160]
    frames = frames - frames.mean(axis=1, keepdims=True)
    y = frames.copy()
    y[:, 1:] -= 0.97 * frames[:, :-1]
    y[:, 0] -= 0.97 * frames[:, 0]
    power = (np.abs(np.fft.rfft(y * window, n=512, axis=1)) ** 2).astype("f")
    features = np.log(np.maximum(power[:, :-1] @ matrix, np.finfo("f").eps))
    if not np.isfinite(features).all():
        raise ValueError("Non-finite speech features")
    return features


def enrollment(signal):
    # user:“我希望它能认出自然状态下的我”+(用登记语音作为识别条件，不据此保证身份)
    x = audio_array(signal)
    if len(x) < SAMPLE_RATE:
        raise ValueError("Enrollment must contain at least one second")
    x = x[: SAMPLE_RATE * 5]
    if numpy().ptp(x) == 0:
        raise ValueError("Enrollment must not be silent or constant")
    f = fbank(x)
    return f - f.mean(axis=0)


def groups(tokens):
    # The vocabulary's explicit no-target token vetoes a conflicting path.
    if 8407 in tokens:
        return []
    result = []
    last = 0
    for i, token in enumerate(tokens):
        k = int(token)
        if 2 < k < 8403:
            if k != last:
                result.append((k, i, i + 1))
            else:
                result[-1] = (k, result[-1][1], i + 1)
        last = k
    return result


def decode(pieces):
    # Remove BPE continuation marks and separate adjacent English words.
    out = ""
    continuation = False
    previous_ascii = False
    for piece in pieces:
        more = piece.endswith("@@")
        word = piece[:-2] if more else piece
        ascii_word = bool(word) and word.isascii() and word[0].isalnum()
        if out and ascii_word and previous_ascii and not continuation:
            out += " "
        out += word
        continuation, previous_ascii = more, ascii_word
    return out


def make_engine(model_bytes):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    options.add_session_config_entry("session.inter_op.allow_spinning", "0")
    try:
        engine = ort.InferenceSession(
            model_bytes, sess_options=options, providers=["CPUExecutionProvider"]
        )
    except Exception as exc:
        raise ValueError("Could not load the verified ONNX model") from exc
    engine.disable_fallback()
    if {item.name for item in engine.get_inputs()} != {"features", "enrollment"}:
        raise ValueError("Unexpected model inputs")
    if [item.name for item in engine.get_outputs()] != ["tokens", "confidence"]:
        raise ValueError("Unexpected model outputs")
    return engine


def recognize(engine, signal, reference, tokens):
    np = numpy()
    x = audio_array(signal)
    r = np.asarray(reference)
    if (
        r.ndim != 2
        or r.shape[1] != 80
        or not 70 <= len(r) <= 498
        or r.dtype.kind != "f"
        or not np.isfinite(r).all()
    ):
        raise ValueError("Invalid enrollment features")
    with np.errstate(over="ignore", invalid="ignore"):
        r = r.astype("f", copy=False)
    if not np.isfinite(r).all():
        raise ValueError("Non-finite enrollment features")
    if len(x) < 1600 or np.ptp(x) == 0:
        return {"text": "", "tokens": []}
    f = fbank(x)
    try:
        y, p = engine.run(None, {"features": f, "enrollment": r})
    except Exception as exc:
        raise RuntimeError("CPU inference failed") from exc
    y, p = np.asarray(y), np.asarray(p)
    expected = (len(f) - 3) // 4
    if (
        y.ndim != 1
        or p.ndim != 1
        or len(y) != expected
        or len(p) != expected
        or y.dtype.kind not in "iu"
        or p.dtype.kind != "f"
        or not np.isfinite(p).all()
        or (p < 0).any()
        or (p > 1).any()
        or (y < 0).any()
        or (y >= 8408).any()
    ):
        raise ValueError("Unexpected model output")
    spans = []
    pieces = []
    for token, start, end in groups(y):
        if token >= len(tokens):
            raise ValueError("Token index outside vocabulary")
        pieces.append(tokens[token])
        spans.append(
            {
                "token": tokens[token],
                "time_ms": start * 40 + 42,
                "score": float(p[start:end].max()),
            }
        )
    return {"text": decode(pieces), "tokens": spans}


def elapsed_ms(start, end):
    if end < start:
        raise ValueError("Monotonic clock moved backwards")
    return (end - start) / 1_000_000


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--model-sha256", required=True)
    parser.add_argument("--tokens", required=True, type=Path)
    parser.add_argument("--enroll", required=True, type=Path)
    parser.add_argument("--wav", required=True, type=Path)
    parser.add_argument("--metrics-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        start = time.perf_counter_ns()
        tokens = load_tokens(args.tokens)
        registration = read_wav(args.enroll)
        x = read_wav(args.wav)
        if numpy().array_equal(registration, x):
            raise ValueError("Use separate enrollment and evaluation recordings")
        ref = enrollment(registration)
        engine = make_engine(load_model_bytes(args.model, args.model_sha256))
        result = recognize(engine, x, ref, tokens)
        duration = elapsed_ms(start, time.perf_counter_ns())
        report = {
            "audio_seconds": len(x) / SAMPLE_RATE,
            "elapsed_ms": duration,
            "token_count": len(result["tokens"]),
            "notice": "Offline diagnostic only. Enrollment does not verify identity.",
        }
        if not args.metrics_only:
            report.update(result)
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, OSError, ImportError, RuntimeError) as exc:
        print("hearing_target: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
