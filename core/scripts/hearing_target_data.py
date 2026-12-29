"""Select and verify the public AISHELL-1 target-speaker experiment.

The transcript must be the original aishell_transcript_v0.8.txt. Audio may
be in the native wav/train/Sxxxx or wav/dev/Sxxxx layout, or in a flat
directory of UID.wav files. No files are downloaded or written.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import re
import struct
import sys
import wave
from pathlib import Path

TRANSCRIPT_SHA256 = "b5f33b9e0b47548e20a5ea4e504297f80df41d559133924c4e5b7b544c15b5c4"
SELECTION_SHA256 = "1644ddf2794bcd6febbe32755ea9ba8923eb6e1737510cccaf42a08112034c8b"
# SHA-256 of the concatenated binary SHA-256 digests in selection order.
AUDIO_SHA256 = "69428686425a10b87e28c8d95b1ab0d16612255001bdc1f53091a6c5e8aa0025"
MAX_WAV_BYTES = 1_500_000
MAX_TRANSCRIPT_BYTES = 32 * 1024 * 1024
_UID = re.compile(r"BAC009(S[0-9]{4})W[0-9]{4}")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bounded_read(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular file")
    if path.stat().st_size > limit:
        raise ValueError("File exceeds size limit")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File exceeds size limit")
    return data


def _choose(text: str) -> list[dict]:
    by: dict[str, list[tuple[str, str]]] = {}
    seen_ids: set[str] = set()
    for line in text.splitlines():
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            raise ValueError("Invalid transcript line")
        match = _UID.fullmatch(parts[0])
        if match is None or parts[0] in seen_ids:
            raise ValueError("Invalid or duplicate utterance ID")
        seen_ids.add(parts[0])
        speaker = match[1]
        number = int(speaker[1:])
        if 2 <= number <= 763:
            canonical = "".join(c for c in parts[1].casefold() if c.isalnum())
            by.setdefault(speaker, []).append((parts[0], canonical))

    # user:“我希望它能认出自然状态下的我”+(隔离训练、开发和保留说话人，登记语音与评估语音分开)
    rng = random.Random(20261229)
    used: set[str] = set()
    out: list[dict] = []
    for split, count, low, high, population in (
        ("train", 96, 2, 723, 340),
        ("dev", 24, 724, 763, 40),
    ):
        speakers = sorted(s for s in by if low <= int(s[1:]) <= high)
        if len(speakers) != population:
            raise ValueError("Unexpected speaker population")
        rng.shuffle(speakers)
        for i, speaker in enumerate(speakers[:count]):
            pool = sorted(by[speaker])
            rng.shuffle(pool)
            chosen: list[str] = []
            for uid, sentence in pool:
                if not sentence or sentence in used:
                    continue
                used.add(sentence)
                chosen.append(uid)
                if len(chosen) == 6:
                    break
            if len(chosen) != 6:
                raise ValueError("Insufficient distinct utterances")
            out.append(
                {
                    "split": split,
                    "speaker": speaker,
                    "role": split if split == "train" or i < 12 else "reserved",
                    "files": chosen,
                }
            )
    return out


def _transcript(transcript: Path) -> str:
    data = _bounded_read(transcript, MAX_TRANSCRIPT_BYTES)
    if _sha(data) != TRANSCRIPT_SHA256:
        raise ValueError("Transcript digest mismatch")
    return data.decode("utf8")


def verified_labels(transcript: Path) -> dict[str, str]:
    # user:“听懂我说的每一句话”+(校验后直接使用同一份文本，保留原始大小写)
    labels = {}
    for line in _transcript(transcript).splitlines():
        fields = line.split()
        if len(fields) < 2 or fields[0] in labels:
            raise ValueError("Invalid transcript")
        labels[fields[0]] = "".join(fields[1:])
    return labels


def select(transcript: Path) -> list[dict]:
    """Return the pinned speaker rows. The first two files are enrollment only."""
    rows = _choose(_transcript(transcript))
    encoded = json.dumps(rows, indent=1).encode("utf8")
    if _sha(encoded) != SELECTION_SHA256:
        raise ValueError("Selection digest mismatch")
    return rows


def _read_wav(path: Path) -> str:
    data = _bounded_read(path, MAX_WAV_BYTES)
    if (
        len(data) < 44
        or data[:4] != b"RIFF"
        or data[8:12] != b"WAVE"
        or int.from_bytes(data[4:8], "little") != len(data) - 8
    ):
        raise ValueError("Invalid WAV container")
    try:
        with wave.open(io.BytesIO(data), "rb") as f:
            if (
                f.getnchannels(),
                f.getsampwidth(),
                f.getframerate(),
                f.getcomptype(),
            ) != (1, 2, 16000, "NONE"):
                raise ValueError("Expected mono 16-bit 16 kHz PCM")
            n = f.getnframes()
            if n <= 0 or n * 2 > len(data) or len(f.readframes(n)) != n * 2:
                raise ValueError("Invalid WAV frame count")
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValueError("Invalid WAV") from exc
    return _sha(data)


def _safe_path(root: Path, relative: Path) -> Path:
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsafe audio path")
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Linked audio path")
    return path


def audio_paths(rows: list[dict], wav_root: Path) -> dict[str, Path]:
    """Map selected UIDs to regular files in one supported audio layout."""
    if wav_root.is_symlink() or not wav_root.is_dir():
        raise ValueError("Expected a regular audio directory")
    root = wav_root.resolve()
    flat = any(p.suffix.lower() == ".wav" for p in root.iterdir())
    native = any((root / split).exists() for split in ("train", "dev"))
    if flat == native:
        raise ValueError("Expected exactly one audio layout")
    paths: dict[str, Path] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("Invalid selection row")
        split, speaker, files = row.get("split"), row.get("speaker"), row.get("files")
        if (
            split not in ("train", "dev")
            or not isinstance(speaker, str)
            or not re.fullmatch(r"S[0-9]{4}", speaker)
            or not isinstance(files, list)
        ):
            raise ValueError("Invalid selection row")
        for uid in files:
            match = _UID.fullmatch(uid) if isinstance(uid, str) else None
            if match is None or match[1] != speaker or uid in paths:
                raise ValueError("Invalid or duplicate selected ID")
            relative = Path(uid + ".wav")
            if native:
                relative = Path(split) / speaker / relative
            path = _safe_path(root, relative)
            if not path.is_file():
                raise ValueError("Missing audio file")
            paths[uid] = path
    return paths


def verify(transcript: Path, wav_root: Path) -> tuple[list[dict], dict[str, str]]:
    """Check selected WAVs and return rows and UID-to-file-digest mapping."""
    rows = select(transcript)
    paths = audio_paths(rows, wav_root)
    hashes: dict[str, str] = {}
    seen: set[str] = set()
    aggregate = hashlib.sha256()
    for uid, path in paths.items():
        digest = _read_wav(path)
        if digest in seen:
            raise ValueError("Duplicate audio")
        seen.add(digest)
        hashes[uid] = digest
        aggregate.update(bytes.fromhex(digest))
    if aggregate.hexdigest() != AUDIO_SHA256:
        raise ValueError("Audio digest mismatch")
    return rows, hashes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcript", type=Path)
    parser.add_argument("--wav-root", type=Path)
    args = parser.parse_args()
    try:
        if args.wav_root is None:
            rows = select(args.transcript)
        else:
            rows, _ = verify(args.transcript, args.wav_root)
    except (OSError, ValueError, UnicodeError) as exc:
        print(f"Verification failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    counts = {
        role: sum(r["role"] == role for r in rows)
        for role in ("train", "dev", "reserved")
    }
    print(
        " ".join(f"{role}={count}" for role, count in counts.items()),
        f"files={sum(len(r['files']) for r in rows)}",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
