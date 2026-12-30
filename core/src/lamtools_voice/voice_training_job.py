"""Private worker for one voice-training job. No network or transcript logging."""
# user:“我提供音频与对应的台词，直接训练出来”+(本机校验、编码、训练、导出；原件不修改)。
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import wave


from .voice_training_audio import _wait, pcm_wave


def _canonical(text):
    return "".join(c.casefold() for c in text if c.isalnum())


def prepare(job, specs, cancelled, progress):
    import numpy as np
    decoded = job / "decoded"
    decoded.mkdir()
    seen = {}
    group = defaultdict(list)
    for j, item in enumerate(specs["examples"]):
        if cancelled():
            raise InterruptedError
        text = item["text"]
        dest = decoded / f"{j:03}.wav"
        try:
            pcm = pcm_wave(Path(item["path"]), dest, Path(specs["ffmpeg"]), cancelled)
            n = len(pcm) // 2
            duration = n / 24000
            # Include a little leading/trailing silence as long as real speech is present.
            x = np.frombuffer(pcm, dtype="<i2")
            active = np.count_nonzero(np.abs(x.astype("int32")) > 160)
            if duration < .75 or duration > 50 or active < min(1800, n//8):
                raise ValueError("audio_duration")
            chars = len(_canonical(text))
            if not 2 <= chars <= 580 or chars / duration > 28 or (duration >= 5 and chars / duration < .65):
                raise ValueError("text_match")
            sig = hashlib.sha256(pcm).hexdigest()
            canonical = _canonical(text)
            if sig in seen:
                if canonical != seen[sig]:
                    raise ValueError("text_match")
                continue
            seen[sig] = canonical
            # Preserve final phonemes; only the end is padded to the 12.5Hz frame boundary.
            with wave.open(str(dest), "wb") as f:
                f.setparams((1, 2, 24000, 0, "NONE", ""))
                f.writeframes(pcm + b"\0" * (2 * (-n % 1920)))
            group[canonical].append((dest, text, duration))
        except (OSError, ValueError, wave.Error) as exc:
            raise ValueError(f"sample_{j+1}_{str(exc) if str(exc) in ('audio_duration','text_match') else 'audio'}") from None
        progress("checking", 8 + 11 * (j+1) // len(specs["examples"]))
    if len(seen) < 10 or len(group) < 9 or sum(row[2] for rows in group.values() for row in rows) < 22:
        raise ValueError("few_samples")
    # Keep repeated canonical transcripts in the same partition. Never use
    # validation audio to derive the speaker embedding or optimize the model.
    ordered = sorted(group, key=lambda k: hashlib.sha256(k.encode("utf8")).digest())
    held = set(ordered[: max(2, round(.15 * len(ordered)))])
    train, valid = [], []
    train_rows = [(i, row) for key in ordered if key not in held for i, row in enumerate(group[key])]
    ordered_rows = [*[(row, False) for _, row in train_rows],
                    *((row, True) for key in ordered if key in held for row in group[key])]
    codec = Path(specs["codec"])
    base = Path(specs["base"])
    binary = Path(specs["qwen_codec"])
    for j, ((wav, text, _duration), validation) in enumerate(ordered_rows):
        flags = ["--model", str(codec), "-i", str(wav)]
        if not validation:
            flags += ["--talker", str(base)]
        # By default the bundled binary selects its available CUDA backend. Setting
        # this in the worker keeps all command arguments/data strictly local.
        _wait([str(binary), *flags], cwd=binary.parent, cancelled=cancelled, timeout=90)
        codes = wav.with_suffix(".rvq")
        speaker = wav.with_suffix(".spk")
        if not codes.is_file() or codes.stat().st_size % 22 or not codes.stat().st_size:
            raise ValueError("codec")
        if not validation and (not speaker.is_file() or speaker.stat().st_size != 8192):
            raise ValueError("speaker")
        (valid if validation else train).append({"text": text, "codes": codes, "speaker": speaker})
        progress("encoding", 20 + 19*(j+1)//len(ordered_rows))
    if len(train) < 8 or len(valid) < 2:
        raise ValueError("few_samples")
    return train, valid


def run(manifest: Path):
    # The three job output paths are assigned by the private parent, not supplied by the UI.
    job = manifest.parent
    model_out = job / "trained"
    signal = job / "cancel"
    cancelled = signal.exists
    l = json.loads(manifest.read_bytes())
    os.environ["GGML_BACKEND"] = "CUDA0"
    os.environ["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
    os.environ["OMP_NUM_THREADS"] = "2"
    def status(phase, progress):
        print(json.dumps({"phase": phase, "progress": int(progress)}, separators=(",", ":")), flush=True)

    from .voice_training_math import train_model
    train, valid = prepare(job, l, cancelled, status)
    scores = train_model(Path(l["base"]), train, valid, model_out, status, cancelled, compact=l.get("shared_base") is True)
    # A short holdout is noisy: only block gross degradation, not a tiny loss fluctuation.
    if scores["selected_holdout_loss"] > 1.35 * scores["baseline_holdout_loss"]:
        raise ValueError("quality")
    with (model_out / "training.json").open("x", encoding="utf-8") as f:
        json.dump(scores, f, ensure_ascii=False)
    status("validating", 95)


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except InterruptedError:
        print('{"issue":"cancelled"}', flush=True)
        raise SystemExit(1)
    except Exception as exc:
        # Don't echo a transcript, filename, or any model error text into an IPC log.
        issue = str(exc)
        if type(exc).__name__ == "OutOfMemoryError" or "cuda out of memory" in issue.lower():
            issue = "memory"
        recognized = {"gpu", "audio", "codec", "few_samples", "base", "train", "speaker", "quality", "memory",
                      "timeout", "format"}
        if re.fullmatch(r"sample_[0-9]{1,3}_(audio|audio_duration|text_match)", issue) or issue in recognized:
            code = issue
        else:
            code = "engine"
        print(json.dumps({"issue": code}), flush=True)
        raise SystemExit(1)