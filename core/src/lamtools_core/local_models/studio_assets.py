"""Private, pinned high-fidelity voice packs; no downloaded scripts or servers."""
# user:“好难听，不自然……按照她的声音调”+(完整语境交给本机语音设计模型，下载只含模型和 CLI，和轻量包分开)。
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
from pathlib import Path
import shutil
import tempfile

from lamtools_voice.reading_files import Archive, Member, valid
from lamtools_voice.studio_files import CUDA, VULKAN
from . import hf_download, speech_assets
from .hub import Model, destination

_REPO = "Serveurperso/Qwen3-TTS-GGUF"
_REV = "b7ee2e8c7459c3bea99da23e3d178125a7d1713c"
TALKER = Model("Qwen3-TTS 1.7B VoiceDesign", "speech", "Q8_0", 0, 0, _REPO,
               "qwen-talker-1.7b-voicedesign-Q8_0.gguf", _REV, 2_042_833_824,
               "575610ab1ddcca4dca6bd9a64bcd859d93bbad8764f9cab24e1dbc0c51f62276")
CODEC = Model("Qwen3-TTS 12 Hz", "speech", "Q8_0", 0, 0, _REPO,
              "qwen-tokenizer-12hz-Q8_0.gguf", _REV, 291_150_624,
              "1883beeed99348fc35e23dd225e9082f93f6f8c109330a33d935baa8acdbfd94")


@dataclass(frozen=True, slots=True)
class Pack:
    home: Path
    backend: str = "cuda"

    @property
    def runtime(self) -> Archive:
        return CUDA if self.backend == "cuda" else VULKAN

    @property
    def bin(self):
        return self.home / ("qwen-tts-0.1.0-" + self.backend)

    def path(self, model: Model):
        return destination(self.home, model)


def trusted_runtime(folder: Path, spec: Archive, *, quick=False) -> bool:
    # GGML discovers backends dynamically in its own directory. Reject extra
    # contents instead of loading a stray provider alongside the pinned set.
    return (valid(folder, spec, quick=quick)
            and {f.name for f in folder.iterdir()} == {m.filename for m in spec.members})


def _weight(pack: Pack, item: Model, quick: bool):
    path = pack.path(item)
    if not path.is_file() or path.stat().st_size != item.size:
        return False
    if quick:
        return True
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == item.digest


def _location(pack: Pack):
    for node in (pack.home, pack.home.parent, pack.bin):
        if node.is_symlink() or node.is_junction():
            raise ValueError("integrity")


def missing(pack: Pack, *, quick=False):
    _location(pack)
    items = [item for item in (CODEC, TALKER) if not _weight(pack, item, quick)]
    if not trusted_runtime(pack.bin, pack.runtime, quick=quick):
        items.append(pack.runtime)
    return items


def ready(pack: Pack, *, quick=False) -> bool:
    return not missing(pack, quick=quick)


async def install(pack: Pack, progress):
    _location(pack)
    pack.home.mkdir(parents=True, exist_ok=True)
    items = await asyncio.to_thread(missing, pack)
    total = sum(item.size for item in items)
    extra = sum(m.size for m in pack.runtime.members) if pack.runtime in items else 0
    if shutil.disk_usage(pack.home).free < total + extra + 16_000_000:
        raise ValueError("space")
    done = 0
    for item in items:
        _location(pack)

        def report(n: int):
            progress("download", int(100 * (done + n) / total))

        def verify():
            progress("verify", int(100 * (done + item.size) / total))

        if isinstance(item, Archive):
            await speech_assets.retrieve(pack.home, item, pack.bin, report, verify)
        else:
            with tempfile.TemporaryDirectory(dir=pack.home) as temp:
                # The standard Sunday downloader pins revision, content size
                # and SHA256, validates redirects and retries interrupted ranges.
                path = await hf_download.acquire(
                    Path(temp), item, False,
                    lambda phase, pct: report(int(item.size * pct / 100)) if phase == "hf_download" else verify(),
                )
                _location(pack)
                file = pack.path(item)
                file.parent.mkdir(exist_ok=True, parents=True)
                if file != pack.path(item):
                    raise ValueError("integrity")
                path.replace(file)
        done += item.size
    if not ready(pack, quick=True):
        raise ValueError("integrity")
