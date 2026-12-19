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
import sys
import tarfile
import tempfile

from . import hf_download
from .assets import get_archive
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
WORKER_SHA = "47c3dd6eff8eb0e8cc1f0762baa138305f878cb11648185908a37ced9acb1821"
ENGINE_SHA = "832fe5909c7da3be23bc439d02599d3cf2078050a2ea35cc9d53130b3cea49ec"
SUPPORT_ARCH = (8, 9)
MIN_DRIVER = (580, 65)
MIN_TOTAL = 11776
MIN_FREE = 8600
MIN_RAM = 13600
MIN_COMMIT = 15600
PREPARE_BYTES = 7_000_000_000
VISION_MMPROJ_SIZE = 902_821_984
VISION_TOKENS = 288

def _model(file, size, sha):
    return Model(NAME, "chat", "Compact-v3", 0, 100, REPO, file, REV, size, sha)

MODEL = _model("Qwen4-35B-A3B-Compact-v3.strata", 15_262_613_504,
               "8719b8a8062958b26345759020c6f72317ef1a1acd83df2387ca032cf226cbf7")
PLE = _model("Qwen4-35B-A3B-PLE-Q4.gguf", 11_520_226_288,
             "2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60")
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


def supported(gpu: Gpu | None) -> bool:
    if not gpu or (gpu.major,gpu.minor)!=SUPPORT_ARCH or gpu.total<MIN_TOTAL:return False
    driver=re.match(r"^(\d+)\.(\d+)",gpu.driver)
    return bool(driver and tuple(map(int,driver.groups()))>=MIN_DRIVER)


def reason(gpu: Gpu | None) -> str:
    if gpu is None or not supported(gpu):
        return "Tide 初版只在 Windows x64、NVIDIA Ada 显卡（12 GB 级别）开放，需要新版 NVIDIA 驱动。"
    if gpu.free<MIN_FREE:return "当前可用显存不足 8.4 GiB。请关闭占用显卡的应用后重试。"
    return ""


def bundle_exe() -> Path:
    if getattr(sys,"frozen",False):
        return Path(sys.executable).resolve().parent / "tide-compact" / BIN
    # Only source-based verification can supply an independent staging directory.
    dev=os.environ.get("SUNDAY_TIDE_BUNDLE_TEST_DIR")
    return (Path(dev) if dev else Path(__file__).parent / "_not_packaged") / BIN


def hash_file(path: Path) -> str:
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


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


def import_path(value: str) -> Path:
    if not isinstance(value,str) or value.startswith(("\\\\","//")) or "\0" in value:
        raise ValueError("请拖入本机的 Compact v3 文件。")
    f=Path(value)
    if not f.is_absolute() or ".." in f.parts or f.suffix.lower()!=".strata" or any(":" in p for p in f.parts[1:]):
        raise ValueError("请选择 Compact v3 的 .strata 主文件。")
    try:
        if f.resolve(strict=True)!=f or not f.is_file() or f.stat().st_size!=MODEL.size:
            raise ValueError("不是此版本支持的 Compact v3 文件。")
        if os.name=="nt":
            drive=ctypes.WinDLL("kernel32").GetDriveTypeW
            drive.argtypes=[ctypes.c_wchar_p];drive.restype=ctypes.c_uint
            if drive(f.anchor) not in (2,3):raise ValueError("请使用本机磁盘上的模型文件。")
        with f.open("rb") as s:
            if s.read(8)!=b"STRATA\x00\x01":raise ValueError("文件不是有效的 .strata 模型。")
    except (OSError,RuntimeError) as exc:
        raise ValueError("无法读取该模型文件。") from exc
    return f


def matches(f: Path, m: Model, *, read_full=False) -> bool:
    try:
        return (not f.is_symlink() and f.is_file() and f.stat().st_size==m.size
                and (not read_full or hash_file(f)==m.digest))
    except OSError:
        return False


def candidates(weights: Path, picked: Path | None = None) -> dict[str,list[Path]]:
    """Reuse known existing upstream storage before considering any new download."""
    old=weights / "models" / FAMILY
    alternate=old / "Qwen4-35B-A3B-Compact.strata"
    c={m.filename:[old/m.filename,destination(weights/REF,m)] for m in (MODEL,PLE,*TOKENIZER)}
    if picked is not None:c[MODEL.filename].insert(0,import_path(str(picked)))
    c[MODEL.filename].insert(1 if picked else 0,alternate)
    return c


def missing_bytes(paths: dict[str,list[Path]]) -> int:
    return sum(m.size for m in (MODEL,PLE,*TOKENIZER) if not any(matches(f,m) for f in paths[m.filename]))


async def acquire_models(weights: Path, picked: Path | None, progress) -> tuple[Path,Path,list[Path]]:
    paths=candidates(weights,picked)
    result=[]
    mirror: bool | None = None
    modelscope_revision: str | None = None
    for m in (MODEL,PLE,*TOKENIZER):
        existing=next((f for f in paths[m.filename] if matches(f,m)),None)
        if existing:
            await hf_download._check(existing,m,progress)
            if not matches(existing,m):raise ValueError("模型文件校验后发生变化，请重试。")
            result.append(existing)
        else:
            if mirror is None:
                # Cold deployment uses the same digest-aware source probe as the
                # HF catalogue. Do not route through a mirror when the official
                # pinned asset is reachable, or adopt an unverified mirror.
                progress("hf_check", 0)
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
            if modelscope_revision is not None:
                result.append(await hf_download.acquire(weights/REF, m, False, progress, wait_on_limit=True,
                                                         modelscope_revision=modelscope_revision))
            else:
                result.append(await hf_download.acquire(weights/REF, m, mirror, progress, wait_on_limit=True))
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


def _take_dlls(archive: Path, folder: Path) -> None:
    # Do not extract executable paths or trust a tar member's destination.
    # The seekable gzip reader avoids the stream-mode decoder getting stuck
    # mid-member on the pinned Windows CUDA archive. Read only pinned DLLs.
    with tarfile.open(archive,"r:gz") as tar:
        used=set()
        for part in tar:
            name=part.name.split("/")[-1]
            if name not in DLLS:continue
            size,digest=DLLS[name]
            if name in used or not part.isfile() or part.size!=size:raise ValueError("CUDA 组件不完整。")
            with tar.extractfile(part) as src, (folder/name).open("xb") as dst:
                shutil.copyfileobj(src,dst,1024*1024)
            if hash_file(folder/name)!=digest:raise ValueError("CUDA 组件校验未通过。")
            used.add(name)
            if used==DLLS.keys():break
        if used!=DLLS.keys():raise ValueError("CUDA 组件缺少必要文件。")


async def get_cuda(root: Path, cache: Path, progress):
    source=old_cuda(root)
    if await asyncio.to_thread(pinned_cuda_folder,source,full=True):
        return source,None
    archive=await get_archive(cache,"tide_cuda",lambda pct:progress("engine",pct))
    temp=tempfile.TemporaryDirectory(dir=cache,prefix="tide-cuda-",ignore_cleanup_errors=True)
    folder=Path(temp.name).resolve()
    task=asyncio.create_task(asyncio.to_thread(_take_dlls,archive,folder))
    try:
        await asyncio.shield(task)
        return folder,temp
    except BaseException:
        await asyncio.gather(task,return_exceptions=True)
        await asyncio.to_thread(temp.cleanup)
        raise


def prepared_folder(weights: Path, main: Path) -> Path:
    provider=hashlib.sha256(os.path.normcase(str(main)).encode("utf-8")).hexdigest()[:24]
    return weights/REF/"prepared"/provider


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

def launch_profile(exe: Path, dlls: Path, trunk: Path, pack: Path, profile: Path, ple: Path, cwd: Path, port: int,
                   *, vision: VisionAssets | None = None) -> dict:
    # (以留出显存为前提开放上下文上限，KV 分块增长，GPU 驻留窗口单独限制。)
    result = dict(exe=str(exe),cwd=str(cwd),tokenizer=str(pack/"tokenizer"),model_name=MODEL_ID,port=port,
                args=["--pack",str(pack),"--native",str(trunk),"--native-dense-gguf",str(trunk),"--ple-gguf",str(ple),
                      "--expert-profile",str(profile),"--expert-cache","auto","--prefill","1024",
                      "--max-context",str(CTX),"--kv","int8","--kv-grow","--kv-resident","16384",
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
