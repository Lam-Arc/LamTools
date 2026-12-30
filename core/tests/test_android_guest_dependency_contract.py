"""Prevent the Android wheel set from drifting away from Core's Linux requirements."""
from pathlib import Path
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def test_android_guest_includes_all_core_linux_requirements():
    core = Path(__file__).resolve().parents[1]
    project = tomllib.loads((core / 'pyproject.toml').read_text(encoding='utf-8'))['project']
    guest = {}
    for line in (core / 'android-runtime/tools/requirements.txt').read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#'):
            requirement = Requirement(line)
            guest[canonicalize_name(requirement.name)] = requirement
    environment = {'sys_platform': 'linux', 'platform_machine': 'aarch64',
                   'python_version': '3.14', 'python_full_version': '3.14.10'}
    missing = []
    for text in project['dependencies'] + project['optional-dependencies']['server']:
        required = Requirement(text)
        if required.marker and not required.marker.evaluate(environment):
            continue
        name = canonicalize_name(required.name)
        installed = guest.get(name)
        # Android selects uvicorn's WebSocket dependency explicitly rather than
        # pulling in all of the desktop/server acceleration extras.
        extras = set() if name == 'uvicorn' else required.extras
        if (installed is None or installed.specifier != required.specifier
                or not extras.issubset(installed.extras)):
            missing.append(str(required))
    assert not missing, f'Android guest lacks Core requirements: {missing}'
    assert 'websockets' in guest and 'certifi' in guest


def test_runtime_manifest_cannot_reuse_a_guest_built_with_old_requirements():
    import importlib.util
    import pytest

    script = Path(__file__).resolve().parents[1] / 'android-host/scripts/android_project.py'
    spec = importlib.util.spec_from_file_location('android_project', script)
    project = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(project)
    manifest = {
        'abi': 'aarch64', 'coreVersion': '0.3.52-a2', 'coreSourceSha256': 'a' * 64,
        'rootfs': 'rootfs-aarch64.targz', 'rootfsBytes': 1, 'rootfsSha256': 'b' * 64,
        'runtimeVersion': '2-0.3.52-a2-aarch64-' + 'b' * 24,
    }
    for old in (None, 'c' * 64):
        if old is not None:
            manifest['runtimeRequirementsSha256'] = old
        with pytest.raises(ValueError, match='requirements'):
            project.validate_runtime_manifest(manifest, 'aarch64', '0.3.52-a2', 'a' * 64, 'd' * 64)
    manifest['runtimeRequirementsSha256'] = 'd' * 64
    assert project.validate_runtime_manifest(manifest, 'aarch64', '0.3.52-a2', 'a' * 64, 'd' * 64) == (
        'rootfs-aarch64.targz', 1, 'b' * 64)


def test_runtime_fingerprint_is_stable_for_rust_checkout_line_endings(tmp_path):
    import importlib.util

    script = Path(__file__).resolve().parents[1] / 'android-runtime/tools/runtime_identity.py'
    spec = importlib.util.spec_from_file_location('runtime_identity', script)
    identity = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(identity)
    root = tmp_path / 'core'
    (root / 'src/lamtools_core').mkdir(parents=True)
    (root / 'src/lamtools_core/__init__.py').write_bytes(b'')
    (root / 'config').mkdir()
    (root / 'skills').mkdir()
    rust = root / 'src/lamtools_core/controller.rs'
    binary = root / 'src/lamtools_core/payload.bin'
    rust.write_bytes(b'fn main() {}\n')
    binary.write_bytes(b'bytes\n')
    canonical = identity.core_source_identity(root)
    rust.write_bytes(b'fn main() {}\r\n')
    assert identity.core_source_identity(root) == canonical
    binary.write_bytes(b'bytes\r\n')
    assert identity.core_source_identity(root) != canonical
