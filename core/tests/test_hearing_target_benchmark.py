"""Synthetic tests for the frozen paired CPU benchmark. No corpus or model is used."""

import importlib.util
import sys
import unittest
from pathlib import Path

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy" or sys.platform == "win32":
        raise
    raise unittest.SkipTest("Optional NumPy environment required") from exc

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hearing_target_benchmark.py"
SPEC = importlib.util.spec_from_file_location("_paired_cli_benchmark_test", SCRIPT)
bench = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bench
try:
    SPEC.loader.exec_module(bench)
finally:
    sys.modules.pop(SPEC.name, None)


def synthetic_rows():
    return [
        {
            "role": "reserved",
            "speaker": f"s{i}",
            "files": [f"s{i}u{j}" for j in range(6)],
        }
        for i in range(12)
    ]


# user:“同时开口”+(按相同波形比较不同登记人，验证耗时记录与线程配置)
class BenchmarkTests(unittest.TestCase):
    def test_import_respects_process_thread_settings(self):
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, OPENBLAS_NUM_THREADS="3"):
            sys.modules[SPEC.name] = bench
            try:
                SPEC.loader.exec_module(bench)
                self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "3")
            finally:
                sys.modules.pop(SPEC.name, None)

    def test_normalization_and_edit_distance(self):
        self.assertEqual(bench.field(" A，b! \u4e2d "), "ab\u4e2d")
        self.assertEqual(bench.distance("abc", "adc"), 1)
        self.assertEqual(bench.distance("", "abc"), 3)
        self.assertEqual(bench.distance("abc", ""), 3)

    def test_pair_matches_relative_level_and_bounds(self):
        x = np.full(16000, 0.1, dtype="f")
        y = np.full(8000, 0.2, dtype="f")
        a, b = bench.pair(x, y, 6)
        self.assertEqual(a.shape, b.shape)
        self.assertAlmostEqual(
            10 * np.log10(np.mean(a[: len(x)] ** 2) / np.mean(b[: len(y)] ** 2)),
            6,
            places=4,
        )
        self.assertTrue(np.all(b[len(y) :] == 0))
        self.assertLessEqual(float(np.max(np.abs(a) + np.abs(b))), 0.80001)
        with self.assertRaises(ValueError):
            bench.pair(np.zeros(5, dtype="f"), y, 0)

    def test_reserved_pairing_and_enrollment_only(self):
        rows = synthetic_rows()
        labels = {u: u for r in rows for u in r["files"]}
        paths = {u: u for r in rows for u in r["files"]}

        def read(u):
            i, j = u[1:].split("u")
            return np.full(16000, (int(i) * 6 + int(j) + 1) / 1000, dtype="f")

        enrollments = []

        def enroll(x):
            enrollments.append(x.copy())
            return len(enrollments)

        cases = list(bench.make_cases(rows, labels, paths, read, enroll))
        self.assertEqual(len(cases), 174)
        self.assertEqual(len(enrollments), 12)
        self.assertEqual(len(enrollments[0]), 32000)
        self.assertAlmostEqual(float(enrollments[0][0]), 0.001, places=5)
        self.assertAlmostEqual(float(enrollments[0][16000]), 0.002, places=5)
        from collections import Counter

        self.assertEqual(
            Counter(c.kind for c in cases),
            {
                "solo": 48,
                "absent": 48,
                "equal": 24,
                "louder": 12,
                "quieter": 12,
                "neither": 24,
                "silence": 6,
            },
        )
        self.assertEqual(
            [(c.kind, c.reference, c.enrollment) for c in cases[:4]],
            [
                ("solo", "s0u2", 1),
                ("solo", "s1u2", 2),
                ("absent", "", 1),
                ("absent", "", 2),
            ],
        )
        self.assertEqual(cases[6].enrollment, 3)
        self.assertTrue(
            all(
                not c.reference
                for c in cases
                if c.kind in ("absent", "neither", "silence")
            )
        )
        self.assertTrue(
            all("u0" not in c.reference and "u1" not in c.reference for c in cases)
        )

    def test_invalid_selection_is_rejected(self):
        rows = synthetic_rows()
        with self.assertRaises(ValueError):
            list(bench.make_cases(rows[:-1], {}, {}, None, None))
        rows[1]["speaker"] = rows[0]["speaker"]
        with self.assertRaises(ValueError):
            list(bench.make_cases(rows, {}, {}, None, None))

    def test_scoring_rotation_failures_and_no_labels_in_inference(self):
        cases = [
            bench.Case("solo", np.ones(2), 7, "Secret", ""),
            bench.Case("absent", np.zeros(2), 8, "", "Other"),
            bench.Case("equal", np.ones(2), 9, "Hello", "World"),
        ]
        calls = []

        def recognize(engine, signal, enrollment, tokens):
            calls.append((engine, enrollment, tokens))
            if engine == "C" and enrollment == 8:
                raise RuntimeError("secret failure")
            return {"text": {"B": "Secret", "C": "Hello"}[engine], "tokens": []}

        clock = iter(range(1000))
        report = bench.run_pair(
            cases,
            {"baseline": "B", "candidate": "C"},
            ["T"],
            recognize,
            clock=lambda: next(clock) * 1000000,
        )
        self.assertEqual([v[0] for v in calls], ["B", "C", "C", "B", "B", "C"])
        self.assertTrue(all(v[2] == ["T"] for v in calls))
        self.assertEqual(report["models"]["candidate"]["total"]["errors"], 1)
        self.assertEqual(report["models"]["baseline"]["total"]["ref_chars"], 11)
        self.assertEqual(
            report["models"]["baseline"]["groups"]["absent"]["nonempty"], 1
        )
        self.assertEqual(report["comparison"]["total"]["candidate_wins"], 1)
        self.assertEqual(report["comparison"]["total"]["baseline_wins"], 1)
        self.assertEqual(report["comparison"]["total"]["unpaired"], 1)
        self.assertEqual(report["models"]["baseline"]["loaded_case_ms"]["p95"], 1)
        self.assertEqual(report["rows"][0]["elapsed_ms"]["baseline"], 1)
        self.assertIsNone(report["rows"][1]["elapsed_ms"]["candidate"])
        import json

        serialized = json.dumps(report)
        for secret in ("Secret", "Other", "Hello", "World", "secret failure"):
            self.assertNotIn(secret, serialized)

    def test_counts_exact_and_non_target(self):
        counts = bench.score(" A! ", "a", "b")
        self.assertEqual(counts["edits"], 0)
        self.assertEqual(counts["ref_chars"], 1)
        self.assertEqual(counts["exact"], 1)
        self.assertEqual(counts["closer"], 1)
        self.assertEqual(bench.score("", "", "a")["nonempty"], 0)
        self.assertEqual(bench.score("x", "", "a")["edits"], 1)

    def test_output_never_overwrites(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "report.json"
            bench.write_report(path, {"ok": 1})
            with self.assertRaises(FileExistsError):
                bench.write_report(path, {"ok": 2})
            self.assertIn('"ok": 1', path.read_text(encoding="utf8"))

    def test_cli_with_synthetic_files_and_digest_failure(self):
        import contextlib
        import hashlib
        import io
        import json
        import tempfile
        import types
        import wave
        from unittest.mock import patch

        rows = synthetic_rows()
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(np.full(16000, 100, dtype="<i2").tobytes())
            raw = buf.getvalue()
            paths = {u: folder / (u + ".wav") for r in rows for u in r["files"]}
            for path in paths.values():
                path.write_bytes(raw)
            hashes = {u: hashlib.sha256(raw).hexdigest() for u in paths}
            labels = {u: "hiddenword" for u in paths}
            calls = []

            def recognize(engine, signal, enrollment, tokens):
                calls.append(
                    (
                        engine,
                        isinstance(signal, np.ndarray),
                        isinstance(enrollment, np.ndarray),
                        tokens,
                    )
                )
                return {"text": "hiddenword"}

            hearing = types.SimpleNamespace(
                MAX_SAMPLES=640000,
                TOKENS_SHA256="synthetic",
                read_bounded=lambda p, limit: p.read_bytes(),
                load_tokens=lambda p: ["token"],
                load_model_bytes=lambda p, digest: digest,
                make_engine=lambda model: model,
                enrollment=lambda signal: np.array([len(signal)]),
                recognize=recognize,
            )
            data = types.SimpleNamespace(
                MAX_WAV_BYTES=1500000,
                verify=lambda transcript, wav_root: (rows, hashes),
                verified_labels=lambda transcript: labels,
                audio_paths=lambda selected, wav_root: paths,
            )
            out = folder / "report.json"
            args = [
                "--baseline",
                "base",
                "--baseline-sha256",
                "B",
                "--candidate",
                "candidate",
                "--candidate-sha256",
                "C",
                "--tokens",
                "tokens",
                "--transcript",
                "transcript",
                "--wav-root",
                str(folder),
                "--output",
                str(out),
            ]
            before = sys.path.copy()
            with patch.dict(
                sys.modules, hearing_target=hearing, hearing_target_data=data
            ):
                self.assertEqual(bench.main(args), 0)
                self.assertEqual(sys.path, before)
                report = json.loads(out.read_text(encoding="utf8"))
                self.assertEqual(len(report["rows"]), 174)
                self.assertEqual(len(calls), 348)
                self.assertTrue(all(a and b and t == ["token"] for _, a, b, t in calls))
                self.assertNotIn("hiddenword", out.read_text(encoding="utf8"))
                self.assertNotIn("s0u0", out.read_text(encoding="utf8"))
                hashes["s0u0"] = "wrong"
                args[-1] = str(folder / "failed.json")
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(bench.main(args), 1)
                self.assertFalse((folder / "failed.json").exists())


if __name__ == "__main__":
    unittest.main()
