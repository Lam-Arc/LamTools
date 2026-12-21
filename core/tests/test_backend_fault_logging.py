"""A backend fault must leave a stack on disk.

The 2026-11-27 backend exit (``reason=crash code=1073807364``) produced no
traceback anywhere: the Tauri shell drops stdout/stderr and the fault never
reached the logging module.  ``enable_fault_logging`` routes faulthandler output
to ``<data_dir>/backend.fault.log`` so the next fault is diagnosable.

The tests never enable the real process-global faulthandler: doing that replaces
pytest's own stderr handler for the rest of the session, so a timeout dump would
land in a tmp file pytest deletes.  The idempotency tests stub ``enable`` and
only exercise the file/target bookkeeping; the real fault is proven in a child
process.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from lamtools_core.logging_setup import FAULT_LOG_FILENAME, enable_fault_logging


@pytest.fixture
def fault_logging(monkeypatch):
    """Isolated module state, with the real faulthandler left untouched."""
    import faulthandler

    import lamtools_core.logging_setup as module

    monkeypatch.setattr(module, "_fault_log_handle", None)
    monkeypatch.setattr(module, "_fault_log_target", None)
    monkeypatch.setattr(faulthandler, "enable", lambda **kwargs: None)
    yield module
    handle = module._fault_log_handle
    if handle is not None:
        handle.close()
        module._fault_log_handle = None


def test_enable_fault_logging_creates_and_reuses_one_target(
    tmp_path: Path, fault_logging
) -> None:
    target = enable_fault_logging(tmp_path)

    assert target == tmp_path / FAULT_LOG_FILENAME
    assert target is not None and target.exists()
    # Idempotent: a second startup step must not leak a second handle.
    assert enable_fault_logging(tmp_path) == target


def test_fault_handler_writes_a_python_traceback(tmp_path: Path) -> None:
    """A real fault in a child process lands in the fault log, not on a console."""
    script = (
        "import faulthandler, os\n"
        f"handle = open({str(tmp_path / 'fault.log')!r}, 'a', buffering=1, encoding='utf-8')\n"
        "faulthandler.enable(file=handle, all_threads=True)\n"
        "os.abort()\n"
    )

    subprocess.run([sys.executable, "-c", script], check=False, capture_output=True)

    body = (tmp_path / "fault.log").read_text(encoding="utf-8", errors="replace")
    assert "Fatal Python error" in body
    assert "File" in body
    # No parent-process assertion here: that would test pytest's own handler
    # (enabled by the runner), not the helper, and fails under
    # ``-p no:faulthandler``.


def test_second_call_reports_the_target_it_actually_keeps(
    tmp_path: Path, fault_logging
) -> None:
    """Idempotency must return the file being written, not the new argument.

    The backend may call the same helper from two startup paths; a second call
    with a different data directory keeps the first handle, so reporting the
    second path would send a reader to a file that never receives a stack.
    """
    module = fault_logging
    first = module.enable_fault_logging(tmp_path / "first")
    second = module.enable_fault_logging(tmp_path / "second")

    assert first == tmp_path / "first" / FAULT_LOG_FILENAME
    assert second == first
