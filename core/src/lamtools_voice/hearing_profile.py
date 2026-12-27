"""Create an offline, current-account Windows hearing profile. No device or service."""

# user:“准确识别目标对象语音”+(跨账户只由用户提供的干净语音重新注册，拒绝覆盖已有档案)
import argparse
import hashlib
import shutil
import wave
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .dictation_worker import verified_runtime
from .hearing_tracker import SPEAKER_MODELS, Tracker, embed, protect, speaker_head, unit


def windows(audio):
    n = 20480
    frames = []
    for i in range(0, len(audio) - n + 1, n):
        x = audio[i : i + n]
        if np.mean(x * x) > 1e-5 and np.mean(abs(x) > 0.99) < 0.05:
            frames.append(x)
    if len(frames) < 5:
        raise ValueError("Use at least 10 seconds of clear speech per file")
    return frames


def _read(path):
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, 16000):
            raise ValueError("Expected mono 16-bit 16 kHz PCM WAV")
        return np.frombuffer(w.readframes(45 * 16000), "<i2").astype("f") / 32768


def fit(positive, negative):
    # Class-balanced ridge discriminant, independent of the number of speakers recorded.
    p, n = (np.asarray(group, dtype="f") for group in (positive, negative))
    if min(len(p), len(n)) < 5 or not np.isfinite(p).all() or not np.isfinite(n).all():
        raise ValueError("Insufficient valid enrollment")
    x = np.vstack([p, n])
    y = np.r_[np.ones(len(p)), -np.ones(len(n))]
    weight = np.r_[np.full(len(p), 0.5 / len(p)), np.full(len(n), 0.5 / len(n))]
    center = weight @ x
    data = x - center
    coef = np.linalg.solve(
        data.T @ (weight[:, None] * data) + 0.025 * np.eye(x.shape[1]),
        data.T @ (weight * y),
    )
    if np.linalg.norm(coef) < 1e-6 or np.linalg.norm(p.mean(0)) < 1e-6:
        raise ValueError("No speaker contrast")
    axis = unit(coef)
    return {"owner": unit(p.mean(0)), "axis": axis, "bias": float(center @ axis)}


def _save(path, values):
    data = BytesIO()
    np.savez(data, **values)
    path.write_bytes(protect(data.getvalue()))


def create(dst, assets, models, target, background, *, voice_range=False):
    if dst.exists():
        raise FileExistsError("Profile exists. Choose an unused output directory.")
    if len(target) != 3 or not 1 <= len(background) <= 8:
        raise ValueError("Provide three enrollment clips and 1-8 non-target clips")
    seen = set()

    def examples(paths):
        parts = []
        for path in paths:
            frames = windows(_read(path))
            digest = hashlib.sha256(np.concatenate(frames).tobytes()).digest()
            if digest in seen:
                raise ValueError("duplicate enrollment audio")
            seen.add(digest)
            parts.extend(frames)
        return parts

    pos, neg = examples(target), examples(background)
    if any((p / ".git").exists() for p in dst.resolve().parents):
        raise ValueError("Store profiles outside source repositories")
    api = verified_runtime(assets, "mixed")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dst.parent) as folder:
        stage = Path(folder) / "profile"
        stage.mkdir()
        addon = {}
        for i, name in enumerate(SPEAKER_MODELS):
            copy = stage / name
            copy.parent.mkdir(exist_ok=True)
            shutil.copyfile(models / name, copy)
            model = speaker_head(api, stage, name)
            enrolled = [v for x in pos if (v := embed(model, x)) is not None]
            contrast = [v for x in neg if (v := embed(model, x)) is not None]
            params = fit(enrolled, contrast)
            _save(stage / f"trial{i}.dat", params)
            _save(stage / f"read{i}.dat", {"center": params["owner"]})
            if voice_range:
                from .hearing_range import make_centers

                addon[f"positive{i}"] = make_centers(model, pos, embed)
                addon[f"contrast{i}"] = make_centers(model, neg, embed)
                addon[f"read{i}"] = params["owner"]
            del model
        if voice_range:
            from .hearing_range import FILENAME

            _save(stage / FILENAME, addon)
        # Re-open both models and decrypt both sets before making the profile visible.
        loaded = Tracker(api, stage)
        if voice_range and loaded.range_banks is None:
            raise ValueError("Range profile verification failed")
        stage.rename(dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--target", type=Path, nargs=3, required=True)
    parser.add_argument("--background", type=Path, nargs="+", required=True)
    parser.add_argument(
        "--voice-range",
        action="store_true",
        help="Build encrypted alternate-pitch references during enrollment",
    )
    opt = parser.parse_args()
    create(
        opt.output,
        opt.assets,
        opt.models,
        opt.target,
        opt.background,
        voice_range=opt.voice_range,
    )
    print("Profile created and re-opened under this Windows account.")


if __name__ == "__main__":
    main()
