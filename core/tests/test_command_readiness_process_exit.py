"""Actual spawned process and loopback HTTP readiness, with no external requests."""
from __future__ import annotations

import asyncio
import http.server
import shlex
import sys
import threading
import time

import pytest

from lamtools_core.runtime.background_processes import BackgroundProcessRegistry
from lamtools_core.tool import ToolCall
from lamtools_core.tool.command_tools import CommandToolHandlers

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process and argv fixture")


@pytest.mark.asyncio
@pytest.mark.parametrize("healthy_reply", [False, True])
async def test_process_exit_during_http_readiness_preserves_exit_code_and_logs(tmp_path, healthy_reply):
    server = None
    server_thread = None
    signal = tmp_path / "probe-started"
    # The subprocess cannot exit before the first HTTP probe actually begins.
    script = tmp_path / "startup.py"
    script.write_text(
        "import time, sys\nfrom pathlib import Path\n"
        "deadline = time.monotonic() + 4\n"
        "while not Path('probe-started').exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.01)\n"
        "print('startup configuration invalid', file=sys.stderr, flush=True)\n"
        "sys.exit(7)\n", encoding="utf-8",
    )

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            signal.touch()
            time.sleep(0.35)  # allow the owned process to exit during the HTTP request
            self.send_response(200 if healthy_reply else 503)
            self.end_headers()
            self.wfile.write(b"ready" if healthy_reply else b"unavailable")
        def log_message(self, *args):
            pass

    registry = BackgroundProcessRegistry()
    handlers = CommandToolHandlers(
        work_root=tmp_path, command_timeout=4, loaded_skill_roots=set(),
        background_process_registry=registry,
    )
    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        port = server.server_address[1]
        result = await asyncio.wait_for(handlers.run_command(ToolCall(
            id="probe", name="run_command",
            arguments={"command": f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}",
                       "background": True, "readiness_url": f"http://127.0.0.1:{port}/",
                       "readiness_text": "ready"},
            metadata={"_runtime_session_id": "test", "_runtime_run_id": "run"},
        )), 14)
        assert result.status == "failed", result.content
        assert result.metadata["exit_code"] == 7, result.content
        assert result.metadata["error_type"] == "BackgroundExited"
        assert result.metadata["process_state"] == "exited"
        assert result.metadata["readiness_state"] == "failed"
        assert "startup configuration invalid" in result.content
        assert result.metadata["duration_seconds"] < 4
        assert registry.list() == []
    finally:
        registry.cleanup_run("test", "run")
        if server is not None:
            server.shutdown()
            server.server_close()
        if server_thread is not None:
            server_thread.join(timeout=2)
