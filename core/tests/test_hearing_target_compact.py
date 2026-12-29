import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import hearing_target
    import hearing_target_compact as c
finally:
    sys.path.pop(0)


try:
    import onnx
except ModuleNotFoundError as exc:
    if exc.name != "onnx":
        raise
    onnx = None


# user:“一般性能的设备也能跑得动”+(压缩仅改变权重表示，核对接口和计算结果)
class OutputTests(unittest.TestCase):
    def test_output_guard(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "result.onnx"
            self.assertEqual(c.check_output(target), target)
            target.write_bytes(b"old")
            with self.assertRaises(ValueError):
                c.check_output(target)
            (root / ".git").mkdir()
            with self.assertRaises(ValueError):
                c.check_output(root / "other.onnx")
            with self.assertRaises(ValueError):
                c.check_output(root / ".git" / "file.onnx")
            self.assertEqual(target.read_bytes(), b"old")


@unittest.skipIf(onnx is None, "ONNX is not installed")
class CompactTests(unittest.TestCase):
    def test_column_quantization(self):
        import numpy as np
        from onnx import TensorProto as T
        from onnx import helper as h
        from onnx import numpy_helper as nh

        w = np.array([[1, -1, 0], [3, 4, 0]], dtype="f")
        graph = h.make_graph(
            [h.make_node("MatMul", ["x", "w"], ["y"])],
            "unit",
            [h.make_tensor_value_info("x", T.FLOAT, [None, 2])],
            [h.make_tensor_value_info("y", T.FLOAT, [None, 3])],
            [nh.from_array(w, "w")],
        )
        model = h.make_model(graph, opset_imports=[h.make_opsetid("", 13)])
        self.assertEqual(c.quantize(model), 1)
        onnx.checker.check_model(model)
        arrays = {v.name: nh.to_array(v) for v in model.graph.initializer}
        np.testing.assert_array_equal(arrays["cq_1_w"], [[21, -16, 0], [63, 63, 0]])
        self.assertEqual(
            [n.op_type for n in model.graph.node],
            ["DynamicQuantizeLinear", "MatMulInteger", "Cast", "Mul", "Mul"],
        )

    def test_reject_unsafe_graph(self):
        from onnx import helper as h

        node = h.make_node("Bad", [], [], domain="custom")
        model = h.make_model(h.make_graph([node], "bad", [], []))
        with self.assertRaises(ValueError):
            c.validate_graph(model)

    def test_graph_fingerprint_ignores_only_weight_values(self):
        import numpy as np
        from onnx import helper as h
        from onnx import numpy_helper as nh

        weight = nh.from_array(np.eye(3, dtype="f"), "w")
        m = h.make_model(
            h.make_graph(
                [h.make_node("MatMul", ["x", "w"], ["y"])], "unit", [], [], [weight]
            ),
            opset_imports=[h.make_opsetid("", 17)],
        )
        before = m.SerializeToString()
        initial = c.graph_digest(m)
        self.assertEqual(before, m.SerializeToString())
        m.graph.initializer[0].CopyFrom(nh.from_array(np.ones((3, 3), dtype="f"), "w"))
        self.assertEqual(initial, c.graph_digest(m))
        m.graph.node[0].op_type = "Add"
        self.assertNotEqual(initial, c.graph_digest(m))
        m.graph.node[0].op_type = "MatMul"
        m.graph.initializer[0].CopyFrom(nh.from_array(np.ones((4, 3), dtype="f"), "w"))
        self.assertNotEqual(initial, c.graph_digest(m))

    def test_bad_tensor_and_external_weights(self):
        import numpy as np
        from onnx import helper as h
        from onnx import numpy_helper as nh

        t = nh.from_array(np.array([np.inf], dtype="f"), "w")
        m = h.make_model(h.make_graph([], "unit", [], [], [t]))
        with self.assertRaises(ValueError):
            c.validate_graph(m)
        t = m.graph.initializer[0]
        t.data_location = onnx.TensorProto.EXTERNAL
        with self.assertRaises(ValueError):
            c.validate_graph(m)

    def test_malformed_protobuf_is_a_clean_cli_error(self):
        import contextlib
        import hashlib
        import io

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "broken.onnx"
            out = Path(tmp) / "new.onnx"
            p.write_bytes(b"invalid graph")
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            with (
                patch.dict(sys.modules, hearing_target=hearing_target),
                contextlib.redirect_stderr(io.StringIO()) as err,
            ):
                code = c.main(
                    ["--model", str(p), "--model-sha256", digest, "--output", str(out)]
                )
            self.assertEqual(code, 1)
            self.assertNotIn("Traceback", err.getvalue())
            self.assertFalse(out.exists())

    def test_unverified_model_never_converted(self):
        import hashlib

        from onnx import helper as h

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "input.onnx"
            out = Path(tmp) / "result.onnx"
            data = h.make_model(
                h.make_graph([], "unit", [], []), opset_imports=[h.make_opsetid("", 17)]
            ).SerializeToString()
            p.write_bytes(data)
            with (
                patch.object(c, "quantize", side_effect=AssertionError),
                patch.dict(sys.modules, hearing_target=hearing_target),
            ):
                for digest in ("0" * 64, hashlib.sha256(data).hexdigest()):
                    with self.assertRaises(ValueError):
                        c.export(p, digest, out)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
