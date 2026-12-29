"""Optional PyTorch implementation for one published speaker-conditioned CTC checkpoint.

The parameter layout and equations follow Unified-TS-ASR (YuCeong-May, revision
098e8dff09c87f73b971f55584b09b3534ad096e) and its FunASR components. This
standalone subset adds enrollment adapters and a compact single-stream export.
The desktop application never imports this module. See the experiment notices.
"""

import hashlib
import math
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F

BASE_SHA256 = "79b4a1f109cbd24a4b8cb305a79c4102f013faf04fa1ba4d274f8b8a9702514e"
WIDTH = 256
TOKENS = 8408


def load_state(path: Path):
    # Validate the exact bytes before tensor deserialization, with no unsafe fallback.
    if path.stat().st_size != 118725087:
        raise ValueError("Wrong speaker checkpoint size")
    import io

    with path.open("rb") as handle:
        blob = handle.read(118725088)
    if hashlib.sha256(blob).hexdigest() != BASE_SHA256:
        raise ValueError("Unexpected speaker checkpoint")
    # The pinned checkpoint also carries a Python set in the checkpoint metadata.
    with torch.serialization.safe_globals([set]):
        state = torch.load(io.BytesIO(blob), map_location="cpu", weights_only=True)[
            "module"
        ]
    if len(state) != 444 or not all(
        isinstance(v, torch.Tensor) for v in state.values()
    ):
        raise ValueError("Unexpected model tensors")
    # Match the half-precision staging used for this experiment.
    return {name: v.half() if v.is_floating_point() else v for name, v in state.items()}


class Projection(nn.Module):
    def __init__(self, hidden):
        super().__init__()
        self.w1 = nn.Linear(WIDTH, hidden)
        self.w2 = nn.Linear(hidden, WIDTH)

    def forward(self, x):
        return self.w2(F.relu(self.w1(x)))


class Attention(nn.Module):
    def __init__(self, heads):
        super().__init__()
        self.heads = heads
        self.width = WIDTH // heads
        self.q = nn.Linear(WIDTH, WIDTH)
        self.k = nn.Linear(WIDTH, WIDTH)
        self.v = nn.Linear(WIDTH, WIDTH)
        self.linear_out = nn.Linear(WIDTH, WIDTH)

    def forward(self, x, memory, valid):
        def split(z):
            return z.reshape(z.shape[0], -1, self.heads, self.width).transpose(1, 2)

        query = split(self.q(x))
        keys = split(self.k(memory))
        values = split(self.v(memory))
        score = (query @ keys.transpose(-2, -1)) / math.sqrt(self.width)
        blocked = ~valid[:, None, None, :]
        probs = (
            score.masked_fill(blocked, -math.inf).softmax(-1).masked_fill(blocked, 0.0)
        )
        combined = (
            (probs @ values).transpose(1, 2).contiguous().reshape(x.shape[0], -1, WIDTH)
        )
        return self.linear_out(combined)


class Convolution(nn.Module):
    def __init__(self):
        super().__init__()
        self.pointwise_conv1 = nn.Conv1d(WIDTH, WIDTH * 2, 1)
        self.depthwise_conv = nn.Conv1d(WIDTH, WIDTH, 15, groups=WIDTH, padding=7)
        self.norm = nn.BatchNorm1d(WIDTH)
        self.pointwise_conv2 = nn.Conv1d(WIDTH, WIDTH, 1)

    def forward(self, x):
        h = F.glu(self.pointwise_conv1(x.transpose(1, 2)), dim=1)
        h = self.depthwise_conv(h)
        return self.pointwise_conv2(self.norm(h).relu()).transpose(1, 2)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.macaron_layer = Projection(2048)
        self.macaron_norm = nn.LayerNorm(WIDTH)
        self.self_att = Attention(4)
        self.input_norm = nn.LayerNorm(WIDTH)
        self.enroll_att = Attention(1)
        self.enroll_q_norm = nn.LayerNorm(WIDTH)
        self.enroll_kv_norm = nn.LayerNorm(WIDTH)
        self.enroll_gate = nn.Parameter(torch.zeros(WIDTH))
        self.conv_norm = nn.LayerNorm(WIDTH)
        self.conv_layer = Convolution()
        self.fnn_norm = nn.LayerNorm(WIDTH)
        self.feed_forward = Projection(2048)

    def forward(self, x, valid, speaker, ref_valid):
        x = x.masked_fill(~valid.unsqueeze(-1), 0)
        x = x + 0.5 * self.macaron_layer(self.macaron_norm(x))
        normalized = self.input_norm(x)
        x = x + self.self_att(normalized, normalized, valid)
        # user:“即使我身处嘈杂的环境”+(每层都用独立登记音，不能用目标文字提示)
        voice = self.enroll_att(
            self.enroll_q_norm(x), self.enroll_kv_norm(speaker), ref_valid
        )
        x = (x + self.enroll_gate.tanh().view(1, 1, -1) * voice) * valid.unsqueeze(-1)
        x = x + self.conv_layer(self.conv_norm(x))
        return x + self.feed_forward(self.fnn_norm(x))


class Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.au_conv = nn.Sequential(
            nn.Conv2d(1, WIDTH, 3, 2),
            nn.ReLU(),
            nn.Conv2d(WIDTH, WIDTH, 3, 2),
            nn.ReLU(),
        )
        self.au_conv_trans = nn.Linear(19 * WIDTH, WIDTH)
        self.input_projection = Projection(WIDTH)
        self.layers = nn.ModuleList(Block() for _ in range(9))
        frequency = torch.exp(
            -math.log(10000.0) / WIDTH * torch.arange(0, WIDTH, 2, dtype=torch.float32)
        )
        angles = torch.arange(5000, dtype=torch.float32)[:, None] * frequency
        pos = torch.stack((angles.sin(), angles.cos()), dim=-1).flatten(1)
        self.register_buffer("position", pos, persistent=False)

    def project(self, x, lengths):
        h = self.au_conv(x.unsqueeze(1)).transpose(1, 2).contiguous().flatten(2)
        h = self.input_projection(self.au_conv_trans(h)) * math.sqrt(WIDTH)
        count = (lengths - 3) // 4
        idx = torch.arange(h.shape[1], device=h.device)
        return h + self.position[idx], count, idx.unsqueeze(0) < count.unsqueeze(1)

    def forward(self, x, lengths, reference, ref_lengths):
        stream, out, valid = self.project(x, lengths)
        voice, _, ref_valid = self.project(reference, ref_lengths)
        for layer in self.layers:
            stream = layer(stream, valid, voice, ref_valid)
        return stream, out


class LowRank(nn.Module):
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.down = nn.Linear(WIDTH, 8, bias=False)
        self.up = nn.Linear(8, WIDTH, bias=False)
        nn.init.zeros_(self.up.weight)

    def forward(self, x):
        return self.base(x) + 2 * self.up(self.down(x))

    @torch.no_grad()
    def merged(self):
        self.base.weight.add_(self.up.weight @ self.down.weight, alpha=2.0)
        return self.base


class TargetModel(nn.Module):
    _projections = ("q", "k", "v", "linear_out")

    def __init__(self):
        super().__init__()
        self.encoder = Encoder()
        self.ctc = nn.Module()
        self.ctc.ctc_lo = nn.Linear(WIDTH, TOKENS)
        self.adapted = False

    def forward(self, x, lengths, reference, ref_lengths):
        h, n = self.encoder(x, lengths, reference, ref_lengths)
        return self.ctc.ctc_lo(h), n

    def adapt(self):
        if self.adapted:
            raise RuntimeError("This model already has adapters")
        self.requires_grad_(False)
        for layer in self.encoder.layers:
            for key in self._projections:
                setattr(layer.enroll_att, key, LowRank(getattr(layer.enroll_att, key)))
            layer.enroll_gate.requires_grad_(True)
            layer.enroll_q_norm.requires_grad_(True)
            layer.enroll_kv_norm.requires_grad_(True)
        self.adapted = True
        self.eval()
        return {k: v for k, v in self.named_parameters() if v.requires_grad}

    def merge(self):
        if not self.adapted:
            raise RuntimeError("No adapters to merge")
        for layer in self.encoder.layers:
            for key in self._projections:
                adapter = getattr(layer.enroll_att, key)
                setattr(layer.enroll_att, key, adapter.merged())
        self.adapted = False
        self.requires_grad_(False)
        return self.eval()


def make_model(checkpoint=None):
    model = TargetModel()
    if checkpoint is not None:
        model.load_state_dict(load_state(checkpoint), strict=True)
    return model.eval()


class Portable(nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, frames, reference):
        n = torch._shape_as_tensor(frames)[:1]
        m = torch._shape_as_tensor(reference)[:1]
        logits, _ = self.model(frames[None], n, reference[None], m)
        confidence, ids = logits[0].softmax(dim=-1).max(dim=-1)
        return ids, confidence


def portable(model):
    if model.adapted:
        raise ValueError("Merge the low-rank projections before export")
    return Portable(model).eval()
