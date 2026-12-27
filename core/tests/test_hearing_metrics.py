"""Lightweight checks for the timing and input contracts; no engine is started."""

import sys
import unittest
from pathlib import Path
from unittest.mock import mock_open, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hearing_smoke import Metrics, distribution, validate_wave, write_report


class Clock:
    def __init__(self):
        self.t = 10.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class WaveInfo:
    def __init__(self, frames=10, rate=16000, channels=1, width=2, compression="NONE"):
        self.values = frames, rate, channels, width, compression

    def getnframes(self):
        return self.values[0]

    def getframerate(self):
        return self.values[1]

    def getnchannels(self):
        return self.values[2]

    def getsampwidth(self):
        return self.values[3]

    def getcomptype(self):
        return self.values[4]


class MetricsTests(unittest.TestCase):
    def test_percentiles_are_interpolated_and_empty_is_null(self):
        self.assertIsNone(distribution([]))
        self.assertEqual(distribution([0, 10, 20]), {"p50": 10, "p95": 19, "max": 20})

    def test_boundaries_and_preview_are_distinct(self):
        c = Clock()
        m = Metrics(100, True, c)
        m.start()
        self.assertAlmostEqual(m.next_deadline(16), 10.16)
        c.advance(0.16)
        p = m.packet_start(16)
        c.advance(0.03)
        m.response(p, preview=True, committed=False)
        c.advance(0.02)
        q = m.packet_start(16)
        c.advance(0.04)
        m.response(q, preview=True, committed=True)
        c.advance(0.01)
        m.receipt(q)
        s = m.summary()
        self.assertEqual(s["packets"], 2)
        self.assertEqual(s["first_preview_audio_ms"]["max"], 160)
        self.assertAlmostEqual(s["packet_send_to_response_ms"]["max"], 40)
        self.assertAlmostEqual(s["packet_audio_start_to_response_ms"]["max"], 190)
        self.assertAlmostEqual(s["response_to_receipt_ms"]["max"], 10)
        self.assertIsNone(s["native_endpoint_to_receipt_ms"])
        self.assertEqual(s["over_budget"], {"count": 0, "denominator": 2})

    def test_backlog_and_recovery_use_audio_deadlines(self):
        c = Clock()
        m = Metrics(100, True, c)
        m.start()
        c.advance(0.30)
        p = m.packet_start(10)
        c.advance(0.01)
        m.response(p, preview=False, committed=False)
        for _ in range(3):
            q = m.packet_start(10)
            c.advance(0.01)
            m.response(q, preview=False, committed=False)
        s = m.summary()
        self.assertAlmostEqual(s["send_lag_ms"]["max"], 200)
        self.assertEqual(s["backlog_recoveries"], 1)
        # At 20 ms the next send is 20 ms late, inside the 30 ms recovery band.
        self.assertAlmostEqual(s["backlog_recovery_ms"]["max"], 20)
        self.assertEqual(s["over_budget"]["denominator"], 4)

    def test_fast_has_no_realtime_lag_and_trends_split(self):
        c = Clock()
        m = Metrics(100, False, c, interval_seconds=1)
        m.start()
        for n in (100, 100):
            p = m.packet_start(n)
            c.advance(1.1)
            m.response(p, preview=False, committed=False)
        s = m.summary()
        self.assertIsNone(s["send_lag_ms"])
        self.assertIsNone(s["first_preview_wall_ms"])
        self.assertEqual(len(s["intervals"]), 2)
        self.assertEqual(s["over_budget"], {"count": 2, "denominator": 2})

    def test_input_validation(self):
        self.assertEqual(validate_wave(WaveInfo()), (16000, 10))
        for kw in (
            {"frames": 0},
            {"rate": 8000},
            {"channels": 2},
            {"width": 1},
            {"compression": "OTHER"},
        ):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                validate_wave(WaveInfo(**kw))

    def test_report_is_exclusive(self):
        opener = mock_open()
        with patch("builtins.open", opener):
            write_report("report.json", {"packets": 1})
        self.assertEqual(opener.call_args.args[1], "x")

    def test_resource_peaks_and_failure_denominators(self):
        c = Clock()
        m = Metrics(100, True, c, interval_seconds=1)
        m.start()
        m.resource((1, 100, 120), (5, 200, 250))
        p = m.packet_start(10)
        c.advance(0.2)
        m.response(p, preview=False, committed=True)
        m.failure(timeout=True)
        m.resource((2, 110, 120), (8, 190, 270))
        s = m.summary()
        self.assertEqual(s["feed_timeouts"], {"count": 1, "denominator": 1})
        self.assertEqual(s["resources"]["worker"]["cpu_seconds_delta"], 3)
        self.assertEqual(s["resources"]["worker"]["sampled_cpu_peak_cores"], 15)
        self.assertEqual(s["resources"]["worker"]["sampled_rss_peak_bytes"], 200)
        self.assertEqual(s["resources"]["worker"]["os_peak_rss_bytes"], 270)
        self.assertIsNone(s["first_preview_audio_ms"])

    def test_endpoint_delay_is_measured_from_the_worker_and_not_the_response(self):
        c = Clock()
        m = Metrics(100, True, c)
        m.start()
        packet = m.packet_start(16)
        c.advance(0.035)
        m.response(packet, preview=False, committed=True, native_at=10.01)
        c.advance(0.005)
        m.receipt(packet)
        s = m.summary()
        self.assertEqual(s["native_endpoint_to_receipt_ms"]["p50"], 30)
        self.assertEqual(s["response_to_receipt_ms"]["p50"], 5)
        self.assertEqual(s["packet_send_to_receipt_ms"]["p50"], 40)
        with self.assertRaises(ValueError):
            m.response(m.packet_start(16), preview=False, committed=True, native_at=9.9)

    def test_empty_endpoint_resets_preview_without_submitting(self):
        c = Clock()
        m = Metrics(100, False, c)
        m.start()
        p = m.packet_start(32)
        m.response(p, preview=False, committed=False, native_at=10.0)
        m.response(m.packet_start(16), preview=True, committed=False)
        self.assertEqual(m.summary()["first_preview_audio_ms"]["max"], 160)
        self.assertIsNone(m.summary()["native_endpoint_to_receipt_ms"])

    def test_invalid_packet_and_duplicate_response(self):
        c = Clock()
        m = Metrics(100, True, c)
        with self.assertRaises(ValueError):
            m.packet_start(10)
        m.start()
        with self.assertRaises(ValueError):
            m.packet_start(0)
        p = m.packet_start(10)
        with self.assertRaises(ValueError):
            m.receipt(p)
        m.response(p, preview=False, committed=False)
        with self.assertRaises(ValueError):
            m.response(p, preview=False, committed=False)


if __name__ == "__main__":
    unittest.main()
