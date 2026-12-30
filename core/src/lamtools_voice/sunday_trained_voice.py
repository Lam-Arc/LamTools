"""Pinned assets for the trained built-in Sunday voice, with no implicit downloads."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import platform
import re
import sys

from .reading_files import Archive, Member

from . import shared_base_adapter as shared

VOICE_ID = "sunday-trained-v1"
HE_YIN_ID = "sunday-he-yin-v1"
QING_LING_ID = "sunday-qing-ling-v1"
VOICE_IDS = (VOICE_ID, HE_YIN_ID, QING_LING_ID)
_PRESET_ROOT = Path(__file__).parent / "voice_presets"


@dataclass(frozen=True, slots=True)
class VoicePreset:
    folder: str
    manifest: tuple[str, int]
    adapter: tuple[str, int]
    speaker: tuple[str, int]

    def members(self):
        return {shared.ADAPTER: self.adapter, shared.SPEAKER: self.speaker}


PRESETS = {
    VOICE_ID: VoicePreset(
        "sunday_trained_v1",
        ("97ac695e2a7e1bb3de96cd0942d645ab6fb45a9203a87d46598191b5154a7010", 742),
        ("f1d82c5af9047594dee3d71cf0effdb4ce38cfe53854010b37b3057138fe4e60", 4_588_524),
        ("9caf43b057fb099d486b02919673c4070b72b2d3f58b46693ca9d3f6078b22db", 8192),
    ),
    HE_YIN_ID: VoicePreset(
        "sunday_he_yin_v1",
        ("3e2a827881b948ad95d0bf61a4f2538e43b2504f8233a606080b3e9a53bbc492", 1728),
        ("a21dd842a08b3cbe7318965551e9cbcbece9dc60a744abd7ffbbdbf532fc0d23", 4_588_524),
        ("56b73932ea07cee539f453d735524defd61eb030355cd1401d36235fd3c86ca3", 8192),
    ),
    QING_LING_ID: VoicePreset(
        "sunday_qing_ling_v1",
        ("c7053bfc7ae57e16c82472b438bb3f7bec67106dadbf6a62bcdab79b6ef4727b", 1731),
        ("261c846be34e44453692b802da063007bf2372327d6d1e1d34b3b9afa3a86138", 4_588_524),
        ("133275180d62d9aec9c3aafed28d4d165302ba93549df09b81ba243b39f0f020", 8192),
    ),
}
# A product-controlled gate, not a profile flag and not a QA env switch.
# Only enable after measuring the published native GPU build and resources.
DEFAULT_APPROVED = True
# Conservative playback-only VRAM admission; net peak measured on Ada: 3681 MiB.
MIN_FREE_GPU_MIB = 4608


@dataclass(frozen=True, slots=True)
class CudaPlaybackRelease:
    tag: str
    capabilities: tuple[int, ...]
    archive: Archive
    minimum_driver: tuple[int, int, int]
    abi: str = "sunday-worker-v1"
    platform: str = "windows-x64"

    @property
    def identity(self) -> str:
        # A new app tag can reference an identical archive. Do not download the
        # same pinned bytes a second time solely because its URL was republished.
        return f"{self.abi}-{self.archive.digest}"

    @property
    def archive_name(self) -> str:
        return f"Sunday-TTS-Shared-CUDA-12.8-v1-{self.platform}.zip"


# Sealed deliberately in source only after the SHA and arch matrix of the actual
# licensed production bundle are known. The product cannot accept a QA URL,
# credentials, installer environment override, or Ada-only substitute.
CUDA_RELEASE: CudaPlaybackRelease | None = CudaPlaybackRelease(
    tag="v0.4.2",
    capabilities=(75, 80, 86, 89, 90, 120),
    minimum_driver=(572, 61, 0),
    archive=Archive(
        'https://github.com/Lam-Arc/LamTools/releases/download/v0.4.2/Sunday-TTS-Shared-CUDA-12.8-v1-windows-x64.zip',
        698497205,
        '118068eec857f705e9ed18212b5cfa1483783e1c51262e8ec6f91980771a3acd',
        (
            Member('cublas64_12.dll', 113716224, '9513540e4ec4c51ee9e7304138c2cc255c29a8c181f9e80c38efa25738becd99'),
            Member('cublasLt64_12.dll', 674667520, 'b199d1ff892a81b7fd3d57ba1781549609b41500b36008fef326038393ad46c7'),
            Member('cudart64_12.dll', 573952, 'c2c9a9c22a9bcba90e261825968836787b331038047a26770cffb7a583c28344'),
            Member('ggml-base.dll', 670720, '35ed0bd8e40ab6ca2ed8e71673eec8c7a0bb96b182933ed1b48f9cd765ba64a3'),
            Member('ggml-cpu-alderlake.dll', 858624, 'ec4687c37e34323e8b710b12b53516f7f60c114a93cd83d179c9ab8df900ab28'),
            Member('ggml-cpu-cannonlake.dll', 902656, '42412212753034045e436cc4042441a6d8fd906c7778dde9ccc7474939b0a29c'),
            Member('ggml-cpu-cascadelake.dll', 900096, 'bf45f88e1cce454779aedff50b3542c50a235da2815c8f14e6eda851caa4b968'),
            Member('ggml-cpu-haswell.dll', 860160, '6f7c06ec4524f6286b44fe2832f5af259ec4e8ce886d867d0257b4b2864cd20c'),
            Member('ggml-cpu-icelake.dll', 900096, '0b38694d39d5a9eb899b6e580300c8f1f9ce09c4597524a56d38d804ba69367a'),
            Member('ggml-cpu-sandybridge.dll', 833536, 'f477647bd171ceede2e212e112bc270652b4c9cbfb59d7b73d07daa8199aa571'),
            Member('ggml-cpu-skylakex.dll', 902656, '96249b4e6cd400aa295ee7e40ce5bf8bc6c0be6c20172207403ba4d768d1acd2'),
            Member('ggml-cpu-sse42.dll', 820736, '768f91fa2093a7ddff07e04ab143b3253ea41fe9fddb749754535d4de2c49999'),
            Member('ggml-cpu-x64.dll', 821760, '14c46953726e60df3327099a412b11b3778eaf9de8cba5332ea3efad6e89fcff'),
            Member('ggml-cuda.dll', 138703360, '37f629be30acc295363e5788e899df2daa336df6f1c68cdd4ebc112c43e30ee9'),
            Member('ggml.dll', 60928, '173aa7b735d61f334035c858e9d47c51a9bdd30208c18e21d2aaee558090c824'),
            Member('LICENSE-GGML-MIT.txt', 1078, '94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d'),
            Member('LICENSE-Microsoft-VC-Runtime-source.txt', 407, 'db215bf26cdb2adb8e82f00ec82519d4e1499ef61610d63d054390dd83cc83fe'),
            Member('LICENSE-NVIDIA-cuBLAS-EULA.txt', 63021, 'e2c71babfd18a8e69542dd7e9ca018f9caa438094001a58e6bc4d8c999bf0d07'),
            Member('LICENSE-NVIDIA-CUDA-Runtime-EULA.txt', 63021, 'e2c71babfd18a8e69542dd7e9ca018f9caa438094001a58e6bc4d8c999bf0d07'),
            Member('LICENSE-QwenTTS-Apache-2.0.txt', 11475, '36a8f986b4328c08c31f9515839c63143a88c8571977789915457e0e30a9d1c7'),
            Member('LICENSE-yyjson-MIT.txt', 1105, 'ab4c707ebd3a2dd146e9ca1caa867e0249830ee1eb4d492b93ae20aae2702444'),
            Member('msvcp140.dll', 557728, '0f885b509a685d2bbfa652fed26b5fb31d88fbdab0a978c641d1c7b8aa460aa9'),
            Member('qwen-tts.exe', 416768, '2f60464e69a90fcf99bd51fd83d09b63de57b93b17d3233dbe2e7be10d781dbe'),
            Member('vcruntime140.dll', 124544, 'd5e4d9a3e835fa679450145d6a7d94e36573a509317111904d9b3712c30d9066'),
            Member('vcruntime140_1.dll', 49792, '1f2d41c4aa5db0bc33ebf7b66d72943a817d7ce6cbe880502a9403823633093f'),
        ),
    ),
)
_DOMAIN = "https://github.com/Lam-Arc/LamTools/releases/download"
_FILE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}\Z")
_HEX = re.compile(r"[a-f0-9]{64}\Z")
_TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+\Z")
_REQUIRED = {"qwen-tts.exe", "ggml.dll", "ggml-base.dll", "ggml-cuda.dll",
             "cudart64_12.dll", "cublas64_12.dll", "cublaslt64_12.dll",
             "msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"}


def release():
    spec = CUDA_RELEASE
    if (spec is None or sys.platform != "win32" or sys.maxsize <= 2**32
            or platform.machine().lower() not in ("amd64", "x86_64")):
        return None
    entries = spec.archive.members
    names = [m.name.lower() for m in entries]
    if (spec.platform != "windows-x64" or spec.abi != "sunday-worker-v1"
            or not _TAG.fullmatch(spec.tag) or not spec.capabilities
            or any(type(cap) is not int or not 50 <= cap <= 150 for cap in spec.capabilities)
            or len(spec.minimum_driver) != 3 or any(type(n) is not int or n < 0 for n in spec.minimum_driver)
            or spec.archive.url != f"{_DOMAIN}/{spec.tag}/{spec.archive_name}"
            or spec.archive.size <= 0 or not _HEX.fullmatch(spec.archive.digest)
            or len(set(names)) != len(entries) or not _REQUIRED.issubset(names)
            or not any(n.startswith("license") for n in names)
            or not any(n == "ggml-cpu.dll" or n.startswith("ggml-cpu-") and n.endswith(".dll") for n in names)
            or any(not _FILE.fullmatch(m.name) or m.size <= 0 or not _HEX.fullmatch(m.digest) for m in entries)):
        raise ValueError("integrity")
    return spec


def artifacts(voice_id: str = VOICE_ID):
    preset = PRESETS.get(voice_id)
    if preset is None:
        raise ValueError("unsupported")
    path = _PRESET_ROOT / preset.folder
    manifest = shared.verified(path / "manifest.json", *preset.manifest)
    expected = {k: {"sha256": digest, "bytes": size} for k, (digest, size) in preset.members().items()}
    data = json.loads(manifest.read_bytes())
    if (data.get("schema") != 1 or data.get("voice") != voice_id
            or data.get("base_sha256") != shared.BASE_SHA256 or data.get("files") != expected):
        raise ValueError("integrity")
    adapter, speaker = (
        shared.verified(path / name, *digest_size) for name, digest_size in preset.members().items()
    )
    shared.read(adapter)
    shared.validate_speaker(speaker)
    return adapter, speaker


def cache_archive(store: Path, spec: CudaPlaybackRelease) -> Path:
    """Single canonical version/digest-bound archive, never a caller-supplied path."""
    return store / "downloads" / (spec.identity + ".zip")


def runtime_dir(store: Path, spec: CudaPlaybackRelease) -> Path:
    return store / "runtime" / spec.identity


def native_files(folder: Path, spec: CudaPlaybackRelease) -> dict[str, Path]:
    """Use the same exact inventory for download, local reuse and launch."""
    if any(node.is_symlink() or node.is_junction() for node in (folder, *folder.parents)):
        raise ValueError("integrity")
    found = {p.name.lower() for p in folder.iterdir()}
    expected = {m.name.lower() for m in spec.archive.members}
    if found != expected:
        raise ValueError("integrity")
    return {m.name.lower(): shared.verified(folder / m.name, m.digest, m.size) for m in spec.archive.members}


def native_binary(store: Path, spec: CudaPlaybackRelease):
    return native_files(runtime_dir(store, spec), spec)["qwen-tts.exe"]


def verified_archive(store: Path, spec: CudaPlaybackRelease) -> Path | None:
    try:
        return shared.verified(cache_archive(store, spec), spec.archive.digest, spec.archive.size)
    except (OSError, ValueError):
        return None


def voice_config(binary, base, codec, codec_spec, base_size, voice_id=VOICE_ID):
    if binary is None or base is None or codec is None:
        return None
    try:
        adapter, speaker = artifacts(voice_id)
        return {
            "model": shared.verified(base, shared.BASE_SHA256, base_size),
            "codec": shared.verified(codec, codec_spec.digest, codec_spec.size),
            "binary": binary, "adapter": adapter, "speaker": speaker,
            "backend": "shared-base-v1", "device": "CUDA0",
            "config_key": tuple(digest for digest, _ in PRESETS[voice_id].members().values()),
        }
    except (OSError, ValueError):
        return None
