#!/usr/bin/env python3
"""Repack the reviewed ARM64 guest with the snapshot-schema repair only.

This is the same source-only guest refresh used for Android 1134. It consumes
the exact previously reviewed runtime assets directory, verifies the archive and
shipped source fingerprint, replaces the one reviewed Python source file, and
checks all archive members (including metadata) and native runtime helpers.
The caller must use the resulting assets/ directory as SUNDAY_RT_ASSETS.
No APK signing, installing, publishing or live data access.
"""
from __future__ import annotations

import argparse
from copy import copy
import gzip
from hashlib import file_digest, sha256
import io
import json
from pathlib import Path
import shutil
import tarfile

from runtime_identity import EXCLUDED, TEXT, core_source_identity

BASE_ROOTFS_SHA256 = "5362c8f3bb476e1498a722376e9fd4f6895b38bfac32b665faac2f1ed85bccfc"
BASE_SOURCE_SHA256 = "4ea6fa9591ecbb664f898ec516153f5329ebf714411c0902b9523ef0f15a21ae"
SOURCE = "src/lamtools_core/app/core_db.py"
BEFORE_SHA256 = "6f7b7934a5dbc1b87b14cf47b605ac5e4ef25313347d9d94a0892e94d66e49ea"
AFTER_SHA256 = "63aed911b3bd5f3ccb257891e419ab769dfc11c5d544dec7f565143acc877c53"
PREFIX = "opt/sunday/app/"


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def relative_source(name: str) -> str | None:
    path = name.removeprefix("./")
    if not path.startswith(PREFIX):
        return None
    path = path[len(PREFIX):]
    if not path.startswith(("src/", "config/", "skills/")):
        return None
    if any(part in EXCLUDED for part in path.split("/")) or path.endswith(".pyc"):
        return None
    return path


def source_fingerprint(index: dict) -> str:
    h = sha256(b"sunday-android-core-source-v1\0")
    for name, (kind, content_hash) in sorted(index.items()):
        h.update(kind + b"\0" + name.encode() + b"\0" + content_hash)
    return h.hexdigest()


def source_digest(path: str, data: bytes) -> bytes:
    if Path(path).suffix.lower() in TEXT:
        data = data.replace(b"\r\n", b"\n")
    return sha256(data).digest()


def inventory(archive: Path) -> tuple[dict, int]:
    entries = {}
    unpacked = 0
    with tarfile.open(archive, "r|gz") as tar:
        for e in tar:
            assert e.name not in entries, e.name
            content = file_digest(tar.extractfile(e), "sha256").hexdigest() if e.isfile() else None
            entries[e.name] = (
                e.mode, e.uid, e.gid, e.type, e.linkname, e.devmajor, e.devminor,
                e.size, e.mtime, e.uname, e.gname, e.pax_headers, content,
            )
            if e.isfile():
                unpacked += e.size
    return entries, unpacked


def repack(base: Path, output: Path, core: Path) -> dict:
    old_assets = base / "assets/runtime"
    original = json.loads((old_assets / "manifest.json").read_bytes())
    assert original["abi"] == "aarch64" and original["coreVersion"] == "0.3.52-a2"
    assert original["rootfsSha256"] == BASE_ROOTFS_SHA256
    assert original["coreSourceSha256"] == BASE_SOURCE_SHA256
    old = old_assets / original["rootfs"]
    assert old.stat().st_size == original["rootfsBytes"]
    assert digest(old) == BASE_ROOTFS_SHA256
    replacement = (core / SOURCE).read_bytes().replace(b"\r\n", b"\n")
    assert sha256(replacement).hexdigest() == AFTER_SHA256, "use the reviewed schema fix source"
    compile(replacement, SOURCE, "exec")
    assert not output.exists(), "provide a new output directory"
    generated = output / "assets/runtime"
    generated.mkdir(parents=True)
    new = generated / original["rootfs"]
    originals, updated = {}, {}
    sizes = None
    changed_name = None
    with tarfile.open(old, "r|gz") as tr, new.open("xb") as fd, \
         gzip.GzipFile(filename="", mode="wb", fileobj=fd, compresslevel=4, mtime=0) as gz, \
         tarfile.open(fileobj=gz, mode="w|", format=tarfile.GNU_FORMAT) as wt:
        for e in tr:
            path = relative_source(e.name)
            f = tr.extractfile(e) if e.isfile() else None
            if path and f is not None:
                data = f.read()
                originals[path] = (b"file", source_digest(path, data))
                if path == SOURCE:
                    assert sha256(data).hexdigest() == BEFORE_SHA256
                    assert sizes is None
                    sizes = (e.size, len(replacement))
                    changed_name = e.name
                    data = replacement
                    e = copy(e)
                    e.size = len(data)
                updated[path] = (b"file", source_digest(path, data))
                f = io.BytesIO(data)
            elif path and e.issym():
                originals[path] = updated[path] = (b"link", sha256(e.linkname.encode()).digest())
            elif path and e.islnk():
                raise AssertionError(f"unexpected source hard link: {path}")
            wt.addfile(e, f)
    assert sizes and changed_name
    assert source_fingerprint(originals) == BASE_SOURCE_SHA256
    assert source_fingerprint(updated) == core_source_identity(core)
    assert {key for key in originals.keys() | updated.keys() if originals.get(key) != updated.get(key)} == {SOURCE}

    # Verify output by independent reads across the entire pair of archives;
    # only the exact source entry and its size/digest may differ.
    before, old_unpacked = inventory(old)
    after, new_unpacked = inventory(new)
    assert old_unpacked == original["rootfsUnpackedBytes"]
    assert new_unpacked == old_unpacked + sizes[1] - sizes[0]
    assert {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)} == {changed_name}
    assert before[changed_name][-1] == BEFORE_SHA256
    assert after[changed_name][-1] == AFTER_SHA256
    assert before[changed_name][:7] == after[changed_name][:7]
    assert before[changed_name][8:-1] == after[changed_name][8:-1]

    manifest = dict(original)
    manifest.update(
        rootfsBytes=new.stat().st_size,
        rootfsSha256=digest(new),
        rootfsUnpackedBytes=new_unpacked,
        uncompressedBytes=original["uncompressedBytes"] + sizes[1] - sizes[0],
        coreSourceSha256=source_fingerprint(updated),
    )
    manifest["runtimeVersion"] = f"2-{manifest['coreVersion']}-{manifest['abi']}-{manifest['rootfsSha256'][:24]}"
    assert manifest["runtimeVersion"] != original["runtimeVersion"]
    assert manifest["launch"] == original["launch"]
    (generated / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")

    # Host build checks sibling JNI helpers from the already reviewed runtime.
    shutil.copytree(base / "jniLibs", output / "jniLibs")
    native = {}
    for p in (base / "jniLibs").rglob("*"):
        if p.is_file():
            relative = p.relative_to(base)
            h = digest(p)
            assert digest(output / relative) == h
            native[relative.as_posix()] = h

    receipt = {
        "outputAssets": str(output / "assets"),
        "oldRootfsSha256": BASE_ROOTFS_SHA256,
        "oldRuntimeVersion": original["runtimeVersion"],
        "newRuntimeVersion": manifest["runtimeVersion"],
        "newRootfsSha256": manifest["rootfsSha256"],
        "newCoreSourceSha256": manifest["coreSourceSha256"],
        "manifestSha256": digest(generated / "manifest.json"),
        "newRootfsBytes": manifest["rootfsBytes"],
        "newRootfsUnpackedBytes": new_unpacked,
        "sameLaunch": True,
        "beforeEntries": len(before),
        "afterEntries": len(after),
        "exactContentAndMetadataMatches": len(before) - 1,
        "changed": {changed_name: {"before": BEFORE_SHA256, "after": AFTER_SHA256}},
        "jniHelpers": native,
        "apkBuilt": False,
        "installed": False,
    }
    (output / "snapshot-schema-guest-receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8", newline="\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="previous reviewed aarch64 runtime directory (assets/ + jniLibs/)")
    parser.add_argument("--output", type=Path, required=True, help="new directory to hold the refreshed runtime")
    parser.add_argument("--core", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    print(json.dumps(repack(args.base, args.output, args.core), indent=2))
