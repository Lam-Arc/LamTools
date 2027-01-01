from __future__ import annotations

import asyncio
import os
import shlex
import sys
from pathlib import Path

import pytest

from lamtools_core.tool import ToolCall
from lamtools_core.tool.default_toolbox import build_core_toolbox
from lamtools_core.tool.command_tools import CommandToolHandlers

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="real POSIX subprocess")

def handlers(root):
    return CommandToolHandlers(work_root=root, command_timeout=5, loaded_skill_roots=set())

async def run(root, command, **kwargs):
    return await handlers(root).run_command(ToolCall("composition", "run_command", {"command":command, **kwargs}))

@pytest.mark.asyncio
async def test_reported_composition_goes_through_actual_toolbox_and_approval(tmp_path):
    box = build_core_toolbox(work_root=tmp_path, data_dir=tmp_path/"data", permission_preset="auto")
    raw = ToolCall("combo", "run_command", {"command":"pwd && uname -a"})
    call = box.prepare_call(raw)
    assert call.requires_approval and call.metadata["approval"]["level"] == 3
    assert (await box.execute(call)).status == "blocked"
    result = await box.execute(box.prepare_approved_call(call))
    assert result.status == "ok", result.error
    assert str(tmp_path) in result.content
    assert os.uname().sysname in result.content
    assert result.metadata["exit_code"] == 0

@pytest.mark.asyncio
async def test_short_circuit_and_pipeline(tmp_path):
    assert (await run(tmp_path, "false && touch should-not-exist")).metadata["exit_code"] != 0
    assert not (tmp_path/"should-not-exist").exists()
    result = await run(tmp_path, "false || printf 'recovered\\n'; printf 'alpha\\n' | grep alpha")
    assert result.status == "ok", result.error
    assert "recovered\nalpha" in result.content
    result = await run(tmp_path, "mkdir sub && cd sub && pwd")
    assert result.status == "ok" and str(tmp_path/"sub") in result.content

@pytest.mark.asyncio
async def test_literal_arguments_keep_direct_semantics(tmp_path):
    result = await run(tmp_path, "printf '%s\\n' '&&' '|' ';' 'a b' '$HOME' '*'")
    assert result.status == "ok", result.error
    assert "&&\n|\n;\na b\n$HOME\n*" in result.content
    assert result.metadata["argv"][0] == "printf"
    escaped = await run(tmp_path, r"printf '%s\n' \&\&")
    assert escaped.status == "ok"
    assert escaped.metadata["argv"][0] == "printf"

@pytest.mark.asyncio
async def test_redirection_has_normal_shell_semantics(tmp_path):
    result = await run(tmp_path, "printf 'hello\\n' > sample.txt && cat sample.txt")
    assert result.status == "ok" and (tmp_path/"sample.txt").read_text() == "hello\n"
    assert "hello" in result.content
    assert (await run(tmp_path, "printf x 2>&1")).status == "ok"

@pytest.mark.asyncio
async def test_compound_timeout_does_not_leave_child_running(tmp_path):
    # Child would write a sentinel after the tool's timeout if only the shell
    # were killed. It is short-lived even on an unfixed baseline.
    script = "import time; from pathlib import Path; time.sleep(1.7); Path('late').touch()"
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(script)} && printf done"
    result = await asyncio.wait_for(run(tmp_path, command, timeout=1), 6)
    assert result.metadata["timed_out"], result.content
    await asyncio.sleep(1.1)
    assert not (tmp_path/"late").exists()

@pytest.mark.asyncio
async def test_compound_background_detachment_is_not_silent(tmp_path):
    result = await run(tmp_path, "printf x &")
    assert result.status == "failed"
    assert "background" in result.error.lower()

@pytest.mark.asyncio
async def test_background_compound_command_can_be_stopped(tmp_path):
    from lamtools_core.runtime.background_processes import BackgroundProcessRegistry
    registry = BackgroundProcessRegistry()
    handler = CommandToolHandlers(work_root=tmp_path, command_timeout=5,
                                  loaded_skill_roots=set(), background_process_registry=registry)
    script = "import time; from pathlib import Path; time.sleep(2); Path('late-background').touch()"
    command = f"{shlex.quote(sys.executable)} -c {shlex.quote(script)} && printf done"
    result = await handler.run_command(ToolCall("background", "run_command",
        {"command": command, "background": True},
        metadata={"_runtime_session_id": "test-session", "_runtime_run_id": "test-run"}))
    assert result.status == "ok", result.error
    assert result.metadata["process_state"] == "running"
    await asyncio.to_thread(registry.cleanup_run, "test-session", "test-run")
    await asyncio.sleep(2.1)
    assert not (tmp_path/"late-background").exists()
