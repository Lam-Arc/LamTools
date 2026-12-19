"""Portable, private prerequisites for voice training on Windows x64."""
# user:“普通用户也能会用”+(安装依赖在 Sunday 的模型目录内自动处理，不修改系统 Python，也不发送训练素材)。
from __future__ import annotations

import asyncio
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import zipfile

import httpx

from lamtools_voice.reading_files import Member
from lamtools_voice.studio_files import CUDA
from . import hf_download, speech_assets, studio_assets
from .hub import Model


BASE = Model("Qwen3-TTS 1.7B Base", "speech", "Q8_0", 0, 0, studio_assets.TALKER.repo,
             "qwen-talker-1.7b-base-Q8_0.gguf", "b7ee2e8c7459c3bea99da23e3d178125a7d1713c", 2_079_448_256,
             "4b9a33a236908dd9435a42f7a396e38038329d053b704342a6413c08544c4fda")
ENCODER = Member("qwen-tts-0.1.0-windows-x64-cuda/qwen-codec.exe", 148_992,
                 "815671da973648217a27a9d6ae38e70851e13c329d778d66e56e49a763166fea")
TRAIN_CLI = replace(CUDA, members=(*CUDA.members, ENCODER))
EMBED = ("https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip",
         "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964", 16_000_000)
TORCH = ("https://download.pytorch.org/whl/cu128/torch-2.9.1%2Bcu128-cp314-cp314-win_amd64.whl",
         "7bcd40cbffac475b478d6ce812f03da84e9a4894956efb89c3b7bcca5dbd4f91", 2_880_837_074)

# Only those distributions necessary for CPU text encoding and local Torch.
# Ordinary users do not have to have either Python or pip installed.
WHEELS = {
    "numpy": "2.4.4", "tokenizers": "0.22.2", "filelock": "3.20.0",
    "typing-extensions": "4.15.0", "fsspec": "2025.12.0", "setuptools": "80.9.0",
    "sympy": "1.14.0", "mpmath": "1.3.0", "networkx": "3.6.1", "jinja2": "3.1.6",
    "MarkupSafe": "3.0.3", "huggingface-hub": "1.10.0", "hf-xet": "1.4.2",
    "packaging": "26.0", "pyyaml": "6.0.3", "tqdm": "4.67.3", "httpx": "0.28.1",
    "httpcore": "1.0.9", "h11": "0.16.0", "anyio": "4.12.1", "idna": "3.11",
    "certifi": "2026.2.25", "typer-slim": "0.19.2", "click": "8.3.0", "shellingham": "1.5.4",
    "rich": "14.2.0", "markdown-it-py": "4.0.0", "mdurl": "0.1.2", "pygments": "2.19.2",
    "colorama": "0.4.6",
}
HOSTS = {"www.python.org", "download.pytorch.org", "download-r2.pytorch.org", "pypi.org", "files.pythonhosted.org"}


def _verified(path: Path, digest: str, size: int | None = None):
    if not path.is_file() or path.is_symlink() or (size is not None and path.stat().st_size != size):
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


async def _download(url, digest, upper, target, progress, cancel, *, size=None):
    if cancel():
        raise InterruptedError
    if await asyncio.to_thread(_verified, target, digest, size):
        return target
    pending = target.with_suffix(target.suffix + ".part")
    if pending.is_symlink():
        raise ValueError("integrity")
    async with httpx.AsyncClient(timeout=httpx.Timeout(90., connect=20.), follow_redirects=False) as client:
        for attempt in range(3):
            current = httpx.URL(url)
            offset = pending.stat().st_size if pending.exists() else 0
            if size and offset == size and await asyncio.to_thread(_verified, pending, digest, size):
                pending.replace(target)
                return target
            if offset > upper:
                offset = 0
            written = offset
            try:
                for _ in range(5):
                    if current.scheme != "https" or current.host not in HOSTS or current.userinfo or current.port not in (None, 443):
                        raise ValueError("integrity")
                    head = {"Accept-Encoding": "identity"}
                    if offset:
                        head["Range"] = f"bytes={offset}-"
                    async with client.stream("GET", current, headers=head) as response:
                        if response.is_redirect and response.next_request:
                            current = response.next_request.url
                            continue
                        response.raise_for_status()
                        append = bool(offset and response.status_code == 206)
                        if append and not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                            raise ValueError("integrity")
                        if not append:
                            written = 0
                        with pending.open("ab" if append else "wb") as output:
                            async for block in response.aiter_bytes(1024 * 1024):
                                if cancel():
                                    raise InterruptedError
                                written += len(block)
                                if written > upper:
                                    raise ValueError("integrity")
                                output.write(block)
                                progress(written, size or upper)
                        break
                if await asyncio.to_thread(_verified, pending, digest, size):
                    pending.replace(target)
                    return target
                raise ValueError("integrity")
            except httpx.HTTPError:
                if attempt == 2:
                    raise ValueError("network") from None
    raise ValueError("network")


def _wheel_rank(name: str):
    if not name.endswith(".whl"):
        return 0
    py, abi, system = name[:-4].rsplit("-", 3)[-3:]
    if system != "any" and system != "win_amd64":
        return 0
    if py == "cp314" and abi in ("cp314", "abi3", "none") and system == "win_amd64":
        return 4
    if py in ("cp37", "cp38", "cp39", "cp310", "cp311", "cp312", "cp313") and abi == "abi3" and system == "win_amd64":
        return 3
    if "py3" in py.split(".") and abi == "none":
        return 2 if system == "win_amd64" else 1
    return 0


async def _wheel(root, name, version, progress, cancel):
    async with httpx.AsyncClient(timeout=30, follow_redirects=False) as client:
        try:
            response = await client.get(f"https://pypi.org/pypi/{name}/{version}/json")
            response.raise_for_status()
            files = response.json()["urls"]
        except (httpx.HTTPError, KeyError, ValueError):
            raise ValueError("network") from None
    found = [x for x in files if not x.get("yanked") and _wheel_rank(x["filename"])]
    if not found:
        raise ValueError("runtime")
    choice = max(found, key=lambda x: _wheel_rank(x["filename"]))
    path = root / choice["filename"]
    if path.parent != root:
        raise ValueError("integrity")
    return await _download(choice["url"], choice["digests"]["sha256"], choice["size"], path,
                           progress, cancel, size=choice["size"])


def _unzip(archive: Path, dest: Path, cancel, *, wheel=False, which=None, torch=False):
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            if cancel():
                raise InterruptedError
            if item.is_dir():
                continue
            rel = PurePosixPath(item.filename)
            if rel.is_absolute() or len(rel.parts) > 24 or any(
                x in ("..", ".", "") or "\\" in x or ":" in x for x in rel.parts
            ) or (item.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("integrity")
            parts = rel.parts
            # The private trainer uses stock CUDA kernels and never compiles C++
            # extensions. Avoid extracting headers, CMake and developer tests.
            if torch and (parts[:2] in {("torch","include"), ("torch","share"), ("torch","test")}
                          or parts[0] == "torchgen" and parts[1:2] == ("packaged",)):
                continue
            if which is not None:
                if item.filename != which:
                    continue
                parts = (rel.name,)
            if wheel and parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue
                parts = parts[2:]
            result = dest.joinpath(*parts)
            result.parent.mkdir(parents=True, exist_ok=True)
            if result.exists():
                raise ValueError("integrity")
            with z.open(item) as source, result.open("xb") as sink:
                while chunk := source.read(1024 * 1024):
                    if cancel():
                        raise InterruptedError
                    sink.write(chunk)


def _dev():
    # Source-build QA may point at already downloaded, independently verified assets.
    # A packaged app ignores this hook and uses its own managed runtime.
    ref = os.environ.get("SUNDAY_WORKSHOP_QA_ASSETS") if not getattr(sys, "frozen", False) else None
    if not ref:
        return None
    asset = json.loads(Path(ref).read_bytes())
    for f in ("python", "base", "codec", "qwen_codec", "qwen_tts", "ffmpeg"):
        if not Path(asset[f]).is_file():
            raise ValueError("runtime")
    if not _verified(Path(asset["base"]), BASE.digest, BASE.size):
        raise ValueError("integrity")
    if not _verified(Path(asset["codec"]), studio_assets.CODEC.digest, studio_assets.CODEC.size):
        raise ValueError("integrity")
    for key, item in [("qwen_codec", ENCODER), ("qwen_tts", next(x for x in CUDA.members if x.filename == "qwen-tts.exe"))]:
        if not _verified(Path(asset[key]), item.digest, item.size):
            raise ValueError("integrity")
    return asset


async def get_ffmpeg(root: Path, progress, cancel):
    ref = os.environ.get("SUNDAY_WORKSHOP_QA_ASSETS") if not getattr(sys, "frozen", False) else None
    if ref:
        f = Path(json.loads(Path(ref).read_bytes())["ffmpeg"])
        if f.is_file():
            return f
    stash = root / "downloads"
    stash.mkdir(parents=True, exist_ok=True)
    target = root / "audio-tools"
    exe = target / "ffmpeg-win-x86_64-v7.1.exe"
    if exe.is_file() and not exe.is_symlink():
        return exe
    pkg = await _wheel(stash, "imageio-ffmpeg", "0.6.0", progress, cancel)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        with zipfile.ZipFile(pkg) as z:
            choices = [f for f in z.namelist() if f.startswith("imageio_ffmpeg/binaries/") and f.endswith(".exe")]
        if len(choices) != 1 or PurePosixPath(choices[0]).name != exe.name:
            raise ValueError("integrity")
        await asyncio.to_thread(_unzip, pkg, Path(tmp), cancel, which=choices[0])
        target.mkdir(exist_ok=True)
        (Path(tmp) / exe.name).replace(exe)
    return exe


async def _weight(root, item, report, cancel):
    # Each source must carry the same pinned LFS object. Pick the quickest
    # approved reachable source; the standard downloader still verifies bytes.
    routes = await asyncio.gather(*(hf_download.probe(source, item) for source in (False, True)))
    order = sorted(range(2), key=lambda index: routes[index] != "online")
    for index in order:
        if cancel():
            raise InterruptedError
        def progress(phase, pct):
            if cancel():
                raise InterruptedError
            report(pct, 100)
        try:
            return await hf_download.acquire(root, item, bool(index), progress)
        except (httpx.HTTPError, TimeoutError, ValueError):
            if cancel():
                raise InterruptedError
    raise ValueError("network")


def _asset_progress(progress):
    return lambda n, total: progress("preparing", min(7, int(n / max(1, total) * 7)))


async def prepare(root: Path, progress, cancel):
    if prebuilt := await asyncio.to_thread(_dev):
        return prebuilt
    root.mkdir(parents=True, exist_ok=True)
    stash = root / "downloads"
    stash.mkdir(exist_ok=True)
    packages = root / "python-3.14"
    bin_dir = root / "native"
    report = _asset_progress(progress)
    ffmpeg = await get_ffmpeg(root, report, cancel)
    if not ((packages / "python.exe").is_file() and (packages / "installed-v1").is_file()):
        if shutil.disk_usage(root).free < 13 * 1024**3:
            raise ValueError("space")
        desktop = await _download(*EMBED, stash / "python-embed.zip", report, cancel)
        wheel = await _download(*TORCH, stash / "torch.whl", report, cancel, size=TORCH[2])
        with tempfile.TemporaryDirectory(dir=root) as temp:
            runtime = Path(temp) / "runtime"
            runtime.mkdir()
            await asyncio.to_thread(_unzip, desktop, runtime, cancel)
            site = runtime / "Lib" / "site-packages"
            site.mkdir(parents=True)
            (runtime / "python314._pth").write_text("python314.zip\n.\nLib/site-packages\nimport site\n", encoding="ascii")
            await asyncio.to_thread(_unzip, wheel, site, cancel, wheel=True, torch=True)
            for name, version in WHEELS.items():
                asset = await _wheel(stash, name, version, report, cancel)
                await asyncio.to_thread(_unzip, asset, site, cancel, wheel=True)
            (runtime / "installed-v1").write_text("Sunday Voice Workshop\n", encoding="ascii")
            if packages.exists():
                raise ValueError("runtime")
            runtime.replace(packages)
    if not await asyncio.to_thread(studio_assets.trusted_runtime, bin_dir, TRAIN_CLI):
        await speech_assets.retrieve(root, TRAIN_CLI, bin_dir, lambda n: report(n, TRAIN_CLI.size), lambda: None)
    pack = studio_assets.Pack(root)
    for item in (BASE, studio_assets.CODEC):
        file = pack.path(item)
        if not await asyncio.to_thread(_verified, file, item.digest, item.size):
            with tempfile.TemporaryDirectory(dir=root) as temp:
                resolved = await _weight(Path(temp), item, report, cancel)
                file.parent.mkdir(parents=True, exist_ok=True)
                resolved.replace(file)
    return {"python": str(packages / "python.exe"), "base": str(pack.path(BASE)),
            "codec": str(pack.path(studio_assets.CODEC)), "qwen_codec": str(bin_dir / "qwen-codec.exe"),
            "qwen_tts": str(bin_dir / "qwen-tts.exe"), "ffmpeg": str(ffmpeg),
            "site": str(packages / "Lib" / "site-packages"), "embedded": True}