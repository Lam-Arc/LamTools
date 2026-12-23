"""Context capability, estimates and llama.cpp arguments for the one GGUF deployment path."""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import struct

_K = 1024
_MIB = _K ** 2
# b13171 parses --ctx-size with std::stoi. 0 delegates to the model.
INT_MAX = 2 ** 31 - 1
AGENT_MIN = 32 * _K


def _tokens(value) -> int:
    return value if type(value) is int and 0 < value <= INT_MAX else 0


@dataclass(frozen=True)
class Context:
    native: int = 0
    maximum: int = 0
    kv_bytes: int = 0
    yarn: bool = False  # Official extension not already configured in the GGUF.

    def selected(self, value) -> int:
        if value is None or (type(value) is int and value == 0):
            return 0
        if not _tokens(value):
            raise ValueError("上下文须为 llama.cpp 支持的正整数 token 数。")
        if self.maximum and value > self.maximum:
            raise ValueError(f"此模型已知支持的上下文上限为 {self.maximum:,} token。")
        return value

    def options(self) -> list[int]:
        if not self.maximum:
            return []
        return sorted({n for n in (
            self.maximum, self.native, 128 * _K, 64 * _K, 32 * _K,
            16 * _K, 8 * _K, 4 * _K, 2 * _K, 1024,
        ) if 0 < n <= self.maximum}, reverse=True)

    def public(self) -> dict:
        return {"contextNative": self.native or None, "contextMax": self.maximum or None,
                "contextOptions": self.options()}

    def args(self, value: int) -> list[str]:
        result = ["--ctx-size", str(value)]
        if self.yarn and value > self.native:
            scale = math.ceil(value / self.native)
            result += ["--rope-scaling", "yarn", "--rope-scale", str(scale),
                       "--yarn-orig-ctx", str(self.native)]
        return result

    def estimate(self, size: int, context: int) -> int:
        return (size + context * self.kv_bytes + _MIB - 1) // _MIB + 640


# Only scalar metadata is read. Tokenizer blobs, strings/arrays and tensors are
# never materialized; malformed/unknown headers leave capability unknown.
_SCALARS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?",
            10: "Q", 11: "q", 12: "d"}
_SUFFIXES = (
    ".context_length", ".rope.scaling.original_context_length", ".rope.scaling.type",
    ".rope.scaling.factor", ".block_count", ".embedding_length", ".attention.head_count",
    ".attention.head_count_kv", ".attention.key_length", ".attention.value_length",
)


def _gguf_scalars(path: Path) -> dict:
    values = {}
    with path.open("rb") as source:
        def read(size):
            block = source.read(size)
            if len(block) != size:
                raise ValueError("short GGUF")
            return block

        def scalar(fmt):
            return struct.unpack("<" + fmt, read(struct.calcsize("<" + fmt)))[0]

        def skip(size):
            if size > boundary - source.tell():
                raise ValueError("invalid GGUF metadata length")
            if size <= 4096:
                read(size)  # keep tokenizer string traversal buffered
            else:
                source.seek(size, 1)

        def string(keep):
            size = scalar("Q")
            if keep and size <= 256:
                return read(size).decode("utf-8")
            skip(size)
            return None

        # Work limit on metadata traversal, not a model size or context limit.
        boundary = min(path.stat().st_size, 128 * _MIB)
        if read(4) != b"GGUF" or scalar("I") not in (2, 3):
            return {}
        scalar("Q")  # tensor count
        count = scalar("Q")
        if count > 65536:
            return {}
        for _ in range(count):
            if source.tell() >= boundary:
                break
            key = string(True)
            kind = scalar("I")
            keep = bool(key and (key == "general.architecture" or key.endswith(_SUFFIXES)))
            if kind == 8:
                value = string(keep)
            elif kind in _SCALARS:
                value = scalar(_SCALARS[kind])
            elif kind == 9:
                element, length = scalar("I"), scalar("Q")
                if element in _SCALARS:
                    skip(struct.calcsize("<" + _SCALARS[element]) * length)
                elif element == 8 and length <= 2_000_000:
                    if length > (boundary - source.tell()) // 8:
                        raise ValueError("invalid GGUF array length")
                    for _ in range(length):
                        string(False)
                else:
                    break
                continue
            else:
                break
            if keep:
                values[key] = value
    return values


def read_context(path: Path) -> Context:
    try:
        values = _gguf_scalars(path)
    except (OSError, ValueError, UnicodeError, struct.error, OverflowError):
        return Context()
    arch = values.get("general.architecture")
    if not isinstance(arch, str):
        return Context()

    def num(key):
        return _tokens(values.get(f"{arch}.{key}"))

    trained = num("context_length")
    original = num("rope.scaling.original_context_length")
    scaling = values.get(f"{arch}.rope.scaling.type")
    factor = values.get(f"{arch}.rope.scaling.factor")
    native = trained
    maximum = trained
    if original and scaling in ("linear", "yarn"):
        if trained > original:
            native = original
        if type(factor) in (int, float) and math.isfinite(factor) and 1 < factor <= INT_MAX / original:
            native, maximum = original, max(trained, int(original * factor))

    # Estimate standard grouped multi-head attention. Only use metadata for
    # architectures known to use one conventional K/V pair per block.
    kv_bytes = 0
    if arch in ("llama", "qwen2", "qwen3", "mistral"):
        blocks, embedding = num("block_count"), num("embedding_length")
        heads, kv = num("attention.head_count"), num("attention.head_count_kv")
        head_size = embedding // heads if heads and embedding % heads == 0 else 0
        k = num("attention.key_length") or head_size
        v = num("attention.value_length") or head_size
        if blocks and heads and k and v:
            kv_bytes = blocks * (kv or heads) * (k + v) * 2
    return Context(native, maximum, kv_bytes)


def output_budget(context: int) -> int:
    """Reserve most of the active window for system prompt, tools and history."""
    return min(16384, max(1, context // 8))
