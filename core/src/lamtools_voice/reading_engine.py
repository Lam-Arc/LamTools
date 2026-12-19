"""Standalone 24 kHz CPU synthesis; never import the application or a model SDK here."""
# user:“最有情感，最快，性能最好”+(音色与韵律分开，控制每一句的重音、语气、节奏；只在点击朗读后载入内存)。
from __future__ import annotations

from array import array
import importlib.util
import json
import math
from multiprocessing.connection import Connection
import os
from pathlib import Path
import sys

RATE = 24_000
IDLE = 60
MAX_AUDIO = RATE * 2 * 45
# Voice ids in Kokoro v1.1-zh. These are the original synthetic presets, not
# recordings of users. Choose distinct identities, not a voice per emotion.
VOICES = {"luna": (10, 1.0), "iris": (53, 1.04), "kai": (63, .99), "river": (78, 1.02)}
# name: (female predictor, male predictor, blend, speed)
DELIVERY = {
    "natural": (0, 0, 0., 1.0),
    "soft": (57, 71, .68, .93),
    "bright": (20, 84, .78, 1.05),
    "serious": (13, 68, .70, 1.0),
    "curious": (25, 64, .58, .98),
}


def profile(voice: str, style: str) -> tuple[int, float]:
    slot = tuple(VOICES).index(voice) * len(DELIVERY) + tuple(DELIVERY).index(style)
    return slot, VOICES[voice][1] * DELIVERY[style][3]


def blend(bank: array, base: int, reference: int, weight: float, frames: int = 510) -> array:
    # The first 128 channels go to Kokoro's decoder; the other 128 condition
    # duration, F0 and noise in its prosody predictor. Keep the same speaker
    # throughout a reply. Only interpolate the predictor half and only once,
    # when installing the pack, never during playback.
    width = frames * 256
    result = bank[base * width:(base + 1) * width]
    if weight:
        for frame in range(frames):
            offset = 256 * frame + 128
            for i in range(offset, offset + 128):
                result[i] += (bank[reference * width + i] - result[i]) * weight
    return result


def condition(path: Path) -> None:
    with path.open("r+b") as f:
        bank = array("f")
        bank.fromfile(f, 103 * 510 * 256)
        f.seek(0)
        for base, _ in VOICES.values():
            for female, male, weight, _ in DELIVERY.values():
                blend(bank, base, female if base < 58 else male, weight).tofile(f)


def encode(samples: list[float], pause_ms: int) -> bytes:
    """Retain a short lead and release, fade the cut, leave room for plosives."""
    if not samples or len(samples) > MAX_AUDIO // 2 - RATE:
        raise ValueError("empty")
    # The model pads every clause. Do not use its variable end padding to
    # schedule the next line; only trim the quiet edges, not internal pauses.
    first = next((i for i, x in enumerate(samples) if abs(x) > .003), None)
    if first is None:
        raise ValueError("empty")
    last = next(i for i, x in enumerate(reversed(samples)) if abs(x) > .003)
    data = samples[max(0, first - 720):len(samples) - max(0, last - 1000)]
    peak = max(max(data), -min(data))
    if not math.isfinite(peak) or len(data) < 480:
        raise ValueError("empty")
    gain = min(2.15, .89 / peak) * 32767
    for i in range(144):
        data[i] *= i / 144
        data[-1 - i] *= i / 144
    frame = array("h", [int(x * gain) for x in data])
    return frame.tobytes() + bytes(2 * (RATE * pause_ms // 1000))


def load(root: Path):
    from .reading_files import ready, components
    if not ready(root):
        raise ValueError("integrity")
    files = components(root)
    runtime, lib = files[1]
    folder = files[-1][1]
    # Avoid both downloaded Python scripts and comma-separated path parsing:
    # use a private child working directory and fixed relative names for FSTs.
    extension = (lib / runtime.members[0].filename).resolve()
    with os.add_dll_directory(str(lib.resolve())):
        spec = importlib.util.spec_from_file_location("_sherpa_onnx", extension)
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
    os.chdir(folder)
    kokoro = api.OfflineTtsKokoroModelConfig(
        model="model.onnx", tokens="tokens.txt", voices="voices.bin",
        lexicon="lexicon-zh.txt,lexicon-us-en.txt",
    )
    # Leave a physical core available for the rest of the desktop.
    threads = min(5, max(1, (os.process_cpu_count() or 4) // 2 - 1))
    model = api.OfflineTtsModelConfig(kokoro=kokoro, num_threads=threads, provider="cpu")
    config = api.OfflineTtsConfig(
        model=model, rule_fsts="phone-zh.fst,date-zh.fst,number-zh.fst",
        silence_scale=.58,
    )
    if not config.validate():
        raise ValueError("integrity")
    engine = api.OfflineTts(config)
    if engine.sample_rate != RATE or engine.num_speakers != 103:
        raise ValueError("integrity")
    return engine


def run(pipe: Connection, root: Path):
    """Exactly one in-flight request. No transcript, model logs or WAV on disk."""
    try:
        # Keep internal lexicon warnings (which may contain words from the
        # reply) out of the desktop log, including in a console-less build.
        if sys.stderr is not None and os.name == "nt":
            with open(os.devnull, "w") as sink:
                os.dup2(sink.fileno(), 2)
        engine = load(root)
        while pipe.poll(IDLE):
            packet = pipe.recv_bytes(2048)
            if packet == b"":
                return
            text, voice, style, speed, pause_ms = json.loads(packet)
            sid, factor = profile(voice, style)
            audio = engine.generate(text, sid=sid, speed=speed * factor)
            pcm = encode(audio.samples, max(15, round(pause_ms / speed)))
            pipe.send_bytes(b"+" + pcm)
            del text, packet, audio, pcm
    except (EOFError, BrokenPipeError):
        return
    except Exception as exc:
        try:
            pipe.send_bytes(b"!integrity" if str(exc) == "integrity" else b"!engine")
        except OSError:
            pass
    finally:
        pipe.close()
