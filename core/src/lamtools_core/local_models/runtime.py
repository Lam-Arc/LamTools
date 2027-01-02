"""Private, explicit desktop actions. Readiness means the owned service returned its model ID."""
# (托管 Strata 或本机 GGUF；只读接入已有服务。)
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time

import httpx

from ..async_tasks import finish_on_cancel

from .registry_io import write_model_config
from .assets import ARCHIVES, archive_present, get_archive, unpack
from .private_s2 import PRIVATE_S2_MIN_FREE_MIB
from .agent_check import verify_tools
from .device import device_snapshot, memory_snapshot, disk_media
from . import hub, hf_download, tide_compact
from .pinned_transfers import TransferRemoved
from .gguf_context import INT_MAX, output_budget, read_context
from .tide_service import TideDeployment, TIDE_VERIFICATION_REF
from .binding import LiveEndpoint, OWNER_MESSAGES, publish, revoke
from .job import ModelJob, lifecycle
from .diagnostics import startup_report, startup_error_message

TIERS = ("Compact", "Balanced")
FAMILY = "qwen4-35b-a3b"
# Control 0.1.79 setup.py fetches this companion even if --vision off is passed.
STRATA_VISION_BYTES = 893_190_144


def _dispose_profile(profile: tempfile.TemporaryDirectory):
    """Windows may still hold a host log briefly after TerminateJobObject returns."""
    folder = Path(profile.name)
    try:
        identity = folder.stat(follow_symlinks=False)
        for delay in (0, .05, .15, .4, 1, 2):
            if delay:
                time.sleep(delay)
            if not os.path.samestat(identity, folder.stat(follow_symlinks=False)):
                return
            profile.cleanup()
            if not folder.exists():
                return
    except FileNotFoundError:
        return
    logging.getLogger(__name__).warning("Temporary model profile is still locked after shutdown")


def child_env(home: Path) -> dict[str, str]:
    home.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k.upper() in (
        "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PATHEXT", "PROCESSOR_ARCHITECTURE",
        "NUMBER_OF_PROCESSORS", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    )}
    for name in ("TEMP", "TMP", "USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        env[name] = str(home)
    system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    env.update(PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
               PATH=os.pathsep.join(map(str, [system / "System32", system])),
               STRATA_COMPONENTS_DIR=str(home / "components"))
    return env


def strata_progress(log: bytes, *, cached: bool = False) -> tuple[str, int]:
    """Only expose counters from the current CLI stage, never output containing local keys."""
    lines = log[-2048:].decode("utf-8", "replace").splitlines()
    last = lines[-1].strip() if lines else ""
    if last.startswith("Downloading the engine"):
        match = re.search(r"\b(\d{1,3})%", last)
        if match and int(match[1]) <= 100:
            return "engine", int(match[1])
    if last.startswith(("Loading the model", "Starting the engine and loading the model")):
        return "load", 0
    if last.startswith("The model files are already on this computer") and "checking" in last:
        return "check_weights", 0
    match = re.search(r"\b(\d{1,4}(?:\.\d+)?) of (\d{1,4}(?:\.\d+)?) GB\b", last)
    if match:
        done, total = map(float, match.groups())
        if 0 <= done <= total and total > 0:
            # A completed transfer counter can remain on screen through a long
            # first-run hash check. It says nothing about model load progress.
            return ("check_weights", 0) if cached else ("weights", int(100 * done / total))
    return "strata", 0


def read_plan(doc: dict, tier: str, port: int, folder: Path) -> dict:
    plan = doc.get("plan") if isinstance(doc, dict) and doc.get("ok") is True else None
    if not isinstance(plan, dict):
        raise ValueError("Strata 无法生成计划。请检查显卡兼容性和磁盘空间。")
    settings = plan.get("settings", {})
    if (not isinstance(settings, dict) or settings.get("family") != FAMILY or settings.get("model") != tier
            or settings.get("port") != port or settings.get("access") != "local" or settings.get("api_key") != "set"
            or settings.get("vision") != "off" or settings.get("mtp") != "off" or settings.get("parallel") != 1
            or settings.get("effort") != "off" or settings.get("context") != 32768 or settings.get("data_dir") != str(folder)):
        raise ValueError("Strata 返回的计划与本机请求不一致，已停止。")
    need = plan.get("download", {})
    gb = need.get("gb")
    if not isinstance(gb, (int, float)) or not math.isfinite(gb) or gb < 0:
        raise ValueError("无法确认下载量，请重试。")
    # The pinned CLI plan does not count the optional vision shard for a text
    # launch. Setup still fetches it. Size estimates never replace its SHA check.
    support = folder / "models" / FAMILY / "Qwen4-35B-A3B-Vision.strata"
    try:
        bundled = not support.is_file() or support.stat().st_size != STRATA_VISION_BYTES
    except OSError:
        bundled = True
    total = round(gb + STRATA_VISION_BYTES / 1e9, 1) if bundled else gb
    return {"engine": "strata", "name": f"Qwen4-35B-A3B · {tier}", "context": 32768,
            "gb": total, "weightGB": gb, "bundledVision": bundled,
            "engineMissing": bool(need.get("engine_missing") or need.get("engine_update")),
            "warnings": [str(t)[:240] for t in (plan.get("warnings") or [])[:3]]}


def model_ids(doc: dict) -> list[str]:
    data = doc.get("data") if isinstance(doc, dict) else None
    if not isinstance(data, list):
        return []
    result = []
    for row in data:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        name = row["id"]
        if (not name or len(name) > 300 or not name.isprintable() or name.strip() != name
                or name.lower().endswith((":cloud", "-cloud")) or row.get("remote_host")
                or row.get("type") in ("embedding", "embeddings") or name in result):
            continue
        result.append(name)
        if len(result) == 500:
            break
    return result


def check_port(port: int) -> None:
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("端口应为 1024 至 65535 的整数。")


async def discover_details(port: int, key: str = "") -> tuple[list[str], dict[str, str]]:
    check_port(port)
    async with asyncio.timeout(5), httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=3) as client:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        async with client.stream("GET", f"http://127.0.0.1:{port}/v1/models", headers=headers) as r:
            if r.status_code in (401, 403):
                raise ValueError("此服务需要密钥，请通过「供应商 → 自定义服务」添加。")
            r.raise_for_status()
            body = bytearray()
            async for chunk in r.aiter_bytes(65_536):
                body.extend(chunk)
                if len(body) > 2_000_000:
                    raise ValueError("本机服务返回的列表过大。")
            doc = json.loads(body)
            result = model_ids(doc)
    if not result:
        raise ValueError("没有发现可用的对话模型，请先加载本机模型。")
    capabilities = {}
    for row in doc["data"]:
        if not isinstance(row, dict) or row.get("id") not in result:
            continue
        arch = row.get("architecture")
        inputs = arch.get("input_modalities") if isinstance(arch, dict) else None
        if isinstance(inputs, list):
            capabilities[row["id"]] = "multimodal" if "image" in inputs else "text"
        elif isinstance(row.get("capabilities"), list) and "vision" in row["capabilities"]:
            capabilities[row["id"]] = "multimodal"
    return result, capabilities


async def discover(port: int, key: str = "") -> list[str]:
    return (await discover_details(port, key))[0]


async def llama_context(port: int, key: str, *, require_vision: bool = False) -> int:
    # API from the pinned b13171 engine. One slot is enforced at launch.
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=3) as client:
        async with client.stream("GET", f"http://127.0.0.1:{port}/props",
                                 headers={"Authorization": f"Bearer {key}"}) as reply:
            reply.raise_for_status()
            body = bytearray()
            async for chunk in reply.aiter_bytes(65536):
                body.extend(chunk)
                if len(body) > 2_000_000:
                    raise ValueError("推理引擎返回的上下文信息过大。")
    doc = json.loads(body)
    if require_vision and (not isinstance(doc, dict) or not isinstance(doc.get("modalities"), dict)
                           or doc["modalities"].get("vision") is not True):
        raise ValueError("引擎没有启用图像能力，请确认视觉权重与模型匹配。")
    if isinstance(doc, dict) and doc.get("total_slots") == 1:
        settings = doc.get("default_generation_settings")
        context = settings.get("n_ctx") if isinstance(settings, dict) else None
        if type(context) is int and 0 < context <= INT_MAX:
            return context
    raise ValueError("无法确认 llama.cpp 实际生效的上下文。")


def _read_gguf(path: str) -> Path:
    if not isinstance(path, str) or path.startswith(("\\\\", "//")) or "\0" in path:
        raise ValueError("请选择本机 GGUF 文件。")
    file = Path(path)
    if not file.is_absolute() or file.suffix.lower() != ".gguf" or ":" in file.name:
        raise ValueError("请选择本机 GGUF 文件。")
    try:
        file = file.resolve(strict=True)
        if not file.is_file() or str(file).startswith("\\\\") or file.suffix.lower() != ".gguf":
            raise ValueError("请选择本机 GGUF 文件。")
        with file.open("rb") as f:
            if f.read(4) != b"GGUF" or int.from_bytes(f.read(4), "little") not in (2, 3) or file.stat().st_size < 256:
                raise ValueError("文件不是有效的 GGUF v2/v3 模型。")
    except OSError as e:
        raise ValueError("找不到或无法读取 GGUF，请重新选择。") from e
    return file


def _import_context(cap, size: int, device: dict, backend: str) -> int:
    if not cap.kv_bytes:
        # No trustworthy estimate for hybrid or recurrent architectures.
        return cap.native or cap.maximum
    vram = device.get("vramMiB") or 0
    ram = device.get("ramMiB")
    for context in cap.options():
        runtime = cap.estimate(size, context)
        if isinstance(ram, int) and runtime + 2048 <= ram and (backend == "cpu" or runtime + 1024 <= vram):
            return context
    # Suggest the native window if system readings or the selected GPU budget
    # are insufficient. The user can choose another length or backend.
    return cap.native or cap.maximum


def _free_port(port: int = 0) -> int:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError as exc:
            raise ValueError("上次使用的本地端口已被占用，未连接其他进程。") from exc
        return s.getsockname()[1]


def managed_port(preferred: int = 0) -> int:
    # A managed deployment is identified by its stable ref, not a saved port.
    # An occupied old port is never contacted; bind a new loopback port instead.
    try:
        return _free_port(preferred)
    except ValueError:
        if not preferred:raise
        return _free_port()


# (WDDM 还要给显存分配预留系统提交额度。)
MEMORY_NOTICE = "系统可用内存不足，已停止本地模型。请先关闭不用的应用，再重新启动模型。"


MIN_COMMIT_MIB, MIN_RAM_MIB = 2560, 1280


def low_memory(device: dict) -> bool:
    return device.get("commitFreeMiB", MIN_COMMIT_MIB) < MIN_COMMIT_MIB or device.get("ramFreeMiB", MIN_RAM_MIB) < MIN_RAM_MIB


def _memory_fields(device: dict) -> dict:
    return dict(ram_free_mib=device.get("ramFreeMiB"), commit_free_mib=device.get("commitFreeMiB"),
                min_ram_mib=MIN_RAM_MIB, min_commit_mib=MIN_COMMIT_MIB)


class StartupMemoryPressure(ValueError):
    def __init__(self, sample: dict):
        super().__init__(MEMORY_NOTICE)
        self.sample = sample


def _check_startup_memory(device: dict) -> None:
    if low_memory(device):
        raise StartupMemoryPressure(device)


def _strata_headroom(device: dict) -> list[str]:
    # On a busy Windows desktop, leave model experts file-backed rather than
    # pinning a second copy in RAM. Reserve part of the available VRAM for WDDM.
    if device.get("commitFreeMiB", 20480) >= 20480 or not device.get("vramMiB"):
        return []
    result = ["--set", "mmap-experts=on", "--set", "prefill=1024"]
    if device.get("vramFreeMiB", 0) >= 8192 and device["vramMiB"] <= 16384:
        result += ["--set", "vram-reserve-mib=2560"]
    return result


def _strata_args(tier: str, port: int, folder: Path, *, plan: bool) -> list[str]:
    if tier not in TIERS:
        raise ValueError("不支持该模型。")
    # The compatible adapter omits the reasoning field for text-only records. The
    # Qwen4 template defaults to high when it is absent, exhausting short replies.
    return ["launch", "--family", FAMILY, "--model", tier, "--context", "32k", "--vision", "off", "--effort", "off",
            "--parallel", "1", "--mtp", "off", "--data-dir", str(folder), "--access", "local",
            "--port", str(port), "--api-key-env", "SUNDAY_LOCAL_INFERENCE_KEY", "--no-tui", "--output", "json" if plan else "human",
            "--plan" if plan else "--yes"]


# (先给出本机实际可用的磁盘空间；切换模型位置不搬走或覆盖原有文件。)
def _local_folder(value: str, *, required: bool = True) -> Path:
    if not isinstance(value, str) or value.startswith(("\\\\", "//")) or "\0" in value:
        raise ValueError("请选择本机文件夹。")
    folder = Path(value)
    if not folder.is_absolute() or ".." in folder.parts or any(":" in p for p in folder.parts[1:]):
        raise ValueError("请选择本机文件夹。")
    if os.name == "nt":
        import ctypes
        if ctypes.WinDLL("kernel32").GetDriveTypeW(folder.anchor) not in (2, 3):
            raise ValueError("请选择本机磁盘。")
    if required:
        try:
            folder = folder.resolve(strict=True)
            if str(folder).startswith("\\\\") or not folder.is_dir():
                raise ValueError("请选择本机文件夹。")
        except OSError as e:
            raise ValueError("目录不可用，请重新选择。") from e
    return folder


def _disk_capacity(location: Path) -> int | None:
    try:
        for parent in (location, *location.parents):
            if parent.is_dir():
                return shutil.disk_usage(parent).total
    except OSError:
        pass
    return None


def _space(location: Path) -> int:
    try:
        for parent in (location, *location.parents):
            if parent.is_dir():
                return shutil.disk_usage(parent).free
    except OSError:
        pass
    return 0


class DesktopModels(TideDeployment):
    # (桌面进程可明确指向独立的已安装目录，不改日常配置或重复下载。)
    @classmethod
    def for_desktop(cls, default_root: Path) -> DesktopModels:
        location = os.environ.get("SUNDAY_LOCAL_MODELS_DIR")
        if not location:
            return cls(default_root)
        try:
            folder = _local_folder(location)
            if folder.parent == folder:
                raise ValueError("请选择单独的模型文件夹。")
        except (ValueError, RuntimeError):
            # An unavailable portable drive must not start a second large
            # download on the system disk, or prevent the rest of Core loading.
            instance = cls(default_root)
            instance.enabled = False
            instance.error = "SUNDAY_LOCAL_MODELS_DIR 指向的本机目录不可用，本次启动已停用托管部署。"
            return instance
        return cls(folder)

    def __init__(self, root: Path):
        self.root = root
        from .reading import Reader
        self.reader = Reader(root, prepare_private_voice=self._prepare_private_voice)
        # user:“本地轻量语音识别功能”+(独立于聊天模型，听写不占用本地大模型管理锁)。
        self.dictation = None
        self.cache = root / "packages"
        self.download_call = None
        self._pinned_transfer_manager = None
        self.transfer = None
        self.storage = root / "storage.json"
        self.weights = root / "models"
        self.storage_error = False
        if self.storage.exists():
            try:
                saved = json.loads(self.storage.read_text(encoding="utf-8"))
                self.weights = _local_folder(saved["folder"], required=False)
            except (KeyError, OSError, TypeError, ValueError):
                self.storage_error = True
        self.device: dict = {}
        self.media = "unknown"
        self.cpu_only = False
        self.sources = hf_download.Sources()
        self.read_at = -float("inf")
        self.measured_active = False
        self.loading: dict | None = None
        self.error_diagnostic = ""
        self.check: dict | None = None
        self.checker: asyncio.Task | None = None
        self.memory_watch: asyncio.Task | None = None
        self._stop_intent: str | None = None
        self.file = root / "registered.json"
        self.plan: dict | None = None
        self.spec: dict = {}
        self.active: dict | None = None
        self.endpoint: LiveEndpoint | None = None
        self.error = ""
        self.phase = ""
        self.progress = 0
        self.job: ModelJob | None = None
        self.worker: asyncio.Task | None = None
        self.retry_work = None
        self.started_at = 0.0
        self.container: tempfile.TemporaryDirectory | None = None
        self.profile: tempfile.TemporaryDirectory | None = None
        self.directory: Path | None = None
        self.ready_backend = ""
        self.tide_gpu = None
        self.tide_cuda = None
        self.lock = asyncio.Lock()
        self.library_lock = asyncio.Lock()
        self.library_moves: dict[str, dict] = {}
        self.enabled = sys.platform == "win32" and platform.machine().lower() in ("amd64", "x86_64")

    async def _prepare_private_voice(self) -> bool:
        # user:把它跑通为止，各项数据记得记录的清清楚楚
        # An idle model can already have yielded the card even when the
        # controller reply is lost. Check actual memory before and after the
        # controller's bounded, atomic attempts; never terminate a busy model.
        async def room():
            gpu = await asyncio.to_thread(tide_compact.gpu_snapshot)
            return gpu is not None and gpu.free >= PRIVATE_S2_MIN_FREE_MIB

        if not self.active or self.active.get("tide") is not True:
            return not bool(self.loading and self.loading.get("tide") and self.worker and not self.worker.done())
        endpoint = self.endpoint
        if endpoint is None:
            return False
        try:
            # Remain below the native desktop's 15 s IPC timeout.
            async with asyncio.timeout(11):
                while self.endpoint is endpoint:
                    if await room():
                        return self.endpoint is endpoint
                    if await self.unload_tide_weights(endpoint):
                        return self.endpoint is endpoint
                    await asyncio.sleep(.3)
        except TimeoutError:
            if self.endpoint is endpoint and await room():
                return self.endpoint is endpoint
        return False

    def _registry(self) -> dict:
        if not self.file.exists():
            return {}
        try:
            result = json.loads(self.file.read_text(encoding="utf-8"))
            if isinstance(result, dict) and all(isinstance(v, dict) for v in result.values()):
                return result
        except (ValueError, OSError):
            pass
        raise ValueError("无法读取本地模型记录，未覆盖已有配置。")

    def _available(self, item: dict) -> bool:
        if item.get("path") and item.get("acquisition") in ("ready", "imported"):
            return Path(item["path"]).is_file()
        if item.get("engine") != "strata" and not item.get("hf"):
            return True
        location = item.get("storage", str(self.root / "models"))
        return isinstance(location, str) and Path(location) == self.weights and not self.storage_error

    def _saved_target(self, ref: str) -> dict:
        saved = self._registry().get(ref)
        if not saved or saved.get("engine") not in ("llama", "strata"):
            raise ValueError("模型记录不存在或无可用运行时。")
        if self.library_moves.get(ref, {}).get("state") == "moving":
            raise ValueError("模型文件正在移动，请等待完成。")
        if saved.get("acquisition") in ("downloading", "interrupted", "error"):
            raise ValueError("模型文件尚未完整获取，请先完成或重新获取。")
        def require_file(value, expected=None):
            path = Path(value)
            if not path.is_file():
                raise ValueError(f"模型文件缺失：{path.name}。")
            if type(expected) is int and path.stat().st_size != expected:
                raise ValueError(f"模型文件大小不匹配：{path.name}。")
        if saved.get("path"):
            require_file(saved["path"])
        if saved.get("mmproj"):
            require_file(saved["mmproj"])
        for asset in saved.get("assetFiles", []):
            require_file(asset["path"], asset.get("bytes"))
        if not self._available(saved):
            raise ValueError("模型记录存储位置已不可用。")
        return saved

    async def _preflight_switch(self, saved: dict) -> None:
        # Validate deterministic target/configuration faults before surrendering
        # the current engine. Dynamic free RAM/VRAM and model loading are still
        # checked after releasing it, since the current engine occupies resources.
        if saved.get("port"):
            check_port(saved["port"])
        if saved.get("tide"):
            self._check_storage()
            if self.cpu_only:
                raise ValueError("当前为仅 CPU 模式，请先关闭再启动 Tide。")
            if not tide_compact.bundle_exe().is_file():
                raise ValueError("本安装不包含 Tide 运行时。")
            if saved.get("path"):
                await asyncio.to_thread(tide_compact.import_path, saved["path"])
        elif saved.get("hf") and not saved.get("relocated"):
            self._check_storage()
            model = hub.MODELS.get(saved["hf"])
            if model is None or saved.get("ref") != "hf-" + saved["hf"]:
                raise ValueError("已保存推荐模型配置已变化，请重新选择。")
            file = hub.destination(self.weights, model)
            if not file.is_file() or file.stat().st_size != model.size:
                raise ValueError("已保存推荐模型权重缺失或不完整，请重新获取。")
            model.capability.selected(saved.get("requestedContext"))
        elif saved["engine"] == "llama":
            if saved.get("backend") not in ("cpu", "vulkan"):
                raise ValueError("请先配置模型的 CPU 或 Vulkan 运行方式。")
            file = await asyncio.to_thread(_read_gguf, saved.get("path"))
            cap = hub.MODELS[saved["hf"]].capability if saved.get("relocated") and saved.get("hf") in hub.MODELS else await asyncio.to_thread(read_context, file)
            cap.selected(saved.get("requestedContext", 0))
            if saved.get("mmproj") and await asyncio.to_thread(_read_gguf, saved["mmproj"]) == file:
                raise ValueError("视觉权重不能与主模型为同一文件。")
        else:
            if saved.get("tier") not in TIERS:
                raise ValueError("未知的 Strata 模型配置。")
            self._check_storage()

    def _record_transfer(self, row) -> None:
        self.transfer = ({"gid": row["gid"], "filename": row.get("filename"), "status": row.get("status"),
                           "completedBytes": int(row.get("completedLength") or 0),
                           "totalBytes": int(row.get("totalLength") or row.get("expected_bytes") or 0),
                           "bytesPerSecond": int(row.get("downloadSpeed") or 0)}
                         if row and isinstance(row.get("gid"), str) else None)

    def resolve_pinned_task(self, row):
        recipe = row.get("recipe") or {}
        if recipe.get("kind") == "component":
            from .assets import resolve_component_task
            return resolve_component_task(row)
        if recipe.get("kind") != "hf-model":
            return None
        try:
            storage = Path(recipe["storage"])
            if not storage.is_absolute():
                return None
            for model in (*hub.MODELS.values(), tide_compact.MODEL, tide_compact.PLE, tide_compact.VISION_SOURCE, *tide_compact.TOKENIZER):
                if (recipe.get("key") != f"{model.repo}/{model.filename}:{model.digest}"
                        or row.get("sha256") != model.digest or row.get("expected_bytes") != model.size
                        or hub.destination(storage, model) != Path(row["directory"]) / row["filename"]):
                    continue
                route = recipe.get("origin_route")
                if route in (f"hf:{model.revision}", f"hf-mirror:{model.revision}"):
                    return hf_download.model_body(storage, model, route.startswith("hf-mirror:"), None)
                if route == f"modelscope:{tide_compact.MODELSCOPE_REV}":
                    hf_download._modelscope_origin(model, tide_compact.MODELSCOPE_REV)
                    return hf_download.model_body(storage, model, False, tide_compact.MODELSCOPE_REV)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return None

    def _model_asset_progress(self):
        # Only model files, not runtime component archives. The active row
        # contains actual transferred bytes, including a resumed prefix.
        transfer = self.transfer
        if not transfer or self.phase != "hf_download":
            return None
        files = (self.loading or {}).get("dependencies", ())
        active = next((row for row in files if row["name"] == transfer.get("filename") and row["state"] == "missing"), None)
        if active is None or transfer.get("totalBytes") != active["bytes"]:
            return None
        total = sum(row["bytes"] for row in files if row["state"] in ("missing", "downloaded"))
        completed = sum(row["bytes"] for row in files if row["state"] == "downloaded")
        completed += min(active["bytes"], transfer.get("completedBytes", 0))
        return {"completedBytes": completed, "totalBytes": total} if total else None

    def _recommendation_device(self):
        return {**self.device, "storageBytes": _disk_capacity(self.weights)}

    def _status(self):
        registered = self._registry()
        unavailable = self.storage_error or (self.storage.exists() and not self.weights.is_dir())
        disk = {"path": str(self.weights), "free": 0 if unavailable else round(_space(self.weights) / 1e9, 1),
                "unavailable": unavailable, "media": self.media}
        busy = self.worker is not None and not self.worker.done()
        idle = self.enabled and not busy and not self.active
        owner = self.endpoint.observe_owner().state if self.endpoint is not None else None
        return {"enabled": self.enabled, "busy": busy, "cpuOnly": self.cpu_only,
                "tideCompact": {"available": bool(self.enabled and not self.cpu_only and tide_compact.bundle_exe().is_file()
                                                  and tide_compact.supported(self.tide_gpu)),
                                "canImport": bool(self.enabled and tide_compact.bundle_exe().is_file()),
                                "context": tide_compact.CTX, "minFreeMiB": tide_compact.MIN_FREE,
                                "message": ("Tide 运行时组件未安装。" if not tide_compact.bundle_exe().is_file()
                                            else tide_compact.reason(self.tide_gpu))},
                "recommendations": hub.hardware_recommendations(self._recommendation_device()),
                "hub": self._hub_catalog() if idle and not unavailable else ([] if idle else None),
                "elapsedSeconds": int(time.monotonic() - self.started_at) if busy else 0,
                "device": self.device, "disk": disk, "check": self.check,
                "error": self.error, "errorDiagnostic": self.error_diagnostic if self.error else "", "progress": self.progress, "phase": self.phase,
                "retryable": self.retry_work is not None and bool(self.error) and not busy and not self.active,
                "failedModel": self.retry_work[2] if self.retry_work is not None and self.error and not busy else None,
                "active": self.active, "plan": self.plan, "loading": self.loading, "transfer": self.transfer,
                "assetProgress": self._model_asset_progress(),
                "connectionStatus": owner, "connectionIssue": OWNER_MESSAGES.get(owner, ""),
                "saved": [{"ref": k, "name": v.get("name"), "engine": v.get("engine"),
                           **({"hf": v["hf"]} if v.get("hf") else {}),
                           **{key: v[key] for key in ("context", "tide", "custom") if key in v}}
                          for k, v in reversed(list(registered.items())) if k != TIDE_VERIFICATION_REF and self._available(v)
                          and v.get("configured", True) and v.get("engine") != "external"]}

    def _schedule(self, work, phase):
        self._record_transfer(None)
        self.started_at = time.monotonic()
        self.phase, self.error, self.progress = phase, "", 0
        self.error_diagnostic = ""
        self.retry_work = (work, phase, self.loading)

        async def run():
            try:
                await work()
                self.retry_work = None
            except asyncio.CancelledError:
                self.retry_work = None
                await self._stop_job(self._stop_intent or "startup_cancelled")
                raise
            except TransferRemoved:
                self.retry_work = None
                self._record_transfer(None)
                await self._stop_job("user_stop")
            except Exception as e:
                process = self.job.process if self.job else None
                code = process.poll() if process else None
                report = startup_report(phase=self.phase, loading=self.loading or self.spec, device=self.device, error=e, job=self.job, exit_code=code, facts=_memory_fields(e.sample) if isinstance(e, StartupMemoryPressure) else None)
                self.error_diagnostic = (report + "\n" + self.error_diagnostic).strip()[:5000]
                if isinstance(e, StartupMemoryPressure):
                    await self._stop_job("startup_low_memory", **_memory_fields(e.sample))
                else:
                    await self._stop_job("startup_worker_exit" if code is not None else "startup_failed", exit_code=code)
                if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError):
                    self.error = str(e)
                elif isinstance(e, httpx.HTTPError):
                    self.error = "下载组件失败，请检查网络后重试。"
                elif isinstance(e, TimeoutError):
                    self.error = "引擎没有在规定时间内就绪，请重试。"
                else:
                    self.error = startup_error_message(e)
            finally:
                self.phase, self.progress = "", 0
                self.loading = None
        self.worker = asyncio.create_task(run())

    def _verify(self):
        # (只由用户对正在托管的本机实例发起，失败不影响已有会话。)
        endpoint = self.endpoint
        if not self.active or not endpoint or not endpoint.owned():
            raise ValueError("请先启动本机模型。")
        if self.checker and not self.checker.done():
            raise ValueError("正在检测工具调用。")
        self.check = {"state": "running"}

        async def run():
            start = time.monotonic()
            try:
                async with asyncio.timeout(100):
                    passed = await verify_tools(endpoint)
                result = "passed" if passed else "unsupported"
            except Exception:
                result = "error"
            if self.endpoint is endpoint:
                self.check = {"state": result, "durationMs": int((time.monotonic() - start) * 1000)}

        self.checker = asyncio.create_task(run())

    async def _watch_memory(self, job: ModelJob, *, check_memory: bool = True, launcher_exited: bool = False):
        # A runtime's lifetime comes from the owned job, not the socket table.
        # Old Strata launchers hand off to a child before exiting with code 0.
        while self.job is job and self.active:
            await asyncio.sleep(.5)
            async with self.lock:
                if self.job is not job or not self.active:
                    return
                process = getattr(job, "process", None)
                code = process.poll() if process is not None else None
                exited = job.active_processes() == 0 if launcher_exited else code is not None
                if exited:
                    await self._stop_job("job_empty" if launcher_exited else "worker_exit",
                                         **({} if launcher_exited else {"exit_code": code}))
                    self.error = ("本地推理进程已退出，请重新启动。" if launcher_exited else
                                  f"本地推理进程已退出（退出码 {code}）。请重新启动。")
                    return
                if check_memory:
                    sample = memory_snapshot()
                    if low_memory(sample):
                        await self._stop_job("low_memory", **_memory_fields(sample))
                        self.error = MEMORY_NOTICE
                        return

    async def _stop_job(self, reason: str, **facts):
        if reason in ("plan_failed", "worker_exit", "job_empty", "low_memory") and self.job:
            self.error_diagnostic = startup_report(phase=self.phase or "service", loading=self.loading or self.active or self.spec, device=self.device, job=self.job, exit_code=facts.get("exit_code"), reason=reason, facts=facts)
        if self.job or self.active or self.profile or (self.loading and reason in ("startup_low_memory", "startup_failed", "user_stop", "core_shutdown")):
            lifecycle("stop", self.job, reason=reason, phase=self.phase or "service", **facts)
        if self.memory_watch and self.memory_watch is not asyncio.current_task():
            self.memory_watch.cancel()
        self.memory_watch = None
        if self.checker and not self.checker.done():
            self.checker.cancel()
        self.check = None
        revoke(self.endpoint)
        self.endpoint, self.active = None, None
        async def release_resources():
            if self.job:
                await asyncio.to_thread(self.job.close)
                self.job = None
            if self.profile:
                profile, self.profile = self.profile, None
                await asyncio.to_thread(_dispose_profile, profile)
            if self.tide_cuda:
                cuda, self.tide_cuda = self.tide_cuda, None
                await asyncio.to_thread(_dispose_profile, cuda)

        # Native termination/log-reader joins can block. Keep ownership of the
        # cleanup even if the startup worker is cancelled by a concurrent stop.
        await finish_on_cancel(release_resources(), name="local-model-release")

    @property
    def pinned_transfer_manager(self):
        return self._pinned_transfer_manager

    @pinned_transfer_manager.setter
    def pinned_transfer_manager(self, manager):
        self._pinned_transfer_manager = manager
        if manager is not None:
            # user:“优化现有的，但是不加新功能”+(下载与推荐页共用现有来源冷却。)
            manager.sources = self.sources

    async def _stop(self, reason: str = "user_stop"):
        async def stop():
            self._stop_intent = reason
            worker = self.worker
            if worker is not None and worker.done():
                worker = None
            try:
                if worker is not None and reason == "user_stop" and self.pinned_transfer_manager is not None:
                    await self.pinned_transfer_manager.cancel_waiter(worker)
            finally:
                # user:“优化现有的，但是不加新功能”+(下载控制失败或被取消时也要释放本次启动占用的资源。)
                try:
                    if worker is not None:
                        worker.cancel()
                        await asyncio.gather(worker, return_exceptions=True)
                    self._record_transfer(None)
                    await self._stop_job(reason)
                finally:
                    self._stop_intent = None
                if self.checker:
                    await asyncio.gather(self.checker, return_exceptions=True)
                    self.checker = None
                self.phase = self.error = ""
                self.error_diagnostic = ""
                self.retry_work = None
                self.progress = 0
                self.plan = self.loading = None
                self.spec = {}

        # Keep the caller's manager lock until cancellation-safe cleanup ends.
        await finish_on_cancel(stop(), name="local-model-stop")

    async def close(self):
        await self.reader.close()
        if self.dictation is not None:
            await self.dictation.close()
        async with self.lock:
            await self._stop("core_shutdown")
            await self._clear_engine()

    async def _clear_engine(self):
        if self.container is not None:
            await asyncio.to_thread(self.container.cleanup)
        self.container = self.directory = None
        self.ready_backend = ""

    async def _engine(self, backend: str, *, cached_only: bool = False) -> Path:
        required = ("python/python.exe", "strata.py") if backend == "strata" else ("llama-server.exe",)
        if (self.ready_backend == backend and self.directory is not None
                and all((self.directory / name).is_file() for name in required)):
            return self.directory
        cached = self.cache / ARCHIVES[backend][0].rsplit("/", 1)[1]
        self.phase = "verify" if cached.is_file() else "component"

        def downloading(value: int) -> None:
            self.phase, self.progress = "component", value

        archive = await get_archive(self.cache, backend, downloading, cached_only=cached_only,
                                    transfer=self.download_call, manager=self.pinned_transfer_manager,
                                    on_task=self._record_transfer)
        self.phase, self.progress = "verify", 0
        await self._clear_engine()
        # The portable control has many small files. Keep ephemeral extraction in
        # the OS temp area, not on the often mechanical model volume.
        container = tempfile.TemporaryDirectory(prefix="sunday-runtime-", ignore_cleanup_errors=True)
        dest = Path(container.name)
        task = asyncio.create_task(asyncio.to_thread(unpack, archive, dest, ARCHIVES[backend][1]))
        try:
            await asyncio.shield(task)
            if not all((dest / name).is_file() for name in required):
                raise ValueError("运行组件解压后缺少启动程序，请检查系统是否拦截了组件，再重试。")
        except BaseException:
            # A worker thread cannot be cancelled in the middle of extraction.
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.to_thread(container.cleanup)
            raise
        self.container, self.directory, self.ready_backend = container, dest, backend
        return dest

    def _plan(self, public: dict, spec: dict):
        self.root.mkdir(parents=True, exist_ok=True)
        port = self._registry().get(spec["ref"], {}).get("port", 0)
        if port:
            check_port(port)
        self.spec = {**spec, "port": managed_port(port), "expires": time.monotonic() + 600}
        self.plan = {**public, "ticket": secrets.token_hex(16),
                     "free": round(_space(self.weights if spec["engine"] == "strata" else self.cache) / 1e9, 1),
                     "folder": str(self.weights) if spec["engine"] == "strata" else str(self.cache)}

    async def _import(self, path: str, backend: str, requested=0, *, reference=None):
        if backend not in ("vulkan", "cpu"):
            raise ValueError("请选择 CPU 或 Vulkan。")
        file = _read_gguf(path)
        stamp = file.stat()
        cap = await asyncio.to_thread(read_context, file)
        saved = self._registry().get(reference, {}) if reference else {}
        hf = saved.get("hf")
        if saved.get("relocated") and hf in hub.MODELS:
            cap=hub.MODELS[hf].capability
        requested = cap.selected(requested)
        recommended = _import_context(cap, stamp.st_size, self.device, backend)
        ref = reference or "gguf-" + hashlib.sha256(os.path.normcase(str(file)).encode()).hexdigest()[:20]
        size = ARCHIVES[backend][2]
        ready = archive_present(self.cache / ARCHIVES[backend][0].split("/")[-1], size)
        projector = saved.get("mmproj")
        # Online acquisition already binds files explicitly chosen together.
        # Never guess a projector from an unrelated model name or folder.
        if "mmproj" not in saved and saved.get("source"):
            companions = [x["path"] for x in saved.get("assetFiles", [])
                          if "mmproj" in Path(x.get("repositoryPath", "")).name.lower()
                          and Path(x["path"]).is_file()]
            if len(companions) == 1:
                projector = companions[0]
        self._plan({"engine": "llama", "name": file.stem, "gb": 0 if ready else size / 1e9,
                    "bytes": stamp.st_size, "context": requested or recommended, "backend": backend,
                     "requestedContext": requested, **cap.public(), "kvBytesPerToken": cap.kv_bytes,
                     "recommendedContext": recommended, "warnings": []},
                   {"engine": "llama", "path": str(file), "ref": ref, "backend": backend,
                    "size": stamp.st_size, "modified": stamp.st_mtime_ns,
                    **({"relocated_hf":hf} if saved.get("relocated") and hf in hub.MODELS else {})})
        self._set_projector(projector, file)

    def _set_projector(self, value, file: Path):
        if value:
            projector = _read_gguf(value)
            if projector == file:
                raise ValueError("视觉权重不能与主模型是同一个文件。")
            stat = projector.stat()
            self.spec.update(mmproj=str(projector), mmprojStamp=(stat.st_size, stat.st_mtime_ns))
            self.plan["mmproj"] = str(projector)
        else:
            self.spec.pop("mmprojStamp", None)
            self.spec["mmproj"] = ""
            self.plan["mmproj"] = ""

    def _strata_job(self, folder: Path, spec: dict, key: str, *, plan: bool) -> ModelJob:
        # Control writes a per-launch API key to LOCALAPPDATA. Give it a fresh
        # private profile; the reusable engine and the weights live outside it.
        self.profile = tempfile.TemporaryDirectory(prefix="sunday-profile-", ignore_cleanup_errors=True)
        env = child_env(Path(self.profile.name))
        env["STRATA_COMPONENTS_DIR"] = str(self.root / "components")
        env["SUNDAY_LOCAL_INFERENCE_KEY"] = key
        # One explicitly selected source for this model download only. Control
        # still uses its own pinned names and SHA-256 checks, never a UI URL.
        if not plan and spec.get("mirror") is True:
            env["STRATA_QWEN4_SOURCE"] = "https://hf-mirror.com/strata-engine/Qwen4-35B-A3B-Strata/resolve/main"
        return ModelJob([str(folder / "python" / "python.exe"), str(folder / "strata.py"),
                         *_strata_args(spec["tier"], spec["port"], self.weights, plan=plan),
                         *_strata_headroom(self.device)], folder, env)

    def _check_storage(self):
        if self.storage_error:
            raise ValueError("目录不可用，请重新选择。")
        if self.storage.exists() and _local_folder(str(self.weights)) != self.weights:
            raise ValueError("目录已改变，请重新选择。")

    async def _strata_plan(self, tier, *, start=False):
        self._check_storage()
        folder = await self._engine("strata")
        self.phase = "plan"
        await self._refresh_device()
        self._plan({}, {"engine": "strata", "tier": tier, "ref": "strata-" + tier.lower()})
        provisional, self.plan = self.plan, None
        self.job = self._strata_job(folder, self.spec, secrets.token_urlsafe(32), plan=True)
        stop_reason = "plan_failed"
        try:
            async with asyncio.timeout(60):
                while self.job.process.poll() is None:
                    await asyncio.sleep(.1)
                await asyncio.to_thread(self.job.readers[0].join, 2)
            try:
                doc = json.loads(bytes(self.job.stdout))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError("无法获取 Strata 计划，请检查硬件支持或网络。") from exc
            self.plan = {**provisional, **read_plan(doc, tier, self.spec["port"], self.weights)}
            if _strata_headroom(self.device):
                self.plan["warnings"].insert(0, "当前内存余量有限，部分权重将从磁盘读取。建议使用固态硬盘。")
            stop_reason = "plan_complete"
        finally:
            code = self.job.process.poll() if self.job else None
            await self._stop_job(self._stop_intent or stop_reason, exit_code=code)
        if start and self.plan and not self.plan.get("gb") and not self.plan.get("engineMissing"):
            plan, spec = self.plan, self.spec
            self.plan, self.spec = None, {}
            await self._deploy(spec, plan)

    # (配置重算与下载分离，点击后再次确认路径、资源和版本。)
    def _hub_catalog(self, selection: tuple[str, int] | None = None) -> list[dict]:
        return hub.catalog(self.device, self.weights, self.cache, _space,
                           cpu_only=self.cpu_only, media=self.media, selection=selection)

    async def _hub_start(self, args: dict, *, saved: dict | None = None) -> None:
        self._check_storage()
        key = args.get("model")
        mirror = args.get("mirror", False)
        if (not isinstance(key, str) or key not in hub.MODELS or not isinstance(mirror, bool)
                or set(args) - {"action", "ticket", "model", "mirror", "context"}):
            raise ValueError("无效的模型或下载来源。")
        await self._refresh_device(force=True)
        requested = hub.MODELS[key].capability.selected((saved or {}).get("requestedContext") if saved else args.get("context"))
        items = self._hub_catalog((key, requested)) if requested else self._hub_catalog()
        item = next(row for row in items if row["id"] == key)
        item["requestedContext"] = requested
        if not item["available"]:
            raise ValueError("当前资源不足或目录不可用，请刷新后重新选择。")
        if not item["cached"] and self.sources.wait(mirror):
            raise ValueError("下载来源正在限流，请稍后再试或切换来源。")
        if saved is None:
            original = next(row for row in self._hub_catalog() if row["id"] == key) if requested else item
            if args.get("ticket") != original["ticket"]:
                raise ValueError("配置或缓存已变化，请刷新推荐后重试。")
        elif not item["cached"] or item["downloadBytes"] or saved.get("ref") != "hf-" + key:
            raise ValueError("文件或运行组件已变化，请从推荐列表重新选择。")
        ref = "hf-" + key
        port = self._registry().get(ref, {}).get("port", 0)
        if port:
            check_port(port)
            port=managed_port(port)
        self.plan, self.spec = None, {}
        self.loading = {"engine": "llama", "hf": key, "name": item["name"] + " · " + item["quant"],
                        "context": item["context"], "backend": item["backend"]}
        self._schedule(lambda: self._run_hub(item, mirror, port), "hf_check" if item["cached"] else "hf_download")

    async def _run_hub(self, item: dict, mirror: bool, port: int):
        key = item["id"]

        def report(phase: str, percent: int) -> None:
            self.phase, self.progress = phase, percent

        try:
            verification = tide_compact.Verification(self._registry().get(TIDE_VERIFICATION_REF, {}).get("files"))
            file = await hf_download.acquire(self.weights, hub.MODELS[key], mirror, report,
                                             verification=verification, manager=self.pinned_transfer_manager,
                                             on_task=self._record_transfer)
            verification.confirm_paths()
            self._save_tide_verification(verification)
        except hf_download.Limited as exc:
            self.sources.pause(mirror, exc.delay)
            raise
        self._check_storage()
        stamp = _read_gguf(str(file)).stat()
        spec = {"engine": "llama", "hf": key, "ref": "hf-" + key, "backend": item["backend"],
                "path": str(file), "storage": str(self.weights), "threads": item["threads"], "port": port,
                "size": stamp.st_size, "modified": stamp.st_mtime_ns}
        await self._deploy(spec, {**item, "name": item["name"] + " · " + item["quant"]})

    async def _deploy(self, spec: dict, plan: dict):
        is_strata = spec["engine"] == "strata"
        if spec.get("hf"):
            folder = await self._engine(spec["backend"], cached_only=not plan["engineBytes"])
            await self._refresh_device(force=True)
        else:
            folder = await self._engine("strata" if is_strata else spec["backend"])
        port = _free_port(spec["port"])
        key = secrets.token_urlsafe(32)
        self.progress = 0
        if is_strata:
            self.phase = "strata"
            await self._refresh_device()
            _check_startup_memory(memory_snapshot())
            self.job = self._strata_job(folder, spec, key, plan=False)
        else:
            self.phase = "load"
            file = _read_gguf(spec["path"])
            if (file.stat().st_size, file.stat().st_mtime_ns) != (spec["size"], spec["modified"]):
                raise ValueError("文件已更改，请重新选择。")
            env = child_env(self.root / "llama-home")
            env["LLAMA_API_KEY"] = key
            threads = spec.get("threads") or max(1, min(6, (os.cpu_count() or 4) // 2))
            hf = spec.get("hf")
            cap = hub.MODELS[hf or spec["relocated_hf"]].capability if hf or spec.get("relocated_hf") else await asyncio.to_thread(read_context, file)
            requested = cap.selected(plan.get("context") if hf else plan.get("requestedContext"))
            launch_context = requested or (0 if not cap.maximum else plan["context"])
            options = ["--reasoning", "off"] if (hf or spec.get("relocated_hf", "")).startswith("q3-") else []
            if spec.get("mmproj"):
                projector = _read_gguf(spec["mmproj"])
                stamp = projector.stat()
                if (stamp.st_size, stamp.st_mtime_ns) != spec["mmprojStamp"]:
                    raise ValueError("视觉权重文件已变化，请重新选择。")
                options += ["--mmproj", str(projector)]
            self.job = ModelJob([
                str(folder / "llama-server.exe"), "--host", "127.0.0.1", "--port", str(port),
                "--model", str(file), "--alias", spec["ref"], "--offline", "--no-webui", "--jinja",
                *cap.args(launch_context), "--parallel", "1", "--threads", str(threads),
                "--gpu-layers", "0" if spec["backend"] == "cpu" else "auto", *options,
            ], folder, env)

        job = self.job
        # Strata returns after spawning its server. The owner is the entire
        # Windows Job, not the short-lived installer or an arbitrary listener.
        async with asyncio.timeout(24 * 3600 if is_strata else 180):
            while True:
                code = job.process.poll()
                if is_strata or spec.get("hf"):
                    _check_startup_memory(memory_snapshot())
                if is_strata:
                    self.phase, self.progress = strata_progress(bytes(job.stdout[-2048:]), cached=plan.get("weightGB", plan["gb"]) == 0)
                if code is not None and (not is_strata or code != 0):
                    raise ValueError("引擎退出。请检查模型格式、显存和可用磁盘，再重新启动。")
                if job.owns(port) and (not is_strata or code == 0):
                    try:
                        items = await discover(port, key)
                    except (httpx.HTTPError, TimeoutError):
                        items = []
                    if items:
                        if not is_strata and spec["ref"] not in items:
                            raise ValueError("引擎没有加载所选模型。")
                        if is_strata:
                            actual_context = plan["context"]
                        else:
                            try:
                                actual_context = await llama_context(port, key, require_vision=True) if spec.get("mmproj") else await llama_context(port, key)
                            except (httpx.HTTPError, TimeoutError):
                                await asyncio.sleep(.35)
                                continue
                        break
                if code == 0 and is_strata and not job.owns(port):
                    raise ValueError("Strata 未在 Sunday 管理的端口上就绪。")
                await asyncio.sleep(.35 if not is_strata else 1)

        model = items[0] if is_strata else spec["ref"]
        public = {"engine": spec["engine"], "model": model, "port": port, "name": plan["name"],
                  "ref": spec["ref"], "context": actual_context, "capability": "multimodal" if spec.get("mmproj") else "text"}
        if not is_strata:
            public.update(**cap.public(), maxOutputTokens=output_budget(actual_context),
                          requestedContext=plan.get("requestedContext", 0), backend=spec["backend"])
        if spec.get("hf"):
            public.update(hf=spec["hf"], backend=spec["backend"], temperature=plan["temperature"],
                          threads=spec["threads"])
        registered = self._registry()
        previous = registered.pop(spec["ref"], {})
        registered[spec["ref"]] = {**previous, **{k: v for k, v in spec.items() if k not in ("expires", "modified", "size", "mirror", "mmprojStamp")},
                                   **public, "configured": True, "acquisition": "ready"}
        if is_strata:
            registered[spec["ref"]]["storage"] = str(self.weights)
        write_model_config(self.file, json.dumps(registered, ensure_ascii=False))
        self.active = public
        self.endpoint = LiveEndpoint(spec["engine"], spec["ref"], f"http://127.0.0.1:{port}/v1",
                                     model, key, lambda: job.owns(port),
                                     context_window=0 if is_strata else actual_context,
                                     output_budget=public.get("maxOutputTokens", 0),
                                     owner_status=lambda: job.owner_status(port), capability=public["capability"])
        publish(self.endpoint)
        lifecycle("ready", job, port=port, engine=spec["engine"])
        self.memory_watch = asyncio.create_task(self._watch_memory(
            job, check_memory=bool(is_strata or spec.get("hf")), launcher_exited=is_strata))

    async def _refresh_device(self, *, force: bool = False):
        active = self.active is not None
        if self.enabled and (force or self.measured_active != active or time.monotonic() - self.read_at > 30):
            self.device = await asyncio.to_thread(device_snapshot)
            self.tide_gpu = await asyncio.to_thread(tide_compact.gpu_snapshot)
            self.media = await asyncio.to_thread(disk_media, self.weights)
            self.read_at = time.monotonic()
            self.measured_active = active

    async def action(self, args: dict) -> dict:
        action = args.get("action")
        if action in ("library_status", "library_import", "library_discover", "library_download", "library_transfer", "library_remove", "library_move", "library_connect"):
            from . import library
            if action == "library_status":
                rows=await library.snapshot(self)
                return {"busy":bool(self.worker and not self.worker.done()),"library":rows,
                        "activeRef":self.active.get("ref") if self.active else None,
                        "loadingRef":self.loading.get("ref") if self.loading else None}
            if action == "library_discover":
                home = Path.home()
                roots = [self.weights, self.root / "models", home / ".cache" / "huggingface" / "hub", home / ".lmstudio" / "models"]
                if args.get("path"):
                    roots = [Path(args["path"])]
                files = await asyncio.to_thread(library.scan, roots)
                return {"busy": False, "files": [str(path) for path in files]}
            if action == "library_import":
                # Files/folders are acquired without starting an engine.
                async with self.library_lock:
                    result = await library.import_files(self, args["paths"])
                return {"busy": False, **result}
            async with self.library_lock:
                if action == "library_transfer":
                    return await library.transfer(self,args["ref"],args["gid"],args["operation"])
                if action == "library_remove":
                    async with self.lock:
                        return await library.remove_library_entry(self,args["ref"],args.get("deleteFiles",False))
                if action == "library_move":
                    # Serialize admission with model switch/start/stop, not the background copy.
                    async with self.lock:
                        return library.begin_move(self,args["ref"],args["directory"])
                if action == "library_connect":
                    return await library.connect(self,args["port"],args["models"])
                return {"busy": False, "download": await library.enqueue(self, args["source"], args["files"], args["primary"])}
        if action in ("catalog_search", "catalog_detail", "catalog_link", "catalog_revisions"):
            from . import online_catalog
            if action == "catalog_search":
                return {"busy": False, "catalog": await online_catalog.search(
                    args["provider"], args.get("query", ""), args.get("cursor"))}
            if action == "catalog_revisions":
                return {"busy":False,"revisions":await online_catalog.revisions(args["provider"],args["repo"])}
            if action == "catalog_detail":
                return {"busy": False, "catalog": await online_catalog.detail(
                    args["provider"], args["repo"], args.get("revision"))}
            link = online_catalog.resolve_link(args["link"])
            return {"busy": False, "catalog": await online_catalog.detail(
                link["provider"], link["repo"], link.get("revision")), "selectedFile": link.get("file")}
        if action == "dictation":
            if not self.enabled:
                return {"busy": False, "issue": "unsupported"}
            if self.dictation is None:
                from lamtools_core.config.root import core_config_root
                from .dictation import Dictation
                self.dictation = Dictation(self.root / "dictation",
                                            transcript_root=core_config_root() / "speech-transcripts")
            return await self.dictation.action(args.get("request"))
        if action == "hub_status":
            key = args.get("model")
            if (not self.enabled or set(args) - {"action", "mirror", "model"} or not isinstance(args.get("mirror"), bool)
                    or not isinstance(key, str) or key not in hub.MODELS):
                raise ValueError("不支持该下载来源。")
            return {"busy": False, "hubStatus": await self.sources.status(args["mirror"], hub.MODELS[key])}
        if action == "read_aloud":
            if not self.enabled or sys.version_info[:2] != (3, 14):
                return {"busy": False, "issue": "unsupported"}
            return await self.reader.action(args.get("request"))
        if action == "discover":
            items, capabilities = await discover_details(args.get("port"))
            return {**self._status(), "items": items, "capabilities": capabilities}
        async with self.lock:
            if action == "status":
                await self._refresh_device()
                return self._status()
            if action in ("pause_transfer", "resume_transfer"):
                gid = args.get("ref")
                if not self.transfer or self.transfer["gid"] != gid or self.download_call is None:
                    raise ValueError("此下载任务已结束或不可用，请刷新。")
                await self.download_call("transfer.action", {"gid": gid,
                    "action": "pause" if action == "pause_transfer" else "resume"})
                # Use the real queue's resulting state, not an optimistic toggle.
                if self.pinned_transfer_manager is not None:
                    row = await self.pinned_transfer_manager.status(gid)
                    if self.transfer and self.transfer["gid"] == gid and row is not None:
                        self._record_transfer(row if row.get("status") != "complete" else None)
                return self._status()
            if action == "stop":
                await self._stop()
                await self._refresh_device()
                return self._status()
            if not self.enabled:
                raise ValueError("托管引擎支持 Windows x64，可连接已运行的本机服务。")
            if action == "verify":
                self._verify()
                return self._status()
            if action in ("start_saved", "switch_saved"):
                # Requests may be retried after a lost response or from another
                # client. A start for the same stable ref is already admitted:
                # return its observed status, never stop and reload that engine.
                ref = args.get("ref")
                if isinstance(ref, str) and ref:
                    if ((self.active or {}).get("ref") == ref
                            or (self.worker and not self.worker.done()
                                and (self.loading or {}).get("ref") == ref)):
                        return self._status()
            if action == "switch_saved":
                # This button explicitly switches the single managed engine.
                saved = self._saved_target(args.get("ref", ""))
                if self.worker and not self.worker.done():
                    raise ValueError("当前模型仍在准备，请先完成或取消任务。")
                if self.active:
                    await self._preflight_switch(saved)
                    await self._stop()
                action = "start_saved"
            if self.active or (self.worker and not self.worker.done()):
                raise ValueError("请先停止当前本地任务。")
            if action == "library_configure":
                ref = args["ref"]
                saved = self._saved_target(ref)
                if not saved.get("path"):
                    raise ValueError("请选择已获取且实际存在的模型文件。")
                if saved["engine"] == "llama":
                    await self._refresh_device()
                    await self._import(saved["path"], args.get("backend") or saved.get("backend") or saved.get("recommendedBackend") or ("vulkan" if self.device.get("vulkan") else "cpu"),
                                       args.get("context", saved.get("requestedContext", saved.get("recommendedContext") or 0)), reference=ref)
                elif saved["engine"] == "strata":
                    picked = await asyncio.to_thread(tide_compact.import_path, saved["path"])
                    await self._plan_tide_import(picked, vision_enabled=saved.get("visionEnabled", True))
                    self.spec["libraryRef"] = ref
                else:
                    raise ValueError("尚无支持此文件格式的本机运行引擎。")
                return self._status()
            if action == "tide_vision_config":
                if not self.plan or not self.spec.get("tideImport") or args.get("ticket") != self.plan["ticket"] or type(args.get("visionEnabled")) is not bool:
                    raise ValueError("请先选择 Tide 部署计划。")
                spec = self.spec
                picked = await asyncio.to_thread(tide_compact.import_path, spec["path"])
                if await asyncio.to_thread(tide_compact.stamp_path, picked) != spec["stamp"]:
                    raise ValueError("所选文件已变化，请重新选择。")
                await self._plan_tide_import(picked, vision_enabled=args["visionEnabled"])
                if spec.get("libraryRef"): self.spec["libraryRef"] = spec["libraryRef"]
                return self._status()
            if action == "gguf_projector":
                if not self.plan or self.spec.get("engine") != "llama" or args.get("ticket") != self.plan["ticket"] or self.spec["expires"] < time.monotonic():
                    raise ValueError("请先选择 GGUF 部署计划。")
                self._set_projector(args.get("path"), Path(self.spec["path"]))
                return self._status()
            if action == "library_save_configuration":
                if not self.plan or args.get("ticket") != self.plan["ticket"]:
                    raise ValueError("请先选择模型部署配置。")
                ref = self.spec.get("libraryRef", self.spec.get("ref"))
                records = self._registry()
                saved = records.get(ref)
                if not saved:
                    raise ValueError("模型记录已移除，请重新选择模型。")
                spec = self.spec
                if (not saved.get("path") or saved.get("engine") != spec["engine"]
                        or Path(saved["path"]) != Path(spec["path"])
                        or self.library_moves.get(ref, {}).get("state") == "moving"):
                    raise ValueError("模型记录已变化，请重新选择模型部署配置。")

                def validate_plan_files():
                    # A saved configuration must still describe the exact files
                    # inspected to create this plan, including optional vision.
                    if spec["engine"] == "llama":
                        def check(path, expected, message):
                            try:
                                file = _read_gguf(path)
                                stat = file.stat()
                            except (OSError, ValueError):
                                raise ValueError(message) from None
                            if (stat.st_size, stat.st_mtime_ns) != expected or str(file) != path:
                                raise ValueError(message)
                        check(spec["path"], (spec["size"], spec["modified"]), "模型文件已变化，请重新选择。")
                        if spec.get("mmproj"):
                            check(spec["mmproj"], spec["mmprojStamp"], "视觉权重文件已变化，请重新选择。")
                    elif tide_compact.stamp_path(Path(spec["path"])) != spec["stamp"]:
                        raise ValueError("模型文件已变化，请重新选择。")

                if spec["engine"] == "llama":
                    cap = hub.MODELS[saved["hf"]].capability if saved.get("relocated") and saved.get("hf") in hub.MODELS else await asyncio.to_thread(read_context, Path(saved["path"]))
                    requested = cap.selected(args.get("context", self.plan.get("requestedContext", 0)))
                await asyncio.to_thread(validate_plan_files)
                # Acquisition and background migration use their own locks.
                # Merge into the current registry after the disk reads.
                latest = self._registry()
                if latest.get(ref) != saved or self.library_moves.get(ref, {}).get("state") == "moving":
                    raise ValueError("模型记录已变化，请重新选择模型部署配置。")
                records, saved = latest, latest[ref]
                if spec["engine"] == "llama":
                    saved.update(backend=spec["backend"], requestedContext=requested,
                                 context=requested or self.plan.get("recommendedContext"), mmproj=spec.get("mmproj", ""))
                else:
                    saved.update(tide=True, context=tide_compact.CTX, storage=str(self.weights), visionEnabled=spec.get("visionEnabled", True))
                saved["configured"] = True
                write_model_config(self.file, json.dumps(records, ensure_ascii=False))
                self.plan, self.spec = None, {}
                return self._status()
            if action == "retry":
                if self.retry_work is None or not self.error:
                    raise ValueError("没有可重试的本地任务。")
                work, phase, self.loading = self.retry_work
                self._schedule(work, phase)
                return self._status()
            if action == "hub_refresh":
                if args.get("backend") not in ("auto", "cpu"):
                    raise ValueError("请重新选择运行方式。")
                self.cpu_only = args["backend"] == "cpu"
                await self._refresh_device(force=True)
                self.plan, self.spec, self.error = None, {}, ""
                return self._status()
            if action == "hub_deploy":
                await self._hub_start(args)
                return self._status()
            if action in ("tide_deploy", "tide_import"):
                if set(args) - ({"action","path"} if action=="tide_import" else {"action","visionEnabled"}) or (action=="tide_import" and not args.get("path")):
                    raise ValueError("请选择支持的本机模型。")
                picked = await asyncio.to_thread(tide_compact.import_path,args["path"]) if action=="tide_import" else None
                if picked is None:
                    if type(args.get("visionEnabled", True)) is not bool: raise ValueError("视觉选项无效。")
                    await self._queue_tide(vision_enabled=args.get("visionEnabled", True))
                else:
                    await self._plan_tide_import(picked)
                return self._status()
            if action == "storage":
                folder = _local_folder(args.get("path"))
                write_model_config(self.storage, json.dumps({"folder": str(folder)}, ensure_ascii=False))
                self.weights, self.storage_error = folder, False
                await self._refresh_device(force=True)
                self.plan, self.spec, self.error = None, {}, ""
                return self._status()
            if action == "deploy":
                if (not self.plan or not self.spec or args.get("ticket") != self.plan["ticket"]
                        or self.spec["expires"] < time.monotonic()):
                    raise ValueError("计划无效或已过期，请重新检查。")
                plan, spec = self.plan, self.spec
                mirror = args.get("mirror", False)
                if not isinstance(mirror, bool) or (mirror and (spec["engine"] != "strata" or plan["gb"] <= 0)):
                    raise ValueError("不支持该下载来源。")
                if spec.get("tideImport"):
                    if mirror:
                        raise ValueError("此导入计划不使用手选镜像。")
                    picked = await asyncio.to_thread(tide_compact.import_path, spec["path"])
                    if await asyncio.to_thread(tide_compact.stamp_path, picked) != spec["stamp"]:
                        raise ValueError("所选文件已变化，请重新选择。")
                    await self._queue_tide(picked, library_ref=spec.get("libraryRef"), vision_enabled=spec.get("visionEnabled", True))
                    return self._status()
                if mirror:
                    spec = {**spec, "mirror": True}
                if spec["engine"] == "llama" and "context" in args:
                    cap = hub.MODELS[spec["relocated_hf"]].capability if spec.get("relocated_hf") else await asyncio.to_thread(read_context, Path(spec["path"]))
                    requested = cap.selected(args["context"])
                    plan = {**plan, "requestedContext": requested, "context": requested or plan["recommendedContext"]}
                if spec["engine"] == "strata":
                    self._check_storage()
                if plan["gb"] * 1e9 > _space(self.weights if spec["engine"] == "strata" else self.cache):
                    raise ValueError("磁盘空间不足，未开始下载。")
                self.plan, self.spec = None, {}
                self.loading = {**{field: plan[field] for field in ("name", "engine", "context")}, "ref": spec.get("ref")}
                self._schedule(lambda: self._deploy(spec, plan), "load")
            else:
                self.plan, self.spec, self.error = None, {}, ""
                start_saved = action == "start_saved"
                if action in ("prepare", "start_saved"):
                    saved = self._saved_target(args.get("ref", ""))
                    if saved.get("tide"):
                        picked=await asyncio.to_thread(tide_compact.import_path,saved["path"]) if saved.get("path") else None
                        await self._queue_tide(picked, previous_ref=args["ref"] if saved.get("model") else None,
                                               previous_digest=saved.get("strata_digest"), library_ref=args["ref"] if not saved.get("model") else None, vision_enabled=saved.get("visionEnabled", True))
                        return self._status()
                    if saved.get("hf") and not saved.get("relocated"):
                        await self._hub_start({"model": saved["hf"]}, saved=saved)
                        return self._status()
                    if saved.get("engine") == "llama":
                        action, args = "import", {**saved, "ref": args["ref"]}
                    else:
                        action, args = "plan", {"model": saved.get("tier")}
                if action == "import":
                    await self._import(args.get("path"), args.get("backend"), args.get("requestedContext", 0), reference=args.get("ref"))
                    if start_saved and self.plan and (not self.plan["gb"] or args.get("configured")) :
                        plan, spec = self.plan, self.spec
                        self.plan, self.spec = None, {}
                        self.loading = {**{field: plan[field] for field in ("name", "engine", "context")}, "ref": spec.get("ref")}
                        self._schedule(lambda: self._deploy(spec, plan), "load")
                elif action == "plan" and args.get("model") in TIERS:
                    self.loading = {"engine": "strata", "name": f"Qwen4-35B-A3B · {args['model']}", "context": 32768}
                    self._schedule((lambda: self._strata_plan(args["model"], start=True)) if start_saved else (lambda: self._strata_plan(args["model"])), "plan")
                else:
                    raise ValueError("未知的本地模型操作。")
            return self._status()
