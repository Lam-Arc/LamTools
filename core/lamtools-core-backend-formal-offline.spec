# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Sunday Core backend sidecar.

Build:
    pyinstaller lamtools-core-backend.spec

The built exe is a thin FastAPI server started by the Tauri shell.
It does NOT manage windows, ports, or idle detection.

Requires the frontend to be built first (optional — for SPA fallback):
    cd core/desktop && npm run build
"""

import os
import sys
import shutil
from pathlib import Path

_SPEC_ROOT = Path(__file__).resolve().parent if "__file__" in globals() else Path.cwd()
_PROJECT_ROOT = _SPEC_ROOT
_BUNDLED_PLUGINS_ROOT = _PROJECT_ROOT / "src" / "lamtools_core" / "plugins" / "bundled"
_BUILTIN_SKILLS_ROOT = _PROJECT_ROOT / "skills"
_EXCLUDED_BUNDLED_PLUGINS = {"workflow"}
_IS_WINDOWS = os.name == "nt"
# (正式 Windows 包内必须包含控制器、已校验内核和许可证)。
if _IS_WINDOWS:
    # Isolated release reconstruction: unrelated network-plugin inputs stay
    # byte-identical to the already accepted public v0.3.53 installer.
    import hashlib
    import json
    _inputs = Path(os.environ["SUNDAY_OFFLINE_VERIFIED_PLUGIN_ROOT"])
    _receipt = _inputs / "network-plugin-official-receipt.json"
    assert hashlib.sha256(_receipt.read_bytes()).hexdigest() == '48a48c5941708c959987c4a7b6d46ed17253f5c4893ddbe83e0a78f265545380'
    _bundle = _inputs / "pinned-published-plugin" / "network-exploration"
    for _relative, _want in json.loads(_receipt.read_text(encoding="utf-8")).items():
        _item = _bundle / _relative
        if not _item.is_file() or hashlib.sha256(_item.read_bytes()).hexdigest() != _want:
            raise RuntimeError("Pinned public network input changed")
else:
    _EXCLUDED_BUNDLED_PLUGINS.add("network-exploration")
_BACKEND_NAME = "SundayCore.exe" if _IS_WINDOWS else "SundayCore"
# PyInstaller only embeds executable icons on Windows/macOS.  Passing a PNG
# on Linux makes older bootloader versions attempt an unsupported conversion;
# the Linux Tauri icon is configured separately in tauri.conf.json.
_BACKEND_ICON = "desktop/app-icon.ico" if _IS_WINDOWS else None
# UPX is optional.  The native Linux build must not depend on a Windows-only
# compressor being present, while retaining the existing optimization when it
# is installed on Windows.
_USE_UPX = shutil.which("upx") is not None


def _backend_win_version_info():
    """Windows version resource for the backend sidecar (None off Windows).

    The Windows installer deploys this executable as ``sunday-core.exe`` (the
    rename itself happens in ``desktop/installer/build-installer.ps1``, because
    the local build and CI reference the PyInstaller artifact by its build-time
    name).  A rename cannot add a resource, so the display strings are embedded
    here, on the artifact, before the installer picks it up: FileDescription is
    what Task Manager shows in the Processes tab, and ProductName ties the
    backend to the product it belongs to.

    The version is read from the desktop app config so it never drifts from the
    application version.
    """
    if not _IS_WINDOWS:
        return None

    import json

    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    _config = _PROJECT_ROOT / "desktop" / "src-tauri" / "tauri.conf.json"
    try:
        _version = str(json.loads(_config.read_text(encoding="utf-8")).get("version") or "0.0.0")
    except Exception:
        _version = "0.0.0"

    _numeric = [int(part) for part in _version.split("-")[0].split("+")[0].split(".") if part.isdigit()][:4]
    while len(_numeric) < 4:
        _numeric.append(0)
    _filevers = tuple(_numeric)

    return VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=_filevers,
            prodvers=_filevers,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,
            fileType=0x1,
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo(
                [
                    StringTable(
                        "040904B0",
                        [
                            StringStruct("CompanyName", "lamtools"),
                            StringStruct("FileDescription", "Sunday Core Backend"),
                            StringStruct("FileVersion", _version),
                            StringStruct("InternalName", "sunday-core"),
                            StringStruct("OriginalFilename", "sunday-core.exe"),
                            StringStruct("ProductName", "Sunday"),
                            StringStruct("ProductVersion", _version),
                        ],
                    )
                ]
            ),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

# ---------------------------------------------------------------------------
# Bundled data files
# ---------------------------------------------------------------------------
_datas: list[tuple[str, str]] = [
    # Frontend SPA (built by Vite) — optional, for SPA fallback
    (str(_PROJECT_ROOT / "desktop" / "dist"), "frontend"),
    # Bundled default resources — seeded into the user config directory on
    # first run (config/defaults.py) and read as fallbacks at runtime.
    (str(_PROJECT_ROOT / "config" / "resources"), "config/resources"),
    (str(_PROJECT_ROOT / "config" / "command"), "config/command"),
    (str(_PROJECT_ROOT / "config" / "llm_adapters"), "config/llm_adapters"),
    # 只读文档集随包分发。
    (str(_PROJECT_ROOT.parent / "wiki"), "resources/wiki"),
    # (UIA 助手是 PowerShell 脚本不是 .py，
    # 必须显式打进后端包，否则安装版读不到无障碍树)。
    (
        str(_PROJECT_ROOT / "src" / "lamtools_core" / "computer_use" / "uia_helper.ps1"),
        "lamtools_core/computer_use",
    ),

]

# Built-in Skills and their shared companion runtimes. Add files explicitly so
# source-tree bytecode caches can never leak into the packaged Skill bundle.
for _skill_file in sorted(_BUILTIN_SKILLS_ROOT.rglob("*")):
    if not _skill_file.is_file():
        continue
    _relative = _skill_file.relative_to(_BUILTIN_SKILLS_ROOT)
    if "__pycache__" in _relative.parts or _skill_file.suffix.casefold() in {".pyc", ".pyo"}:
        continue
    _datas.append(
        (
            str(_skill_file),
            str(Path("resources") / "skills" / _relative.parent),
        )
    )

# Core-owned bundled plugins ship with the backend.  The workflow plugin
# remains optional source-only and must not be embedded in the installer.
for _plugin_dir in sorted(_BUNDLED_PLUGINS_ROOT.iterdir()):
    if _IS_WINDOWS and _plugin_dir.name == "network-exploration":
        _plugin_dir = _bundle
    if not _plugin_dir.is_dir() or _plugin_dir.name in _EXCLUDED_BUNDLED_PLUGINS:
        continue
    # (安装包保留控制器和引擎，排除本地调试缓存及旧副本)。
    for _directory, _subdirs, _files in os.walk(_plugin_dir):
        _subdirs[:] = sorted(name for name in _subdirs
                             if name not in {"target", "node_modules", "__pycache__", ".git"})
        _source_dir = Path(_directory)
        _destination = Path("resources/plugins/bundled") / _plugin_dir.name / _source_dir.relative_to(_plugin_dir)
        for _name in sorted(_files):
            if _name.casefold().endswith((".pyc", ".pyo")) or ".exe.previous-" in _name.casefold():
                continue
            _datas.append((str(_source_dir / _name), str(_destination)))

# ---------------------------------------------------------------------------
# Hidden imports — every submodule reachable in lamtools_core
# (every module under src/lamtools_core + 3rd-party runtime deps;
#  the explicit list below is what the spec actually pins)
# ---------------------------------------------------------------------------
_hiddenimports = [
    # === bootstrap (imported before lamtools_core) ===
    "lamtools_boot",
    "lamtools_boot.import_hook",
    "lamtools_boot.overrides",
    # === 3rd-party runtime dependencies ===
    "httpx",
    # (插件动态导入的 requests 必须进入冻结桌面包)。
    "requests",
    "httpcore",
    "sqlalchemy",
    "sqlalchemy.ext.asyncio",
    # Conditional import inside sqlalchemy.util.concurrency: static analysis can
    # miss it, so it is listed explicitly.
    "greenlet",
    "aiosqlite",
    "aiosqlite.core",
    "sqlite3",
    "docx",
    "pypdf",
    "openpyxl",
    "openpyxl.cell",
    "openpyxl.chart",
    "openpyxl.styles",
    "openpyxl.utils",
    "pptx",
    "pptx.chart",
    "pptx.enum",
    "pptx.oxml",
    "fitz",
    "pymupdf",
    # HTTP server stack
    "fastapi",
    "starlette",
    "starlette.routing",
    "uvicorn",
    "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.logging",
    # Form/multipart parsing (FastAPI requires python-multipart at import time)
    "python_multipart",
    # Misc
    "multiprocessing",
    "asyncio",
    "websockets",
    # (只带共享运行依赖，不内置市场插件)。
    "cryptography.hazmat.primitives.ciphers.aead",

    # === lamtools_core top-level modules ===
    "lamtools_core",
    "lamtools_core.agent",
    "lamtools_core.checkpoint",
    "lamtools_core.cli",
    "lamtools_core.composer_commands",
    "lamtools_core.context_compaction",
    "lamtools_core.skills",
    "lamtools_core.sub_agent",
    # 更新脚本用 --compact-sync-journal 调用；入口在函数内导入，显式列出来避免漏打包。
    "lamtools_core.sync_journal_maintenance",
    "lamtools_core.tokens",

    # === lamtools_core top-level packages ===

    # === app/ submodules ===
    "lamtools_core.app.agent_app",
    "lamtools_core.app.approval_resolution",
    "lamtools_core.app.base_agent",
    "lamtools_core.app.cli_live",
    "lamtools_core.app.command_execution",
    "lamtools_core.app.core_db",
    "lamtools_core.app.core_session_store",
    "lamtools_core.app.default_agent",
    "lamtools_core.app.durable_operations",
    "lamtools_core.app.event_store",
    "lamtools_core.app.factory",
    "lamtools_core.app.http_agent_app",
    "lamtools_core.app.http_agent_server",
    "lamtools_core.app.live_approval",
    "lamtools_core.app.live_client",
    "lamtools_core.app.live_hub",
    "lamtools_core.app.live_member",
    "lamtools_core.app.live_operations",
    "lamtools_core.app.live_protocol",
    "lamtools_core.app.live_router",
    "lamtools_core.app.operation_catalog",
    "lamtools_core.app.operation_groups",
    "lamtools_core.app.persistence_host",
    "lamtools_core.app.project_context",
    "lamtools_core.app.project_store",
    "lamtools_core.app.queue_state", "lamtools_core.app.rust_db",
    "lamtools_core.app.snapshot_store",
    "lamtools_core.app.sqlite_write",
    "lamtools_core.app.turn_acceptance",

    # === attachment/ submodules ===
    "lamtools_core.attachment.files",
    "lamtools_core.attachment.http",
    "lamtools_core.attachment.service",
    "lamtools_core.attachment.store",

    # === direct/ submodules（调用台：直调服务、执行器、历史、RPC）===
    "lamtools_core.direct",
    "lamtools_core.direct.executor",
    "lamtools_core.direct.operations",
    "lamtools_core.direct.service",
    "lamtools_core.direct.store",

    # === config/ submodules ===
    "lamtools_core.config.operations",
    "lamtools_core.config.provider_store",
    "lamtools_core.config.settings_store",
    "lamtools_core.config.model_store",
    "lamtools_core.config.root",
    "lamtools_core.config.defaults",

    # === event/ submodules ===
    "lamtools_core.event.run_item",
    "lamtools_core.event.runtime_projection",

    # === http/ submodules ===
    "lamtools_core.http.routes",

    # === kernel/ submodules ===
    "lamtools_core.kernel.display",
    "lamtools_core.kernel.errors",
    "lamtools_core.kernel.kit",
    "lamtools_core.kernel.loop",
    "lamtools_core.kernel.policy",
    "lamtools_core.kernel.state",
    "lamtools_core.kernel.tracing",

    # === llm/ submodules ===
    "lamtools_core.llm.adapter",
    "lamtools_core.llm.helpers",
    "lamtools_core.llm.policy",
    "lamtools_core.llm.profiles",
    "lamtools_core.llm.reasoning",
    "lamtools_core.llm.retry",
    "lamtools_core.llm.shallow_thinking",

    # === mcp/ submodules ===
    "lamtools_core.mcp.client",
    "lamtools_core.mcp.config",
    "lamtools_core.mcp.registry",
    "lamtools_core.mcp.schemas",

    # === member/ submodules ===
    "lamtools_core.member.kit",
    "lamtools_core.member.manifest",
    "lamtools_core.member.registry",

    # === bundled plugin handlers ===
    # The plugin host lives in lamtools_core.plugin_system and is reached
    # through ordinary imports. Do not pin the retired lamtools_core.plugins.*
    # names here: the frozen build reports each as "Hidden import not found"
    # (ten such lines in the 2026-11-16 log), burying real missing modules.
    # Manifest-declared plugin handlers are imported dynamically and therefore
    # must be explicit PyInstaller roots. Copying plugin data alone does not
    # make this Python module importable from the frozen application.
    "lamtools_core.plugins.bundled.websearch.backend.operations",
    "lamtools_core.plugins.bundled.study",
    "lamtools_core.plugins.bundled.study.backend",
    "lamtools_core.plugins.bundled.study.store",
    "lamtools_core.plugins.bundled.study.exams",
    "lamtools_core.plugins.bundled.study.marks",
    "lamtools_core.plugins.bundled.study.lexicon",
    # === project/ submodules ===

    # === run_event/ submodules ===
    "lamtools_core.run_event.hub",

    # === runtime/ submodules ===
    "lamtools_core.runtime.arrange",
    "lamtools_core.runtime.audit",
    "lamtools_core.runtime.background_processes",
    "lamtools_core.runtime.evidence",
    "lamtools_core.runtime.goal",
    "lamtools_core.runtime.observer",
    "lamtools_core.runtime.persistent_process_store",
    "lamtools_core.runtime.plan",

    # === tool/ submodules ===
    "lamtools_core.tool.approval",
    "lamtools_core.tool.approval_continuation",
    "lamtools_core.tool.command",
    "lamtools_core.tool.command_runner",
    "lamtools_core.tool.command_tools",
    "lamtools_core.tool.default_toolbox",
    "lamtools_core.tool.document_normalize",
    "lamtools_core.tool.durable_tools",
    "lamtools_core.tool.git_tools",
    "lamtools_core.tool.loadtools",
    "lamtools_core.tool.mcp_tools",
    "lamtools_core.tool.permission",
    "lamtools_core.tool.spreadsheet",
    "lamtools_core.tool.sub_agent_runner",
    "lamtools_core.tool.web_tools",
    "lamtools_core.tool.workspace",
    "lamtools_core.tool.workspace_files",
    "lamtools_core.app.security",
    "lamtools_core.app.session_autotitle",
    "lamtools_core.artifact.registry",
    "lamtools_core.config.agents_md",
    "lamtools_core.config.id_validation",
    "lamtools_core.config.imagegen_store",
    "lamtools_core.config.migrate_projects",
    "lamtools_core.config.retry_store",
    "lamtools_core.config.subagent_prompt",
    "lamtools_core.llm.model_capabilities",
    "lamtools_core.mem.library",
    "lamtools_core.tool.memory_tools",
    "lamtools_core.tool.image_tools",
    "lamtools_core.tool.search.baidu",
    "lamtools_core.tool.search.bing",
    "lamtools_core.tool.search.duckduckgo",
    "lamtools_core.tool.search.external",
    "lamtools_core.tool.search.factory",
    "lamtools_core.tool.search.protocol",
    "lamtools_core.update.checker",
    "lamtools_core.update.installer",
    "lamtools_core.update.operations",
    "lamtools_core.app",
    "lamtools_core.attachment",
    "lamtools_core.config",
    "lamtools_core.event",
    "lamtools_core.http",
    "lamtools_core.kernel",
    "lamtools_core.llm",
    "lamtools_core.mcp",
    "lamtools_core.member",
    "lamtools_core.plugins",
    "lamtools_core.project",
    "lamtools_core.prompt",
    "lamtools_core.provider",
    "lamtools_core.run_event",
    "lamtools_core.runtime",
    "lamtools_core.session",
    "lamtools_core.snapshot",
    "lamtools_core.tool",
    "lamtools_core.usage",
]

# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------
# The voice workshop starts a private portable training worker. Torch stays in its separate runtime.
if _IS_WINDOWS:
    _datas.extend((str(_PROJECT_ROOT / 'src' / 'lamtools_voice' / name), 'voice_training_source/lamtools_voice')
                  for name in ('__init__.py', 'voice_training_audio.py', 'voice_training_job.py', 'voice_training_math.py', 'shared_base_adapter.py'))
    _vad_dest = 'lamtools_voice/silero_vad'
    _datas.extend((str(_PROJECT_ROOT / 'src' / _vad_dest / name), _vad_dest)
                  for name in ('silero_vad.onnx', 'LICENSE-Silero.txt', 'LICENSE-Sherpa-ONNX.txt', 'NOTICE.txt'))
    _preset_root_dest = 'lamtools_voice/voice_presets'
    _preset_root = _PROJECT_ROOT / 'src' / _preset_root_dest
    _datas.extend((str(_preset_root / name), _preset_root_dest)
                  for name in ('LICENSE-APACHE-2.0.txt', 'NOTICE-QWEN3-TTS.txt'))
    for _voice_name in ('sunday_trained_v1', 'sunday_he_yin_v1', 'sunday_qing_ling_v1'):
        _preset_dest = f'lamtools_voice/voice_presets/{_voice_name}'
        _preset = _PROJECT_ROOT / 'src' / _preset_dest
        _datas.extend((str(_preset / name), _preset_dest)
                      for name in ('manifest.json', 'adapter.lora', 'speaker.spk'))


a = Analysis(
    [str(_PROJECT_ROOT / "desktop_backend.py")],
    pathex=[str(_PROJECT_ROOT / "src")],
    binaries=[((str(_PROJECT_ROOT / "sunday-core" / "target" / "release" / ("sunday_core_db.dll" if _IS_WINDOWS else "libsunday_core_db.so")), "lamtools_core/app")) ] if (_PROJECT_ROOT / "sunday-core" / "target" / "release" / ("sunday_core_db.dll" if _IS_WINDOWS else "libsunday_core_db.so")).is_file() else [],
    datas=_datas,
    hiddenimports=_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

def _frozen_metadata(rows, project_file, work_dir):
    """Keep plugin version discovery, not pip's editable checkout URL or stale version."""
    import tomllib

    project = tomllib.loads(project_file.read_text(encoding="utf-8"))["project"]
    assert project["name"] == "lamtools-core"
    dist = f"lamtools_core-{project['version']}.dist-info"
    metadata = [
        "Metadata-Version: 2.4",
        f"Name: {project['name']}",
        f"Version: {project['version']}",
        f"Summary: {project['description']}",
        f"Requires-Python: {project['requires-python']}",
    ]
    metadata.extend(f"Requires-Dist: {req}" for req in project["dependencies"])
    for extra, requirements in project.get("optional-dependencies", {}).items():
        metadata.append(f"Provides-Extra: {extra}")
        for requirement in requirements:
            req, _, marker = requirement.partition(";")
            prefix = f"({marker.strip()}) and " if marker else ""
            metadata.append(f"Requires-Dist: {req.strip()}; {prefix}extra == '{extra}'")

    original = Path(work_dir) / dist / "METADATA"
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_text("\n".join(metadata) + "\n\n", encoding="utf-8", newline="\n")
    kept = [(f"{dist}/METADATA", str(original), "DATA")]
    for target, source, kind in rows:
        directory, _, name = target.replace("\\", "/").partition("/")
        if directory.lower().endswith(".dist-info") and name.lower() == "direct_url.json":
            continue
        if directory.lower().startswith("lamtools_core-") and directory.lower().endswith(".dist-info"):
            # Metadata about editable installs and wheel contents does not apply
            # to a frozen executable. Preserve licenses and any entry points.
            if name.lower() in {"metadata", "installer", "record", "wheel", "requested"}:
                continue
            target = f"{dist}/{name}"
        kept.append((target, source, kind))
    return kept


pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=_BACKEND_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=_USE_UPX,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_BACKEND_ICON,
    version=_backend_win_version_info(),
)

coll = COLLECT(
    exe,
    a.binaries,
    _frozen_metadata(a.datas, _PROJECT_ROOT / "pyproject.toml", workpath),
    strip=False,
    upx=_USE_UPX,
    upx_exclude=[],
    name="SundayCore",
)
