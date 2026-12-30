"""One-shot local transcription of a user-selected training audio file."""
# user:“后续 stt x tts 导入音频，自动生成台词稿，供核对，可修改，若不修改，可直接一键训练”
# (STT reads a local source and returns a draft without editing that source, storing a log, or starting training.)
from __future__ import annotations

import array
import json
import multiprocessing as mp
from multiprocessing.connection import Connection
import os
from pathlib import Path
import sys
from typing import TypedDict
import wave

from . import dictation_files as assets
from .dictation_worker import clean, join_segments, recognizer

MAX_SECONDS = 1_800
MAX_RESPONSE = 1_048_576
CHUNK_MS = 160


class TranscriptClip(TypedDict):
    start_ms: int
    end_ms: int
    text: str


class TrainingTranscript(TypedDict):
    duration_ms: int
    text: str
    clips: list[TranscriptClip]


def _local_wave(path: str | Path) -> Path:
    try:
        p = Path(path)
        if not p.is_absolute() or p.suffix.casefold() not in {".wav", ".wave"}:
            raise ValueError("format")
        if str(p).startswith(("\\\\", "//")):
            raise ValueError("format")
        p = p.resolve(strict=True)
        if str(p).startswith(("\\\\", "//")) or not p.is_file():
            raise ValueError("format")
        return p
    except (TypeError, OSError, RuntimeError) as e:
        raise ValueError("format") from e


def _shape(wav: wave.Wave_read) -> tuple[int, int, int, int]:
    rate, channels, width, frames = wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()
    if (wav.getcomptype() != "NONE" or channels not in (1, 2) or width not in (1, 2, 3, 4)
            or not 8_000 <= rate <= 96_000):
        raise ValueError("format")
    if frames > rate * MAX_SECONDS:
        raise ValueError("too_long")
    if frames < rate // 20:
        raise ValueError("no_speech")
    return rate, channels, width, frames


def _pcm_duration(path: Path) -> int:
    try:
        with path.open("rb") as source, wave.open(source, "rb") as wav:
            rate, _, _, frames = _shape(wav)
    except (EOFError, OSError, wave.Error) as e:
        raise ValueError("format") from e
    return frames * 1000 // rate


def _mono(data: bytes, width: int, channels: int) -> list[float]:
    """Decode bounded interleaved PCM. Averaging preserves level before ASR."""
    if width == 1:
        source = [n - 128 for n in data]
    elif width in (2, 4):
        source = array.array("h" if width == 2 else "i", data)
        if sys.byteorder != "little":
            source.byteswap()
    else:
        source = [int.from_bytes(data[i:i + 3], "little", signed=True) for i in range(0, len(data), 3)]
    scale = 1.0 / (1 << (width * 8 - 1))
    if channels == 1:
        return [n * scale for n in source]
    return [(source[i] + source[i + 1]) * (scale / 2) for i in range(0, len(source), 2)]


def _decode_wave(path: Path, engine) -> TrainingTranscript:
    """Stream input in the same chunk size as the microphone, without using it."""
    try:
        with path.open("rb") as source, wave.open(source, "rb") as wav:
            rate, channels, width, frames = _shape(wav)
            chunk = rate * CHUNK_MS // 1000
            stream = engine.create_stream()
            at = begin = 0
            any_signal = False
            clips: list[TranscriptClip] = []

            def decode():
                while engine.is_ready(stream):
                    engine.decode_stream(stream)

            def keep():
                text = clean(engine.get_result(stream).text)
                if any(c.isalnum() for c in text):
                    clips.append({"start_ms": begin * 1000 // rate, "end_ms": at * 1000 // rate,
                                  "text": text})

            while at < frames:
                n = min(chunk, frames - at)
                raw = wav.readframes(n)
                if len(raw) != n * channels * width:
                    raise ValueError("format")
                samples = _mono(raw, width, channels)
                any_signal = any_signal or any(samples)
                stream.accept_waveform(rate, samples)
                at += n
                decode()
                if engine.is_endpoint(stream):
                    keep()
                    begin = at
                    if at < frames:
                        stream = engine.create_stream()

            if begin < at:
                stream.accept_waveform(rate, [0.0] * rate)
                stream.input_finished()
                decode()
                keep()
    except (EOFError, OSError, wave.Error) as e:
        raise ValueError("format") from e
    if not any_signal or not clips:
        raise ValueError("no_speech")
    text = ""
    for clip in clips:
        text = join_segments(text, clip["text"])
    return {"duration_ms": frames * 1000 // rate, "text": text, "clips": clips}


_WORKER_ERRORS = {"format", "no_speech", "too_long", "integrity"}


def _import_worker(pipe: Connection, path: Path, dictation: Path, pack: str):
    try:
        engine = recognizer(dictation, pack)
        result = _decode_wave(path, engine)
        body = b"+" + json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        pipe.send_bytes(body if len(body) <= MAX_RESPONSE else b"!too_long")
    except (BrokenPipeError, EOFError):
        pass
    except Exception as e:
        reason = str(e) if isinstance(e, ValueError) and str(e) in _WORKER_ERRORS else "engine"
        try:
            pipe.send_bytes(b"!" + reason.encode("ascii"))
        except OSError:
            pass
    finally:
        pipe.close()


def transcribe_audio(path: str | Path, models_root: str | Path, *,
                     pack: str = "mixed") -> TrainingTranscript:
    """Transcribe a selected PCM WAV using installed Sunday voice assets.

    models_root is DesktopModels.root, which contains the dictation/ folder.
    This synchronous call belongs off the UI thread. A new child per import
    avoids loading the same Sherpa extension twice into the backend process.
    Clip boundaries are decoder segments, not per-word alignment.
    """
    if not isinstance(pack, str) or pack not in assets.PACKS:
        raise ValueError("invalid")
    selected = _local_wave(path)
    duration = _pcm_duration(selected)
    dictation = Path(models_root) / "dictation"
    if not assets.ready(dictation, pack, quick=True):
        raise ValueError("missing")
    if os.name != "nt":
        raise ValueError("unsupported")
    wait = min(600, max(45, 30 + duration / 500))
    ctx = mp.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_import_worker, args=(send, selected, dictation, pack), daemon=True)
    try:
        try:
            child.start()
        finally:
            send.close()
        if not receive.poll(wait):
            raise ValueError("timeout")
        payload = receive.recv_bytes(MAX_RESPONSE)
        if payload.startswith(b"!"):
            return_reason = payload[1:].decode("ascii", errors="replace")
            raise ValueError(return_reason if return_reason in _WORKER_ERRORS else "engine")
        if not payload.startswith(b"+"):
            raise ValueError("engine")
        try:
            return json.loads(payload[1:])
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ValueError("engine") from e
    except (OSError, EOFError, RuntimeError) as e:
        raise ValueError("engine") from e
    finally:
        receive.close()
        if child.pid is not None:
            child.join(1)
            if child.is_alive():
                child.terminate()
                child.join(2)
        if not child.is_alive():
            child.close()


def _cli() -> int:
    import argparse

    cli = argparse.ArgumentParser(description="Transcribe PCM WAV using an installed Sunday STT pack")
    cli.add_argument("audio", type=Path)
    cli.add_argument("--models-root", required=True, type=Path)
    cli.add_argument("--pack", choices=tuple(assets.PACKS), default="mixed")
    args = cli.parse_args()
    try:
        result = transcribe_audio(args.audio, args.models_root, pack=args.pack)
    except ValueError as e:
        print(json.dumps({"issue": str(e)}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    mp.freeze_support()
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(_cli())
