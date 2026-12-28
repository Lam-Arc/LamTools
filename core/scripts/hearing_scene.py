"""Fit a separate Windows speaker profile from verified single-speaker time ranges.

Uses the original enrollment for the reading anchor and optional pitch bank.
Does not change the source profile or open a microphone.
"""

import argparse
import csv
import hashlib
import shutil
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from lamtools_voice.dictation_worker import verified_runtime
from lamtools_voice.hearing_profile import _save, fit
from lamtools_voice.hearing_range import FILENAME
from lamtools_voice.hearing_tracker import SPEAKER_MODELS, Tracker, embed, speaker_head


# user:“它能认出自然状态下的我”+(在自然谈话中单独选取本人和旁人，不能跨越发言边界)
def clips(wav, marks):
    groups = {"user": [], "other": []}
    counts = dict.fromkeys(groups, 0)
    seen = set()
    last = 0
    total = 0
    with (
        wave.open(str(wav), "rb") as src,
        marks.open(encoding="utf-8-sig", newline="") as f,
    ):
        if (src.getframerate(), src.getsampwidth(), src.getnchannels()) != (
            16000,
            2,
            1,
        ):
            raise ValueError("Expected mono 16-bit 16 kHz PCM WAV")
        rows = csv.reader(f, strict=True)
        if next(rows, None) != ["start_ms", "end_ms", "role"]:
            raise ValueError("Expected start_ms,end_ms,role")
        for number, row in enumerate(rows, 2):
            if (
                len(row) != 3
                or not all(
                    s.isascii() and s.isdecimal() and len(s) <= 10 for s in row[:2]
                )
                or row[2] not in groups
            ):
                raise ValueError(f"Invalid row {number}")
            a, b, role = int(row[0]), int(row[1]), row[2]
            total += b - a
            if (
                a < last
                or not 580 <= b - a <= 30000
                or total > 300000
                or b * 16 > src.getnframes()
            ):
                raise ValueError(f"Check bounds, order and duration at row {number}")
            last = b
            src.setpos(a * 16)
            raw = src.readframes((b - a) * 16)
            if len(raw) != (b - a) * 32:
                raise ValueError(f"Truncated audio at row {number}")
            key = hashlib.sha256(raw).digest()
            if key in seen:
                raise ValueError("duplicate audio segment")
            seen.add(key)
            x = np.frombuffer(raw, "<i2").astype("f") / 32768
            if np.mean(x * x) < 1e-9 or np.mean(np.abs(x) > 0.99) > 0.05:
                raise ValueError(f"Silent or clipped example at row {number}")
            counts[role] += 1
            for width in (960, 1600):
                for off in range(0, max(50, b - a - width + 120), 560):
                    groups[role].append(x[off * 16 : (off + width) * 16])
    if min(counts.values()) < 5:
        raise ValueError("Select at least five separate examples for each role")
    return groups


# user:“不需要选择环境”+(生成可独立比较的档案，不在日常使用中添加模式开关)
def create(src, dst, assets, wav, marks):
    if dst.exists() or dst.is_symlink():
        raise FileExistsError("Choose a new output directory")
    if src.resolve() in dst.resolve().parents:
        raise ValueError("Choose a destination outside the source profile")
    if any((p / ".git").exists() for p in dst.resolve().parents):
        raise ValueError("Store profiles outside source repositories")
    parts = clips(wav, marks)
    api = verified_runtime(assets, "mixed")
    original = Tracker(api, src)
    pitch = src / FILENAME
    if pitch.exists() and not original.range_banks:
        raise ValueError("Invalid source range profile")
    dst.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=dst.parent) as tmp:
        stage = Path(tmp) / "profile"
        stage.mkdir()
        for i, name in enumerate(SPEAKER_MODELS):
            (stage / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src / name, stage / name)
            head = speaker_head(api, stage, name)

            def vectors(head, role):
                return [v for x in parts[role] if (v := embed(head, x)) is not None]

            params = fit(vectors(head, "user"), vectors(head, "other"))
            _save(stage / f"trial{i}.dat", params)
            anchor = f"read{i}.dat"
            shutil.copyfile(src / anchor, stage / anchor)
            del head
        if original.range_banks:
            shutil.copyfile(pitch, stage / FILENAME)
        candidate = Tracker(api, stage)
        if bool(candidate.range_banks) != bool(original.range_banks) or not all(
            np.array_equal(x, y)
            for x, y in zip(candidate.read, original.read, strict=True)
        ):
            raise ValueError("Reference verification failed")
        del candidate
        if dst.exists() or dst.is_symlink():
            raise FileExistsError("Output already exists")
        stage.rename(dst)
    return {role: len(q) for role, q in parts.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("profile", "output", "assets", "wav", "marks"):
        parser.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    try:
        counts = create(args.profile, args.output, args.assets, args.wav, args.marks)
    except (ValueError, RuntimeError, OSError, wave.Error, EOFError, csv.Error) as e:
        parser.error(str(e) or "Unable to create the candidate profile")
    print(
        "Candidate verified. Compare separate recordings before use. Training windows:",
        counts,
    )


if __name__ == "__main__":
    main()
