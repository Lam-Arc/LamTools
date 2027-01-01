"""Run actual isolated Linux process trees via the workflow entry point."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shlex
import signal
import sys

import pytest

from lamtools_core.plugins.bundled.workflow.backend import runner_process
from lamtools_core.plugins.bundled.workflow.backend.runtime import WorkflowDef, WorkflowNode, WorkflowPort, WorkflowRunner


def _running(pid: int) -> bool:
    # A reparented zombie can remain visible in a container; it cannot execute.
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state not in {"Z", "X"}


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process group semantics")
@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["timeout", "cancel"])
async def test_workflow_stops_entire_owned_process_group(tmp_path, monkeypatch, mode):
    ready = tmp_path / "child.pid"
    parent = tmp_path / "parent.py"
    parent.write_text(
        "import subprocess, sys\n"
        "from pathlib import Path\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])\n"
        "Path(sys.argv[1]).write_text(str(child.pid))\n"
        "child.wait()\n"
    )
    command = shlex.join([sys.executable, str(parent), str(ready)])
    config = {"command": command, **({"timeout": 0.8} if mode == "timeout" else {})}
    workflow = WorkflowDef(name="owned process test", nodes=[WorkflowNode(
        id="command", kind="command", config=config,
        ports=[WorkflowPort(name="out", direction="out")],
    )])
    processes = []
    create = runner_process._create_workflow_process

    async def capture(*args, **kwargs):
        proc = await create(*args, **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(runner_process, "_create_workflow_process", capture)
    runner = WorkflowRunner()
    task = asyncio.create_task(runner.run(workflow, work_root=str(tmp_path)))
    try:
        for _ in range(150):
            if ready.exists() and ready.read_text().strip():
                break
            await asyncio.sleep(.01)
        assert ready.exists() and ready.read_text().strip(), "child did not start"
        child_id = int(ready.read_text())
        assert len(processes) == 1
        proc = processes[0]
        assert os.getpgid(child_id) == proc.pid
        if mode == "cancel":
            task.cancel()
        result = await asyncio.wait_for(task, 3)
        # Give the OS a short bounded period to reap the killed children.
        for _ in range(50):
            if proc.returncode is not None and not _running(child_id):
                break
            await asyncio.sleep(.01)
        assert proc.returncode is not None and not _running(child_id), "workflow left a subprocess running"
        assert result.status == ("failed" if mode == "timeout" else "cancelled")
        if mode == "timeout":
            assert "timed out" in result.node_states["command"].error
    finally:
        # Red tests must never leave their own synthetic process tree running.
        if not task.done():
            task.cancel()
        for proc in processes:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await asyncio.wait_for(proc.wait(), 3)
        await asyncio.gather(task, return_exceptions=True)
