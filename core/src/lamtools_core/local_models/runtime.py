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

from lamtools_core.config.root import atomic_write_text
from .assets import ARCHIVES, get_archive, unpack
from .private_s2 import PRIVATE_S2_MIN_FREE_MIB
from .agent_check import verify_tools
from .device import device_snapshot, memory_snapshot, disk_media
from . import hub, hf_download, tide_compact
from .gguf_context import INT_MAX, output_budget, read_context
from .tide_service import TideDeployment
from .binding import LiveEndpoint, publish, revoke
from .job import ModelJob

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


async def discover(port: int, key: str = "") -> list[str]:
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
            result = model_ids(json.loads(body))
    if not result:
        raise ValueError("没有发现可用的对话模型，请先加载本机模型。")
    return result


async def llama_context(port: int, key: str) -> int:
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
    vram = device.get("vramFreeMiB") or 0
    for context in cap.options():
        runtime = cap.estimate(size, context)
        if not hub.memory_issue(device, runtime) and (backend == "cpu" or runtime + 1024 <= vram):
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


# (WDDM 还要给显存分配预留系统提交额度。)
MEMORY_NOTICE = "系统可用内存不足，已停止本地模型。请先关闭不用的应用，再重新启动模型。"


def low_memory(device: dict) -> bool:
    return device.get("commitFreeMiB", 2560) < 2560 or device.get("ramFreeMiB", 1280) < 1280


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
        self.check: dict | None = None
        self.checker: asyncio.Task | None = None
        self.memory_watch: asyncio.Task | None = None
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
        self.started_at = 0.0
        self.container: tempfile.TemporaryDirectory | None = None
        self.profile: tempfile.TemporaryDirectory | None = None
        self.directory: Path | None = None
        self.ready_backend = ""
        self.tide_gpu = None
        self.tide_cuda = None
        self.lock = asyncio.Lock()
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
        if item.get("engine") != "strata" and not item.get("hf"):
            return True
        location = item.get("storage", str(self.root / "models"))
        return isinstance(location, str) and Path(location) == self.weights and not self.storage_error

    def _status(self):
        registered = self._registry()
        unavailable = self.storage_error or (self.storage.exists() and not self.weights.is_dir())
        disk = {"path": str(self.weights), "free": 0 if unavailable else round(_space(self.weights) / 1e9, 1),
                "unavailable": unavailable, "media": self.media}
        busy = self.worker is not None and not self.worker.done()
        idle = self.enabled and not busy and not self.active
        return {"enabled": self.enabled, "busy": busy, "cpuOnly": self.cpu_only,
                "tideCompact": {"available": bool(self.enabled and not self.cpu_only and tide_compact.bundle_exe().is_file()
                                                  and tide_compact.supported(self.tide_gpu)),
                                "canImport": bool(self.enabled and tide_compact.bundle_exe().is_file()),
                                "context": tide_compact.CTX, "minFreeMiB": tide_compact.MIN_FREE,
                                "message": tide_compact.reason(self.tide_gpu)},
                "hub": self._hub_catalog() if idle and not unavailable else ([] if idle else None),
                "elapsedSeconds": int(time.monotonic() - self.started_at) if busy else 0,
                "device": self.device, "disk": disk, "check": self.check,
                "error": self.error, "progress": self.progress, "phase": self.phase,
                "active": self.active, "plan": self.plan, "loading": self.loading,
                "saved": [{"ref": k, "name": v.get("name"), "engine": v.get("engine"),
                           **({"hf": v["hf"]} if v.get("hf") else {})}
                          for k, v in registered.items() if self._available(v)]}

    def _schedule(self, work, phase):
        self.started_at = time.monotonic()
        self.phase, self.error, self.progress = phase, "", 0

        async def run():
            try:
                await work()
            except asyncio.CancelledError:
                await self._stop_job()
                raise
            except Exception as e:
                await self._stop_job()
                if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError):
                    self.error = str(e)
                elif isinstance(e, httpx.HTTPError):
                    self.error = "下载组件失败，请检查网络后重试。"
                elif isinstance(e, TimeoutError):
                    self.error = "引擎没有在规定时间内就绪，请重试。"
                else:
                    self.error = "本地组件启动失败，请检查磁盘、显卡驱动和模型格式后重试。"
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

    async def _watch_memory(self, job: ModelJob):
        # This must still run with Settings closed. Do not touch a replacement
        # service or connect to a stale port if the user stopped the old model.
        while self.job is job and self.active:
            await asyncio.sleep(.5)
            if low_memory(memory_snapshot()):
                async with self.lock:
                    if self.job is job and self.active:
                        await self._stop_job()
                        self.error = MEMORY_NOTICE
                return

    async def _stop_job(self):
        if self.memory_watch and self.memory_watch is not asyncio.current_task():
            self.memory_watch.cancel()
        self.memory_watch = None
        if self.checker and not self.checker.done():
            self.checker.cancel()
        self.check = None
        revoke(self.endpoint)
        self.endpoint, self.active = None, None
        if self.job:
            self.job.close()
            self.job = None
        if self.profile:
            profile, self.profile = self.profile, None
            await asyncio.to_thread(_dispose_profile, profile)
        if self.tide_cuda:
            cuda, self.tide_cuda = self.tide_cuda, None
            await asyncio.to_thread(_dispose_profile, cuda)

    async def _stop(self):
        if self.worker and not self.worker.done():
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
        await self._stop_job()
        if self.checker:
            await asyncio.gather(self.checker, return_exceptions=True)
            self.checker = None
        self.phase = self.error = ""
        self.progress = 0
        self.plan = self.loading = None
        self.spec = {}

    async def close(self):
        await self.reader.close()
        if self.dictation is not None:
            await self.dictation.close()
        async with self.lock:
            await self._stop()
            await self._clear_engine()

    async def _clear_engine(self):
        if self.container is not None:
            await asyncio.to_thread(self.container.cleanup)
        self.container = self.directory = None
        self.ready_backend = ""

    async def _engine(self, backend: str, *, cached_only: bool = False) -> Path:
        if self.ready_backend == backend and self.directory is not None:
            return self.directory
        cached = self.cache / ARCHIVES[backend][0].rsplit("/", 1)[1]
        self.phase = "verify" if cached.is_file() else "component"

        def downloading(value: int) -> None:
            self.phase, self.progress = "component", value

        archive = await get_archive(self.cache, backend, downloading, cached_only=cached_only)
        self.phase, self.progress = "verify", 0
        await self._clear_engine()
        # The portable control has many small files. Keep ephemeral extraction in
        # the OS temp area, not on the often mechanical model volume.
        container = tempfile.TemporaryDirectory(prefix="sunday-runtime-", ignore_cleanup_errors=True)
        dest = Path(container.name)
        task = asyncio.create_task(asyncio.to_thread(unpack, archive, dest, ARCHIVES[backend][1]))
        try:
            await asyncio.shield(task)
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
        self.spec = {**spec, "port": _free_port(port), "expires": time.monotonic() + 600}
        self.plan = {**public, "ticket": secrets.token_hex(16),
                     "free": round(_space(self.weights if spec["engine"] == "strata" else self.cache) / 1e9, 1),
                     "folder": str(self.weights) if spec["engine"] == "strata" else str(self.cache)}

    async def _import(self, path: str, backend: str, requested=0):
        if backend not in ("vulkan", "cpu"):
            raise ValueError("请选择 CPU 或 Vulkan。")
        file = _read_gguf(path)
        stamp = file.stat()
        cap = await asyncio.to_thread(read_context, file)
        requested = cap.selected(requested)
        recommended = _import_context(cap, stamp.st_size, self.device, backend)
        ref = "gguf-" + hashlib.sha256(os.path.normcase(str(file)).encode()).hexdigest()[:20]
        size = ARCHIVES[backend][2]
        ready = (self.cache / ARCHIVES[backend][0].split("/")[-1]).is_file()
        self._plan({"engine": "llama", "name": file.stem, "gb": 0 if ready else size / 1e9,
                    "bytes": stamp.st_size, "context": requested or recommended, "backend": backend,
                     "requestedContext": requested, **cap.public(), "kvBytesPerToken": cap.kv_bytes,
                     "recommendedContext": recommended, "warnings": []},
                   {"engine": "llama", "path": str(file), "ref": ref, "backend": backend,
                    "size": stamp.st_size, "modified": stamp.st_mtime_ns})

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

    async def _strata_plan(self, tier):
        self._check_storage()
        folder = await self._engine("strata")
        self.phase = "plan"
        await self._refresh_device()
        self._plan({}, {"engine": "strata", "tier": tier, "ref": "strata-" + tier.lower()})
        provisional, self.plan = self.plan, None
        self.job = self._strata_job(folder, self.spec, secrets.token_urlsafe(32), plan=True)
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
        finally:
            await self._stop_job()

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
            _free_port(port)
        self.plan, self.spec = None, {}
        self.loading = {"engine": "llama", "hf": key, "name": item["name"] + " · " + item["quant"],
                        "context": item["context"], "backend": item["backend"]}
        self._schedule(lambda: self._run_hub(item, mirror, port), "hf_check" if item["cached"] else "hf_download")

    async def _run_hub(self, item: dict, mirror: bool, port: int):
        key = item["id"]

        def report(phase: str, percent: int) -> None:
            self.phase, self.progress = phase, percent

        try:
            file = await hf_download.acquire(self.weights, hub.MODELS[key], mirror, report)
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
            if low_memory(memory_snapshot()):
                raise ValueError(MEMORY_NOTICE)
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
            cap = hub.MODELS[hf].capability if hf else await asyncio.to_thread(read_context, file)
            requested = cap.selected(plan.get("context") if hf else plan.get("requestedContext"))
            launch_context = requested or (0 if not cap.maximum else plan["context"])
            options = ["--reasoning", "off"] if hf and hf.startswith("q3-") else []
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
                if (is_strata or spec.get("hf")) and low_memory(memory_snapshot()):
                    raise ValueError(MEMORY_NOTICE)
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
                                actual_context = await llama_context(port, key)
                            except (httpx.HTTPError, TimeoutError):
                                await asyncio.sleep(.35)
                                continue
                        break
                if code == 0 and is_strata and not job.owns(port):
                    raise ValueError("Strata 未在 Sunday 管理的端口上就绪。")
                await asyncio.sleep(.35 if not is_strata else 1)

        model = items[0] if is_strata else spec["ref"]
        public = {"engine": spec["engine"], "model": model, "port": port, "name": plan["name"],
                  "ref": spec["ref"], "context": actual_context}
        if not is_strata:
            public.update(**cap.public(), maxOutputTokens=output_budget(actual_context),
                          requestedContext=plan.get("requestedContext", 0), backend=spec["backend"])
        if spec.get("hf"):
            public.update(hf=spec["hf"], backend=spec["backend"], temperature=plan["temperature"],
                          threads=spec["threads"])
        registered = self._registry()
        registered[spec["ref"]] = {**{k: v for k, v in spec.items() if k not in ("expires", "modified", "size", "mirror")}, **public}
        if is_strata:
            registered[spec["ref"]]["storage"] = str(self.weights)
        atomic_write_text(self.file, json.dumps(registered, ensure_ascii=False))
        self.active = public
        self.endpoint = LiveEndpoint(spec["engine"], spec["ref"], f"http://127.0.0.1:{port}/v1",
                                     model, key, lambda: job.owns(port),
                                     context_window=0 if is_strata else actual_context,
                                     output_budget=public.get("maxOutputTokens", 0))
        publish(self.endpoint)
        if is_strata or spec.get("hf"):
            self.memory_watch = asyncio.create_task(self._watch_memory(job))

    async def _refresh_device(self, *, force: bool = False):
        active = self.active is not None
        if self.enabled and (force or self.measured_active != active or time.monotonic() - self.read_at > 30):
            self.device = await asyncio.to_thread(device_snapshot)
            self.tide_gpu = (await asyncio.to_thread(tide_compact.gpu_snapshot)
                             if tide_compact.bundle_exe().is_file() else None)
            self.media = await asyncio.to_thread(disk_media, self.weights)
            self.read_at = time.monotonic()
            self.measured_active = active

    async def action(self, args: dict) -> dict:
        action = args.get("action")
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
            items = await discover(args.get("port"))
            return {**self._status(), "items": items}
        async with self.lock:
            if action == "status":
                if self.endpoint and not self.endpoint.owned():
                    await self._stop_job()
                    self.error = "本地服务已停止，请重新启动。"
                await self._refresh_device()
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
            if self.active or (self.worker and not self.worker.done()):
                raise ValueError("请先停止当前本地任务。")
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
                if set(args) - ({"action","path"} if action=="tide_import" else {"action"}) or (action=="tide_import" and not args.get("path")):
                    raise ValueError("请选择支持的本机模型。")
                picked = await asyncio.to_thread(tide_compact.import_path,args["path"]) if action=="tide_import" else None
                if picked is None:
                    await self._queue_tide()
                else:
                    await self._plan_tide_import(picked)
                return self._status()
            if action == "storage":
                folder = _local_folder(args.get("path"))
                atomic_write_text(self.storage, json.dumps({"folder": str(folder)}, ensure_ascii=False))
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
                    if tide_compact._stamp(picked.stat()) != spec["stamp"]:
                        raise ValueError("所选文件已变化，请重新选择。")
                    await self._queue_tide(picked)
                    return self._status()
                if mirror:
                    spec = {**spec, "mirror": True}
                if spec["engine"] == "llama" and "context" in args:
                    cap = await asyncio.to_thread(read_context, Path(spec["path"]))
                    requested = cap.selected(args["context"])
                    plan = {**plan, "requestedContext": requested, "context": requested or plan["recommendedContext"]}
                if spec["engine"] == "strata":
                    self._check_storage()
                if plan["gb"] * 1e9 > _space(self.weights if spec["engine"] == "strata" else self.cache):
                    raise ValueError("磁盘空间不足，未开始下载。")
                self.plan, self.spec = None, {}
                self.loading = {field: plan[field] for field in ("name", "engine", "context")}
                self._schedule(lambda: self._deploy(spec, plan), "load")
            else:
                self.plan, self.spec, self.error = None, {}, ""
                if action == "prepare":
                    saved = self._registry().get(args.get("ref", ""))
                    if not saved or not self._available(saved):
                        raise ValueError("模型记录不存在。")
                    if saved.get("tide"):
                        picked=await asyncio.to_thread(tide_compact.import_path,saved["path"]) if saved.get("path") else None
                        await self._queue_tide(picked, previous_ref=args["ref"],
                                               previous_digest=saved.get("strata_digest"))
                        return self._status()
                    if saved.get("hf"):
                        await self._hub_start({"model": saved["hf"]}, saved=saved)
                        return self._status()
                    if saved.get("engine") == "llama":
                        action, args = "import", saved
                    else:
                        action, args = "plan", {"model": saved.get("tier")}
                if action == "import":
                    await self._import(args.get("path"), args.get("backend"), args.get("requestedContext", 0))
                elif action == "plan" and args.get("model") in TIERS:
                    self.loading = {"engine": "strata", "name": f"Qwen4-35B-A3B · {args['model']}", "context": 32768}
                    self._schedule(lambda: self._strata_plan(args["model"]), "plan")
                else:
                    raise ValueError("未知的本地模型操作。")
            return self._status()
