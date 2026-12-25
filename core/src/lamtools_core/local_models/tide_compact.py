"""Tide Compact v1: a small, pinned Windows/NVIDIA release of the Strata-derived engine."""
# (只追加经过校验的可选引擎；不替换现有引擎、配置或会话。)
from __future__ import annotations

import asyncio
import ctypes
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from collections.abc import Mapping
import re
import shutil
import struct
import sys
import tarfile
import tempfile

from . import hf_download
from .assets import get_archive
from .file_verification import open_verification_read, FileStamp, Verification, stamp_path, unchanged, verify_file
from .hub import Model, destination

FAMILY = "qwen4-35b-a3b"
REF = "tide-compact-v1"
MODEL_ID = "sunday-tide-compact"
NAME = "Qwen4-35B-A3B · Compact v3"
CTX = 262144
REPO = "strata-engine/Qwen4-35B-A3B-Strata"
REV = "7075570aadec5c33168c9295521d032bc2b83c48"
# Official ModelScope tree with the same six byte-identical pinned payloads.
MODELSCOPE_REV = "8014efb170c7a986101e11add614d17d8fc28ac2"
BIN = "tide.exe"
WORKER_SHA = "f6eec05ea383b5f844e914e88e4828f887c085015b4859f615d3555e2c83610d"
ENGINE_SHA = "832fe5909c7da3be23bc439d02599d3cf2078050a2ea35cc9d53130b3cea49ec"
SUPPORT_ARCH = (8, 9)
MIN_DRIVER = (580, 65)
MIN_TOTAL = 11776
MIN_FREE = 8600
MIN_RAM = 13600
MIN_COMMIT = 15600
PREPARE_BYTES = 7_000_000_000
VISION_MMPROJ_SIZE = 902_821_984
VISION_MMPROJ_SHA = "173c8a94123f999b01040b25e2826265407b40fa36f8b8fff67dd7e8926f6400"
VISION_EXE_SHA = "d268ba43633c6f8c9708e567f55c85fcc70caa32d7424d91bcee701b030be27d"
VISION_EXE_SIZE = 1_271_808
VISION_PROJECTOR = "mmproj-Qwen4-35B-A3B-Vision.gguf"
VISION_TOKENS = 288

def _model(file, size, sha):
    return Model(NAME, "chat", "Compact-v3", 0, 100, REPO, file, REV, size, sha)

MODEL = _model("Qwen4-35B-A3B-Compact-v3.strata", 15_262_613_504,
               "8719b8a8062958b26345759020c6f72317ef1a1acd83df2387ca032cf226cbf7")
PLE = _model("Qwen4-35B-A3B-PLE-Q4.gguf", 11_520_226_288,
             "2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60")
# Pinned by Strata Control 0.1.79's qwen4_family.py; projector is generated
# locally via the converter in that same verified archive.
VISION_SOURCE = _model("Qwen4-35B-A3B-Vision.strata", 893_190_144,
                       "950cf1924f70cc7022d77a8608e2530441c877c4668095571392ded39f2005b0")
TOKENIZER = tuple(_model("tokenizer/" + file, size, sha) for file,size,sha in (
    ("tokenizer.json",13_305_274,"acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e"),
    ("tokenizer_config.json",8_645,"316eca8075beddb07a7b31357de252d0a208b9e550d44ec723459e46c8dafda9"),
    ("chat_template.jinja",11_897,"33d8fe1cbc49b3320af4afe54b00b9cb14dbf26745e2284fa601bbf46eb958e0"),
    ("generation_config.json",201,"fd7aeda4b1c5c23c80381ab32a06bde66a1da9a0266a3ae75eff7395c83a09fc"),
))
DLLS = {
    "cublas64_13.dll": (51_776_624,"b5846446f2a151ca24b74b8113d4ca32c52105ad89d4c2f1bc56a4ccffa9ea61"),
    "cublasLt64_13.dll": (478_140_016,"680561bdc5d8a8c921e9ae974e6b60a6608c9d9fca8c0fd125e9da08c5c33ff1"),
}
COMPONENT = "0.1.79-windows-x86_64-cuda-cuda13"


@dataclass(frozen=True)
class Gpu:
    major: int
    minor: int
    total: int
    free: int
    driver: str


def gpu_snapshot() -> Gpu | None:
    if sys.platform != "win32":return None
    class Memory(ctypes.Structure):
        _fields_ = [(s, ctypes.c_uint64) for s in ("total","free","used")]
    try:
        dll = ctypes.WinDLL(str(Path(os.environ["SystemRoot"]) / "System32" / "nvml.dll"))
        def call(name,*args):
            if getattr(dll,"nvml"+name)(*args):raise ValueError(name)
        call("Init_v2")
        try:
            # v1 selects GPU 0 and only ships one Ada code target. Do not guess
            # CUDA/NVML numbering when a machine has mixed NVIDIA devices.
            count=ctypes.c_uint()
            call("DeviceGetCount_v2",ctypes.byref(count))
            if count.value!=1:return None
            card=ctypes.c_void_p(); major=ctypes.c_int(); minor=ctypes.c_int()
            mem=Memory(); driver=ctypes.create_string_buffer(80)
            call("DeviceGetHandleByIndex_v2",0,ctypes.byref(card))
            call("DeviceGetCudaComputeCapability",card,ctypes.byref(major),ctypes.byref(minor))
            call("DeviceGetMemoryInfo",card,ctypes.byref(mem))
            call("SystemGetDriverVersion",driver,len(driver))
            return Gpu(major.value,minor.value,mem.total>>20,mem.free>>20,driver.value.decode("ascii"))
        finally:call("Shutdown")
    except (OSError,AttributeError,KeyError,ValueError,UnicodeError):
        return None


def engine_supported(gpu: Gpu | None) -> bool:
    if not gpu or (gpu.major, gpu.minor) != SUPPORT_ARCH:
        return False
    driver = re.match(r"^(\d+)\.(\d+)", gpu.driver)
    return bool(driver and tuple(map(int,driver.groups())) >= MIN_DRIVER)


def supported(gpu: Gpu | None) -> bool:
    return bool(engine_supported(gpu) and gpu and gpu.total >= MIN_TOTAL)


def reason(gpu: Gpu | None, *, imported: bool = False) -> str:
    if not engine_supported(gpu):
        return "此 Tide 引擎需要 NVIDIA Ada 显卡和 580.65 或更新的驱动。"
    if imported:
        return ""  # Stock VRAM estimates do not determine native compatibility.
    if not supported(gpu):
        return "官方一键配置建议使用 12 GB 级 NVIDIA Ada 显卡。仍可选择本机 .strata 文件。"
    if gpu.free<MIN_FREE:return "当前可用显存不足 8.4 GiB。请关闭占用显卡的应用后重试。"
    return ""


def bundle_exe() -> Path:
    if getattr(sys,"frozen",False):
        return Path(sys.executable).resolve().parent / "tide-compact" / BIN
    # Only source-based verification can supply an independent staging directory.
    dev=os.environ.get("SUNDAY_TIDE_BUNDLE_TEST_DIR")
    return (Path(dev) if dev else Path(__file__).parent / "_not_packaged") / BIN


def hash_file(path: Path) -> str:
    with open_verification_read(path) as f:return hashlib.file_digest(f,"sha256").hexdigest()


def worker_script() -> Path:
    p=bundle_exe().with_name("tide_worker.py") if getattr(sys,"frozen",False) else Path(__file__).with_name("tide_worker.py")
    if not p.is_file() or p.is_symlink() or hash_file(p)!=WORKER_SHA:
        raise ValueError("Tide 运行脚本校验未通过。请重新安装 Sunday。")
    return p


def bundle_check() -> Path:
    f=bundle_exe()
    if not f.is_file() or f.is_symlink() or hash_file(f)!=ENGINE_SHA:
        raise ValueError("Tide 运行组件校验未通过。请重新安装 Sunday。")
    return f


def _local_pack_path(value: str) -> Path:
    if not isinstance(value, str) or value.startswith(("\\\\", "//")) or "\0" in value:
        raise ValueError("请输入本机 .strata 文件路径。")
    f = Path(value)
    if not f.is_absolute() or ".." in f.parts or f.suffix.lower() != ".strata" or any(":" in p for p in f.parts[1:]):
        raise ValueError("请选择本机的 .strata 模型文件。")
    try:
        if f.resolve(strict=True) != f or not f.is_file():
            raise ValueError("请选择磁盘上的原始 .strata 文件。")
        if os.name == "nt":
            drive = ctypes.WinDLL("kernel32").GetDriveTypeW
            drive.argtypes = [ctypes.c_wchar_p]; drive.restype = ctypes.c_uint
            if drive(f.anchor) not in (2, 3):
                raise ValueError("请使用本机磁盘上的模型文件。")
    except (OSError, RuntimeError) as exc:
        raise ValueError("无法读取所选模型文件。") from exc
    return f


def _strata_header(header: bytes, size: int) -> None:
    """Cheap compatibility sanity check; the installed converter validates tensors."""
    if len(header) < 32 or header[:8] != b"STRATA\x00\x01":
        raise ValueError("所选文件不是 Tide 可识别的 .strata 模型。")
    nsec = struct.unpack_from("<H", header, 14)[0]
    # Match the pinned Qwen4 reader: old table starts at 0x10, current at 0x20.
    table = 0x20 if struct.unpack_from("<Q", header, 0x10)[0] < 4096 else 0x10
    if nsec < 5 or table + nsec * 64 > len(header):
        raise ValueError(".strata 分区表不完整，文件可能还没下载完。")
    for i in range(nsec):
        entry = table + i * 64
        offset, length = struct.unpack_from("<QQ", header, entry)
        sid = struct.unpack_from("<I", header, entry + 48)[0]
        if (sid != i or offset > size or length > size - offset
                or (length > 0 and offset < table + nsec * 64)
                or (i in (0, 1, 3, 4) and not length)):
            raise ValueError(".strata 分区数据不完整或格式不受支持。")


def import_path(value: str) -> Path:
    f = _local_pack_path(value)
    try:
        with f.open("rb") as stream:
            _strata_header(stream.read(4096), os.fstat(stream.fileno()).st_size)
    except OSError as exc:
        raise ValueError("无法读取所选模型文件。") from exc
    return f


def tide_model_id(value: object) -> bool:
    return isinstance(value, str) and (value == MODEL_ID or
        re.fullmatch(re.escape(MODEL_ID) + r"-[0-9a-f]{32}", value) is not None)


@dataclass(frozen=True)
class ImportedPack:
    path: Path
    digest: str
    stamp: FileStamp

    @property
    def is_official(self) -> bool:
        return self.digest == MODEL.digest

    @property
    def name(self) -> str:
        return NAME if self.is_official else self.path.stem

    @property
    def ref(self) -> str:
        return REF if self.is_official else f"{REF}-sha256-{self.digest[:32]}"

    @property
    def model_id(self) -> str:
        return MODEL_ID if self.is_official else f"{MODEL_ID}-{self.digest[:32]}"

    def check_unchanged(self) -> None:
        unchanged(self.path, self.stamp)


async def identify_import(path: Path, progress, *, verification: Verification | None = None) -> ImportedPack:
    """Content identity (not publisher trust). Never compare custom packs to the official pin."""
    if verification is None:
        verification = Verification()
    try:
        digest, stamp = await verify_file(path, progress, verification=verification, header=_strata_header)
    except OSError as exc:
        raise ValueError("无法读取所选模型文件。") from exc
    return ImportedPack(path, digest, stamp)


def matches(f: Path, m: Model, *, read_full=False) -> bool:
    try:
        return (not f.is_symlink() and f.is_file() and f.stat().st_size==m.size
                and (not read_full or hash_file(f)==m.digest))
    except OSError:
        return False


def candidates(weights: Path, picked: Path | None = None,
               companion_roots: tuple[Path, ...] = ()) -> dict[str, list[Path]]:
    """Prefer existing selected/managed storage; only the imported main is unpinned."""
    old = weights / "models" / FAMILY
    alternate = old / "Qwen4-35B-A3B-Compact.strata"
    models = (PLE, *TOKENIZER) if picked is not None else (MODEL, PLE, *TOKENIZER)
    paths = {m.filename: [old / m.filename, destination(weights / REF, m)] for m in models}
    if picked is None:
        paths[MODEL.filename].insert(0, alternate)
    else:
        for model in models:
            paths[model.filename] += [picked.parent / model.filename]
            for root in companion_roots:
                if root != weights:
                    paths[model.filename] += [root / "models" / FAMILY / model.filename,
                                              destination(root / REF, model)]
    return paths


def missing_bytes(paths: dict[str, list[Path]]) -> int:
    return sum(m.size for m in (MODEL, PLE, *TOKENIZER)
               if m.filename in paths and not any(matches(f, m) for f in paths[m.filename]))


def dependency_plan(paths: dict[str, list[Path]], picked: Path | None = None) -> list[dict]:
    models = (PLE, *TOKENIZER) if picked is not None else (MODEL, PLE, *TOKENIZER)
    rows = [{"name": m.filename, "bytes": m.size,
             "state": "present" if any(matches(f, m) for f in paths[m.filename]) else "missing"}
            for m in models]
    if picked is not None:
        rows.insert(0, {"name": picked.name, "bytes": picked.stat().st_size, "state": "imported"})
    return rows


async def acquire_models(weights: Path, picked: Path | None, progress, *,
                         companion_roots: tuple[Path, ...] = (),
                         verification: Verification | None = None, manager=None,
                         on_task=None, on_asset=None) -> tuple[Path, Path, list[Path]]:
    persistent = verification is not None
    if verification is None:
        verification = Verification()
    paths = candidates(weights, picked, companion_roots)
    models = (PLE, *TOKENIZER) if picked is not None else (MODEL, PLE, *TOKENIZER)
    result = [picked] if picked is not None else []
    mirror: bool | None = None
    modelscope_revision: str | None = None
    for m in models:
        existing = None
        for file in dict.fromkeys(paths[m.filename]):
            if not matches(file, m):
                continue
            # Keep the official automatic-download verification behavior.
            # A custom pack can have unrelated companion files alongside it;
            # prefer a content-verified matching cache rather than the name.
            try:
                await verify_file(file, progress, verification=verification, pin=m)
            except (OSError, ValueError):
                if picked is None:
                    raise
                continue
            existing = file
            break
        if existing is not None:
            result.append(existing)
            if on_asset is not None:
                on_asset(m.filename, "verified")
        else:
            if on_asset is not None:
                on_asset(m.filename, "missing")
            # Do not fetch or hash an already rejected managed destination a
            # second time; the existing downloader intentionally does not overwrite it.
            if destination(weights / REF, m).exists():
                raise ValueError("模型校验失败。请检查文件或更换模型目录，未覆盖已有文件。")
            if mirror is None:
                # Cold deployment uses the same digest-aware source probe as the
                # HF catalogue. Do not route through a mirror when the official
                # pinned asset is reachable, or adopt an unverified mirror.
                progress("source_probe", 0)
                sources = hf_download.Sources()
                official = await sources.status(False, m)
                if official != "offline":
                    mirror = False
                elif await hf_download.probe_modelscope(m, MODELSCOPE_REV):
                    # The alternate official publisher tree has the same byte
                    # count and SHA pin; it has its own immutable revision.
                    mirror = False
                    modelscope_revision = MODELSCOPE_REV
                else:
                    mirror_status = await sources.status(True, m)
                    mirror = mirror_status in ("online", "limited", "offline")
                # A metadata throttle is already a request to cool down; do not
                # immediately start a weight GET to the same source.
                delay = sources.wait(mirror)
                if delay:
                    await asyncio.sleep(delay)
            options = {"wait_on_limit": True}
            if modelscope_revision is not None:
                options["modelscope_revision"] = modelscope_revision
            if persistent:
                options["verification"] = verification
            if manager is not None:
                options.update(manager=manager,on_task=on_task)
            result.append(await hf_download.acquire(weights / REF, m, mirror, progress, **options))
            if on_asset is not None:
                on_asset(m.filename, "downloaded")
    return result[0],result[1],result[2:]


def old_cuda(root: Path) -> Path:
    return root/"components"/"shapes"/"q4_lite"/"engine"/COMPONENT


def pinned_cuda_folder(folder: Path, *, full=False) -> bool:
    try:
        return folder.resolve()==folder and all(
            not (p:=folder/n).is_symlink() and p.is_file() and p.stat().st_size==s and (not full or hash_file(p)==h)
            for n,(s,h) in DLLS.items())
    except OSError:
        return False


def _take_dlls(archive: Path, folder: Path, need_vision=False) -> None:
    # Do not extract executable paths or trust a tar member's destination.
    # The seekable gzip reader avoids the stream-mode decoder getting stuck
    # mid-member on the pinned Windows CUDA archive. Read only pinned DLLs.
    pins = {**DLLS, **({"strata-vision.exe": (VISION_EXE_SIZE, VISION_EXE_SHA)} if need_vision else {})}
    with tarfile.open(archive,"r:gz") as tar:
        used=set()
        for part in tar:
            name=part.name.split("/")[-1]
            if name not in pins:continue
            size,digest=pins[name]
            if name in used or not part.isfile() or part.size!=size:raise ValueError("CUDA 组件不完整。")
            with tar.extractfile(part) as src, (folder/name).open("xb") as dst:
                shutil.copyfileobj(src,dst,1024*1024)
            if hash_file(folder/name)!=digest:raise ValueError("CUDA 组件校验未通过。")
            used.add(name)
            if used==pins.keys():break
        if used!=pins.keys():raise ValueError("CUDA 组件缺少必要文件。")


async def get_cuda(root: Path, cache: Path, progress, *, transfer=None, manager=None, on_task=None, need_vision=False):
    source=old_cuda(root)
    if await asyncio.to_thread(pinned_cuda_folder,source,full=True) and (
        not need_vision or await asyncio.to_thread(verified_vision_exe, source / "strata-vision.exe")):
        return source,None
    archive=await get_archive(cache,"tide_cuda",lambda pct:progress("engine",pct), transfer=transfer,
                              manager=manager, on_task=on_task)
    temp=tempfile.TemporaryDirectory(dir=cache,prefix="tide-cuda-",ignore_cleanup_errors=True)
    folder=Path(temp.name).resolve()
    task=asyncio.create_task(asyncio.to_thread(_take_dlls,archive,folder,*([True] if need_vision else [])))
    try:
        await asyncio.shield(task)
        return folder,temp
    except BaseException:
        await asyncio.gather(task,return_exceptions=True)
        await asyncio.to_thread(temp.cleanup)
        raise


def prepared_folder(weights: Path, main: Path, imported: ImportedPack | None = None) -> Path:
    provider = hashlib.sha256(os.path.normcase(str(main)).encode("utf-8")).hexdigest()[:24]
    root = weights / REF / "prepared"
    # GGUF metadata/native pack embed the absolute source file path, not just
    # content. A move preserves the deployed model ID but prepares a new view.
    if imported is not None and not imported.is_official:
        return root / "import" / imported.digest / provider
    return root / provider


# user:你加油，我希望我一觉醒来能在 constant 上用上 tide x Interact x tts x stt+(当前仅为显式指定本机资产的托管视觉接入，不下载或修改其他用户的部署。)
@dataclass(frozen=True)
class VisionAssets:
    exe: Path
    mmproj: Path


def _vision_file(value: str, suffix: str) -> Path:
    if not isinstance(value,str) or value.startswith(("\\\\","//")) or "\0" in value:
        raise ValueError("Tide 视觉只使用本机文件。")
    f=Path(value)
    if not f.is_absolute() or f.suffix.lower()!=suffix or ".." in f.parts or any(":" in p for p in f.parts[1:]):
        raise ValueError("请选择 Tide 视觉组件和权重的本机绝对路径。")
    try:
        if f.resolve(strict=True)!=f or not f.is_file():
            raise ValueError("Tide 视觉文件不可用。")
        if os.name=="nt":
            drive=ctypes.WinDLL("kernel32").GetDriveTypeW
            drive.argtypes=[ctypes.c_wchar_p];drive.restype=ctypes.c_uint
            if drive(f.anchor) not in (2,3):raise ValueError("Tide 视觉只使用本机磁盘。")
    except (OSError,RuntimeError) as exc:
        raise ValueError("Tide 视觉文件不可读。") from exc
    return f


def vision_from_env(env: Mapping[str,str]) -> VisionAssets | None:
    exe,mmproj=env.get("SUNDAY_TIDE_VISION_EXE",""),env.get("SUNDAY_TIDE_VISION_MMPROJ","")
    if not exe and not mmproj:return None
    if not exe or not mmproj:raise ValueError("请同时指定 Tide 视觉组件和 mmproj 权重。")
    reader,weights=_vision_file(exe,".exe"),_vision_file(mmproj,".gguf")
    if reader.name.lower()!="strata-vision.exe" or weights.stat().st_size!=VISION_MMPROJ_SIZE:
        raise ValueError("不是此版本支持的 Qwen4 Tide 视觉资产。")
    return VisionAssets(reader,weights)


def configured_vision(root: Path, env: Mapping[str, str]) -> VisionAssets | None:
    # user:也需要你也自己配置
    # A Constant install may name its existing pinned local assets once, rather
    # than requiring a special launcher or setting account-wide environment variables.
    if env.get("SUNDAY_TIDE_VISION_EXE") or env.get("SUNDAY_TIDE_VISION_MMPROJ"):
        return vision_from_env(env)
    config = root / "tide-vision.json"
    if not config.exists():
        return None
    try:
        if config.is_symlink() or not config.is_file() or config.stat().st_size > 8192:
            raise ValueError("invalid configuration file")
        data = json.loads(config.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or set(data) != {"exe", "mmproj"}
                or not all(isinstance(value, str) and value for value in data.values())):
            raise ValueError("invalid configuration fields")
    except (ValueError, OSError) as error:
        raise ValueError("本机 Tide 视觉配置不可读，请重新配置视觉文件。") from error
    # The same pinned executable, model size and worker hashes remain mandatory
    # for both environment overrides and per-install configuration.
    return vision_from_env({
        "SUNDAY_TIDE_VISION_EXE": data["exe"],
        "SUNDAY_TIDE_VISION_MMPROJ": data["mmproj"],
    })

def verified_vision_exe(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.stat().st_size == VISION_EXE_SIZE and hash_file(path) == VISION_EXE_SHA
    except OSError:
        return False


def vision_projector(weights: Path) -> Path:
    return weights / REF / "vision" / VISION_PROJECTOR


def vision_sources(weights: Path, picked: Path | None) -> list[Path]:
    paths = [weights / "models" / FAMILY / VISION_SOURCE.filename,
             destination(weights / REF, VISION_SOURCE)]
    if picked is not None:
        paths.append(picked.parent / VISION_SOURCE.filename)
    return paths


def vision_dependency_plan(root: Path, weights: Path, picked: Path | None, env: Mapping[str, str]) -> list[dict]:
    configured = configured_vision(root, env)
    projector = configured.mmproj if configured else vision_projector(weights)
    try:
        ready = projector.is_file() and not projector.is_symlink() and projector.stat().st_size == VISION_MMPROJ_SIZE
    except OSError:
        ready = False
    if ready:
        return [{"name": VISION_PROJECTOR, "bytes": VISION_MMPROJ_SIZE, "state": "present"}]
    return [{"name": VISION_SOURCE.filename, "bytes": VISION_SOURCE.size,
             "state": "present" if any(matches(p,VISION_SOURCE) for p in vision_sources(weights,picked)) else "missing"}]


async def acquire_vision_source(weights: Path, picked: Path | None, progress, *, verification: Verification, manager=None, on_task=None) -> Path:
    m = VISION_SOURCE
    for path in vision_sources(weights,picked):
        if not matches(path,m):
            continue
        try:
            await verify_file(path,progress,verification=verification,pin=m)
            return path
        except (OSError,ValueError):
            continue
    if destination(weights / REF,m).exists():
        raise ValueError("视觉权重文件校验失败，请重新获取；未覆盖原文件。")
    sources = hf_download.Sources()
    progress("source_probe", 0)
    official = await sources.status(False,m)
    options = {"wait_on_limit": True, "verification": verification, "manager": manager, "on_task": on_task}
    mirror = False
    if official == "offline":
        if await hf_download.probe_modelscope(m, MODELSCOPE_REV):
            options["modelscope_revision"] = MODELSCOPE_REV
        else:
            await sources.status(True,m)
            mirror = True
    if delay := sources.wait(mirror):
        await asyncio.sleep(delay)
    return await hf_download.acquire(weights / REF,m,mirror,progress,**options)


def launch_profile(exe: Path, dlls: Path, trunk: Path, pack: Path, profile: Path, ple: Path, cwd: Path, port: int,
                   *, vision: VisionAssets | None = None, model_id: str = MODEL_ID,
                   small_gpu: bool = False) -> dict:
    # (以留出显存为前提开放上下文上限，KV 分块增长，GPU 驻留窗口单独限制。)
    result = dict(exe=str(exe),cwd=str(cwd),tokenizer=str(pack/"tokenizer"),model_name=model_id,port=port,
                args=["--pack",str(pack),"--native",str(trunk),"--native-dense-gguf",str(trunk),"--ple-gguf",str(ple),
                      "--expert-profile",str(profile),"--expert-cache","auto","--prefill","512" if small_gpu else "1024",
                      "--max-context",str(CTX),"--kv","int8","--kv-grow","--kv-resident","8192" if small_gpu else "16384",
                      "--vram-reserve-mib","2560","--mmap-experts","--ple-io","direct","--spec","2",
                      "--suffix-draft","0","--lookup-max-t","0"],
                arch="qwen4exp_q4_lite",lib_dirs=[str(dlls)],drafting="off",effort="off",thinking="off",mtp=False,
                qwen4_mtp_mode="off",env={"STRATA_PREFILL_CPU_SHARE":"auto","STRATA_RAM_KEEP_GIB":"8",
                                          "STRATA_ARENA_RAM_WAIT_S":"0","TIDE_AVX2":"1","TIDE_HARBOR_MIB":"0"})
    if vision is not None:
        result["args"].append("--vision")
        result["vision"]=dict(exe=str(vision.exe),mmproj=str(vision.mmproj),model=str(trunk),
                              gpu=True,max_tokens=VISION_TOKENS)
    return result
