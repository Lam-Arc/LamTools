"""Synthetic acceptance tests for the offline, file-to-file recognizer."""

import contextlib
import hashlib
import importlib
import io
import json
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy" or sys.platform == "win32":
        raise
    raise unittest.SkipTest("Optional NumPy environment required") from exc

script_dir = Path(__file__).resolve().parent
if not (script_dir / "hearing_target.py").is_file():
    script_dir = script_dir.parent / "scripts"
sys.path.insert(0, str(script_dir))
try:
    target = importlib.import_module("hearing_target")
finally:
    sys.path.pop(0)


def wav_bytes(samples=16000, channels=1, rate=16000, width=2):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(bytes(samples * channels * width))
    return buf.getvalue()


class TargetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def put(self, name, data):
        p = self.root / name
        p.write_bytes(data)
        return p

    def test_wave_contract(self):
        x = target.read_wav(self.put("ok.wav", wav_bytes()))
        self.assertEqual(x.shape, (16000,))
        self.assertEqual(x.dtype, np.float32)
        for data in (
            wav_bytes(channels=2),
            wav_bytes(rate=48000),
            wav_bytes(width=1),
            wav_bytes()[:-2],
            b"invalid",
            wav_bytes(samples=16000 * 40 + 1),
        ):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                target.read_wav(self.put("bad.wav", data))

    def test_malformed_wave_headers(self):
        raw = bytearray(wav_bytes())
        wrong_bits = raw.copy()
        struct.pack_into("<H", wrong_bits, 34, 12)
        wrong_size = raw.copy()
        struct.pack_into("<I", wrong_size, 4, 1)
        wrong_rate = raw.copy()
        struct.pack_into("<I", wrong_rate, 28, 123)
        for data in (wrong_bits, wrong_size, wrong_rate):
            with self.assertRaises(ValueError):
                target.read_wav(self.put("bad.wav", data))

    def test_enrollment_and_feature_boundaries(self):
        x = np.random.default_rng(4).normal(0, 0.03, 16000 * 6).astype("f")
        r = target.enrollment(x)
        self.assertEqual(r.shape, target.enrollment(x[:80000]).shape)
        np.testing.assert_array_equal(r, target.enrollment(x[:80000]))
        np.testing.assert_allclose(r.mean(axis=0), 0, atol=2e-5)
        self.assertEqual(target.fbank(x[:400]).shape, (1, 80))
        self.assertEqual(target.fbank(x[:399]).shape, (0, 80))
        for bad in (
            x[:15999],
            np.full(16000, np.nan, dtype="f"),
            np.zeros((16000, 1), dtype="f"),
        ):
            with self.assertRaises(ValueError):
                target.enrollment(bad)
        with self.assertRaises(ValueError):
            target.fbank(np.array([np.inf], dtype="f"))

    def test_hashes_and_strict_json(self):
        p = self.put("model.onnx", b"abc")
        digest = hashlib.sha256(b"abc").hexdigest()
        self.assertEqual(target.load_model_bytes(p, digest), b"abc")
        for bad in ("", "x" * 64, "0" * 64):
            with self.assertRaises(ValueError):
                target.load_model_bytes(p, bad)
        p = self.put("tokens.json", b'["a", "b"]')
        with self.assertRaises(ValueError):
            target.load_tokens(p)
        with (
            patch.object(
                target, "TOKENS_SHA256", hashlib.sha256(p.read_bytes()).hexdigest()
            ),
            self.assertRaises(ValueError),
        ):
            target.load_tokens(p)

    def test_metrics_only_and_clock_failure(self):
        with (
            patch.object(target, "load_tokens", return_value=[""] * 5),
            patch.object(
                target,
                "read_wav",
                side_effect=lambda p: (
                    np.random.default_rng(92 if str(p) == "e" else 96)
                    .normal(0, 0.03, 16000)
                    .astype("f")
                ),
            ),
            patch.object(target, "load_model_bytes", return_value=b"model"),
            patch.object(target, "make_engine", return_value=object()),
            patch.object(
                target, "recognize", return_value={"text": "secret", "tokens": []}
            ),
        ):
            args = [
                "--model",
                "m",
                "--model-sha256",
                "0" * 64,
                "--tokens",
                "t",
                "--enroll",
                "e",
                "--wav",
                "w",
                "--metrics-only",
            ]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(target.main(args), 0)
            report = json.loads(out.getvalue())
            self.assertNotIn("text", report)
            self.assertNotIn("tokens", report)
            err = io.StringIO()
            with (
                patch.object(target.time, "perf_counter_ns", side_effect=[10, 9]),
                contextlib.redirect_stderr(err),
            ):
                self.assertEqual(target.main(args), 1)

    def test_clock_validation(self):
        self.assertEqual(target.elapsed_ms(1000000, 3500000), 2.5)
        with self.assertRaises(ValueError):
            target.elapsed_ms(10, 9)

    def test_engine_load_error(self):
        class Options:
            def add_session_config_entry(self, key, value):
                pass

        class RuntimeFailure(Exception):
            pass

        class Runtime:
            SessionOptions = Options

            @staticmethod
            def InferenceSession(*args, **kwargs):
                raise RuntimeFailure("bad model")

        with (
            patch.dict(sys.modules, {"onnxruntime": Runtime}),
            self.assertRaises(ValueError),
        ):
            target.make_engine(b"invalid")

    def test_decode_and_engine_validation(self):
        self.assertEqual(
            target.groups([0, 4, 4, 0, 4, 5, 1]), [(4, 1, 3), (4, 4, 5), (5, 5, 6)]
        )

        class Fake:
            def run(self, names, feeds):
                n = (len(feeds["features"]) - 3) // 4
                y = np.zeros(n, dtype=np.int64)
                y[1:3] = 4
                return [y, np.full(n, 0.7, dtype="f")]

        x = np.random.default_rng(85).normal(0, 0.03, 16000).astype("f")
        r = target.enrollment(x)
        result = target.recognize(Fake(), x, r, [""] * 4 + ["你"])
        self.assertEqual(result["text"], "你")
        self.assertEqual(result["tokens"][0]["time_ms"], 82)
        self.assertAlmostEqual(result["tokens"][0]["score"], 0.7, places=5)

        class Failing:
            def run(self, names, feeds):
                raise RuntimeError("inference failed")

        with self.assertRaises(RuntimeError):
            target.recognize(Failing(), x, r, [""] * 5)

        class Broken:
            def run(self, names, feeds):
                return [np.array([4], dtype=np.int64), np.array([np.nan])]

        with self.assertRaises(ValueError):
            target.recognize(Broken(), x, r, [""] * 5)
        with self.assertRaises(ValueError):
            target.recognize(Fake(), np.zeros(640001, dtype="f"), r, [""] * 5)
        with self.assertRaises(ValueError):
            target.recognize(Fake(), x, r * np.nan, [""] * 5)
        with self.assertRaises(ValueError):
            target.recognize(Fake(), x, np.full(r.shape, 1e300), [""] * 5)
        self.assertEqual(target.decode(["hel@@", "lo", "world", "你"]), "hello world你")

    def test_reject_silent_enrollment_and_ignore_silent_input(self):
        # user:“我希望它能认出自然状态下的我”+(避免把无声的登记当作有效的说话人线索)
        for level in (0.0, 0.2, -0.25):
            with self.assertRaises(ValueError):
                target.enrollment(np.full(16000, level, dtype="f"))
        r = target.enrollment(np.random.default_rng(26).normal(0, 0.02, 16000))
        self.assertEqual(
            target.recognize(None, np.zeros(16000, "f"), r, []),
            {"text": "", "tokens": []},
        )

    def test_inconsistent_outputs(self):
        class Broken:
            def run(self, names, feeds):
                n = (len(feeds["features"]) - 3) // 4
                return [np.full(n, 3, np.int64), np.full(n, value, dtype="f")]

        x = np.random.default_rng(752).normal(0, 0.04, 16000)
        r = target.enrollment(x)
        for value in (1.2, -0.01, np.nan):
            with self.assertRaises(ValueError):
                target.recognize(Broken(), x, r, [""] * 4)
        self.assertEqual(target.groups([0, 3, 0, 8407, 0]), [])

    def test_reject_identical_recordings(self):
        raw = bytearray(wav_bytes())
        raw[-20] = 93
        e = self.put("enroll.wav", raw)
        w = self.put("sample.wav", raw)
        with (
            patch.object(target, "load_tokens", return_value=[""] * 4),
            patch.object(target, "load_model_bytes", side_effect=AssertionError),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            for query in (e, w):
                self.assertEqual(
                    target.main(
                        [
                            "--model",
                            "m",
                            "--model-sha256",
                            "1" * 64,
                            "--tokens",
                            "t",
                            "--enroll",
                            str(e),
                            "--wav",
                            str(query),
                        ]
                    ),
                    1,
                )


if __name__ == "__main__":
    unittest.main()
