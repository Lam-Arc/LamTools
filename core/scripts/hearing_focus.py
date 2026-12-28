"""Make an aligned raw/focused pair from local mono WAV files, without ASR or device access.

Model interface: VoxLock by Arbaz Siddiqui, ONNX v2. The weights are not
bundled. See agent_docs/realtime_hearing.md for attribution and model hashes.
"""

import argparse
import hashlib
import json
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

N = 512
HOP = 128
STEP = 2560
LATENCY = N - HOP
ENVELOPE = (np.sin(np.pi * np.arange(N) / N) ** 4).astype("f")
WEIGHTS = {
    "enroll.onnx": "81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29",
    "chunk_int8.onnx": "c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172",
}


def reference(x):
    if x.ndim != 1 or len(x) < 48000 or not np.isfinite(x).all():
        raise ValueError("record three seconds of speech")
    x = x[:480000]
    energy = np.r_[0.0, np.cumsum(x * x, dtype="d")]
    i = int(np.argmax((energy[48000:] - energy[:-48000])[::STEP])) * STEP
    y = np.asarray(x[i : i + 48000], dtype="f")
    if np.mean(y * y) < 1e-7:
        raise ValueError("quiet registration")
    return y.copy()


class Encoder:
    def __init__(self, path, threads=2):
        params = []
        for (name, digest), size in zip(
            WEIGHTS.items(), (21023799, 56560589), strict=True
        ):
            with (path / name).open("rb") as f:
                data = f.read(size + 1)
            if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
                raise ValueError("Incorrect model digest for " + name)
            params.append(data)
        import onnxruntime as ort

        opt = ort.SessionOptions()
        opt.intra_op_num_threads = threads
        opt.inter_op_num_threads = 1
        opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.graphs = [
            ort.InferenceSession(data, opt, providers=["CPUExecutionProvider"])
            for data in params
        ]

    def enroll(self, v):
        a = self.graphs[0].run(["enroll_n", "k", "v"], {"enroll": v[None]})
        return dict(zip(["enroll_n", "k", "v"], a, strict=True))

    def step(self, x, ref, state):
        h, c = state
        frames, h1, c1 = self.graphs[1].run(
            ["frames", "h_out", "c_out"], dict(ref, wav=x[None], h=h, c=c)
        )
        return frames[0], (h1, c1)


# user:“几个人同时开口”+(用已收到的单麦声音和单独的登记音建立第二条对照音轨)
class Focus:
    def __init__(self, net, voice):
        self.net = net
        self.condition = net.enroll(reference(voice))
        self.reset()

    def reset(self):
        self.memory = tuple(np.zeros((6, 32, 256), dtype="f") for i in range(2))
        self.history = None
        self.residue = np.zeros((2, LATENCY), dtype="f")

    def feed(self, packet):
        if packet.shape != (STEP,) or not np.isfinite(packet).all():
            raise ValueError("160ms mono required")
        first = self.history is None
        lead = packet[N // 2 : 0 : -1] if first else self.history
        x = np.concatenate([lead, packet]).astype("f", copy=False)
        f, memory = self.net.step(x, self.condition, self.memory)
        count = (len(x) - LATENCY) // HOP
        if (
            f.shape != (count, N)
            or not np.isfinite(f).all()
            or any(not np.isfinite(v).all() for v in memory)
        ):
            raise ValueError("bad prediction")
        t = np.zeros((2, len(x)), dtype="f")
        t[:, :LATENCY] = self.residue
        # Each of four interleaved frame sequences contributes once per bin.
        for i in range(4):
            part = f[i::4].reshape(-1)
            window = slice(i * HOP, i * HOP + part.size)
            t[0, window] += part
            t[1, window].reshape(-1, N)[:] += ENVELOPE
        self.residue = t[:, -LATENCY:].copy()
        self.history = x[-LATENCY:].copy()
        self.memory = memory
        valid = t[:, (N // 2 if first else 0) : -LATENCY]
        # Restore the model-specific output polarity and nominal scale.
        signal = valid[0] * (-0.5) / np.maximum(valid[1], 1e-10)
        if not np.isfinite(signal).all():
            raise ValueError("invalid audio")
        return np.pad(signal, (LATENCY, 0)) if first else signal


RATE = 16000


def validate(src):
    if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (
        1,
        2,
        RATE,
    ) or src.getnframes() == 0:
        raise ValueError("Use nonempty 16 kHz mono 16-bit PCM WAV files.")
    src.setpos(src.getnframes() - 1)
    if len(src.readframes(1)) != 2:
        raise ValueError("Truncated WAV.")
    src.rewind()


def read(src, n):
    data = src.readframes(n)
    if len(data) != n * 2:
        raise ValueError("Truncated WAV.")
    return np.frombuffer(data, dtype="<i2").astype("f") / 32768


def pcm(samples):
    return np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2").tobytes()


# user:“朋友插话时，它知道那是朋友”+(保存同延迟的完整原声供复核，提取结果不负责判断身份)
def render(src, focus, original, focused, same_length):
    frames = src.getnframes()
    total = frames if same_length else frames + LATENCY
    for writer in (original, focused):
        writer.setparams((1, 2, RATE, total, "NONE", ""))
    last = np.zeros(LATENCY, "f")
    count = clipped = slow = 0
    seconds = longest = 0.0
    for offset in range(0, total, STEP):
        valid = min(STEP, max(0, frames - offset))
        block = np.zeros(STEP, "f")
        if valid:
            block[:valid] = read(src, valid)
            count += 1
        aligned = np.concatenate([last, block])
        last = aligned[-LATENCY:].copy()
        start = time.perf_counter()
        enhanced = focus.feed(block)
        cost = time.perf_counter() - start
        if valid:
            seconds += cost
            longest = max(longest, cost)
            slow += int(cost > STEP / RATE)
        take = min(STEP, total - offset)
        clipped += int(np.count_nonzero((enhanced[:take] * 32768).round() > 32767))
        clipped += int(np.count_nonzero((enhanced[:take] * 32768).round() < -32768))
        original.writeframesraw(pcm(aligned[:take]))
        focused.writeframesraw(pcm(enhanced[:take]))
    if original.tell() != total or focused.tell() != total:
        raise RuntimeError("Incomplete tracks.")
    return {
        "frames": total,
        "delay_samples": LATENCY,
        "sample_rate": RATE,
        "input_packets": count,
        "clipped_samples": clipped,
        "over_160ms": slow,
        "max_ms": round(longest * 1000, 3),
        "mean_ms": round(seconds * 1000 / count, 3),
        "same_length": same_length,
    }


def convert(src, ref, out, model, *, same_length=False):
    if out.exists() or out.is_symlink():
        raise FileExistsError("Choose a new output directory.")
    if any((parent / ".git").exists() for parent in out.resolve().parents):
        raise ValueError("Keep recordings outside source repositories.")
    if src.samefile(ref):
        raise ValueError("The solo sample must be a different recording.")
    with wave.open(str(ref), "rb") as speech:
        validate(speech)
        sample = read(speech, min(speech.getnframes(), 30 * RATE))
    with wave.open(str(src), "rb") as audio:
        validate(audio)
        engine = Focus(model, sample)
        # Complete and close both WAV files before exposing the destination.
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            stage = Path(tmp) / "pair"
            stage.mkdir()
            with (
                wave.open(str(stage / "original.wav"), "wb") as raw,
                wave.open(str(stage / "focused.wav"), "wb") as filtered,
            ):
                report = render(audio, engine, raw, filtered, same_length)
            (stage / "metrics.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf8"
            )
            if out.exists() or out.is_symlink():
                raise FileExistsError("Output already exists.")
            stage.rename(out)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wav", type=Path, required=True, help="Recording to compare")
    parser.add_argument(
        "--solo",
        type=Path,
        required=True,
        help="Earlier target-only audio, at least 3 seconds",
    )
    parser.add_argument(
        "--models",
        type=Path,
        required=True,
        help="Pinned VoxLock v2 enrollment and int8 chunk models",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="New private output directory outside source repositories",
    )
    parser.add_argument(
        "--same-length",
        action="store_true",
        help="Keep input length by trimming the last 24 ms from both tracks",
    )
    args = parser.parse_args()
    try:
        net = Encoder(args.models)
        result = convert(
            args.wav, args.solo, args.out, net, same_length=args.same_length
        )
    except ImportError:
        parser.error("This comparison requires the optional onnxruntime package.")
    except (ValueError, OSError, RuntimeError, EOFError, wave.Error) as e:
        parser.error(str(e) or "Unable to process WAV.")
    print(json.dumps(result))
    print(
        "Keep the original. The focused track can omit the target or retain other speakers."
    )


if __name__ == "__main__":
    main()
