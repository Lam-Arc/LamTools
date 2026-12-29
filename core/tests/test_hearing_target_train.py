"""Unit checks for the optional CUDA recipe. These tests only use the CPU."""

import sys
import unittest
from pathlib import Path

try:
    import numpy as np
except ModuleNotFoundError as exc:
    if exc.name != "numpy" or sys.platform == "win32":
        raise
    raise unittest.SkipTest("Optional NumPy environment required") from exc

try:
    import torch
except ModuleNotFoundError as exc:
    if exc.name != "torch":
        raise
    raise unittest.SkipTest("Optional training environment required") from exc
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import hearing_target_train as trainer
    from hearing_target_train import Bank, batch, collapse, ctc, dist, score
finally:
    sys.path.pop(0)


# user:“几个人同时开口”+(用相同的混声更换登记人，核对另一方的字不会作为本人标签)
class RecipeTest(unittest.TestCase):
    def test_unpaired_batch_rejected(self):
        with self.assertRaises(ValueError):
            Bank.__new__(Bank).sample(np.random.default_rng(13), 3)

    def test_collapse_and_distance(self):
        self.assertEqual(collapse([2, 55, 55, 0, 55, 70, 1, 8407]), [])
        self.assertEqual(collapse([2, 55, 55, 0, 55, 70, 1, 8406]), [55, 55, 70])
        self.assertEqual(dist([55, 70], [55, 55, 70]), 1)
        self.assertEqual(dist([], [12, 13]), 2)

    def test_cannot_learn_from_reserved_people(self):
        with self.assertRaises(ValueError):
            Bank("reserved", [], {}, Path("missing"), {})

    def test_different_references_for_one_wave(self):
        obj = Bank.__new__(Bank)
        obj.people = 6
        rng = np.random.default_rng(455)
        obj.x = [rng.normal(-11.0, 2, (230, 80)).astype("f") for _ in range(36)]
        obj.y = [[t + 3] for t in range(36)]
        q = obj.sample(rng, 8)
        for a, b in zip(q[::2], q[1::2]):
            np.testing.assert_array_equal(a.wave, b.wave)
            self.assertNotEqual(a.person, b.person)
            self.assertEqual((a.ids[0] - 3) // 6, a.person)
            self.assertGreaterEqual((a.ids[0] - 3) % 6, 2)
            if b.kind in ("absent", "neither"):
                self.assertEqual(b.ids, [])
            else:
                self.assertEqual((b.ids[0] - 3) // 6, b.person)
            self.assertFalse(np.shares_memory(a.ref, a.wave))
        x, _n, _ref, _m, y, sizes = batch(q, "cpu")
        self.assertEqual(x.shape[0], 8)
        self.assertEqual(int(sizes.sum()), len(y))
        out = torch.randn(8, 12, 42, requires_grad=True)
        cost = ctc(out, torch.full((8,), 12), y, sizes)
        cost.backward()
        self.assertTrue(bool(torch.isfinite(out.grad).all()))

    def test_best_step_roundtrip_after_parameter_replacement(self):
        import copy
        import tempfile

        model = torch.nn.Sequential(torch.nn.Linear(2, 3), torch.nn.Linear(3, 4))
        model[0].requires_grad_(False)
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "selection.bin"
            digest = trainer.save_adapter(model, file)
            self.assertEqual(file.stat().st_size, 16 * 4)
            with self.assertRaises(FileExistsError):
                trainer.save_adapter(model, file)
            new = copy.deepcopy(model)
            with torch.no_grad():
                new[0].weight.zero_()
                new[1].weight.fill_(-33.0)
            trainer.restore_adapter(new, file, digest)
            self.assertTrue(torch.equal(new[1].weight, model[1].weight))
            self.assertFalse(bool(new[0].weight.any()))
            with self.assertRaises(ValueError):
                trainer.restore_adapter(new, file, "0" * 64)
            file.write_bytes(file.read_bytes()[:-4])
            with self.assertRaises(ValueError):
                trainer.restore_adapter(new, file, digest)

    def test_only_export_selected_development_step(self):
        from unittest.mock import patch

        with patch.object(trainer, "measure", return_value={"metric": [12]}):
            trainer.confirm_selection(None, None, "cpu", {"metric": [12]})
            with self.assertRaises(ValueError):
                trainer.confirm_selection(None, None, "cpu", {"metric": [10]})

    def test_partial_training_log_recovery(self):
        import json
        import tempfile
        from unittest.mock import patch

        model = torch.nn.Linear(2, 3)
        model.adapt = lambda: None
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            digest = trainer.save_adapter(model, folder / "best-0100.bin")
            stats = {
                "solo": [1, 4, 1, 1, 1],
                "both": [0, 3, 1, 1, 1],
                "absent": [3, 0, 1, 1, 0],
                "neither": [0, 0, 0, 1, 1],
            }
            record = {"step": 0, "score": trainer.score(stats), "metrics": stats}
            top = {
                "step": 100,
                "score": 0.0,
                "metrics": {k: [0, 0, 0, 1, 1] for k in stats},
                "adapter_sha256": digest,
            }
            log = folder / "curve.jsonl"
            log.write_bytes(
                (json.dumps(record) + "\n" + json.dumps(top) + "\n{").encode()
            )
            with patch.object(trainer, "confirm_selection") as verify:
                step, rows = trainer.recover(model, None, folder, "cpu")
                self.assertEqual((step, len(rows)), (100, 2))
                verify.assert_called_once()
                top["score"] = 0.01
                log.write_bytes(
                    (json.dumps(record) + "\n" + json.dumps(top) + "\n").encode()
                )
                with self.assertRaises(ValueError):
                    trainer.recover(model, None, folder, "cpu")

    def test_empty_inputs_have_a_cost(self):
        result = {
            "solo": [0, 4, 1, 1, 1],
            "both": [0, 3, 1, 1, 1],
            "absent": [3, 0, 1, 1, 0],
            "neither": [0, 0, 0, 1, 1],
        }
        self.assertAlmostEqual(score(result), 0.35)


if __name__ == "__main__":
    unittest.main()
