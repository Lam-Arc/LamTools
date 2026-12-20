"""Fixed runtime and model identities. Keep this module standard-library only."""
# user:“本地轻量语音识别功能”+(冷启动不导入 SDK、应用和网络栈，主进程与子进程使用同一份文件清单)。
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import sys
from pathlib import Path


@dataclass(frozen=True)
class Member:
    name: str
    size: int
    digest: str

    @property
    def filename(self):
        return self.name.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Archive:
    url: str
    size: int
    digest: str
    members: tuple[Member, ...]


# Pinned PyPI wheels are just archives. Only the native extension, CPU runtime and
# license below are selected; no downloaded Python scripts or pip installation.
_PYPI = "https://files.pythonhosted.org/packages/"
_RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
_ZH = "sherpa-onnx-streaming-zipformer-small-ctc-zh-int8-2025-04-01"
_MIX = "sherpa-onnx-x-asr-480ms-streaming-zipformer-transducer-zh-en-punct-int8-2026-06-05"
RUNTIME = (
    Archive(_PYPI + "17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/"
            "sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl", 18_346_926,
            "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574", (
                Member("sherpa_onnx/lib/onnxruntime.dll", 17_799_168,
                       "7f66f939a881baf4f46a2216496798edf4a1429878b646d12674aa62f27d8a25"),
            )),
    Archive(_PYPI + "f1/4c/fe3f65b1b81153c3d986c2216cb30830baa1a1ba23546282e54937b5f57b/"
            "sherpa_onnx-2.0.4-cp314-cp314-win_amd64.whl", 2_920_803,
            "750c9ebaddfb3de27e27dd78385d8a0dea9f8c333f4678e8aa05f959150983f5", (
                Member("sherpa_onnx/lib/_sherpa_onnx.cp314-win_amd64.pyd", 7_156_736,
                       "2fc9e3939354e87ca7ba58e6a50238ce65e60ceabfb50170b723d86f08220171"),
                Member("sherpa_onnx-2.0.4.dist-info/licenses/LICENSE", 11_560,
                       "3ddf9be5c28fe27dad143a5dc76eea25222ad1dd68934a047064e56ed2fa40c5"),
            )),
)
PACKS = {
    "zh": Archive(_RELEASE + _ZH + ".tar.bz2", 21_264_113,
                  "b3b309f7ce4a737195fcc6963ea19b0653a7d3401580af5ae0d3e284cbb71f0b", (
                      Member(_ZH + "/model.int8.onnx", 26_342_340,
                             "68c9c943840f7d9cf3e8a4970ba50f404feb5277f611fa82b7e72267786fa84a"),
                      Member(_ZH + "/tokens.txt", 13_366,
                             "6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd"),
                  )),
    "mixed": Archive(_RELEASE + _MIX + ".tar.bz2", 133_895_136,
                     "fa5f63d618e5a01526e275a358bb7772e403f84808a4769fba52cffd8160bf74", (
                         Member(_MIX + "/encoder.int8.onnx", 155_278_641,
                                "908596dcc137a73b95be908ca55e88caa1b3dbbe8027c171615f4b0609c5eb1e"),
                         Member(_MIX + "/decoder.onnx", 11_309_084,
                                "a1cbc9eac2d5e3fb6617a218c67ad6daaa7f4e0fd225f08b2c22ab0413c8c257"),
                         Member(_MIX + "/joiner.int8.onnx", 2_581_422,
                                "aedb7fa697b2ab43f20499826fff7c997eea7d67db77be97769aeeeb726e63b3"),
                         Member(_MIX + "/tokens.txt", 58_806,
                                "b818a60878b9aae978cbb8ad594acbd403d76d1af2e31ef4197c84e2dbdba27c"),
                     )),
}


# user:“你先听一遍这个音频，心里有数了就继续推进”+(轻量声学检测与听写模型共用 CPU 运行库；按需安装并固定文件身份)。
SILERO_VAD = Archive(_RELEASE + "silero_vad.onnx", 643_854,
    "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", (
        Member("silero_vad.onnx", 643_854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6"),
    ))


def turn_components(root: Path):
    return [(SILERO_VAD, root / "turn-v1")]


def _bundled_turn_model() -> Path | None:
    if sys.platform != "win32":
        return None
    # The source build and both frozen Windows packages ship the same pin.
    directory = (Path(sys._MEIPASS) / "lamtools_voice"
                 if getattr(sys, "frozen", False) else Path(__file__).resolve().parent)
    return directory / "silero_vad" / SILERO_VAD.members[0].filename


def turn_model(root: Path) -> Path | None:
    """Use the validated existing model first, otherwise the immutable Windows asset."""
    if root.is_symlink() or root.is_junction():
        return None
    spec, folder = turn_components(root)[0]
    member = spec.members[0]
    for path in (folder / member.filename, _bundled_turn_model()):
        try:
            if (path is not None and not path.parent.is_symlink() and not path.parent.is_junction()
                    and _matches(path, member)):
                return path
        except OSError:
            continue
    return None


def turn_ready(root: Path, *, quick=False):
    # The model is < 1 MB: verify even during status, keeping availability
    # and the worker's load decision consistent for same-sized corruption.
    return turn_model(root) is not None


def components(root: Path, pack: str):
    return [*((spec, root / "runtime-2.0.4") for spec in RUNTIME), (PACKS[pack], root / pack)]


def _matches(path: Path, spec: Archive | Member, *, quick=False) -> bool:
    if path.is_symlink() or not path.is_file() or path.stat().st_size != spec.size:
        return False
    if quick:
        return True
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == spec.digest


def valid(folder: Path, spec: Archive, *, quick=False):
    return (not folder.is_symlink() and not folder.is_junction()
            and all(_matches(folder / m.filename, m, quick=quick) for m in spec.members))


def ready(root: Path, pack: str, *, quick=False) -> bool:
    return (not root.is_symlink() and not root.is_junction()
            and all(valid(folder, spec, quick=quick) for spec, folder in components(root, pack)))
