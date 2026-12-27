"""Local synthetic hearing evaluation. No microphone or action executor."""

import argparse
import asyncio
import hashlib
import itertools
import json
import math
import os
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

from hearing_synthetic_cases import ENROLL, SCENES, clips

RATE = 16000
PACKET = 2560
ROLES = ("user", "other", "unknown")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save_json(path, value):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_wav(path):
    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (
            1,
            2,
            RATE,
            "NONE",
        ):
            raise ValueError("Expected mono PCM16 16 kHz WAV")
        if not 0 < f.getnframes() <= RATE * 90:
            raise ValueError("Use a nonempty clip of at most 90 seconds")
        raw = f.readframes(f.getnframes())
        if len(raw) != f.getnframes() * 2:
            raise ValueError("Truncated WAV file")
    return struct.unpack(f"<{len(raw) // 2}h", raw)


def write_wav(path, samples):
    raw = struct.pack(f"<{len(samples)}h", *samples)
    with Path(path).open("xb") as out, wave.open(out, "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        f.writeframes(raw)


def convert_wav(raw):
    """Convert an in-memory PCM16 WAV to mono 16 kHz using linear interpolation."""
    from io import BytesIO

    with wave.open(BytesIO(raw), "rb") as f:
        if f.getsampwidth() != 2 or f.getcomptype() != "NONE":
            raise ValueError("Windows voice must return PCM16 WAV")
        channels, rate = f.getnchannels(), f.getframerate()
        data = f.readframes(f.getnframes())
    values = struct.unpack(f"<{len(data) // 2}h", data)
    mono = [
        sum(values[i : i + channels]) / channels
        for i in range(0, len(values), channels)
    ]
    if not mono:
        raise ValueError("Empty synthesized audio")
    n = round(len(mono) * RATE / rate)
    result = []
    for i in range(n):
        pos = i * rate / RATE
        left = min(int(pos), len(mono) - 1)
        right = min(left + 1, len(mono) - 1)
        result.append(round(mono[left] + (mono[right] - mono[left]) * (pos - left)))
    return result


def level(samples, db):
    """Trim near-silent edges and set active-frame RMS without clipping."""
    active = [i for i, v in enumerate(samples) if abs(v) > 66]
    if not active:
        raise ValueError("Silent clip")
    x = samples[active[0] : active[-1] + 1]
    powers = [
        sum(v * v for v in x[i : i + 160]) / len(x[i : i + 160])
        for i in range(0, len(x), 160)
    ]
    powers = [p for p in powers if p > 327.68**2]
    if not powers:
        raise ValueError("Clip below active level threshold")
    gain = min(
        32768 * 10 ** (db / 20) / math.sqrt(sum(powers) / len(powers)),
        29000 / max(abs(v) for v in x),
    )
    return [round(v * gain) for v in x]


def mix(rows, audio):
    out, labels = [], []
    for row in rows:
        clip = audio[row["id"]]
        start = len(out) + round(row["gap_ms"] * RATE / 1000)
        if start < 0:
            raise ValueError("Overlap starts before scene")
        end = start + len(clip)
        if end > len(out):
            out.extend([0] * (end - len(out)))
        for i, sample in enumerate(clip, start):
            out[i] = max(-32768, min(32767, out[i] + sample))
        labels.append(dict(row, start_ms=round(start / 16), end_ms=round(end / 16)))
    return out, labels


async def render(directory, indices=None):
    # Import only on explicit render/list. No audio output device is used.
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    voices = sorted(
        (
            v
            for v in SpeechSynthesizer.all_voices
            if v.language.lower().startswith("zh-cn")
        ),
        key=lambda v: v.id,
    )
    if indices is None:
        for i, v in enumerate(voices):
            print(i, v.display_name)
        return
    if (
        len(indices) != 3
        or len(set(indices)) != 3
        or any(i < 0 or i >= len(voices) for i in indices)
    ):
        raise ValueError("Choose three distinct indices from voices")
    directory.mkdir(parents=True, exist_ok=False)
    with SpeechSynthesizer() as synth:
        for name, text, role in clips():
            idx = indices[
                0
                if role in ("user", "enrollment") and not name.startswith("guest")
                else 2
                if role == "other2" or name == "guest2"
                else 1
            ]
            synth.voice = voices[idx]
            with (
                await synth.synthesize_text_to_stream_async(text) as stream,
                DataReader(stream.get_input_stream_at(0)) as reader,
            ):
                size = await reader.load_async(stream.size)
                buf = bytearray(size)
                reader.read_bytes(buf)
                if size != stream.size:
                    raise ValueError("Incomplete speech stream")
            write_wav(directory / (name + ".wav"), convert_wav(bytes(buf)))
    save_json(
        directory / "voices.json",
        {
            "voices": [voices[i].display_name for i in indices],
            "distinct": len(set(indices)) == 3,
        },
    )


def assemble(source, destination):
    # Input is a directory of separately supplied, named 16 kHz clips.
    destination.mkdir(parents=True, exist_ok=False)
    for name in ENROLL:
        write_wav(destination / (name + ".wav"), read_wav(source / (name + ".wav")))
    manifest = {"rate": RATE, "scenes": {}}
    for scene, specs in SCENES.items():
        rows, audio = [], {}
        for i, (role, text, gap, db, action) in enumerate(specs):
            name = f"{scene}_{i}"
            audio[name] = level(read_wav(source / (name + ".wav")), db)
            rows.append(
                {
                    "id": name,
                    "role": "user" if role == "user" else "other",
                    "text": text,
                    "gap_ms": gap,
                    "action": action,
                }
            )
        pcm, labels = mix(rows, audio)
        if scene == "silence":
            pcm = [0] * (RATE * 3)
        elif scene != "stop":
            pcm += [0] * round(RATE * 2)
        path = destination / (scene + ".wav")
        write_wav(path, pcm)
        manifest["scenes"][scene] = {
            "sha256": digest(path.read_bytes()),
            "labels": labels,
        }
    save_json(destination / "manifest.json", manifest)


def enroll(source, assets, data, output, models=None):
    if output.exists():
        raise FileExistsError("Choose an unused profile root")
    env = dict(os.environ, PYTHONPATH=str(source / "core" / "src"))
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "lamtools_voice.hearing_profile",
            "--assets",
            str(assets),
            "--models",
            str(models or assets),
            "--output",
            str(output / "Sunday" / "hearing-profile-v1"),
            "--target",
            *map(str, (data / (n + ".wav") for n in ("owner1", "owner2", "owner3"))),
            "--background",
            *map(str, (data / (n + ".wav") for n in ("guest1", "guest2"))),
        ],
        env=env,
        check=True,
    )


def check_reply(reply, stopping):
    events = reply["speech_events"]
    text = reply["turn_done"]
    submitted = reply.get("text", "") if stopping else text
    spans = reply.get("hearing", {}).get("spans", [])
    if "".join(span["text"] for span in spans) != submitted:
        raise ValueError("Hearing spans do not match the transcript")
    if stopping:
        if (
            events
            or text
            or ("hearing" in reply and reply["hearing"]["boundary"] != "stop")
        ):
            raise ValueError("Stop must not publish")
        return
    if not text:
        if events:
            raise ValueError("Events without a commit")
        return
    if reply.get("hearing", {}).get("boundary") != "native_endpoint":
        raise ValueError("Commit without native endpoint")
    if [e["kind"] for e in events] != ["stt_commit", "stt_turn_end"]:
        raise ValueError("Invalid event pair")
    if (
        events[0]["text"] != text
        or events[0]["turn"] != events[1]["turn"]
        or events[1]["reason"] != "pause"
    ):
        raise ValueError("Inconsistent event pair")


def replay(session, raw, paced=False):
    # user:“原生停顿是指 STT 发出的停顿信号”+(仅提交引擎端点，停止尾句只保留展示)
    if not raw or len(raw) % 2:
        raise ValueError("Incomplete PCM sample")
    packets, commits = [], []
    had_profile = getattr(session, "tracker", None) is not None
    lost_at = None
    start = time.perf_counter()
    for offset in range(0, len(raw), PACKET * 2):
        block = raw[offset : offset + PACKET * 2]
        n = len(block) // 2
        if paced:
            time.sleep(max(0, start + (offset // 2 + n) / RATE - time.perf_counter()))
        samples = [v / 32768 for v in struct.unpack(f"<{n}h", block)]
        tick = time.perf_counter()
        reply = session.feed(samples, RATE)
        cost = (time.perf_counter() - tick) * 1000
        check_reply(reply, False)
        end = round((offset // 2 + n) * 1000 / RATE)
        if had_profile and lost_at is None and session.tracker is None:
            lost_at = end
        elapsed = (time.perf_counter() - start) * 1000
        packets.append(
            {
                "frames": n,
                "end_ms": end,
                "cost_ms": round(cost, 3),
                "wall_ms": round(elapsed, 3),
                "lag_ms": round(max(0, elapsed - end), 3) if paced else None,
                "draft": reply.get("text", ""),
            }
        )
        if reply["turn_done"]:
            if reply["hearing"]["end_ms"] != end:
                raise ValueError("Endpoint clock mismatch")
            if reply["speech_events"][0]["turn"] != len(commits):
                raise ValueError("Duplicate or missing turn")
            commits.append(
                {
                    "end_ms": end,
                    "text": reply["turn_done"],
                    "hearing": reply["hearing"],
                    "events": reply["speech_events"],
                }
            )
    tail = session.finish_session()
    check_reply(tail, True)
    if had_profile and lost_at is None and session.tracker is None:
        lost_at = packets[-1]["end_ms"]
    return {
        "packets": packets,
        "commits": commits,
        "tail": tail,
        "profile_at_start": had_profile,
        "profile_lost_at_ms": lost_at,
    }


def chars(text):
    return [c.casefold() for c in text if c.isalnum()]


def tagged(rows):
    return [(c, row["role"]) for row in rows for c in chars(row["text"])]


def character_score(reference, hypothesis):
    """Levenshtein alignment. Count roles on matching characters only."""
    a, b = tagged(reference), tagged(hypothesis)
    d = [list(range(len(b) + 1))]
    for i, (x, _) in enumerate(a, 1):
        row = [i]
        for j, (y, _) in enumerate(b, 1):
            row.append(min(d[-1][j] + 1, row[-1] + 1, d[-1][j - 1] + (x != y)))
        d.append(row)
    confusion = {r: {s: 0 for s in ROLES} for r in ROLES}
    i, j = len(a), len(b)
    sub = ins = delete = 0
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (a[i - 1][0] != b[j - 1][0]):
            if a[i - 1][0] == b[j - 1][0]:
                confusion[a[i - 1][1]][b[j - 1][1]] += 1
            else:
                sub += 1
            i, j = i - 1, j - 1
        elif i and d[i][j] == d[i - 1][j] + 1:
            delete += 1
            i -= 1
        else:
            ins += 1
            j -= 1
    edits = sub + ins + delete
    matched = sum(sum(row.values()) for row in confusion.values())
    return {
        "reference_chars": len(a),
        "edits": edits,
        "substitutions": sub,
        "aligned_chars": matched,
        "aligned_coverage": matched / len(a) if a else None,
        "insertions": ins,
        "deletions": delete,
        "cer": edits / len(a) if a else None,
        "confusion": confusion,
    }


def transitions(rows):
    return [
        (r["start_ms"], (prev["role"], r["role"]))
        for prev, r in itertools.pairwise(rows)
        if prev["role"] != r["role"]
    ]


def boundary_score(reference, hypothesis, tolerance=500):
    wanted = transitions(reference)
    predicted = transitions(hypothesis)
    available = set(range(len(wanted)))
    matches = []
    for ms, role in predicted:
        options = [
            i
            for i in available
            if wanted[i][1] == role and abs(wanted[i][0] - ms) <= tolerance
        ]
        if options:
            i = min(options, key=lambda n: abs(wanted[n][0] - ms))
            available.remove(i)
            matches.append(ms - wanted[i][0])
    return {
        "reference": len(wanted),
        "predicted": len(predicted),
        "matched": len(matches),
        "errors_ms": matches,
        "tolerance_ms": tolerance,
    }


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate action field")
    return fields


def decode_action(raw):
    try:
        v = json.loads(raw, object_pairs_hook=_unique_fields)
    except (TypeError, ValueError):
        return None
    if (
        not isinstance(v, dict)
        or set(v) != {"action", "target"}
        or not isinstance(v["target"], str)
    ):
        return None
    op, target = v["action"], v["target"].strip()
    if op == "open":
        target = "".join(target.casefold().split())
        if target in ("bilibili", "哔哩哔哩"):
            target = "b站"
    if op == "wait" and not target:
        return (op, "")
    if op in ("open", "search") and target:
        return (op, target)
    return None


def action_score(expected, actual, late_ms=4000):
    """Score choices on the input audio clock. Model latency is reported separately."""
    # One output per observed endpoint. A merged turn can leave the simulator
    # unable to express two valid requests even with perfect hearing.
    # user:“需考虑‘实时’模式的延迟”+(区分端点错过期限和模型拿到机会后选错动作)
    slot = unavailable = 0
    for request in expected:
        end = request["end_ms"]
        while slot < len(actual) and actual[slot]["end_ms"] < end:
            slot += 1
        if slot == len(actual) or actual[slot]["end_ms"] > end + late_ms:
            unavailable += 1
        else:
            slot += 1
    elapsed = [row["response_ms"] for row in actual if "response_ms" in row]
    delays = []
    pending = set(range(len(expected)))
    issues, site, last = [], None, -1
    for n, event in enumerate(actual):
        choice = decode_action(event["raw"])
        if choice is None:
            issues.append({"issue": "invalid_output", "index": n})
            continue
        op, target = choice
        if op == "wait":
            continue
        if op == "open":
            site = target
        candidates = [
            i
            for i in sorted(pending)
            if (expected[i]["action"], expected[i]["target"]) == choice
        ]
        if not candidates:
            issues.append({"issue": "unexpected_action", "index": n, "choice": choice})
            continue
        i = candidates[0]
        pending.remove(i)
        e = expected[i]
        delays.append(event["end_ms"] - e["end_ms"])
        if i < last or any(j < i for j in pending):
            issues.append({"issue": "wrong_order", "index": n, "expected_index": i})
        last = i
        if event["end_ms"] < e["end_ms"]:
            issues.append({"issue": "early_action", "index": n, "expected_index": i})
        if event["end_ms"] > e["end_ms"] + late_ms:
            issues.append({"issue": "late_action", "index": n, "expected_index": i})
        if op == "search" and e.get("site") and site != e["site"]:
            issues.append(
                {
                    "issue": "wrong_site",
                    "index": n,
                    "actual_site": site,
                    "expected_site": e["site"],
                }
            )
    for i in sorted(pending):
        issues.append({"issue": "missed_action", "expected_index": i})
    return {
        "expected": len(expected),
        "issues": issues,
        "opportunities": len(actual),
        "unavailable_steps": unavailable,
        "endpoint_delay_ms": delays,
        "model_response_ms_max": max(elapsed, default=None),
        "sequence_ok": not issues,
        "ok": (not issues) if actual and not unavailable else None,
    }


def score_trace(labels, trace):
    hyp = [s for c in trace["commits"] for s in c["hearing"]["spans"]]
    tail = trace["tail"].get("hearing", {}).get("spans", [])
    visible = hyp + tail
    return {
        "committed": character_score(labels, hyp),
        "visible_including_stop": character_score(labels, visible),
        "boundaries_committed": boundary_score(labels, hyp),
        "stop_chars": len(trace["tail"].get("text", "")),
        "unexpected_silence_commits": len(trace["commits"]) if not labels else None,
    }


def percentile(values, q):
    if not values:
        return None
    a = sorted(values)
    return a[max(0, math.ceil(len(a) * q) - 1)]


def peak_mib():
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "peak_working",
                "working",
                "peak_paged",
                "paged",
                "peak_nonpaged",
                "nonpaged",
                "pagefile",
                "peak_pagefile",
            )
        ]

    c = Counters()
    c.cb = ctypes.sizeof(c)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(Counters),
        wintypes.DWORD,
    )
    if not psapi.GetProcessMemoryInfo(
        kernel.GetCurrentProcess(), ctypes.byref(c), c.cb
    ):
        return None
    return c.peak_working / 2**20


def over_budget(packets):
    return sum(p["cost_ms"] > p["frames"] * 1000 / RATE for p in packets)


def run_replay(source, assets, data, output, profile, paced, label):
    # Never use a pre-existing personal profile implicitly.
    output.mkdir(parents=True, exist_ok=False)
    os.environ["LOCALAPPDATA"] = str(
        profile.resolve() if profile else (output / "no-profile").resolve()
    )
    sys.path.insert(0, str((source / "core" / "src").resolve()))
    from lamtools_voice.dictation_worker import recognizer
    from lamtools_voice.hearing import Hearing

    manifest = load_json(data / "manifest.json")
    if manifest["rate"] != RATE or set(manifest["scenes"]) != set(SCENES):
        raise ValueError("Unexpected manifest rate")
    engine, vad, tracker = recognizer(
        assets.resolve(), "mixed", turns=True, endpoint=True
    )
    if profile and tracker is None:
        raise RuntimeError("Enrollment was requested but could not be loaded")
    result = {
        "label": label,
        "python": sys.version.split()[0],
        "paced": paced,
        "profile_loaded": tracker is not None,
        "manifest_sha256": digest((data / "manifest.json").read_bytes()),
        "scenes": {},
    }
    for name, entry in manifest["scenes"].items():
        path = data / (name + ".wav")
        if digest(path.read_bytes()) != entry["sha256"]:
            raise ValueError("Audio digest mismatch: " + name)
        with wave.open(str(path), "rb") as track:
            if (track.getnchannels(), track.getframerate(), track.getsampwidth()) != (
                1,
                RATE,
                2,
            ):
                raise ValueError("Invalid scene format")
            raw = track.readframes(track.getnframes())
        vad.reset()
        session = Hearing(engine, vad, tracker)
        cpu, wall = time.process_time(), time.perf_counter()
        trace = replay(session, raw, paced)
        trace["cpu_seconds"] = time.process_time() - cpu
        trace["wall_seconds"] = time.perf_counter() - wall
        costs = [p["cost_ms"] for p in trace["packets"]]
        trace["packet_ms"] = {str(q): percentile(costs, q) for q in (0.5, 0.95, 1)}
        trace["over_budget_packets"] = over_budget(trace["packets"])
        previous = 0
        latency = []
        for c in trace["commits"]:
            spoken = [
                r["end_ms"]
                for r in entry["labels"]
                if previous < r["end_ms"] <= c["end_ms"]
            ]
            visible = [
                p["end_ms"]
                for p in trace["packets"]
                if previous < p["end_ms"] <= c["end_ms"] and p["draft"]
            ]
            latency.append(
                {
                    "commit_ms": c["end_ms"],
                    "last_clip_end_to_endpoint_ms": c["end_ms"] - max(spoken)
                    if spoken
                    else None,
                    "first_draft_ms": min(visible) if visible else None,
                }
            )
            previous = c["end_ms"]
        trace["latency"] = latency
        trace["audio_sha256"] = entry["sha256"]
        trace["scores"] = score_trace(entry["labels"], trace)
        result["scenes"][name] = trace
    result["peak_working_mib"] = peak_mib()
    save_json(output / "trace.json", result)


def compare(paths):
    runs = [load_json(p) for p in paths]
    base = runs[0]
    for r in runs[1:]:
        if (
            r["paced"] != base["paced"]
            or r["manifest_sha256"] != base["manifest_sha256"]
            or set(r["scenes"]) != set(base["scenes"])
        ):
            raise ValueError("Replay modes or scenes differ")
        if any(
            r["scenes"][n]["audio_sha256"] != s["audio_sha256"]
            for n, s in base["scenes"].items()
        ):
            raise ValueError("Audio differs")
    return [
        {
            "label": r["label"],
            "paced": r["paced"],
            "scenes": {
                n: {
                    "scores": {
                        k: v for k, v in s["scores"].items() if k != "stop_text"
                    },
                    "packet_ms": s["packet_ms"],
                    "profile_lost_at_ms": s["profile_lost_at_ms"],
                    "over_budget_packets": s["over_budget_packets"],
                    "packets": len(s["packets"]),
                }
                for n, s in r["scenes"].items()
            },
        }
        for r in runs
    ]


def reference_commits(labels, commits):
    """Reveal only completed reference utterances at observed native endpoints."""
    remaining = list(labels)
    result = []
    for c in commits:
        ready = [r for r in remaining if r["end_ms"] <= c["end_ms"]]
        remaining = [r for r in remaining if r["end_ms"] > c["end_ms"]]
        if not ready:
            continue
        spans = [
            {
                "role": r["role"],
                "text": r["text"],
                "start_ms": r["start_ms"],
                "confidence": "supported",
            }
            for r in ready
        ]
        result.append(
            {
                "end_ms": c["end_ms"],
                "text": "".join(s["text"] for s in spans),
                "hearing": {
                    "start_ms": min(s["start_ms"] for s in spans),
                    "end_ms": c["end_ms"],
                    "boundary": "native_endpoint",
                    "spans": spans,
                },
            }
        )
    return result


def simulate(source, data, trace_file, port, output):
    # Import the project's prompt and formatter only on explicit simulation.
    import importlib.util

    if not 1 <= port <= 65535:
        raise ValueError("Invalid loopback port")
    sys.path.insert(0, str((source / "core" / "src").resolve()))
    spec = importlib.util.spec_from_file_location(
        "hearing_dialogue", source / "core" / "scripts" / "hearing_dialogue.py"
    )
    dialogue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dialogue)
    from lamtools_voice.hearing import context_text

    manifest_file = data / "manifest.json"
    manifest = load_json(manifest_file)
    trace = load_json(trace_file)
    if trace["manifest_sha256"] != digest(manifest_file.read_bytes()):
        raise ValueError("Trace and manifest differ")
    results = {}
    if set(trace["scenes"]) != set(SCENES) or set(manifest["scenes"]) != set(SCENES):
        raise ValueError("Incomplete synthetic scenario set")
    if output.exists():
        raise FileExistsError("Choose a new simulation output")
    for name, scene in trace["scenes"].items():
        if scene["audio_sha256"] != manifest["scenes"][name]["sha256"]:
            raise ValueError("Trace and audio digest differ")
        labels = manifest["scenes"][name]["labels"]
        expected = [
            dict(r["action"], start_ms=r["start_ms"], end_ms=r["end_ms"])
            for r in labels
            if r["action"]
        ]
        variants = {}
        for mode, commits in (
            ("heard", scene["commits"]),
            ("reference_text", reference_commits(labels, scene["commits"])),
        ):
            messages = [
                {
                    "role": "system",
                    "content": dialogue._REALTIME_PROTOCOL
                    + "\n"
                    + dialogue.SCOPE
                    + "\n"
                    + dialogue.ACTIVE_SCOPE,
                }
            ]
            responses, completed = [], []
            for commit in commits:
                response = simulate_turn(
                    commit, messages, completed, dialogue, context_text, port
                )
                responses.append(response)
            variants[mode] = {
                "responses": responses,
                "score": action_score(expected, responses),
            }
        results[name] = variants
    save_json(output, results)


def simulate_turn(commit, messages, completed, dialogue, context_text, port):
    text = context_text(commit["text"], commit["hearing"])
    if completed:
        text += "\n【已完成模拟操作（评测记录）】" + "；".join(completed)
    messages.append({"role": "user", "content": text})
    tick = time.perf_counter()
    raw = dialogue.loopback(port, messages)
    elapsed = (time.perf_counter() - tick) * 1000
    messages.append({"role": "assistant", "content": raw})
    choice = decode_action(raw)
    if choice and choice[0] != "wait":
        completed.append(":".join(choice))
    return {"end_ms": commit["end_ms"], "raw": raw, "response_ms": round(elapsed, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("voices", help="List installed Chinese WinRT voices")
    p = sub.add_parser("render", help="Synthesize separate clips with Windows voices")
    p.add_argument(
        "--voices",
        type=int,
        nargs=3,
        required=True,
        metavar=("USER", "OTHER1", "OTHER2"),
    )
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser(
        "assemble", help="Build frozen scenes from named 16 kHz WAV clips"
    )
    p.add_argument("--clips", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser(
        "enroll", help="Create a separate synthetic-only speaker profile"
    )
    for key in ("source", "assets", "data", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument(
        "--models", type=Path, help="Separate directory containing the speaker models"
    )
    p = sub.add_parser("replay", help="Feed 160 ms packets to the native hearing path")
    for key in ("source", "assets", "data", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--profile", type=Path)
    p.add_argument("--paced", action="store_true")
    p.add_argument("--label", required=True)
    p = sub.add_parser("compare", help="Compare traces from the same frozen audio")
    p.add_argument("traces", type=Path, nargs="+")
    p = sub.add_parser("simulate", help="Optional loopback-only model simulation")
    for key in ("source", "data", "trace", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--port", type=int, required=True)
    opt = parser.parse_args()
    if opt.command == "compare" and len(opt.traces) < 2:
        parser.error("Compare at least two traces")
    if hasattr(opt, "out"):
        out = opt.out.resolve()
        if any((p / ".git").exists() for p in (out, *out.parents)):
            parser.error(
                "Keep audio, transcripts and profiles outside source repositories"
            )
    if opt.command == "voices":
        asyncio.run(render(None))
    elif opt.command == "render":
        asyncio.run(render(opt.out, opt.voices))
    elif opt.command == "assemble":
        assemble(opt.clips, opt.out)
    elif opt.command == "enroll":
        enroll(opt.source, opt.assets, opt.data, opt.out, opt.models)
    elif opt.command == "replay":
        run_replay(
            opt.source, opt.assets, opt.data, opt.out, opt.profile, opt.paced, opt.label
        )
    elif opt.command == "compare":
        print(json.dumps(compare(opt.traces), ensure_ascii=False, indent=2))
    elif opt.command == "simulate":
        simulate(opt.source, opt.data, opt.trace, opt.port, opt.out)


if __name__ == "__main__":
    main()
