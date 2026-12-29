"""Compare two verified target-conditioned ONNX models on the frozen AISHELL split.

Only aggregate metrics and anonymous per-case counts are written. No audio,
transcripts, speaker IDs, enrollment features or predictions are exported.
Run with Python 3.14, NumPy and ONNX Runtime on CPU.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path

# Limit numerical libraries before importing NumPy. ONNX uses its own limits.
if __name__ == "__main__":
    for _key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "BLIS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[_key] = "1"

import numpy as np


@dataclass
class Case:
    kind: str
    signal: np.ndarray
    enrollment: object
    reference: str
    other: str


def field(text: str) -> str:
    """Match the frozen benchmark's case-folded alphanumeric scoring."""
    return "".join(c for c in text.casefold() if c.isalnum())


def distance(a: str, b: str) -> int:
    """Levenshtein distance over Unicode code points."""
    if len(a) > len(b):
        a, b = b, a
    previous = list(range(len(a) + 1))
    for j, y in enumerate(b, 1):
        current = [j]
        for i, x in enumerate(a, 1):
            current.append(
                min(current[-1] + 1, previous[i] + 1, previous[i - 1] + (x != y))
            )
        previous = current
    return previous[-1]


def pair(x: np.ndarray, y: np.ndarray, db: int) -> tuple[np.ndarray, np.ndarray]:
    # user:“几个人同时开口”+(按冻结规则控制两路相对电平并防止削波)
    x, y = np.asarray(x, dtype="f"), np.asarray(y, dtype="f")
    if (
        x.ndim != 1
        or y.ndim != 1
        or not len(x)
        or not len(y)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
    ):
        raise ValueError("Invalid waveform")
    rx, ry = float(np.sqrt(np.mean(x * x))), float(np.sqrt(np.mean(y * y)))
    if rx <= 0 or ry <= 0:
        raise ValueError("Silent source")
    n = max(len(x), len(y))
    a = np.pad(x, (0, n - len(x))) * 10 ** (db / 40) / rx
    b = np.pad(y, (0, n - len(y))) * 10 ** (-db / 40) / ry
    scale = min(0.027, 0.8 / float(np.max(np.abs(a) + np.abs(b))))
    return (a * scale).astype("f"), (b * scale).astype("f")


def make_cases(rows, labels, paths, read_wav, enroll):
    """Use only reserved rows. The first two recordings are enrollment only."""
    if (
        len(rows) != 12
        or any(r.get("role") != "reserved" for r in rows)
        or len({r["speaker"] for r in rows}) != 12
        or any(len(r["files"]) != 6 for r in rows)
    ):
        raise ValueError("Invalid reserved selection")
    ids = [uid for row in rows for uid in row["files"]]
    if len(set(ids)) != 72 or any(uid not in labels or uid not in paths for uid in ids):
        raise ValueError("Incomplete reserved selection")
    if any(not field(labels[uid]) for uid in ids):
        raise ValueError("Empty reference")
    # user:“即使我身处嘈杂的环境”+(登记与评估音频分离，按同一登记条件比较两个模型)
    waves = {uid: read_wav(paths[uid]) for uid in ids}
    refs = [
        enroll(np.concatenate([waves[u] for u in row["files"][:2]])[:80000])
        for row in rows
    ]
    for i in range(0, len(rows), 2):
        for t, db in enumerate((0, 6, -6, 0)):
            a, b = rows[i]["files"][2 + t], rows[i + 1]["files"][2 + t]
            x, z = pair(waves[a], waves[b], db)
            one, two = field(labels[a]), field(labels[b])
            yield Case("solo", x, refs[i], one, "")
            yield Case("solo", z, refs[i + 1], two, "")
            yield Case("absent", z, refs[i], "", two)
            yield Case("absent", x, refs[i + 1], "", one)
            yield Case(
                "equal" if db == 0 else "louder" if db > 0 else "quieter",
                x + z,
                refs[i],
                one,
                two,
            )
            yield Case(
                "equal" if db == 0 else "louder" if db < 0 else "quieter",
                x + z,
                refs[i + 1],
                two,
                one,
            )
            yield Case("neither", x + z, refs[(i + 2) % len(rows)], "", "")
        yield Case("silence", np.zeros(48000, dtype="f"), refs[i], "", "")


def score(hypothesis: str, reference: str, other: str) -> dict[str, int]:
    h, r, o = field(hypothesis), field(reference), field(other)
    edits = distance(h, r)
    return {
        "edits": edits,
        "target_edits": edits if r else 0,
        "ref_chars": len(r),
        "nonempty": int(bool(h)),
        "target_cases": int(bool(r)),
        "target_exact": int(bool(r) and h == r),
        "non_target_cases": int(not r),
        "non_target_nonempty": int(not r and bool(h)),
        "exact": int(h == r),
        "closer": int(edits < distance(h, o)),
    }


def empty_total():
    return {
        "cases": 0,
        "scored": 0,
        "errors": 0,
        "edits": 0,
        "target_edits": 0,
        "ref_chars": 0,
        "nonempty": 0,
        "target_cases": 0,
        "target_exact": 0,
        "non_target_cases": 0,
        "non_target_nonempty": 0,
        "exact": 0,
        "closer": 0,
    }


def add_counts(total, counts):
    total["cases"] += 1
    if counts is None:
        total["errors"] += 1
        return
    total["scored"] += 1
    for key, value in counts.items():
        total[key] += value


def empty_comparison():
    return {
        "baseline_wins": 0,
        "candidate_wins": 0,
        "ties": 0,
        "unpaired": 0,
        "candidate_minus_baseline_edits": 0,
    }


def add_comparison(total, b, c):
    if b is None or c is None:
        total["unpaired"] += 1
        return
    delta = c["edits"] - b["edits"]
    total["candidate_minus_baseline_edits"] += delta
    total[
        "candidate_wins" if delta < 0 else "baseline_wins" if delta > 0 else "ties"
    ] += 1


def milliseconds(values):
    if not values:
        return {"count": 0, "p50": None, "p95": None, "max": None}
    p50, p95 = np.percentile(values, [50, 95])
    return {
        "count": len(values),
        "p50": float(p50),
        "p95": float(p95),
        "max": float(max(values)),
    }


def run_pair(cases, engines, tokens, recognize, clock=time.perf_counter_ns):
    """Inference receives only engine, waveform, enrollment and vocabulary."""
    names = ("baseline", "candidate")
    if set(engines) != set(names):
        raise ValueError("Expected two engines")
    models = {name: {"total": empty_total(), "groups": {}} for name in names}
    comparison = {"total": empty_comparison(), "groups": {}}
    elapsed = {name: [] for name in names}
    rows = []
    for index, case in enumerate(cases):
        counts = {}
        times = {name: None for name in names}
        order = names if index % 2 == 0 else names[::-1]
        for name in order:
            start = clock()
            try:
                result = recognize(engines[name], case.signal, case.enrollment, tokens)
                end = clock()
                if end < start or not isinstance(result.get("text"), str):
                    raise ValueError("Invalid inference result")
                counts[name] = score(result["text"], case.reference, case.other)
                times[name] = (end - start) / 1_000_000
                elapsed[name].append(times[name])
            except Exception:  # noqa: BLE001
                # Model runtimes may raise provider-specific exceptions. Never export them.
                counts[name] = None
            group = models[name]["groups"].setdefault(case.kind, empty_total())
            add_counts(group, counts[name])
            add_counts(models[name]["total"], counts[name])
        group = comparison["groups"].setdefault(case.kind, empty_comparison())
        add_comparison(group, counts["baseline"], counts["candidate"])
        add_comparison(comparison["total"], counts["baseline"], counts["candidate"])
        rows.append(
            {
                "index": index,
                "elapsed_ms": times,
                "group": case.kind,
                "counts": {n: counts[n] for n in names},
            }
        )
    for name in names:
        models[name]["loaded_case_ms"] = milliseconds(elapsed[name])
    return {"models": models, "comparison": comparison, "rows": rows}


def read_verified(path, expected, hearing, limit):
    """Decode exactly the bytes whose digest was checked by data.verify."""
    raw = hearing.read_bounded(path, limit)
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Audio digest mismatch")
    with wave.open(io.BytesIO(raw), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (
            1,
            2,
            16000,
            "NONE",
        ):
            raise ValueError("Invalid audio format")
        n = f.getnframes()
        if not 0 < n <= hearing.MAX_SAMPLES:
            raise ValueError("Invalid audio length")
        data = f.readframes(n)
        if len(data) != n * 2:
            raise ValueError("Truncated audio")
    return np.frombuffer(data, dtype="<i2").astype("f") / 32768.0


def timed(call):
    start = time.perf_counter_ns()
    value = call()
    return value, (time.perf_counter_ns() - start) / 1_000_000


def write_report(path: Path, report):
    # Exclusive creation protects existing results and all other files.
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, ensure_ascii=True, allow_nan=False, indent=2)
        f.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "candidate", "tokens", "transcript", "wav-root", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--baseline-sha256", required=True)
    parser.add_argument("--candidate-sha256", required=True)
    args = parser.parse_args(argv)
    # -I excludes the script directory. The two reviewed modules are installed
    # beside this script by the caller.
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import hearing_target as hearing
            import hearing_target_data as data
        finally:
            sys.path.pop(0)

        if args.output.exists():
            raise FileExistsError()
        (rows, hashes), verify_ms = timed(
            lambda: data.verify(args.transcript, args.wav_root)
        )
        labels = data.verified_labels(args.transcript)
        reserved = [r for r in rows if r["role"] == "reserved"]
        paths = data.audio_paths(reserved, args.wav_root)
        tokens, tokens_ms = timed(lambda: hearing.load_tokens(args.tokens))
        engines, loading_ms = {}, {}
        for name in ("baseline", "candidate"):
            path, digest = getattr(args, name), getattr(args, name + "_sha256")
            engines[name], loading_ms[name] = timed(
                lambda path=path, digest=digest: hearing.make_engine(
                    hearing.load_model_bytes(path, digest)
                )
            )

        def read(path):
            return read_verified(path, hashes[path.stem], hearing, data.MAX_WAV_BYTES)

        # Paths are indexed by UID, but only arrays and enrollment reach inference.
        cases, preparation_ms = timed(
            lambda: list(make_cases(reserved, labels, paths, read, hearing.enrollment))
        )
        if len(cases) != 174:
            raise ValueError("Unexpected case count")
        report = run_pair(cases, engines, tokens, hearing.recognize)
        report["setup_ms"] = {
            "data_verification": verify_ms,
            "tokens": tokens_ms,
            "model_loading": loading_ms,
            "case_preparation": preparation_ms,
        }
        report["method"] = {
            "split": "reserved",
            "sample_rate": 16000,
            "cpu_threads": 1,
            "timing": "Loaded case includes feature preprocessing, inference and decoding; "
            "excludes WAV reading, enrollment and model loading.",
            "scoring": "Case-folded alphanumeric Levenshtein. Target edits exclude "
            "non-target cases; comparison uses all edits. Exact includes "
            "empty references. Errors are excluded from score denominators.",
            "baseline_sha256": args.baseline_sha256.lower(),
            "candidate_sha256": args.candidate_sha256.lower(),
            "tokens_sha256": hearing.TOKENS_SHA256,
        }
        write_report(args.output, report)
        return (
            2
            if any(
                report["models"][n]["total"]["errors"]
                for n in ("baseline", "candidate")
            )
            else 0
        )
    except (
        OSError,
        ValueError,
        TypeError,
        ImportError,
        RuntimeError,
        KeyError,
        EOFError,
        wave.Error,
    ) as exc:
        print(
            f"Benchmark failed ({type(exc).__name__}). Check inputs, digests, dependencies and output access.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
