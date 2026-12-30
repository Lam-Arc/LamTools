"""Curated public HF GGUFs. Never trust model names, URLs, filenames or options from the UI."""
# (内存、提交额度、显存、磁盘和上下文一起算，缺少关键实测值不放行。)
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import tempfile
from typing import Callable

from .assets import ARCHIVES, archive_present
from .gguf_context import AGENT_MIN, Context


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

    @property
    def capability(self) -> Context:
        return _CONTEXT[self.repo]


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

# Additional roles for the independent acquisition recommendations. Exact public
# files and their current immutable revisions were checked via HF metadata.
RECOMMENDATION_MODELS = {
    "llama31-8": Model("Llama 3.1 8B Instruct", "chat", "Q4_K_M", 128, 86,
        "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF", "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf",
        "bf5b95e96dac0462e2a09145ec66cae9a3f12067", 4_920_739_232,
        "7b064f5842bf9532c91456deda288a1b672397a54fa729aa665952863033557c"),
    "deepseek-r1-7": Model("DeepSeek R1 Distill 7B", "reasoning", "Q4_K_M", 56, 90,
        "bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF", "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
        "361004151d4f4f6b446dc5e6d46fbf4422a80d5f", 4_683_073_504,
        "731ece8d06dc7eda6f6572997feb9ee1258db0784827e642909d9b565641937b"),
}

# Official GGUF model cards/configs, keyed by the same repository as the
# pinned model artifact. No name/family inference on user-imported weights.
_CONTEXT = {
    **{m.repo: Context(131072, 131072) for m in RECOMMENDATION_MODELS.values()},
    **{f"Qwen/Qwen3-{size}-GGUF": Context(32768, 131072, yarn=True)
       for size in ("4B", "8B", "32B")},
    **{f"Qwen/{name}-GGUF": Context(32768, 32768)
       for name in ("Qwen3-0.6B", "Qwen3-1.7B", "Qwen2.5-Coder-7B-Instruct")},
    "HuggingFaceTB/SmolLM2-1.7B-Instruct-GGUF": Context(8192, 8192),
    "bartowski/SmolLM2-135M-Instruct-GGUF": Context(8192, 8192),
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


def memory_issue(device: dict, runtime: int) -> str:
    ram, commit = device.get("ramFreeMiB"), device.get("commitFreeMiB")
    if not isinstance(ram, int) or not isinstance(commit, int):
        return "unknown"
    return "memory" if runtime + 2048 > ram or runtime + 3072 > commit else ""


def _fit(device: dict, model: Model, cpu_only: bool, requested: int = 0) -> dict:
    vram = 0 if cpu_only else _gpu_free(device, model)
    cap = model.capability
    options = [requested] if requested else cap.options()
    choice = None
    # Increase context before favoring a backend. Do not trade a comfortable
    # Agent window for a fast but short GPU allocation.
    for context in options:
        runtime = _runtime_mib(model, context)
        reason = memory_issue(device, runtime)
        if not reason:
            choice = (context, runtime, "vulkan" if runtime + 1024 <= vram else "cpu", "")
            break
    if choice is None:
        context = options[-1] if not requested else requested
        runtime = _runtime_mib(model, context)
        choice = (context, runtime, "vulkan" if runtime + 1024 <= vram else "cpu", memory_issue(device, runtime))
    context, runtime, backend, warning = choice
    return {"backend": backend, "context": context, **cap.public(), "memoryWarning": warning,
            "threads": max(1, min(6, (device.get("threads") or 4) // 2)),
            "gpuLayers": "auto" if backend == "vulkan" else "0", "ramNeedMiB": runtime,
            "vramNeedMiB": runtime if backend == "vulkan" else 0, "reason": "",
            "temperature": .7 if model.name.startswith("Qwen3") else .2}


def hardware_fit(device: dict, model: Model, cpu_only: bool = False) -> dict:
    """Estimate a stable recommendation from physical capacity, not current occupancy."""
    ram = device.get("ramMiB")
    vram = device.get("vramMiB") if device.get("vulkan") and device.get("gpu") and not cpu_only else 0
    cap = model.capability
    fits = [(context,_runtime_mib(model,context)) for context in cap.options()
            if isinstance(ram,int) and context>=AGENT_MIN and _runtime_mib(model,context)+2048<=ram]
    # Favor accelerated Agent-sized contexts, never trade an adequate window
    # for an 8K recommendation just to use the GPU.
    # The default workbench can have a large fixed prefix. Prefer at least
    # 64K where this hardware supports it; 32K remains a lightweight option.
    fuller = [(context,runtime) for context,runtime in fits if context>=65536]
    options=fuller or fits
    gpu_fit=next(((context,runtime) for context,runtime in options
                  if isinstance(vram,int) and runtime+1024<=vram),None)
    chosen=gpu_fit or (options[0] if options else None)
    if chosen:
        context,runtime=chosen
        backend="vulkan" if gpu_fit else "cpu"
        return {"context":context,"backend":backend,"ramNeedMiB":runtime,
                "vramNeedMiB":runtime if gpu_fit else 0,"fit":"estimated"}
    return {"context": None, "backend": None, "ramNeedMiB": None, "vramNeedMiB": None,
            "fit": "unknown" if not isinstance(ram, int) else "limited"}


# Manually checked public model-level AA Progress Index v1 reference values.
# 2026-12-24. Same index version across all rows; never infer scores from
# parameter count or transfer an unrelated model's score to a quantized file.
# Compact is a conversion of Qwen4-35B-A3B, not an independently AA-tested build.
AA_SOURCE = "https://artificialanalysis.ai/models/open-source/small/"
AA_PROGRESS_V1 = {
    "strata-engine/Qwen4-35B-A3B-Strata": (305, "Qwen4 35B A3B (Xhigh)", AA_SOURCE),
    "Qwen/Qwen3-4B-GGUF": (183, "Qwen3 4B (Reasoning)", "https://artificialanalysis.ai/models/open-source/tiny"),
    "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF": (133, "Llama 3.1 Instruct 8B", AA_SOURCE),
}
RECOMMENDATION_MIN_CONTEXT = 100_000
_DISK_RESERVE = 1024 * _MIB


def hardware_recommendations(device: dict) -> list[dict]:
    """Eligibility: fixed VRAM/RAM/storage and >=100K deployable context.
    Rank comparable, manually verified AA base-model scores; never live load,
    component presence, drivers, arbitrary family diversity or unscored fillers.
    """
    from . import tide_compact as tide
    storage = device.get("storageBytes")
    ram, vram = device.get("ramMiB"), device.get("vramMiB", 0)
    if not isinstance(storage, int) or not isinstance(ram, int):
        return []
    vram = vram if isinstance(vram, int) else 0
    candidates = []
    def score_fields(repo):
        score, aa_model, source = AA_PROGRESS_V1[repo]
        return dict(aaScore=score, aaIndex="Progress Index v1", aaModel=aa_model, aaSource=source)

    # All three limits are capacity estimates; the independent deployment
    # checks retain the actual engine/driver and current-resource validation.
    tide_disk = tide.MODEL.size + tide.PLE.size + tide.VISION_SOURCE.size + sum(m.size for m in tide.TOKENIZER) + tide.PREPARE_BYTES
    if (vram >= tide.MIN_TOTAL and ram >= tide.MIN_RAM + 2048
            and storage >= tide_disk + _DISK_RESERVE and tide.CTX >= RECOMMENDATION_MIN_CONTEXT
            and tide.REPO in AA_PROGRESS_V1):
        candidates.append((100, dict(id="tide-compact", name=tide.NAME, repo=tide.REPO, quant="Compact-v3",
                           purpose="chat", bytes=tide.MODEL.size, filename=tide.MODEL.filename, revision=tide.REV,
                           context=tide.CTX, contextNative=1048576, contextMax=tide.CTX,
                           backend="tide", fit="estimated", **score_fields(tide.REPO))))

    for key, model in {**MODELS, **RECOMMENDATION_MODELS}.items():
        if model.repo not in AA_PROGRESS_V1 or storage < model.size + _DISK_RESERVE:
            continue
        # CPU deployments are valid with zero dedicated VRAM. Choose the
        # largest context that fits RAM, then report the estimated backend.
        options = [(context, _runtime_mib(model, context)) for context in model.capability.options()
                   if context >= RECOMMENDATION_MIN_CONTEXT and _runtime_mib(model, context) + 2048 <= ram]
        if not options:
            continue
        context, runtime = max(options)
        gpu = runtime + 1024 <= vram
        candidates.append((model.rank, dict(id=key, name=model.name, repo=model.repo, quant=model.quant,
                            purpose=model.purpose, bytes=model.size, filename=model.filename, revision=model.revision,
                            **model.capability.public(), context=context, backend="vulkan" if gpu else "cpu",
                            ramNeedMiB=runtime, vramNeedMiB=runtime if gpu else 0, fit="estimated",
                            **score_fields(model.repo))))
    # Select the highest precision variant per original model without
    # letting variant count or subjective quality scores rank different models.
    distinct = {}
    for quant_rank, row in candidates:
        current = distinct.get(row["repo"])
        if current is None or (row["context"], quant_rank) > (current[1]["context"], current[0]):
            distinct[row["repo"]] = (quant_rank, row)
    rows = [row for _, row in distinct.values()]
    rows.sort(key=lambda row: (-row["aaScore"], -row["context"], row["repo"]))
    return rows[:3]


def catalog(device: dict, weights: Path, packages: Path, space: Callable[[Path], int], *,
            cpu_only: bool = False, media: str = "unknown", selection: tuple[str, int] | None = None) -> list[dict]:
    temp = Path(tempfile.gettempdir())
    free, cache_free, temp_free = space(weights), space(packages), space(temp)
    same_cache = packages.anchor.lower() == weights.anchor.lower()
    same_temp = temp.anchor.lower() == weights.anchor.lower()
    engine_space = {}
    for backend in ("vulkan", "cpu"):
        url, _, size = ARCHIVES[backend]
        archive = packages / url.split("/")[-1]
        engine_space[backend] = 0 if archive_present(archive, size) else size
    options = []
    for key, model in MODELS.items():
        # Keep the resource/ticket validation on the actual selected backend.
        requested = model.capability.selected(selection[1]) if selection and selection[0] == key else 0
        item = _fit(device, model, cpu_only, requested)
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
        score = model.rank + (5 if cached else 0)
        if item["backend"] == "cpu":
            score -= 20 + min(52, 5 * (model.size / 1e9))
        if media == "hdd" and not cached:
            score -= min(12, model.size / 1e9)
        agent_context = item["context"] if item["context"] >= AGENT_MIN and not item["memoryWarning"] else 0
        options.append((not reason, agent_context, score, item))
    options.sort(key=lambda row: row[:3], reverse=True)
    return [row[3] for row in options]
