"""Compare a local microphone array against its first channel (offline WAV only)."""

import argparse
import wave
from pathlib import Path

import numpy as np

RATE = 16000
PACKET = 2560
HOP = 256
SIZE = 2 * HOP
WINDOW = np.sin(np.pi * (np.arange(SIZE) + 0.5) / SIZE)


def spectrum(audio):
    frames = np.lib.stride_tricks.sliding_window_view(audio, SIZE, axis=0)[::HOP]
    return np.fft.rfft(frames * WINDOW, axis=-1).transpose(0, 2, 1)


def spatial_shape(audio):
    if (
        len(audio) < RATE
        or not np.isfinite(audio).all()
        or np.max(np.abs(audio)) < 1e-6
    ):
        raise ValueError("Calibration needs at least one second of non-silent audio.")
    channels = audio.shape[1]
    # A copied, inverted or silent input gives no independent direction cue.
    gram = np.einsum("ni,nj->ij", audio, audio, dtype=np.float64)
    level = np.sqrt(np.diag(gram))
    if np.any(level < 1e-6):
        raise ValueError("Silent calibration channel.")
    similarity = gram / np.outer(level, level)
    if np.any(np.abs(np.triu(similarity, 1)) >= 1 - 1e-10):
        raise ValueError("Repeated calibration channels. Use independent microphones.")
    matrix = np.zeros((HOP + 1, channels, channels), complex)
    for start in range(0, len(audio) - SIZE + 1, 256 * HOP):
        part = spectrum(audio[start : start + 257 * HOP])
        matrix += np.einsum("tfc,tfd->fcd", part, part.conj(), optimize=True)
    matrix /= len(audio) // HOP - 1
    power = np.trace(matrix, axis1=1, axis2=2).real / channels
    return (
        matrix / np.maximum(power, 1e-10)[:, None, None]
        + np.eye(channels)[None] * 0.035
    )


# user:“甚至几个人同时开口”+(从已收到的同步麦克风信号估计目标方向，单路原声另保留)
class SpatialFilter:
    """Use an earlier solo recording and an unlabelled scene in the same layout."""

    def __init__(self, solo, scene):
        if (
            solo.ndim != 2
            or scene.ndim != 2
            or solo.shape[1] != scene.shape[1]
            or solo.shape[1] not in (2, 8)
        ):
            raise ValueError("Use two or eight synchronous microphone channels.")
        self.channels = solo.shape[1]
        target = spatial_shape(solo)
        room = spatial_shape(scene)
        self.target = np.linalg.inv(target)
        self.room = np.linalg.inv(room)
        self.log_ratio = np.linalg.slogdet(room)[1] - np.linalg.slogdet(target)[1]
        self.reset()

    def reset(self):
        self.previous = np.zeros(HOP + 1)
        self.last = np.zeros((HOP, self.channels))
        self.tail = np.zeros(HOP)
        self.first = True

    def _project(self, f):
        def power(matrix):
            return np.maximum(
                1e-16,
                np.einsum("tfi,fij,tfj->tf", f.conj(), matrix, f, optimize=True).real,
            )

        # Log ratio of two angular Gaussian densities. It is evidence about
        # position and acoustics, not a calibrated probability of identity.
        ratio = self.log_ratio + self.channels * np.log(
            power(self.room) / power(self.target)
        )
        score = np.clip(ratio, -5, 5)
        pad = np.pad(score, ((0, 0), (1, 1)), mode="edge")
        smooth = 0.25 * pad[:, :-2] + 0.5 * score + 0.25 * pad[:, 2:]
        prior = np.vstack((self.previous, smooth[:-1]))
        self.previous = smooth[-1].copy()
        z = 0.75 * smooth + 0.25 * prior

        # Use a broad speech band so one loud tone cannot decide the frame.
        energy = np.sqrt(np.sum(np.abs(f[:, 8:145]) ** 2, axis=2))
        weight = np.sqrt(energy)
        center = np.sum(weight * z[:, 8:145], axis=1) / (np.sum(weight, axis=1) + 1e-12)
        if self.channels == 8:
            gain = 0.10 + 0.90 / (
                1 + np.exp(-1.10 * (z + 0.80 + 0.42 * center[:, None]))
            )
        else:
            gain = 0.06 + 0.94 / (
                1 + np.exp(-1.85 * (z + 0.22 + 0.80 * center[:, None]))
            )
        return f[:, :, 0] * gain

    def feed(self, audio):
        if (
            audio.ndim != 2
            or audio.shape[1] != self.channels
            or not len(audio)
            or len(audio) % HOP
            or not np.isfinite(audio).all()
        ):
            raise ValueError(
                "Expected finite, synchronized blocks in multiples of 256 frames."
            )
        f = spectrum(np.concatenate((self.last, audio)))
        frames = np.fft.irfft(self._project(f), n=SIZE, axis=-1) * WINDOW
        out = frames[:, :HOP].copy()
        out[0] += self.tail
        out[1:] += frames[:-1, HOP:]
        if self.first:
            out[0] = 0
            self.first = False
        self.tail = frames[-1, HOP:].copy()
        self.last = audio[-HOP:].copy()
        return out.ravel()

    def finish(self):
        end = self.feed(np.zeros_like(self.last))
        self.reset()
        return end


def validate(wav, channels=None):
    m = wav.getnchannels()
    if (
        m not in (2, 8)
        or (channels and channels != m)
        or wav.getsampwidth() != 2
        or wav.getframerate() != RATE
        or not wav.getnframes()
    ):
        raise ValueError(
            "Use nonempty matching 16 kHz, 16-bit, 2- or 8-channel PCM WAV files."
        )
    wav.setpos(wav.getnframes() - 1)
    if len(wav.readframes(1)) != 2 * m:
        raise ValueError("Truncated WAV.")
    wav.rewind()
    return m


def read(wav, n):
    data = wav.readframes(n)
    m = wav.getnchannels()
    if len(data) != 2 * m * n:
        raise ValueError("Truncated WAV.")
    return np.frombuffer(data, dtype="<i2").reshape(-1, m).astype("f") / 32768


def calibration(path, channels, seconds):
    with wave.open(str(path), "rb") as wav:
        validate(wav, channels)
        return read(wav, min(wav.getnframes(), seconds * RATE))


def render(wav, layer, limit):
    n = wav.getnframes()
    previous = np.zeros(HOP)
    remaining = limit
    for start in range(0, n, PACKET):
        block = read(wav, min(PACKET, n - start))
        if layer is None:
            delayed = np.concatenate((previous, block[:, 0]))
            y, previous = delayed[:-HOP], delayed[-HOP:]
        else:
            y = layer.feed(np.pad(block, ((0, -len(block) % HOP), (0, 0))))
        yield y[:remaining]
        remaining -= min(len(y), remaining)
    if remaining:
        yield (previous if layer is None else layer.finish())[:remaining]


# user:“听懂我说的每一句话”+(只新建供同一时间轴对照的单声道副本，不改原始录音)
def convert(src, out, solo, scene, *, same_length=False):
    if (solo is None) != (scene is None):
        raise ValueError("Use both calibration inputs or first-channel mode.")
    if out.suffix.lower() != ".wav" or any(
        (p / ".git").exists() for p in out.resolve().parents
    ):
        raise ValueError("Choose a new WAV output outside source repositories.")
    if solo is not None and (
        src.samefile(solo) or src.samefile(scene) or solo.samefile(scene)
    ):
        raise ValueError("Use distinct earlier recordings for calibration.")
    with wave.open(str(src), "rb") as wav:
        m = validate(wav)
        layer = None
        if solo is not None:
            layer = SpatialFilter(calibration(solo, m, 30), calibration(scene, m, 110))
        count = wav.getnframes() + (0 if same_length else HOP)
        with out.open("xb") as dest, wave.open(dest, "wb") as writer:
            writer.setparams((1, 2, RATE, count, "NONE", ""))
            for y in render(wav, layer, count):
                writer.writeframesraw(
                    np.clip(np.rint(y * 32768), -32768, 32767).astype("<i2").tobytes()
                )
            if writer.tell() != count:
                raise RuntimeError("Output length mismatch.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--wav", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--first", action="store_true", help="First microphone with matching delay"
    )
    mode.add_argument("--solo", type=Path, help="Earlier target-only audio")
    p.add_argument(
        "--scene", type=Path, help="Earlier mixed audio from the same microphones"
    )
    p.add_argument(
        "--same-length",
        action="store_true",
        help="Keep the 16 ms leading silence and trim 16 ms from the end",
    )
    args = p.parse_args()
    try:
        convert(args.wav, args.out, args.solo, args.scene, same_length=args.same_length)
    except (ValueError, EOFError, OSError, wave.Error, np.linalg.LinAlgError) as e:
        p.error(str(e) or "Invalid WAV file.")
    print("mono 16000 Hz, alignment delay 16 ms")


if __name__ == "__main__":
    main()
