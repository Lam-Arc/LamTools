"""Curated public HF GGUFs. Never trust model names, URLs, filenames or options from the UI."""
# (内存、提交额度、显存、磁盘和上下文一起算，缺少关键实测值不放行。)
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Callable

from .assets import ARCHIVES


@dataclass(frozen=True)
class Model:
    name: str
    purpose: str
    quant: str
    kv_kib: int
    rank: int
    repo: str
    filename: str
    revision: str
    size: int
    digest: str


# Each revision and LFS OID is pinned; no remote code, tokenizer scripts or moving "main".
# KV = layers * kv_heads * head_dim * 4 bytes per token (FP16 K and V), rounded up.
# Rank is an ordering preference within this small catalog, NOT a benchmark score.
MODELS = {
    "q3-8": Model("Qwen3 8B", "chat", "Q4_K_M", 144, 88,
                   "Qwen/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf",
                   "7c41481f57cb95916b40956ab2f0b139b296d974", 5_027_783_488,
                   "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785"),
    "q3-8-hq": Model("Qwen3 8B", "chat", "Q8_0", 144, 92,
                      "Qwen/Qwen3-8B-GGUF", "Qwen3-8B-Q8_0.gguf",
                      "7c41481f57cb95916b40956ab2f0b139b296d974", 8_709_518_112,
                      "408b955510e196121c1c375201744783b5c9a43c7956d73fc78df54c66e883d6"),
    "q3-4": Model("Qwen3 4B", "chat", "Q4_K_M", 144, 78,
                   "Qwen/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf",
                   "bc640142c66e1fdd12af0bd68f40445458f3869b", 2_497_280_256,
                   "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5"),
    "q3-4-hq": Model("Qwen3 4B", "chat", "Q8_0", 144, 82,
                      "Qwen/Qwen3-4B-GGUF", "Qwen3-4B-Q8_0.gguf",
                      "bc640142c66e1fdd12af0bd68f40445458f3869b", 4_280_404_704,
                      "8c2f07f26af9747e41988551106f149b03eb9b5cb6df636027b6bf6278473300"),
    "q3-32": Model("Qwen3 32B", "chat", "Q4_K_M", 256, 98,
                    "Qwen/Qwen3-32B-GGUF", "Qwen3-32B-Q4_K_M.gguf",
                    "938a7432affaec9157f883a87164e2646ae17555", 19_762_149_024,
                    "efd971561896866f0e910cce52761ca77b1b138090c7f15fe284676d57d1f689"),
    "coder7": Model("Qwen2.5 Coder 7B", "code", "Q4_K_M", 56, 84,
                     "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF", "qwen2.5-coder-7b-instruct-q4_k_m.gguf",
                     "13fb94bfda8c8cf22497dc57b78f391a9acb426a", 4_683_073_536,
                     "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c"),
    "q3-17": Model("Qwen3 1.7B", "light", "Q8_0", 112, 70,
                    "Qwen/Qwen3-1.7B-GGUF", "Qwen3-1.7B-Q8_0.gguf",
                    "90862c4b9d2787eaed51d12237eafdfe7c5f6077", 1_834_426_016,
                    "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a"),
    "q3-06": Model("Qwen3 0.6B", "light", "Q8_0", 112, 58,
                    "Qwen/Qwen3-0.6B-GGUF", "Qwen3-0.6B-Q8_0.gguf",
                    "23749fefcc72300e3a2ad315e1317431b06b590a", 639_446_688,
                    "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031"),
    "smol17": Model("SmolLM2 1.7B", "light", "Q4_K_M", 192, 63,
                     "HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF", "smollm2-1.7b-instruct-q4_k_m.gguf",
                     "2d4a76a30b4af41ecd395c35725ac11688d4cfe4", 1_055_609_536,
                     "decd2598bc2c8ed08c19adc3c8fdd461ee19ed5708679d1c54ef54a5a30d4f33"),
    "smol135": Model("SmolLM2 135M", "light", "Q4_0", 23, 40,
                      "bartowski/SmolLM2-135M-Instruct-GGUF", "SmolLM2-135M-Instruct-Q4_0.gguf",
                      "09816acd5d99df7be770d85ea30822623dab342c", 91_893_088,
                      "bcc3af2849ad6095af57e9b5cd43775256efdc66e306acb529172f92d0c04b03"),
}

_MIB = 1024 * 1024


def destination(weights: Path, model: Model) -> Path:
    root = weights.resolve()
    file = root / "huggingface" / model.repo.split("/")[0] / model.filename
    for node in (file.parent.parent, file.parent, file):
        if node.is_symlink() or getattr(node, "is_junction", lambda: False)():
            raise ValueError("模型目录包含链接，请重新选择。")
    if file.resolve() != file:
        raise ValueError("模型目录已改变，请重新选择。")
    return file


def _gpu_free(device: dict, model: Model) -> int:
    free, total = device.get("vramFreeMiB") or 0, device.get("vramMiB") or 0
    if (model.size >= 512 * _MIB and device.get("vulkan") and device.get("gpu")
            and isinstance(free, int) and isinstance(total, int) and 0 < free <= total):
        return free
    return 0


def _runtime_mib(model: Model, context: int) -> int:
    return (model.size + _MIB - 1) // _MIB + (context * model.kv_kib // 1024) + 640


def _memory_issue(device: dict, runtime: int) -> str:
    ram, commit = device.get("ramFreeMiB"), device.get("commitFreeMiB")
    if not isinstance(ram, int) or not isinstance(commit, int):
        return "unknown"
    return "memory" if runtime + 2048 > ram or runtime + 3072 > commit else ""


def can_start(device: dict, model: Model, backend: str, context: int) -> bool:
    """Recheck the exact selected plan after any slow network or disk operations."""
    if context not in (2048, 4096, 8192) or (context > 4096 and model.name.startswith("SmolLM2")):
        return False
    runtime = _runtime_mib(model, context)
    return not _memory_issue(device, runtime) and (
        backend == "cpu" or (backend == "vulkan" and runtime + 1024 <= _gpu_free(device, model)))


def _fit(device: dict, model: Model, cpu_only: bool) -> dict:
    vram = 0 if cpu_only else _gpu_free(device, model)
    # Reserve OS and driver headroom separately from the estimate shown in the UI.
    # Prefer full GPU offload with a shorter context over slow partial offload.
    for gpu in ([True, False] if vram else [False]):
        for context in (8192, 4096, 2048):
            if context > 4096 and model.name.startswith("SmolLM2"):
                continue
            runtime = _runtime_mib(model, context)
            if gpu and runtime + 1024 > vram:
                continue
            reason = _memory_issue(device, runtime)
            if not reason or (not gpu and context == 2048):
                return {"backend": "vulkan" if gpu else "cpu", "context": context,
                        "threads": max(1, min(6, (device.get("threads") or 4) // 2)),
                        "gpuLayers": "auto" if gpu else "0", "ramNeedMiB": runtime,
                        "vramNeedMiB": runtime if gpu else 0, "reason": reason,
                        "temperature": .7 if model.name.startswith("Qwen3") else .2}
    raise AssertionError("Missing CPU estimate")


def catalog(device: dict, weights: Path, packages: Path, space: Callable[[Path], int], *,
            cpu_only: bool = False, media: str = "unknown") -> list[dict]:
    temp = Path(tempfile.gettempdir())
    free, cache_free, temp_free = space(weights), space(packages), space(temp)
    same_cache = packages.anchor.lower() == weights.anchor.lower()
    same_temp = temp.anchor.lower() == weights.anchor.lower()
    engine_space = {}
    for backend in ("vulkan", "cpu"):
        url, _, size = ARCHIVES[backend]
        archive = packages / url.split("/")[-1]
        try:
            present = archive.is_file() and not archive.is_symlink() and archive.stat().st_size == size
        except OSError:
            present = False
        engine_space[backend] = 0 if present else size
    options = []
    for key, model in MODELS.items():
        item = _fit(device, model, cpu_only)
        reason, cached = item["reason"], False
        try:
            file = destination(weights, model)
            if file.exists():
                cached = file.is_file() and file.stat().st_size == model.size
                if not cached:
                    reason = "conflict"
        except (OSError, ValueError, RuntimeError):
            reason = "conflict"

        engine = engine_space[item["backend"]]
        download = 0 if cached else model.size
        # Allow space for portable extraction in the OS temp area, even for cached archives.
        extract = 256 * _MIB
        reserve = 1024 * _MIB
        required = download + (engine if same_cache else 0) + (extract if same_temp else 0)
        if cache_free < engine + reserve or temp_free < extract + reserve + (
                engine if temp.anchor.lower() == packages.anchor.lower() else 0):
            reason = "engine_disk"
        elif free < required + reserve:
            reason = "disk"
        sig = (key, model.digest, os.path.normcase(str(weights)), download, engine, cpu_only,
               item["backend"], item["context"], item["threads"], item["temperature"])
        item.update(id=key, name=model.name, repo=model.repo, quant=model.quant, purpose=model.purpose,
                    bytes=model.size, cached=cached, engineBytes=engine, downloadBytes=download + engine,
                    diskNeedBytes=required, reason=reason, available=not reason,
                    ticket=hashlib.sha256(repr(sig).encode()).hexdigest()[:32])
        # CPU-bound desktops prioritize smaller working sets. Avoid expensive cold loads on HDD.
        score = model.rank + (5 if cached else 0) - (2 if item["context"] < 8192 else 0)
        if item["backend"] == "cpu":
            score -= 20 + min(52, 5 * (model.size / 1e9))
        if media == "hdd" and not cached:
            score -= min(12, model.size / 1e9)
        options.append((not reason, score, item))
    options.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return [row[2] for row in options]
