"""Fixed runtime and model identities. Keep this module standard-library only."""
# user:“最快，性能最好”+(冷启动不导入 SDK、应用和网络栈，主进程与子进程使用同一份文件清单)。
from __future__ import annotations

from dataclasses import dataclass
import hashlib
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


_RELEASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
_NAME = "kokoro-multi-lang-v1_1"
# Same CPU library and folder as the dictation candidate. Use full precision:
# the smaller package spent most of its time in ConvInteger on the target CPU.
KOKORO = Archive(_RELEASE + _NAME + ".tar.bz2", 364_855_331,
                 "b78e1ac42b852e839cceaafbe88f66806bf5860992d1d7b9a3f2ad1198427aed", (
    Member(_NAME + "/model.onnx", 325_561_476,
           "99db0bc8fd0c5033d249fe922db16768b71b4a6b26cfd93d206fbf66c76efb5f"),
    Member(_NAME + "/voices.bin", 53_790_720,
           "e64a5a581d8c2a350d848f51c3121657cd83aa07ed6109172177345874a7244c"),
    Member(_NAME + "/lexicon-zh.txt", 2_120_131,
           "fea060803db3e59193987f1a3436f56917bda09f3b3595b6588e46ae60cebf93"),
    Member(_NAME + "/lexicon-us-en.txt", 5_956_885,
           "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14"),
    Member(_NAME + "/tokens.txt", 1_111,
           "931ab2df2400cd65d580a22402024c2347ced8ae9ea300e545144b1aacc48e14"),
    Member(_NAME + "/phone-zh.fst", 88_630,
           "1ac2b6fa56b1442320c4de7db08353bab8963a2b57f365eebcdd3a2d3562f8d7"),
    Member(_NAME + "/date-zh.fst", 59_154,
           "eb8aa079ae3cb81d8f4404992f39d61a0cb990947512b5b8d1e54d1f6980e718"),
    Member(_NAME + "/number-zh.fst", 64_482,
           "743f402181fcfebf76cc2f0546b71fa26476e626fbe4e460fb7b4c3a7a8bd5bd"),
    Member(_NAME + "/LICENSE", 11_358,
           "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"),
))
BANK = "a47e25563c221c46b05acfc67a0939aaca75d99e585d1bc78d09122e0cf4d4bc"
INSTALLED = Archive(KOKORO.url, KOKORO.size, KOKORO.digest, tuple(
    Member(m.name, m.size, BANK) if m.filename == "voices.bin" else m for m in KOKORO.members))


def components(root: Path):
    lib = root / "dictation" / "runtime-2.0.4"
    return [(RUNTIME[0], lib), (RUNTIME[1], lib), (INSTALLED, root / "reading" / "zh-en-v1.1")]


def ready(root: Path, *, quick=False) -> bool:
    return all(valid(folder, spec, quick=quick) for spec, folder in components(root))
