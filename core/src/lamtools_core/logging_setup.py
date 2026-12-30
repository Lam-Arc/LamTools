"""Backend log formatting and the shared backend log file.

Two facts drive this module:

* The file log is the only durable trace of a run in an installed build (the
  Tauri shell discards the backend's stdout/stderr), so the packaged entry
  point and the HTTP app factory must attach the *same* handler.
* Millisecond timestamps are load-bearing, not cosmetic.  Step timing is read
  by subtracting adjacent lines — request dispatched, first stream event,
  response received — so second resolution silently hides the thing being
  measured.

Step timings the kernel emits and their meaning:

    step=N dispatching model request ... gap_since_last_result=X
        → X seconds between the previous response arriving and this request
          going out (tool execution, history writeback, state save, UI events)
    step=N ... first stream event ... ttft=X
        → X seconds from dispatch to the first streamed event (provider wait)
    step=N model response received ... elapsed=X
        → X seconds for the whole call
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from typing import TextIO

BACKEND_LOG_FILENAME = "backend.log"
# user:“调查并检修 constant 内 sunday 出现过的所有报错，整理并给出方案，然后修复，不要出错”+(限制日志磁盘占用，并保留最近五份历史供排查)。
BACKEND_LOG_MAX_BYTES = 16 * 1024 * 1024
BACKEND_LOG_BACKUP_COUNT = 5

#: Millisecond precision: step timings are compared across lines.
LOG_FORMAT = "%(asctime)s.%(msecs)03d [%(levelname)s] [%(name)s] %(message)s"
LOG_DATEFMT = "%Y-%m-%d %H:%M:%S"


def backend_log_formatter() -> logging.Formatter:
    """Return the shared formatter for the console and file backend logs."""
    return logging.Formatter(LOG_FORMAT, datefmt=LOG_DATEFMT)


def attach_backend_file_logger(data_dir: Path | str) -> Path | None:
    """Attach ``<data_dir>/backend.log`` to the root logger.

    Idempotent per path: the packaged entry point and the HTTP app factory both
    call it, and a second call must not duplicate every line.  Returns the log
    path, or ``None`` when it could not be created (a read-only install
    directory must not stop the backend from starting).
    """
    try:
        target = Path(data_dir) / BACKEND_LOG_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
        resolved = os.path.normcase(os.path.abspath(str(target)))
    except OSError:
        return None
    root = logging.getLogger()
    for handler in root.handlers:
        existing = getattr(handler, "baseFilename", None)
        if existing and os.path.normcase(os.path.abspath(str(existing))) == resolved:
            return target
    try:
        handler = RotatingFileHandler(
            str(target), maxBytes=BACKEND_LOG_MAX_BYTES,
            backupCount=BACKEND_LOG_BACKUP_COUNT, encoding="utf-8",
        )
    except OSError:
        return None
    handler.setLevel(logging.INFO)
    handler.setFormatter(backend_log_formatter())
    root.addHandler(handler)
    return target


#: faulthandler output for fatal signals that never reach the logging module
#: (SIGSEGV, SIGABRT, SIGFPE, stack overflow). A deadlocked interpreter needs
#: ``dump_traceback_later`` and is not covered here. Windows forced termination
#: (including the observed DBG_TERMINATE_PROCESS status) can bypass faulthandler;
#: the desktop watcher records the process identity and exit status separately.
FAULT_LOG_FILENAME = "backend.fault.log"

_fault_log_handle: TextIO | None = None
# The directory actually being written. A second call with a different
# data_dir keeps the first handle, so it must report that file, not its own
# argument (a reader would otherwise open a file no fault ever reaches).
_fault_log_target: Path | None = None


def enable_fault_logging(data_dir: Path | str) -> Path | None:
    """Route faulthandler output to ``<data_dir>/backend.fault.log``.

    The first successful caller wins: faulthandler is process-global, so this
    helper never switches or disables an existing handler. Returns ``None`` when
    the file cannot be created or faulthandler is unavailable — a read-only data
    directory must not stop the backend from starting.
    """
    global _fault_log_handle, _fault_log_target
    try:
        target = Path(data_dir) / FAULT_LOG_FILENAME
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    if _fault_log_handle is not None:
        return _fault_log_target or target
    try:
        handle = open(target, "a", buffering=1, encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        import faulthandler

        faulthandler.enable(file=handle, all_threads=True)
    except (ImportError, OSError, ValueError):
        handle.close()
        return None
    _fault_log_handle = handle
    _fault_log_target = target
    return target


__all__ = [
    "BACKEND_LOG_FILENAME",
    "FAULT_LOG_FILENAME",
    "LOG_DATEFMT",
    "LOG_FORMAT",
    "attach_backend_file_logger",
    "backend_log_formatter",
    "enable_fault_logging",
]
