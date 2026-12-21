from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


@pytest.mark.parametrize("arguments", ['"tauri"', '"run", "--", "tauri"'])
def test_generated_android_build_runs_cli_js_directly(tmp_path, monkeypatch, arguments):
    source = Path(__file__).resolve().parents[1] / "android-host/scripts/android_project.py"
    spec = spec_from_file_location("android_project", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    project = tmp_path / "generated"
    task = project / "buildSrc/src/main/java/com/lamtools/sunday/core/kotlin/BuildTask.kt"
    task.parent.mkdir(parents=True)
    task.write_text(
        'val executable = """npm"""\n'
        f'val args = listOf({arguments}, "android", "android-studio-script");\n',
        encoding="utf-8",
    )
    cli = tmp_path / "tauri.js"
    monkeypatch.setattr(module, "PROJECT", project)
    monkeypatch.setattr(module.shutil, "which", lambda name: str(tmp_path / "node.exe"))
    monkeypatch.setattr(module, "tauri_cli_js", lambda: cli)
    module.fix_generated_node_path()
    result = task.read_text(encoding="utf-8")
    assert f'val executable = """{(tmp_path / "node.exe").as_posix()}"""' in result
    assert f'val args = listOf("{cli.as_posix()}", "android", "android-studio-script")' in result


def _android_project():
    source = Path(__file__).resolve().parents[1] / "android-host/scripts/android_project.py"
    spec = spec_from_file_location("android_project", source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("fresh", [True, False])
def test_android_build_passes_the_validated_runtime_to_gradle(tmp_path, monkeypatch, fresh):
    import json
    import zipfile

    module = _android_project()
    assets, _, _, _ = _staged_runtime(tmp_path, module, monkeypatch)
    apk = tmp_path / "app.apk"
    apk.touch()
    monkeypatch.setattr(module, "fix_generated_node_path", lambda: None)
    monkeypatch.setattr(module, "tauri_cli", lambda: ["tauri"])
    monkeypatch.setattr(module, "PROJECT", tmp_path / "generated")
    monkeypatch.setattr(module, "apk_candidates", lambda debug: [apk])
    monkeypatch.setattr(module, "android_input_sha256", lambda: "a" * 64)
    verified = []
    monkeypatch.setattr(module, "verify", lambda path, *, target, expected: verified.append((path, target)) or 0)

    def run(command, cwd, env, timeout):
        assert env["SUNDAY_RT_ABI"] == "aarch64"
        assert env["SUNDAY_RT_ASSETS"] == str(assets.resolve())
        stamp = module.PROJECT / "app/src/main" / module.APK_BUILD_ASSET
        identity = json.loads(stamp.read_text(encoding="utf-8"))
        if not fresh:
            identity["buildId"] = "0" * 32
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr(module.APK_BUILD_ASSET, json.dumps(identity))
        return 0

    monkeypatch.setattr(module, "run", run)
    assert module.build({"SUNDAY_RT_ASSETS": str(assets)}, debug=True, target="aarch64", timeout=60) == (
        module.EXIT_OK if fresh else module.EXIT_BUILD
    )
    assert verified == ([(apk, "aarch64")] if fresh else [])


@pytest.mark.parametrize("case", [
    "complete", "no_rootfs", "different_target", "changed_archive", "different_elf", "changed_android_inputs",
])
def test_android_apk_verification_binds_embedded_runtime(tmp_path, monkeypatch, case):
    import json
    import zipfile

    module = _android_project()
    assets, rootfs, manifest, _ = _staged_runtime(tmp_path, module, monkeypatch)
    monkeypatch.setattr(module, "android_input_sha256", lambda: "a" * 64)
    apk = tmp_path / "app.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr(module.APK_BUILD_ASSET, json.dumps({
            "buildId": "1" * 32,
            "variant": "debug",
            "abi": "aarch64",
            "inputSha256": ("b" if case == "changed_android_inputs" else "a") * 64,
        }))
        archive.writestr("lib/arm64-v8a/libsunday_android_host_lib.so", _elf("aarch64"))
        archive.writestr("classes.dex", b"LifecycleBridge MainActivity SundayOverlayService")
        for path in (assets.parent / "jniLibs/arm64-v8a").iterdir():
            data = _elf("x86_64") if (case, path.name) == ("different_elf", "libandroid-shmem.so") else path.read_bytes()
            archive.writestr(f"lib/arm64-v8a/{path.name}", data)
        archive.writestr("assets/runtime/manifest.json", json.dumps(manifest))
        if case != "no_rootfs":
            if case == "changed_archive":
                rootfs = b"x" + rootfs[1:]  # Same length, different digest.
            archive.writestr("assets/runtime/rootfs-aarch64.targz", rootfs)
    expected = module.EXIT_OK if case == "complete" else module.EXIT_BUILD
    target = "x86_64" if case == "different_target" else "aarch64"
    assert module.verify(apk, target=target) == expected


def _elf(abi):
    machine = {"aarch64": 183, "x86_64": 62}[abi]
    return b"\x7fELF\x02\x01\x01" + bytes(11) + machine.to_bytes(2, "little")


def _staged_runtime(tmp_path, module, monkeypatch):
    import hashlib
    import json
    assets = tmp_path / "assets"
    runtime = assets / "runtime"
    runtime.mkdir(parents=True)
    rootfs = b"fixture runtime"
    (runtime / "rootfs-aarch64.targz").write_bytes(rootfs)
    for name in ("libproot.so", "libproot-loader.so", "libtalloc.so", "libandroid-shmem.so"):
        jni = tmp_path / "jniLibs/arm64-v8a"
        jni.mkdir(parents=True, exist_ok=True)
        (jni / name).write_bytes(_elf("aarch64"))
    manifest = {
        "abi": "aarch64",
        "rootfs": "rootfs-aarch64.targz",
        "rootfsBytes": len(rootfs),
        "rootfsSha256": hashlib.sha256(rootfs).hexdigest(),
        "runtimeVersion": "2-0.3.52-a2-aarch64-" + hashlib.sha256(rootfs).hexdigest()[:24],
        "coreVersion": "0.3.52-a2",
        "coreSourceSha256": "1" * 64,
    }
    monkeypatch.setattr(module, "checkout_core_version", lambda: "0.3.52-a2")
    monkeypatch.setattr(module, "checkout_core_identity", lambda: "1" * 64, raising=False)

    def write_manifest():
        (runtime / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    write_manifest()
    return assets, rootfs, manifest, write_manifest


def test_android_preflight_refuses_same_version_different_core(tmp_path, monkeypatch):
    module = _android_project()
    assets, _, manifest, write_manifest = _staged_runtime(tmp_path, module, monkeypatch)
    manifest["coreSourceSha256"] = "2" * 64
    write_manifest()
    assert module.check_runtime_matches_core({"SUNDAY_RT_ASSETS": str(assets)}, "aarch64") == module.EXIT_ENV


def test_android_preflight_refuses_cross_abi_runtime(tmp_path, monkeypatch):
    module = _android_project()
    assets, _, _, _ = _staged_runtime(tmp_path, module, monkeypatch)
    assert module.check_runtime_matches_core(
        {"SUNDAY_RT_ASSETS": str(assets), "SUNDAY_RT_ABI": "aarch64"}, "x86_64"
    ) == module.EXIT_ENV


def test_android_preflight_binds_all_native_runtime_libraries(tmp_path, monkeypatch):
    module = _android_project()
    assets, _, _, _ = _staged_runtime(tmp_path, module, monkeypatch)
    assert module.check_runtime_matches_core({"SUNDAY_RT_ASSETS": str(assets)}, "aarch64") == module.EXIT_OK
    # The normal developer mistake: a different emulator build's dependency was copied here.
    (tmp_path / "jniLibs/arm64-v8a/libtalloc.so").write_bytes(_elf("x86_64"))
    assert module.check_runtime_matches_core({"SUNDAY_RT_ASSETS": str(assets)}, "aarch64") == module.EXIT_ENV



def test_source_fingerprint_matches_packaged_tree_not_line_endings_or_caches(tmp_path):
    from importlib.util import module_from_spec, spec_from_file_location
    source = Path(__file__).resolve().parents[1] / "android-runtime/tools/runtime_identity.py"
    spec = spec_from_file_location("android_runtime_identity", source)
    identity = module_from_spec(spec)
    spec.loader.exec_module(identity)
    for name in ("windows", "staged"):
        root = tmp_path / name
        for folder in ("src/lamtools_core", "config", "skills"):
            (root / folder).mkdir(parents=True)
    windows, staged = tmp_path / "windows", tmp_path / "staged"
    file = "src/lamtools_core/__init__.py"
    (windows / file).write_bytes(b"VALUE = 1\r\n")
    (windows / "src/stale.pyc").write_bytes(b"bytecode")
    (staged / file).write_bytes(b"VALUE = 1\n")
    assert identity.core_source_identity(windows) == identity.core_source_identity(staged)
    (staged / file).write_bytes(b"VALUE = 2\n")
    assert identity.core_source_identity(windows) != identity.core_source_identity(staged)
