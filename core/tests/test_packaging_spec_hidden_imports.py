"""The frozen backend must not pin hidden imports that do not exist.

The 2026-11-16 package log carried ten ``ERROR: Hidden import ... not found``
lines (``lamtools_core.sub_session``, ``lamtools_core.plugins.engine``, ...).
They came from stale spec entries left over from the plugin-system rename — the
modules live under ``lamtools_core.plugin_system`` or no longer exist at all.
A stale entry does not fail the build, but it buries a real "module missing"
error in noise, so the spec is checked here instead of re-adding names.
"""

from __future__ import annotations

import ast
from pathlib import Path

SPEC = Path(__file__).resolve().parents[1] / "lamtools-core-backend.spec"
SRC = SPEC.parent / "src"


def _pinned_core_modules() -> list[str]:
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "_hiddenimports"
            for target in node.targets
        ):
            return [str(item) for item in ast.literal_eval(node.value)]
    raise AssertionError("_hiddenimports not found in the spec")


def test_every_pinned_lamtools_core_module_exists() -> None:
    missing = []
    for name in _pinned_core_modules():
        if not name.startswith("lamtools_core."):
            continue
        rel = Path(*name.split("."))
        source = (SRC / rel).with_suffix(".py")
        package = SRC / rel / "__init__.py"
        if not source.is_file() and not package.is_file():
            missing.append(name)

    assert not missing, f"spec pins modules that do not exist: {missing}"



def test_bundled_plugin_data_excludes_local_build_outputs(tmp_path: Path) -> None:
    import os

    plugin = tmp_path / "network-exploration"
    bundled = (
        "plugin.json",
        "bin/sunday-network-controller.exe",
        "resources/engines/mihomo.exe",
        "ui/page.mjs",
    )
    excluded = (
        "controller/target/debug/cache",
        "ui/node_modules/package/index.js",
        "__pycache__/backend.pyc",
        "bin/sunday-network-controller.exe.previous-deadbeef",
    )
    for relative in (*bundled, *excluded):
        path = plugin / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    tree = ast.parse(SPEC.read_text(encoding="utf-8"))
    loop = next(node for node in tree.body if isinstance(node, ast.For)
                and isinstance(node.target, ast.Name) and node.target.id == "_plugin_dir")
    scope = {
        "_BUNDLED_PLUGINS_ROOT": tmp_path,
        "_EXCLUDED_BUNDLED_PLUGINS": set(),
        "_datas": [],
        "Path": Path,
        "os": os,
    }
    exec(compile(ast.Module(body=[loop], type_ignores=[]), str(SPEC), "exec"), scope)
    expected = {
        (str(plugin / relative), str(Path("resources/plugins/bundled/network-exploration") / Path(relative).parent))
        for relative in bundled
    }
    assert set(scope["_datas"]) == expected
