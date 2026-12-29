"""Numerical checks on synthetic features. No model files or network are needed."""

import sys
import unittest
from pathlib import Path

try:
    import torch
except ModuleNotFoundError as exc:
    if exc.name != "torch":
        raise
    raise unittest.SkipTest("Optional training environment required") from exc
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    from hearing_target_model import load_state, make_model, portable
finally:
    sys.path.pop(0)


# user:“我希望它能认出自然状态下的我”+(微调只改变登记相关的计算，导出后输出不漂移)
class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)

    def test_refuse_non_model_before_load(self):
        with self.assertRaises(ValueError):
            load_state(Path(__file__))

    def test_handled_lengths_freeze_and_merge(self):
        torch.manual_seed(9)
        model = make_model().eval()
        self.assertEqual(sum(v.numel() for v in model.parameters()), 29631192)
        signal = torch.randn(2, 81, 80)
        voice = torch.randn(2, 144, 80)
        lengths = torch.tensor([81, 27])
        rlen = torch.tensor([144, 120])
        with torch.no_grad():
            original, n = model(signal, lengths, voice, rlen)
        self.assertEqual(n.tolist(), [19, 6])
        tuned = model.adapt()
        self.assertEqual(sum(v.numel() for v in tuned.values()), 158976)
        before, m = model(signal, lengths, voice, rlen)
        torch.testing.assert_close(before, original, rtol=0, atol=0)
        self.assertTrue(torch.equal(n, m))
        with self.assertRaises(RuntimeError):
            model.adapt()
        optim = torch.optim.SGD(tuned.values(), lr=0.01)
        optim.zero_grad(set_to_none=True)
        before.square().mean().backward()
        self.assertTrue(
            all(v.grad is None for v in model.parameters() if not v.requires_grad)
        )
        self.assertTrue(any(v.grad.abs().sum() > 0 for v in tuned.values()))
        optim.step()
        with torch.no_grad():
            adapted, _ = model(signal, lengths, voice, rlen)
            self.assertFalse(torch.equal(original, adapted))
            model.merge()
            after, _ = model(signal, lengths, voice, rlen)
            torch.testing.assert_close(adapted, after, rtol=1.0e-4, atol=1.0e-5)
            compact = portable(model)
            token, confidence = compact(signal[0], voice[0])
            self.assertEqual(tuple(token.shape), (19,))
            self.assertTrue(bool(torch.isfinite(confidence).all()))
            self.assertTrue(bool(((confidence >= 0) & (confidence <= 1)).all()))


if __name__ == "__main__":
    unittest.main()
