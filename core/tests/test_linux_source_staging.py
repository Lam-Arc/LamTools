"""Exercise the Linux source archive without installing any toolchains."""

import io
import shlex
import subprocess
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def manifest(path: str) -> dict:
    return tomllib.loads((ROOT / path).read_text(encoding="utf-8"))


# user:“优化现有的，但是不加新功能”+(用真实打包清单验证必需源码、锁文件和旧构建产物的边界。)
def test_linux_source_staging(tmp_path: Path) -> None:
    workspace = manifest("core/sunday-core/Cargo.toml")["workspace"]
    desktop = ROOT / "core/desktop/src-tauri"
    dependencies = manifest("core/desktop/src-tauri/Cargo.toml")["dependencies"]
    required = {
        "core/desktop/src-tauri/Cargo.toml",
        "core/desktop/src-tauri/Cargo.lock",
        "core/sunday-core/Cargo.toml",
        "core/sunday-core/Cargo.lock",
        "core/sunday-core/crates/sunday-core-db/src/lib.rs",
        "core/p2p-status/src/lib.rs",
        "core/p2p-status/Cargo.lock",
        "core/desktop/package-lock.json",
        "core/ui/package-lock.json",
        "wiki/README.md",
    }
    for member in workspace["members"]:
        required.add(f"core/sunday-core/{member}/Cargo.toml")
    for spec in dependencies.values():
        if isinstance(spec, dict) and "path" in spec:
            path = (desktop / spec["path"] / "Cargo.toml").resolve()
            required.add(path.relative_to(ROOT).as_posix())
    targets = manifest("core/pyproject.toml")["tool"]["hatch"]["build"]["targets"]
    for source in targets["wheel"]["force-include"]:
        path = ROOT / "core" / source
        assert path.exists()
        required.add(f"core/{source}" + ("/fixture" if path.is_dir() else ""))

    stale = {
        "core/desktop/artifacts/old-installer.exe",
        "core/desktop/src-tauri/target/release/Sunday",
        "core/sunday-core/target/release/libsunday_core_db.so",
        "core/p2p-status/target/debug/old",
        "core/runtime/windows-sandbox/node_modules/old",
    }
    script = (ROOT / "scripts/package-linux.sh").read_text(encoding="utf-8")
    # Pass just the archive operands to tar, never run the build or its cleanup.
    operands = script.split('tar -C "$ROOT"', 1)[1].split("| tar", 1)[0]
    args = shlex.split(operands.replace("\\\n", " "))
    index = args.index("-cf")
    assert all(arg.startswith("--exclude=") for arg in args[:index])
    assert args[index + 1] == "-"
    for name in args[index + 2 :]:
        assert not name.startswith("-") and (ROOT / name).resolve().is_relative_to(ROOT)
        assert (ROOT / name).exists()
        if (ROOT / name).is_dir():
            (tmp_path / name).mkdir(parents=True, exist_ok=True)
        else:
            required.add(name)
    for name in required | stale:
        path = tmp_path / name
        assert path.resolve().is_relative_to(tmp_path.resolve())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    raw = subprocess.check_output(["tar", *args], cwd=tmp_path)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        files = {member.name for member in archive if member.isfile()}
    assert not required - files, sorted(required - files)
    assert not stale & files, sorted(stale & files)
