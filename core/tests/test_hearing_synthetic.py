"""Synthetic-only tests. No Windows voices, models, devices, or HTTP."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hearing_synthetic as h


class SyntheticTests(unittest.TestCase):
    def test_packets_and_stop_are_not_endpoint(self):
        class Fake:
            def __init__(self):
                self.n = 0

            def feed(self, samples, rate):
                self.n += 1
                return {"text": "草稿", "turn_done": "", "speech_events": []}

            def finish_session(self):
                return {
                    "text": "尾句",
                    "turn_done": "",
                    "speech_events": [],
                    "hearing": {"boundary": "stop", "spans": [{"text": "尾句"}]},
                }

        trace = h.replay(Fake(), b"\0\0" * 3000, paced=False)
        self.assertEqual([p["frames"] for p in trace["packets"]], [2560, 440])
        self.assertEqual(trace["commits"], [])
        self.assertEqual(trace["tail"]["text"], "尾句")

    def test_reject_fake_commit(self):
        with self.assertRaises(ValueError):
            h.check_reply(
                {
                    "turn_done": "嗯",
                    "text": "",
                    "speech_events": [],
                    "hearing": {"boundary": "native_endpoint"},
                },
                False,
            )
        with self.assertRaises(ValueError):
            h.check_reply({"turn_done": "尾句", "text": "", "speech_events": []}, True)

    def test_only_late_endpoint_fails_sequence_without_blame_on_model(self):
        expected = [{"action": "open", "target": "甲", "end_ms": 100}]
        actual = [{"end_ms": 4500, "raw": '{"action":"open","target":"甲"}'}]
        result = h.action_score(expected, actual)
        self.assertEqual(result["unavailable_steps"], 1)
        self.assertIsNone(result["ok"])
        self.assertFalse(result["sequence_ok"])
        self.assertEqual(result["issues"][0]["issue"], "late_action")
        actual[0]["end_ms"] = 4100
        self.assertTrue(h.action_score(expected, actual)["ok"])

    def test_late_endpoint_is_still_usable_for_next_request(self):
        expected = [
            {"action": "open", "target": "甲", "end_ms": 100},
            {"action": "open", "target": "乙", "end_ms": 4500},
        ]
        actual = [{"end_ms": 4500, "raw": '{"action":"open","target":"乙"}'}]
        self.assertEqual(h.action_score(expected, actual)["unavailable_steps"], 1)

    def test_duplicate_choices_cannot_override_unwanted_actions(self):
        raw = '{"action":"open","target":"甲","action":"wait","target":""}'
        result = h.action_score([], [{"end_ms": 100, "raw": raw}])
        self.assertFalse(result["ok"])
        self.assertEqual(result["issues"][0]["issue"], "invalid_output")

    def test_mismatched_spans_cannot_replace_visible_or_committed_text(self):
        for stop in (True, False):
            with self.subTest(stop=stop), self.assertRaisesRegex(ValueError, "span"):
                h.check_reply(
                    {
                        "turn_done": "" if stop else "乙",
                        "text": "乙" if stop else "",
                        "speech_events": []
                        if stop
                        else [
                            {"turn": 0, "kind": "stt_commit", "text": "乙"},
                            {"turn": 0, "kind": "stt_turn_end", "reason": "pause"},
                        ],
                        "hearing": {
                            "boundary": "stop" if stop else "native_endpoint",
                            "spans": [{"role": "user", "text": "甲"}],
                        },
                    },
                    stop,
                )

    def test_short_tail_budget_uses_actual_frames(self):
        self.assertEqual(
            h.over_budget(
                [
                    {"frames": 2560, "cost_ms": 160},
                    {"frames": 440, "cost_ms": 50},
                ]
            ),
            1,
        )

    def test_character_alignment_not_midpoint(self):
        ref = [
            {"role": "user", "text": "甲乙", "start_ms": 0, "end_ms": 200},
            {"role": "other", "text": "丙丁", "start_ms": 200, "end_ms": 400},
        ]
        hyp = [
            {"role": "user", "text": "甲乙丙", "start_ms": 0},
            {"role": "unknown", "text": "丁", "start_ms": 300},
        ]
        score = h.character_score(ref, hyp)
        self.assertEqual(score["edits"], 0)
        self.assertEqual(score["confusion"]["other"]["user"], 1)
        self.assertEqual(score["confusion"]["other"]["unknown"], 1)

    def test_silence_and_unexpected_action(self):
        out = h.action_score(
            [], [{"end_ms": 900, "raw": '{"action":"open","target":"测试站"}'}]
        )
        self.assertEqual(out["issues"][0]["issue"], "unexpected_action")

    def test_site_and_time(self):
        expected = [
            {"action": "open", "target": "测试站", "start_ms": 100, "end_ms": 500},
            {
                "action": "search",
                "target": "折纸",
                "site": "测试站",
                "start_ms": 800,
                "end_ms": 1200,
            },
        ]
        actual = [
            {"end_ms": 200, "raw": '{"action":"open","target":"测试站"}'},
            {"end_ms": 1400, "raw": '{"action":"search","target":"折纸"}'},
        ]
        result = h.action_score(expected, actual)
        self.assertIn("early_action", [i["issue"] for i in result["issues"]])

    def test_no_speech_or_future_target_in_loopback_context(self):
        seen = []

        class Model:
            @staticmethod
            def loopback(port, history):
                self.assertEqual(port, 7654)
                seen.append(history.copy())
                return '{"action":"open","target":"bilibili"}'

        sample = {"end_ms": 500, "text": "打开。", "hearing": {}}
        completed = []
        reply = h.simulate_turn(sample, [], completed, Model, lambda t, m: t, 7654)
        self.assertEqual(seen, [[{"role": "user", "content": "打开。"}]])
        self.assertEqual(reply["end_ms"], 500)
        self.assertEqual(completed, ["open:b站"])

    def test_reference_at_native_event_excludes_future_clips(self):
        labels = [
            {"text": "甲", "role": "user", "start_ms": 0, "end_ms": 100},
            {"text": "乙", "role": "other", "start_ms": 20, "end_ms": 510},
        ]
        commits = h.reference_commits(labels, [{"end_ms": 90}, {"end_ms": 500}])
        self.assertEqual(len(commits), 1)
        self.assertEqual(commits[0]["text"], "甲")
        self.assertEqual(
            set(commits[0]["hearing"]["spans"][0]),
            {"role", "text", "start_ms", "confidence"},
        )

    def test_wrong_site_and_out_of_order_are_not_success(self):
        expected = [
            {"action": "open", "target": "甲站", "start_ms": 0, "end_ms": 500},
            {
                "action": "search",
                "target": "花",
                "site": "甲站",
                "start_ms": 600,
                "end_ms": 900,
            },
        ]
        calls = [
            {"raw": '{"action":"search","target":"花"}', "end_ms": 900},
            {"raw": '{"action":"open","target":"甲站"}', "end_ms": 920},
        ]
        issues = {e["issue"] for e in h.action_score(expected, calls)["issues"]}
        self.assertIn("wrong_order", issues)
        self.assertIn("wrong_site", issues)

    def test_missing_opportunity_is_not_a_model_success(self):
        empty = h.action_score([], [])
        self.assertIsNone(empty["ok"])
        self.assertEqual(empty["opportunities"], 0)
        calls = [{"end_ms": 500, "raw": '{"action":"open","target":"甲"}'}]
        result = h.action_score(
            [
                {"action": "open", "target": "甲", "end_ms": 100},
                {"action": "search", "target": "乙", "end_ms": 300},
            ],
            calls,
        )
        self.assertIsNone(result["ok"])
        self.assertFalse(result["sequence_ok"])
        self.assertEqual(result["unavailable_steps"], 1)

    def test_response_delay_separate_from_audio_decision(self):
        result = h.action_score(
            [{"action": "open", "target": "甲", "end_ms": 100}],
            [
                {
                    "end_ms": 500,
                    "response_ms": 10000,
                    "raw": '{"action":"open","target":"甲"}',
                }
            ],
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["model_response_ms_max"], 10000)
        self.assertEqual(result["endpoint_delay_ms"], [400])

    def test_direction_of_switch_and_label_coverage(self):
        reference = [
            {"start_ms": 0, "text": "一二", "role": "user"},
            {"start_ms": 200, "text": "三", "role": "other"},
        ]
        hypothesis = [
            {"start_ms": 0, "text": "二", "role": "unknown"},
            {"start_ms": 200, "text": "三", "role": "other"},
        ]
        self.assertEqual(h.boundary_score(reference, hypothesis)["matched"], 0)
        self.assertAlmostEqual(
            h.character_score(reference, hypothesis)["aligned_coverage"], 2 / 3
        )

    def test_summary_omits_tail_and_records_profile_loss(self):
        class Fake:
            tracker = True

            def feed(self, samples, rate):
                self.tracker = None
                return {"text": "", "turn_done": "", "speech_events": []}

            def finish_session(self):
                return {
                    "text": "私密",
                    "turn_done": "",
                    "speech_events": [],
                    "hearing": {
                        "boundary": "stop",
                        "spans": [{"role": "user", "text": "私密", "start_ms": 0}],
                    },
                }

        trace = h.replay(Fake(), b"\0\0" * 2560)
        self.assertEqual(trace["profile_lost_at_ms"], 160)
        self.assertNotIn("私密", str(h.score_trace([], trace)))

    def test_enroll_uses_given_models_without_modifying_personal_profile(self):
        from unittest.mock import patch

        with (
            patch.object(h.subprocess, "run") as invoke,
            patch.object(Path, "exists", return_value=False),
        ):
            h.enroll(
                Path("src"),
                Path("engine"),
                Path("audio"),
                Path("synthetic"),
                Path("speaker-models"),
            )
        args = invoke.call_args.args[0]
        self.assertEqual(args[args.index("--assets") + 1], "engine")
        self.assertEqual(args[args.index("--models") + 1], "speaker-models")
        self.assertEqual(
            Path(args[args.index("--output") + 1]).parts,
            ("synthetic", "Sunday", "hearing-profile-v1"),
        )
        self.assertTrue(invoke.call_args.kwargs["check"])

    def test_no_empty_pcm(self):
        with self.assertRaises(ValueError):
            h.replay(None, b"")

    def test_mix_preserves_overlap_and_tail(self):
        rows = [
            {"id": "a", "role": "user", "text": "甲", "gap_ms": 0},
            {"id": "b", "role": "other", "text": "乙", "gap_ms": -50},
        ]
        pcm, labels = h.mix(rows, {"a": [100] * 1600, "b": [100] * 1600})
        self.assertEqual(labels[1]["start_ms"], 50)
        self.assertEqual(pcm[800], 200)
        self.assertEqual(len(pcm), 2400)


if __name__ == "__main__":
    unittest.main()
