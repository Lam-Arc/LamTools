"""Offline research export for the verified hearing target model.

Run beside hearing_target.py. Use only a trusted local export. The product model and defaults are unchanged.
"""

import argparse
import hashlib
import stat
import sys
from pathlib import Path

# The exporter fixes topology and dimensions. A local run may produce different weights.
GRAPH_SHA256 = "0068adbc93a90aacce44fedb0f88006fe665d06f0be51fc46db4ca47859165a9"
EXPECTED_COUNT = 112


def check_output(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.name.lower() == ".git":
            raise ValueError("Output inside Git metadata is forbidden")
        if part.exists():
            info = part.lstat()
            if (
                stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400
            ):
                raise ValueError("Output through a link is forbidden")
    if any((parent / ".git").exists() for parent in path.parents):
        raise ValueError("Output inside a Git worktree is forbidden")
    if (
        path.exists()
        or path.is_symlink()
        or ":" in path.name
        or not path.parent.is_dir()
    ):
        raise ValueError("Output must be new and its parent must exist")
    return path


def validate_graph(model):
    import onnx

    def validate_tensor(tensor, allow_mask=False):
        if tensor.external_data or tensor.data_location == onnx.TensorProto.EXTERNAL:
            raise ValueError("External weights are forbidden")
        if tensor.data_type == onnx.TensorProto.FLOAT:
            import numpy as np
            from onnx import numpy_helper

            array = numpy_helper.to_array(tensor)
            if not np.isfinite(array).all() and not (
                allow_mask and array.size == 1 and np.isneginf(array).all()
            ):
                raise ValueError("Non-finite weights")

    if model.functions or model.training_info or model.graph.sparse_initializer:
        raise ValueError("Unsupported model features")
    if any(o.domain not in ("", "ai.onnx") for o in model.opset_import):
        raise ValueError("Custom opset")
    if any(n.domain not in ("", "ai.onnx") for n in model.graph.node):
        raise ValueError("Custom operator")
    for node in model.graph.node:
        for attr in node.attribute:
            if attr.type in (
                onnx.AttributeProto.GRAPH,
                onnx.AttributeProto.GRAPHS,
                onnx.AttributeProto.SPARSE_TENSOR,
                onnx.AttributeProto.SPARSE_TENSORS,
            ):
                raise ValueError("Subgraphs and sparse tensors are forbidden")
            tensors = (
                [attr.t]
                if attr.type == onnx.AttributeProto.TENSOR
                else list(attr.tensors)
                if attr.type == onnx.AttributeProto.TENSORS
                else []
            )
            for tensor in tensors:
                validate_tensor(tensor, node.op_type == "Constant")
    for tensor in model.graph.initializer:
        validate_tensor(tensor)


def graph_digest(model):
    import math

    import onnx

    if [(v.domain, v.version) for v in model.opset_import] != [("", 17)]:
        raise ValueError("Unexpected ONNX opset")
    graph = onnx.GraphProto()
    graph.CopyFrom(model.graph)
    for tensor in graph.initializer:
        if tensor.data_type != onnx.TensorProto.FLOAT or len(
            tensor.raw_data
        ) != 4 * math.prod(tensor.dims):
            raise ValueError("Expected embedded float32 tensors")
        tensor.ClearField("raw_data")
    return hashlib.sha256(graph.SerializeToString(deterministic=True)).hexdigest()


def quantize(model):
    import numpy as np
    from onnx import TensorProto as T
    from onnx import helper as h
    from onnx import numpy_helper as nh

    initial = {x.name: x for x in model.graph.initializer}
    nodes, added, cache = [], [], {}
    count = 0
    for node in model.graph.node:
        if (
            node.op_type != "MatMul"
            or len(node.input) != 2
            or node.input[1] not in initial
        ):
            nodes.append(node)
            continue
        weight = nh.to_array(initial[node.input[1]])
        if weight.ndim != 2 or weight.dtype != np.float32:
            nodes.append(node)
            continue
        if not np.isfinite(weight).all():
            raise ValueError("Non-finite weight")
        count += 1
        prefix = "cq_" + str(count)
        if node.input[0] not in cache:
            a, scale, zero = prefix + "_a", prefix + "_as", prefix + "_az"
            nodes.append(
                h.make_node(
                    "DynamicQuantizeLinear",
                    [node.input[0]],
                    [a, scale, zero],
                    name=prefix + "_dynamic",
                )
            )
            cache[node.input[0]] = (a, scale, zero)
        a, scale, zero = cache[node.input[0]]
        ws = np.maximum(np.max(np.abs(weight), axis=0) / 63, np.float32(1e-12)).astype(
            "f"
        )
        qw = np.clip(np.rint(weight / ws), -63, 63).astype(np.int8)
        wn, sn, zn = prefix + "_w", prefix + "_ws", prefix + "_wz"
        added.extend(
            [
                nh.from_array(qw, wn),
                nh.from_array(ws, sn),
                nh.from_array(np.array(0, dtype=np.int8), zn),
            ]
        )
        acc, cast, sc = prefix + "_acc", prefix + "_float", prefix + "_scales"
        nodes.extend(
            [
                h.make_node(
                    "MatMulInteger", [a, wn, zero, zn], [acc], name=prefix + "_integer"
                ),
                h.make_node("Cast", [acc], [cast], to=T.FLOAT, name=prefix + "_cast"),
                h.make_node("Mul", [scale, sn], [sc], name=prefix + "_scale"),
                h.make_node("Mul", [cast, sc], list(node.output), name=prefix + "_out"),
            ]
        )
    del model.graph.node[:]
    model.graph.node.extend(nodes)
    used = {i for node in nodes for i in node.input}
    keep = [v for v in model.graph.initializer if v.name in used]
    del model.graph.initializer[:]
    model.graph.initializer.extend(keep + added)
    return count


def smoke(data):
    import numpy as np
    from hearing_target import make_engine

    engine = make_engine(data)
    for length, reference in ((80, 70), (160, 100), (320, 160)):
        features = np.zeros((length, 80), dtype="f")
        enrollment = np.zeros((reference, 80), dtype="f")
        tokens, confidence = engine.run(
            None, {"features": features, "enrollment": enrollment}
        )
        expected = (length - 3) // 4
        if (
            tokens.shape != (expected,)
            or confidence.shape != (expected,)
            or tokens.dtype.kind not in "iu"
            or confidence.dtype.kind != "f"
            or not np.isfinite(confidence).all()
            or (confidence < 0).any()
            or (confidence > 1).any()
            or (tokens < 0).any()
            or (tokens >= 8408).any()
        ):
            raise ValueError("Unexpected CPU smoke output")


def export(source, sha256, output):
    import onnx
    from hearing_target import load_model_bytes, read_bounded

    # user:“一般性能的设备也能跑得动”+(研究用逐列量化，产品默认保持不变)
    destination = check_output(output)
    raw = load_model_bytes(source, sha256)
    from google.protobuf.message import DecodeError

    try:
        model = onnx.load_model_from_string(raw)
    except DecodeError as exc:
        raise ValueError("Invalid ONNX data") from exc
    del raw
    if graph_digest(model) != GRAPH_SHA256:
        raise ValueError("Unexpected hearing target architecture")
    validate_graph(model)
    onnx.checker.check_model(model)

    def signature():
        return [
            (v.name, v.type.SerializeToString())
            for v in list(model.graph.input) + list(model.graph.output)
        ]

    before = signature()
    count = quantize(model)
    if count != EXPECTED_COUNT or signature() != before:
        raise ValueError("Unexpected conversion count or model IO")
    validate_graph(model)
    onnx.checker.check_model(model)
    data = model.SerializeToString()
    smoke(data)
    digest = hashlib.sha256(data).hexdigest()
    with destination.open("xb") as stream:
        stream.write(data)
    if hashlib.sha256(read_bounded(destination, len(data))).hexdigest() != digest:
        raise ValueError("Written model digest mismatch")
    return count, len(data), digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--model-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        count, size, digest = export(args.model, args.model_sha256, args.output)
    except (ValueError, OSError, ImportError, RuntimeError) as exc:
        print("hearing_target_compact: " + str(exc), file=sys.stderr)
        return 1
    print(f"converted={count} bytes={size} sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
