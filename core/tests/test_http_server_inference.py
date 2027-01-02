"""Actual foreground command results should not become detached HTTP servers."""
import sys

import pytest
from lamtools_core.tool import ToolCall
from lamtools_core.tool.command_tools import CommandToolHandlers

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX executable fixture")

@pytest.mark.asyncio
@pytest.mark.parametrize(("command", "expected"), [
    ("printf '%s\\n' 'python -m http.server 8765'", "python -m http.server 8765"),
    ('python -c "print(\'python -m http.server 8765\')"', "python -m http.server 8765"),
    ("python -m http.server --help", "usage:"),
    ("python -m http.server -h", "usage:"),
])
async def test_foreground_command_is_not_an_http_server(tmp_path, command, expected):
    handler = CommandToolHandlers(work_root=tmp_path, command_timeout=5, loaded_skill_roots=set())
    result = await handler.run_command(ToolCall("test", "run_command", {"command": command}))
    assert result.status == "ok", (result.error, result.content)
    assert result.metadata["background_inferred"] is False
    assert result.metadata["process_state"] == "exited"
    assert expected in result.content
    assert not list(tmp_path.glob(".lamtools-http-probe-*"))
