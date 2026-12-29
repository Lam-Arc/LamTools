"""Rebuild the opt-in target-speaker research model on a Windows CUDA worker.

This script does not install packages, fetch datasets, or modify application settings.
It accepts the exact pinned public resources described in the hearing documentation.
"""

import argparse
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from hearing_target import groups, load_tokens, read_bounded
from hearing_target_data import audio_paths, verified_labels, verify
from hearing_target_model import make_model, portable
from torch import nn
from torch.nn import functional as F


def tokens(path):
    return {word: i for i, word in enumerate(load_tokens(path))}


def sound(path, digest):
    with path.open("rb") as f:
        blob = f.read(4000000)
    if hashlib.sha256(blob).hexdigest() != digest:
        raise ValueError("Public sample changed")
    with wave.open(io.BytesIO(blob), "rb") as w:
        if (w.getnchannels(), w.getframerate(), w.getsampwidth(), w.getcomptype()) != (
            1,
            16000,
            2,
            "NONE",
        ):
            raise ValueError("Expected 16 kHz mono PCM16")
        return (
            np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("f") / 32768
        )


@dataclass
class Example:
    wave: np.ndarray
    ref: np.ndarray
    ids: list
    person: int
    kind: str


# user:“无论我轻声说话、突然提高音量”+(按人隔离数据，在训练中改变两人的相对响度)
class Bank:
    def __init__(self, role, rows, inputs, labels, vocabulary):
        if role not in ("train", "dev"):
            raise ValueError("Do not use held-out people for fitting or selection")
        import torchaudio

        selected = [r for r in rows if r["role"] == role]
        self.people = len(selected)
        if self.people != (96 if role == "train" else 12):
            raise ValueError("Unexpected number of speakers")
        self.x = []
        self.y = []
        for row in selected:
            for uid in row["files"]:
                x = sound(*inputs[uid])
                f = torchaudio.compliance.kaldi.fbank(
                    torch.from_numpy(x)[None],
                    num_mel_bins=80,
                    window_type="povey",
                    snip_edges=True,
                    dither=0.0,
                    energy_floor=0.0,
                )
                ids = [
                    vocabulary.get(c, vocabulary.get(c.lower(), 8403))
                    for c in labels[uid]
                ]
                if (
                    not ids
                    or min(ids) < 3
                    or max(ids) >= 8403
                    or not torch.isfinite(f).all()
                ):
                    raise ValueError("Unsupported public example")
                self.x.append(f.numpy().astype("f2").astype("f"))
                self.y.append(ids)

    def ref(self, i, rng, training):
        a, b = self.x[6 * i : 6 * i + 2]
        x = np.concatenate((a, b))
        if training:
            n = min(len(x), int(rng.integers(220, 520)))
            start = int(rng.integers(0, len(x) - n + 1))
            r = x[start : start + n]
        else:
            r = x[:498]
        return r - r.mean(axis=0, keepdims=True)

    def sample(self, rng, size, training=True):
        if size < 2 or size % 2:
            raise ValueError("Use speaker pairs")
        out = []
        for j in range(size // 2):
            a, b, c = map(int, rng.choice(self.people, 3, replace=False))
            k, l = 6 * a + int(rng.integers(2, 6)), 6 * b + int(rng.integers(2, 6))
            x, y = self.x[k], self.x[l]
            level = float(rng.uniform(-1.6, 1.6)) if training else 0.0
            mode = j % 4
            if mode == 0 or mode == 2:
                wave = x + level
                second = b
                types = ("solo", "absent")
            else:
                dx = (
                    int(rng.integers(0, len(y) + 50))
                    if training and rng.random() < 0.38
                    else 0
                )
                dy = (
                    int(rng.integers(0, len(x) + 50))
                    if not dx and training and rng.random() < 0.35
                    else 0
                )
                n = max(dx + len(x), dy + len(y))
                db = float(rng.uniform(-7.5, 7.5))
                px = np.zeros((n, 80), "f")
                py = np.zeros_like(px)
                px[dx : dx + len(x)] = np.exp(x)
                py[dy : dy + len(y)] = np.exp(y)
                ratio = (
                    px.sum()
                    / max(1.0e-7, py.sum())
                    * len(y)
                    / len(x)
                    * 10.0 ** (-db / 10.0)
                )
                wave = (
                    np.log(np.maximum(px + py * ratio, np.finfo(np.float32).eps))
                    + level
                )
                second = c if mode == 3 and rng.random() < 0.65 else b
                types = ("both", "neither" if second == c else "both")
            wave = np.ascontiguousarray(wave, dtype="f")
            if training and rng.random() < 0.45:
                band = rng.normal(0, 0.5, 6)
                wave += np.interp(
                    np.arange(80), np.linspace(0, 79, len(band)), band
                ).astype("f")
            out.append(
                Example(wave, self.ref(a, rng, training), self.y[k], a, types[0])
            )
            out.append(
                Example(
                    wave,
                    self.ref(second, rng, training),
                    self.y[l] if types[1] == "both" else [],
                    second,
                    types[1],
                )
            )
        return out


def batch(examples, device):
    def pad(items):
        lens = torch.tensor(list(map(len, items)), dtype=torch.long, device=device)
        buf = nn.utils.rnn.pad_sequence(
            [torch.from_numpy(v) for v in items], batch_first=True
        )
        return buf.to(device), lens

    x, n = pad([e.wave for e in examples])
    ref, m = pad([e.ref for e in examples])
    y = torch.tensor(
        [v for e in examples for v in e.ids], dtype=torch.long, device=device
    )
    lens = torch.tensor([len(e.ids) for e in examples], dtype=torch.long)
    return x, n, ref, m, y, lens


def ctc(logits, lengths, labels, sizes):
    p = logits.float().log_softmax(-1).transpose(0, 1)
    costs = F.ctc_loss(
        p, labels, lengths.cpu(), sizes, blank=0, reduction="none", zero_infinity=False
    )
    # Scale absent rows like a complete short utterance, never by one token.
    den = sizes.to(logits.device).clamp_min(10).float()
    return (costs / den).mean()


def collapse(path):
    return [k for k, _, _ in groups(path)]


def dist(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a):
        r = [i + 1]
        for j, y in enumerate(b):
            r.append(min(row[j + 1] + 1, r[j] + 1, row[j] + (x != y)))
        row = r
    return row[-1]


def measure(net, dev, batches, device):
    rng = np.random.default_rng(226600)
    stats = {t: [0, 0, 0, 0, 0] for t in ("solo", "absent", "both", "neither")}
    with torch.no_grad():
        for _ in range(batches):
            z = dev.sample(rng, 8, False)
            x = batch(z, device)
            logits, n = net(*x[:4])
            pred = logits.argmax(-1).cpu().numpy()
            for e, row, m in zip(z, pred, n.tolist()):
                hyp = collapse(row[:m])
                r = stats[e.kind]
                r[0] += dist(e.ids, hyp)
                r[1] += len(e.ids)
                r[2] += bool(hyp)
                r[3] += 1
                r[4] += int(hyp == e.ids)
            del logits

    return stats


def score(v):
    return sum(v[k][0] / max(1, v[k][1]) for k in ("both", "solo")) + 0.35 * sum(
        v[k][2] / max(1, v[k][3]) for k in ("absent", "neither")
    )


def guard(destination):
    # Respect the other work on this Windows host. GPU 0 is the only training device.
    exe = Path(os.environ["SystemRoot"]) / "System32" / "nvidia-smi.exe"
    for _ in range(12):
        if (destination / "PAUSE").exists() or (Path.cwd() / "PAUSE").exists():
            raise InterruptedError("Training paused")
        raw = subprocess.check_output(
            [
                str(exe),
                "-i",
                "0",
                "--query-gpu=temperature.gpu,utilization.gpu,memory.free",
                "--format=csv,noheader,nounits",
            ],
            creationflags=subprocess.CREATE_NO_WINDOW,
            text=True,
            timeout=10,
        )
        temp, load, free = map(float, raw.strip().split(","))
        if temp >= 80 or free < 2200:
            raise InterruptedError("GPU reserve reached")
        if temp < 74 and load < 89:
            return temp
        time.sleep(4)
    raise InterruptedError("GPU busy")


def banks(transcript, wav_root, token_file):
    vocab = tokens(token_file)
    rows, expected = verify(transcript, wav_root)
    inputs = {
        uid: (path, expected[uid]) for uid, path in audio_paths(rows, wav_root).items()
    }
    text = verified_labels(transcript)
    return tuple(Bank(k, rows, inputs, text, vocab) for k in ("train", "dev"))


# user:“你这边暂停一下吧”+(每次开发集改善就保存小型参数文件，暂停后可独立导出)
def _parameters(model):
    return sorted((name, v) for name, v in model.named_parameters() if v.requires_grad)


def save_adapter(model, file):
    raw = b"".join(
        v.detach().cpu().numpy().astype("<f4", copy=False).tobytes()
        for _, v in _parameters(model)
    )
    if not raw or not np.isfinite(np.frombuffer(raw, dtype="<f4")).all():
        raise ValueError("Invalid adapter")
    with file.open("xb") as stream:
        stream.write(raw)
    return hashlib.sha256(raw).hexdigest()


@torch.no_grad()
def restore_adapter(model, file, digest):
    params = _parameters(model)
    size = sum(v.numel() * 4 for _, v in params)
    raw = read_bounded(file, size)
    if not size or len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Adapter digest mismatch")
    weights = np.frombuffer(raw, dtype="<f4")
    if not np.isfinite(weights).all():
        raise ValueError("Non-finite adapter")
    offset = 0
    for _, v in params:
        part = torch.from_numpy(weights[offset : offset + v.numel()].copy()).reshape_as(
            v
        )
        v.copy_(part)
        if not torch.equal(v.cpu(), part):
            raise ValueError("Parameter restoration mismatch")
        offset += v.numel()


def confirm_selection(model, dev, device, expected):
    if measure(model, dev, 24, device) != expected:
        raise ValueError("Selected model did not reproduce its development metrics")


def apply_best(model, dev, folder, rows, device):
    best = min(rows, key=lambda t: t["score"])
    step = best["step"]
    if not step:
        raise ValueError("No improvement on the base model")
    model.to(device)
    restore_adapter(model, folder / f"best-{step:04d}.bin", best["adapter_sha256"])
    confirm_selection(model, dev, device, best["metrics"])
    model.cpu()
    restore_adapter(model, folder / f"best-{step:04d}.bin", best["adapter_sha256"])
    return step, rows


def recover(model, dev, folder, device):
    # Use complete log records only. The original optimizer is not resumed.
    lines = read_bounded(folder / "curve.jsonl", 128 * 1024).splitlines(keepends=True)
    rows = [json.loads(line) for line in lines if line.endswith(b"\n")]
    if not 2 <= len(rows) <= 19:
        raise ValueError("Need a base record and at least one evaluation")
    for i, row in enumerate(rows):
        if (
            type(row["step"]) is not int
            or row["step"] != i * 100
            or row["score"] != score(row["metrics"])
            or not math.isfinite(row["score"])
        ):
            raise ValueError("Inconsistent development log")
    model.adapt()
    return apply_best(model, dev, folder, rows, device)


def train(model, training, dev, output):
    # user:“即使我身处嘈杂的环境”+(按独说、混声和本人缺席的开发集成绩选参数，保留基准)
    rng = np.random.default_rng(473829)
    model.adapt()
    device = "cuda:0"
    model.to(device)
    tuned = {k: v for k, v in model.named_parameters() if v.requires_grad}
    optimizer = torch.optim.AdamW(list(tuned.values()), lr=0.00042, weight_decay=0.018)
    best = float("inf")
    measurements = []
    with (output / "curve.jsonl").open("x", encoding="utf8") as log:
        for step in range(1801):
            if step % 25 == 0:
                guard(output)
            if step % 100 == 0:
                stats = measure(model, dev, 24, device)
                cost = score(stats)
                if not math.isfinite(cost):
                    raise ValueError("Invalid score")
                row = {"step": step, "score": cost, "metrics": stats}
                if cost < best:
                    best = cost
                    if step:
                        row["adapter_sha256"] = save_adapter(
                            model, output / f"best-{step:04d}.bin"
                        )
                log.write(json.dumps(row) + "\n")
                log.flush()
                measurements.append(row)
                print(f"step={step} development_cost={cost:.5f}", flush=True)
            if step == 1800:
                break
            pack = batch(training.sample(rng, 8), device)
            optimizer.param_groups[0]["lr"] = (
                0.00042
                * min(1.0, (step + 1) / 80)
                * (0.3 + 0.7 * 0.5 * (1 + math.cos(math.pi * step / 1800)))
            )
            optimizer.zero_grad(set_to_none=True)
            logits, sizes = model(*pack[:4])
            loss = ctc(logits, sizes, *pack[4:])
            if not torch.isfinite(loss):
                raise ValueError("Non-finite CTC loss")
            loss.backward()
            nn.utils.clip_grad_norm_(list(tuned.values()), 2.0, error_if_nonfinite=True)
            optimizer.step()
            del logits, pack, loss
            time.sleep(0.036)
    return apply_best(model, dev, output, measurements, device)


def export_cpu(model, folder):
    import onnx
    import onnxruntime as ort

    model.cpu().eval()
    args = [
        (
            torch.linspace(-15.0, 1.0, n * 80).reshape(n, 80),
            torch.linspace(-2.0, 3.0, m * 80).reshape(m, 80),
        )
        for n, m in ((371, 498), (39, 115), (623, 300))
    ]
    before = []
    with torch.no_grad():
        for x, ref in args:
            logits, _ = model(
                x[None], torch.tensor([len(x)]), ref[None], torch.tensor([len(ref)])
            )
            before.append(logits[0].softmax(-1).max(-1))
    name = "candidate" if model.adapted else "base"
    ready = portable(model.merge() if model.adapted else model)
    path = folder / f"{name}.onnx.partial"
    torch.onnx.export(
        ready,
        args[0],
        str(path),
        opset_version=17,
        do_constant_folding=True,
        dynamo=False,
        input_names=["features", "enrollment"],
        output_names=["tokens", "confidence"],
        dynamic_axes={
            "features": {0: "time"},
            "enrollment": {0: "reference"},
            "tokens": {0: "encoded"},
            "confidence": {0: "encoded"},
        },
    )
    graph = onnx.load(str(path), load_external_data=False)
    if any(t.external_data for t in graph.graph.initializer) or any(
        n.domain not in ("", "ai.onnx") for n in graph.graph.node
    ):
        raise ValueError("Unexpected ONNX content")
    onnx.checker.check_model(graph, full_check=True)
    del graph
    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    blob = path.read_bytes()
    engine = ort.InferenceSession(
        blob, sess_options=options, providers=["CPUExecutionProvider"]
    )
    for (x, r), (prob, ids) in zip(args, before):
        a, b = engine.run(None, {"features": x.numpy(), "enrollment": r.numpy()})
        if not np.array_equal(a, ids.numpy()) or not np.allclose(
            b, prob.numpy(), rtol=0, atol=1.0e-4
        ):
            raise ValueError("Exported frame IDs or probabilities do not match")
    path.rename(folder / f"{name}.onnx")
    return hashlib.sha256(blob).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("transcript", "wav-root", "checkpoint", "tokens", "output"):
        parser.add_argument("--" + flag, required=True, type=Path)
    parser.add_argument(
        "--recover-best",
        type=Path,
        help="Validate and export a previous best adapter without resuming the optimizer",
    )
    options = parser.parse_args()
    if sys.platform != "win32" or not torch.cuda.is_available():
        parser.error("Use a Windows CUDA development host to rebuild the model")
    out = options.output
    if (
        out.exists()
        or out.is_symlink()
        or any((p / ".git").exists() for p in out.resolve().parents)
    ):
        parser.error("Use a new output folder outside version control")
    import onnx
    import onnxruntime as ort
    import torchaudio

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    guard(out)
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    torch.backends.cudnn.benchmark = False
    torch.cuda.set_per_process_memory_fraction(0.27, 0)
    training, dev = banks(options.transcript, options.wav_root, options.tokens)
    torch.manual_seed(871)
    model = make_model(options.checkpoint)
    out.mkdir(parents=True, exist_ok=False)
    base_digest = export_cpu(model, out)
    guard(out)
    if options.recover_best is None:
        selected, results = train(model, training, dev, out)
    else:
        selected, results = recover(model, dev, options.recover_best, "cuda:0")
    digest = export_cpu(model, out)
    summary = {
        "base_sha256": base_digest,
        "selected": selected,
        "model_sha256": digest,
        "base": results[0],
        "best": min(results, key=lambda s: s["score"]),
        "versions": {
            "torch": torch.__version__,
            "torchaudio": torchaudio.__version__,
            "numpy": np.__version__,
            "onnx": onnx.__version__,
            "runtime": ort.__version__,
        },
    }
    (out / "metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(f"selected={selected} sha256={digest}")


if __name__ == "__main__":
    main()
