"""Static contract checks for the Sunday backend plugin packaging boundary."""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = (ROOT / "core" / "lamtools-core-backend.spec").read_text(encoding="utf-8")
PACKAGE_SCRIPT = (ROOT / "scripts" / "package.ps1").read_text(encoding="utf-8")
RELEASE_WORKFLOW = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
EXCLUDED_PLUGINS = {"workflow"}


def _candidate_skill_roots(root: Path) -> list[Path]:
    """找出所有可能已经有 .agents/skills 的检出目录（主仓库 + 各工作树）。"""
    roots = [root]
    try:
        output = subprocess.run(
            ["git", "worktree", "list", "--porcelain", "-z"],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        if output.returncode == 0:
            for line in output.stdout.split("\0"):
                if line.startswith("worktree "):
                    roots.append(Path(line[len("worktree "):]))
    except (OSError, subprocess.SubprocessError):
        pass
    return roots


# user:“优化现有的，但是不加新功能”+(只读取发布说明，不能把其他检出的配置复制进当前工作树。)
def _find_release_skill(roots: list[Path]) -> Path | None:
    for root in roots:
        guide = root / ".agents" / "skills" / "release-lamtools" / "SKILL.md"
        if guide.is_file():
            return guide
    return None


def test_guide_lookup_preserves_unrelated_material(tmp_path: Path) -> None:
    here, other = tmp_path / "local", tmp_path / "other"
    shared = Path(".agents/skills/other/SKILL.md")
    guide = Path(".agents/skills/release-lamtools/SKILL.md")
    for root in (here, other):
        (root / shared).parent.mkdir(parents=True)
        (root / shared).write_text(root.name, encoding="utf-8")
    roots = [here, other]
    assert _find_release_skill(roots) is None
    (other / guide).parent.mkdir()
    (other / guide).write_text("reference", encoding="utf-8")
    assert _find_release_skill(roots) == other / guide
    assert (here / shared).read_text(encoding="utf-8") == here.name
    assert not (here / guide).exists()
    (here / guide).parent.mkdir()
    (here / guide).write_text("local", encoding="utf-8")
    assert _find_release_skill(roots) == here / guide


def _declared_plugin_lists(script: str) -> list[set[str]]:
    """Every ``foreach (... in @("a", "b"))`` plugin list in a PowerShell step.

    Pinning the whole loop text made these checks fail whenever the list grew,
    even though a longer exclusion list is strictly safer.  Parsing the lists
    keeps the contract about which plugins are excluded/required, and lets the
    local script and the release workflow be compared with each other.
    """
    return [
        {item.strip().strip('"') for item in match.split(",") if item.strip().strip('"')}
        for match in re.findall(r'foreach \(\$\w+ in @\(([^)]*)\)\)', script)
    ]


def _excluded_plugins(script: str) -> set[str]:
    matches = [names for names in _declared_plugin_lists(script) if "workflow" in names]
    assert len(matches) == 1, "each build path must declare exactly one excluded plugin list"
    return matches[0]


def _required_plugins(script: str) -> set[str]:
    matches = [names for names in _declared_plugin_lists(script) if "imagegen" in names]
    assert len(matches) == 1, "each build path must declare exactly one required plugin list"
    return matches[0]


def _spec_excluded_plugins(spec: str) -> set[str]:
    match = re.search(r"_EXCLUDED_BUNDLED_PLUGINS\s*=\s*(\{[^\n]+\})", spec)
    assert match, "spec must declare the excluded bundled plugin set"
    value = ast.literal_eval(match.group(1))
    assert isinstance(value, set)
    return {str(item) for item in value}


def test_spec_excludes_optional_plugins_and_drops_workflow_hidden_imports() -> None:
    assert _spec_excluded_plugins(SPEC) == EXCLUDED_PLUGINS
    assert not re.search(r'"lamtools_core\.plugins\.bundled\.workflow(?:\.|")', SPEC)


def test_spec_embeds_manifest_declared_websearch_python_handler() -> None:
    assert '"lamtools_core.plugins.bundled.websearch.backend.operations"' in SPEC


def test_local_packaging_boundary_checks_excluded_and_required_plugins() -> None:
    excluded = _excluded_plugins(PACKAGE_SCRIPT)
    required = _required_plugins(PACKAGE_SCRIPT)

    assert EXCLUDED_PLUGINS <= excluded
    assert {"imagegen", "websearch"} <= required
    # A plugin cannot be both required and forbidden: that combination would
    # make the build fail no matter what the spec embedded.
    assert not (excluded & required)


def test_release_workflow_boundary_checks_excluded_and_required_plugins() -> None:
    excluded = _excluded_plugins(RELEASE_WORKFLOW)
    required = _required_plugins(RELEASE_WORKFLOW)

    assert EXCLUDED_PLUGINS <= excluded
    assert {"imagegen", "websearch"} <= required
    assert not (excluded & required)
    # The local script and CI must enforce the same boundary; a plugin checked
    # in one place and not the other ships silently.
    assert excluded == _excluded_plugins(PACKAGE_SCRIPT)
    assert required == _required_plugins(PACKAGE_SCRIPT)


def test_release_skill_documents_the_same_plugin_boundary() -> None:
    guide = _find_release_skill(_candidate_skill_roots(ROOT))
    if guide is None:
        pytest.fail("各工作树都缺少 .agents/skills/release-lamtools/SKILL.md，无法核实发布说明。", pytrace=False)
    release_skill = guide.read_text(encoding="utf-8")
    assert "`resources/plugins/bundled/workflow`" in release_skill
    required_line = re.search(r"(?m)^- Still contains (.+)$", release_skill)
    assert required_line, "release skill must explicitly list the required bundled plugins"
    required_plugins = re.findall(r"`([^`]+)`", required_line.group(1))
    assert len(required_plugins) == 3
    assert set(required_plugins) == {"git", "websearch", "imagegen"}
    assert "四个必要内置插件" not in release_skill
