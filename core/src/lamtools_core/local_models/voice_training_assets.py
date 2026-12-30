"""Portable, private prerequisites for voice training on Windows x64."""
# user:“普通用户也能会用”+(安装依赖在 Sunday 的模型目录内自动处理，不修改系统 Python，也不发送训练素材)。
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import threading
import zipfile

import httpx
from lamtools_core.distribution import asset_client

from lamtools_voice import shared_base_adapter
from lamtools_voice.reading_files import Member
from lamtools_voice.studio_files import CUDA
from . import hf_download, speech_assets, studio_assets
from .hub import Model
from .download_budget import pinned_remaining, retained_bytes
from .speech_download import partial_file, partial_size, speech_transfer_enabled, transfer_speech_asset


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


async def _download(url, digest, upper, target, progress, cancel, *, size=None, verify=None):
    if cancel():
        raise InterruptedError
    if target.is_file() and verify:
        verify()
    if await asyncio.to_thread(_verified, target, digest, size):
        return target
    if not speech_transfer_enabled():
        return await _download_http(url, digest, upper, target, progress, cancel, size=size, verify=verify)

    verified_here = False

    async def run(report):
        # The Download Center owns cancellation of the shared byte pump.
        nonlocal verified_here
        result = await _download_http(url, digest, upper, target, lambda n, _: report(n),
                                      lambda: False, size=size)
        verified_here = True
        return result

    def report(received):
        # Preserve the workshop phase budget. Only the queue contract has a
        # byte total, which stays unknown when a pin has a maximum only.
        progress(received, size or upper)

    result = await transfer_speech_asset(kind="workshop-dependency", title=Path(httpx.URL(url).path).name,
                                         path=target, digest=digest, size=size, max_bytes=upper,
                                         run=run, report=report, cancelled=cancel)
    if cancel():
        raise InterruptedError
    if verify:
        verify()
    if Path(result).absolute() != target.absolute() or (
        not verified_here and not await asyncio.to_thread(_verified, target, digest, size)
    ):
        raise ValueError("integrity")
    return target


async def _download_http(url, digest, upper, target, progress, cancel, *, size=None, verify=None):
    pending = target.with_suffix(target.suffix + ".part")
    if pending.is_symlink():
        raise ValueError("integrity")
    async with asset_client(timeout=httpx.Timeout(90., connect=20.)) as client:
        for attempt in range(3):
            current = httpx.URL(url)
            offset = pending.stat().st_size if pending.exists() else 0
            if size and offset == size:
                if await asyncio.to_thread(_verified, pending, digest, size):
                    pending.replace(target)
                    return target
                offset = 0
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
                    client.cookies.clear()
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
                if verify:
                    verify()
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


async def _wheel(root, name, version, progress, cancel, *, verify=None):
    async with asset_client(timeout=30) as client:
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
                           progress, cancel, size=choice["size"], verify=verify)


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


async def get_ffmpeg(root: Path, progress, cancel, *, download=True, stage=lambda _: None):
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
    if not download:
        raise ValueError("setup_required")
    pkg = await _wheel(stash, "imageio-ffmpeg", "0.6.0", progress, cancel, verify=lambda: stage("verify"))
    stage("extract")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        with zipfile.ZipFile(pkg) as z:
            choices = [f for f in z.namelist() if f.startswith("imageio_ffmpeg/binaries/") and f.endswith(".exe")]
        if len(choices) != 1 or PurePosixPath(choices[0]).name != exe.name:
            raise ValueError("integrity")
        await asyncio.to_thread(_unzip, pkg, Path(tmp), cancel, which=choices[0])
        target.mkdir(exist_ok=True)
        (Path(tmp) / exe.name).replace(exe)
    return exe


async def _weight(root, item, report, cancel, *, transfer=None):
    # Whichever pinned metadata check succeeds first can start. Keep bounded
    # probes for the other source in flight only as a fallback.
    async def check(mirror):
        return mirror, await hf_download.probe(mirror, item)

    pending = [asyncio.create_task(check(mirror)) for mirror in (False, True)]
    offline = []

    async def attempt(mirror):
        if cancel():
            raise InterruptedError

        def progress(_phase, pct):
            if cancel():
                raise InterruptedError
            report(pct, 100)

        try:
            kwargs = {"transfer": transfer} if transfer else {}
            return await hf_download.acquire_speech(root, item, mirror, progress, **kwargs)
        except (httpx.HTTPError, TimeoutError, ValueError):
            if cancel():
                raise InterruptedError
            return None

    try:
        for finished in asyncio.as_completed(pending):
            mirror, state = await finished
            if state == "online":
                result = await attempt(mirror)
                if result is not None:
                    return result
            elif state == "offline":
                # Metadata API may be unavailable; the fixed source still
                # must pass endpoint, byte count and pinned digest checks.
                offline.append(mirror)
        for mirror in sorted(offline):
            result = await attempt(mirror)
            if result is not None:
                return result
        raise ValueError("network")
    finally:
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)



def _asset_progress(progress):
    return lambda n, total: progress("preparing", min(7, int(n / max(1, total) * 7)))


def _shared_model(root: Path, item: Model):
    origin = root.parents[1]
    if item is studio_assets.CODEC:
        origin = origin / "reading" / "studio"
    shared = studio_assets.Pack(origin).path(item)
    if any(node.is_symlink() or node.is_junction() for node in (shared, *shared.parents)):
        return None
    return shared


def _stable_local(path: Path):
    return (path.is_absolute() and not path.drive.startswith("\\\\")
            and ":" not in str(path)[len(path.drive):]
            and not any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))
            and path.is_file())


def _temporary(path: Path):
    roots = {Path(tempfile.gettempdir()).resolve()}
    if local := os.environ.get("LOCALAPPDATA"):
        roots.add((Path(local) / "Temp").resolve())
    return any(temp == path.parent or temp in path.parents for temp in roots)


def _asset_registry(root: Path):
    path = root / "registered-assets-v1.json"
    try:
        if not _stable_local(path) or path.stat().st_size > 32_768:
            return {}
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def _registered(root: Path, key, digest, size):
    record = _asset_registry(root).get(key)
    if not isinstance(record, dict) or record.get("sha256") != digest or record.get("bytes") != size:
        return None
    raw = record.get("path")
    if not isinstance(raw, str):
        return None
    path = Path(raw)
    if (_stable_local(path) and path.resolve() == path and not _temporary(path)
            and _pinned_local(path, digest, size)):
        return path
    return None


def _register(root: Path, key, source, digest, size, progress, cancel):
    start = _identity(source)
    actual = hashlib.sha256()
    count = 0
    with source.open("rb") as stream:
        fd_identity = _identity(os.fstat(stream.fileno()))
        while chunk := stream.read(1024 * 1024):
            if cancel():
                raise InterruptedError
            count += len(chunk)
            if count > size:
                raise ValueError("unrecognized_asset")
            progress("import", count, size)
            actual.update(chunk)
        if (_identity(os.fstat(stream.fileno())) != fd_identity or _identity(source) != start
                or count != size or actual.hexdigest() != digest):
            raise ValueError("unrecognized_asset")
    if cancel():
        raise InterruptedError
    existing = _asset_registry(root)
    existing[key] = {"path": str(source), "sha256": digest, "bytes": size}
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as work:
        sidecar = Path(work) / "assets.json"
        sidecar.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
        sidecar.replace(root / "registered-assets-v1.json")


def cache_import(root: Path, selected: str, progress, cancel, *, copy_temporary=False):
    source = Path(selected)
    if source.suffix.lower() not in {".gguf", ".whl", ".zip"} or not _stable_local(source):
        raise ValueError("invalid")
    source = source.resolve(strict=True)
    size = source.stat().st_size
    pack = studio_assets.Pack(root)
    pins = (
        ("base", BASE.size, BASE.digest, pack.path(BASE)),
        ("codec", studio_assets.CODEC.size, studio_assets.CODEC.digest, pack.path(studio_assets.CODEC)),
        ("torch", TORCH[2], TORCH[1], root / "downloads" / "torch.whl"),
        ("cuda", TRAIN_CLI.size, TRAIN_CLI.digest, root / "downloads" / "training-cuda.zip"),
    )
    match = next((x for x in pins if x[1] == size), None)
    if match is None:
        raise ValueError("unrecognized_asset")
    key, _, expected, target = match
    if any(p.is_symlink() or p.is_junction() for p in (target, *target.parents)):
        raise ValueError("integrity")
    if cancel():
        raise InterruptedError
    if not _temporary(source):
        if _registered(root, key, expected, size) != source:
            _register(root, key, source, expected, size, progress, cancel)
        return
    if not copy_temporary:
        raise ValueError("temporary_asset")
    if _verified(target, expected, size):
        if source == target or _verified(source, expected, size):
            return
        raise ValueError("unrecognized_asset")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "asset"
        digest = hashlib.sha256()
        read = 0
        with source.open("rb") as input_file, staged.open("xb") as output_file:
            while chunk := input_file.read(1024 * 1024):
                if cancel():
                    raise InterruptedError
                read += len(chunk)
                if read > size:
                    raise ValueError("unrecognized_asset")
                digest.update(chunk)
                output_file.write(chunk)
                progress("import", read, size)
        if read != size or digest.hexdigest() != expected:
            raise ValueError("unrecognized_asset")
        if cancel():
            raise InterruptedError
        staged.replace(target)


def _identity(path):
    st = path.stat() if isinstance(path, Path) else path
    return (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_dev, st.st_ino)


def _pinned_local(path, digest, size):
    try:
        shared_base_adapter.verified(path, digest, size)
        return True
    except (OSError, ValueError):
        return False


def _local_asset(root, key, managed, digest, size):
    return managed if _pinned_local(managed, digest, size) else _registered(root, key, digest, size)


def model_path(root: Path, model: Model):
    key = "base" if model is BASE else "codec"
    managed = _local_asset(root, key, studio_assets.Pack(root).path(model), model.digest, model.size)
    if managed is not None:
        return managed
    shared = _shared_model(root, model)
    return shared if shared is not None and _pinned_local(shared, model.digest, model.size) else None


def _checked_model(root, model):
    file = model_path(root, model)
    if file is None or not _stable_local(file):
        return None
    try:
        return shared_base_adapter.verified(file, model.digest, model.size)
    except (OSError, ValueError):
        return None


@contextmanager
def _verified_archive(path, digest, size, cancel):
    if not _stable_local(path):
        raise ValueError("integrity")
    initial = _identity(path)
    with path.open("rb") as f:
        fd_identity = _identity(os.fstat(f.fileno()))
        h = hashlib.sha256()
        count = 0
        while block := f.read(1024 * 1024):
            if cancel():
                raise InterruptedError
            count += len(block)
            if count > size:
                raise ValueError("integrity")
            h.update(block)
        if count != size or h.hexdigest() != digest or _identity(os.fstat(f.fileno())) != fd_identity or _identity(path) != initial:
            raise ValueError("integrity")
        f.seek(0)
        yield f
        if _identity(os.fstat(f.fileno())) != fd_identity:
            raise ValueError("integrity")


def setup_status(root: Path, *, dev_ready=False):
    """Local, cheap estimate; prepare still verifies pinned content before use."""
    if dev_ready:
        return {"state": "ready", "knownBytes": 0, "additional": False}
    stash, packages = root / "downloads", root / "python-3.14"
    ffmpeg = root / "audio-tools" / "ffmpeg-win-x86_64-v7.1.exe"
    missing_ffmpeg = not ffmpeg.is_file() or ffmpeg.is_symlink()
    missing_python = not (packages.joinpath("python.exe").is_file()
                          and packages.joinpath("installed-v1").is_file())
    missing_native = not studio_assets.trusted_runtime(root / "native", TRAIN_CLI, quick=True)
    known = (pinned_remaining(root, TRAIN_CLI.digest, TRAIN_CLI.size)
             if missing_native and _local_asset(root, "cuda", stash / "training-cuda.zip", TRAIN_CLI.digest, TRAIN_CLI.size) is None else 0)
    if missing_python and _local_asset(root, "torch", stash / "torch.whl", TORCH[1], TORCH[2]) is None:
        known += TORCH[2] - retained_bytes(stash / "torch.whl.part", TORCH[1], TORCH[2])
    missing_weights = [item for item in (BASE, studio_assets.CODEC) if model_path(root, item) is None]
    known += sum(pinned_remaining(root, item.digest, item.size) for item in missing_weights)
    missing = missing_ffmpeg or missing_python or missing_native or bool(missing_weights)
    return {"state": "missing" if missing else "ready", "knownBytes": known,
            "additional": missing_python or missing_ffmpeg}


async def acquire_playback_weights(root: Path, progress, *, transfer=None):
    items = (BASE, studio_assets.CODEC)
    missing = [item for item in items if await asyncio.to_thread(_checked_model, root, item) is None]
    if not missing:
        if transfer:
            transfer(0, 0)
        return
    total = sum(item.size for item in missing)
    if transfer:
        transfer(0, total)
    remaining = sum(item.size - partial_size(partial_file(root, item.digest, item.size), item.size)
                    for item in missing)
    if shutil.disk_usage(root).free < remaining + 256 * 1024**2:
        raise ValueError("space")
    done = 0
    pack = studio_assets.Pack(root)
    for item in missing:
        def report(n, upper):
            progress("model", min(99, int(100 * (done + item.size * n / max(1, upper)) / total)))
        def bytes_for_item(count, _):
            transfer(done + count, total)

        kwargs = {"transfer": bytes_for_item} if transfer else {}
        resolved = await _weight(root, item, lambda pct, _: report(pct, 100), lambda: False, **kwargs)
        target = pack.path(item)
        if resolved != target and await asyncio.to_thread(_checked_model, root, item) is None:
            # Keep the verified external-override interface for tests and cached sources.
            target.parent.mkdir(parents=True, exist_ok=True)
            resolved.replace(target)
        if await asyncio.to_thread(_checked_model, root, item) is None:
            raise ValueError("integrity")
        done += item.size
        if transfer:
            transfer(done, total)
    progress("model", 100)


async def prepare(root: Path, progress, cancel, *, transfer=None, ffmpeg_lock=None, download=True):
    if prebuilt := await asyncio.to_thread(_dev):
        return prebuilt
    if not download and (await asyncio.to_thread(setup_status, root))["state"] != "ready":
        raise ValueError("setup_required")
    root.mkdir(parents=True, exist_ok=True)
    stash = root / "downloads"
    stash.mkdir(exist_ok=True)
    packages = root / "python-3.14"
    bin_dir = root / "native"
    def stage(label):
        if transfer is not None:
            transfer(label, 0, 0)
        def report(n, total):
            _asset_progress(progress)(n, total)
            if transfer is not None:
                transfer(label, n, 0 if label == "python" else total)
        return report
    report = stage("audio")
    if ffmpeg_lock is None:
        ffmpeg = await get_ffmpeg(root, report, cancel, download=download, stage=stage)
    else:
        async with ffmpeg_lock:
            ffmpeg = await get_ffmpeg(root, report, cancel, download=download, stage=stage)
    if not ((packages / "python.exe").is_file() and (packages / "installed-v1").is_file()):
        if not download:
            raise ValueError("setup_required")
        if shutil.disk_usage(root).free < 13 * 1024**3:
            raise ValueError("space")
        desktop = await _download(*EMBED, stash / "python-embed.zip", stage("python"), cancel,
                                  verify=lambda: stage("verify"))
        wheel = await asyncio.to_thread(_local_asset, root, "torch", stash / "torch.whl", TORCH[1], TORCH[2])
        if wheel is None:
            wheel = await _download(*TORCH, stash / "torch.whl", stage("torch"), cancel, size=TORCH[2],
                                    verify=lambda: stage("verify"))
        stage("extract")
        with tempfile.TemporaryDirectory(dir=root) as temp:
            runtime = Path(temp) / "runtime"
            runtime.mkdir()
            await asyncio.to_thread(_unzip, desktop, runtime, cancel)
            site = runtime / "Lib" / "site-packages"
            site.mkdir(parents=True)
            (runtime / "python314._pth").write_text("python314.zip\n.\nLib/site-packages\nimport site\n", encoding="ascii")
            def unpack_torch():
                with _verified_archive(wheel, TORCH[1], TORCH[2], cancel) as archive:
                    _unzip(archive, site, cancel, wheel=True, torch=True)
            await asyncio.to_thread(unpack_torch)
            for name, version in WHEELS.items():
                asset = await _wheel(stash, name, version, stage("dependency"), cancel, verify=lambda: stage("verify"))
                stage("extract")
                await asyncio.to_thread(_unzip, asset, site, cancel, wheel=True)
            (runtime / "installed-v1").write_text("Sunday Voice Workshop\n", encoding="ascii")
            if packages.exists():
                raise ValueError("runtime")
            runtime.replace(packages)
    if not await asyncio.to_thread(studio_assets.trusted_runtime, bin_dir, TRAIN_CLI):
        if not download:
            raise ValueError("integrity")
        report = stage("native")
        def native_transfer(n):
            if cancel():
                raise InterruptedError
            report(n, TRAIN_CLI.size)
        cached = await asyncio.to_thread(_local_asset, root, "cuda", stash / "training-cuda.zip",
                                         TRAIN_CLI.digest, TRAIN_CLI.size)
        if cached is not None:
            stage("extract")
            stop = threading.Event()
            def unpack_cuda():
                with _verified_archive(cached, TRAIN_CLI.digest, TRAIN_CLI.size,
                                       lambda: cancel() or stop.is_set()) as archive:
                    speech_assets.unpack(cached, bin_dir, TRAIN_CLI, stop, source=archive)
            job = asyncio.create_task(asyncio.to_thread(unpack_cuda))
            try:
                await asyncio.shield(job)
            except asyncio.CancelledError:
                stop.set()
                await asyncio.gather(job, return_exceptions=True)
                raise
        else:
            await speech_assets.retrieve(root, TRAIN_CLI, bin_dir, native_transfer, lambda: stage("extract"))
    pack = studio_assets.Pack(root)
    resolved_models = {}
    for item in (BASE, studio_assets.CODEC):
        found = await asyncio.to_thread(_checked_model, root, item)
        if found is None:
            if not download:
                raise ValueError("integrity")
            weight_progress = stage("base" if item is BASE else "codec")
            resolved = await _weight(root, item,
                lambda pct, _: weight_progress(item.size * pct // 100, item.size), cancel)
            if cancel():
                raise InterruptedError
            found = pack.path(item)
            if resolved != found:
                found.parent.mkdir(parents=True, exist_ok=True)
                resolved.replace(found)
        resolved_models[item] = found
    return {"python": str(packages / "python.exe"), "base": str(resolved_models[BASE]),
            "codec": str(resolved_models[studio_assets.CODEC]), "qwen_codec": str(bin_dir / "qwen-codec.exe"),
            "qwen_tts": str(bin_dir / "qwen-tts.exe"), "ffmpeg": str(ffmpeg),
            "site": str(packages / "Lib" / "site-packages"), "embedded": True}