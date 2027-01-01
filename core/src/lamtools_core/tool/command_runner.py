from __future__ import annotations

import asyncio
import contextlib
import datetime
import functools
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import time
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lamtools_core.config.settings_store import get_setting
from lamtools_core.runtime.execution_guard import (
    ensure_spawn_allowed,
    register_process,
)

from lamtools_core.tool.command import (
    CommandExecution as _CommandExecution,
    format_command_output as _format_command_output,
    format_running_command_output as _format_running_command_output,
    run_subprocess as _run_subprocess,
    run_subprocess_blocking as _run_subprocess_blocking,
    run_subprocess_streaming_blocking as _run_subprocess_streaming_blocking,
    terminate_process_tree as _terminate_process_tree,
    read_command_log as _read_command_log,
)


def _exception_summary(exc: BaseException) -> str:
    message = str(exc).strip()
    if message:
        return f"{type(exc).__name__}: {message}"
    return type(exc).__name__


@dataclass(frozen=True)
class _BackgroundProbeResult:
    ok: bool
    error: str = ""
    error_type: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class _BackgroundHttpProbe:
    url_value: str
    expected_text: str = ""
    port: int | None = None
    path: str = ""
    file_path: Path | None = None
    timeout_seconds: float = 10.0

    @property
    def url(self) -> str:
        return self.url_value


def _run_background_subprocess_blocking(
    argv: list[str] | str,
    *,
    cwd: Path,
    command: str,
    env: dict[str, str] | None = None,
    http_probe: _BackgroundHttpProbe | None = None,
    process_registry: Any | None = None,
    session_id: str = "",
    run_id: str = "",
    cancel_event: threading.Event | None = None,
    persistent: bool = False,
) -> _CommandExecution:
    started_at = time.monotonic()
    log_dir = cwd / ".lamtools" / "background"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", command.strip())[:48].strip("-") or "command"
    log_id = uuid.uuid4().hex
    stdout_path = log_dir / f"{stamp}-{safe_name}-{log_id}.out.log"
    stderr_path = log_dir / f"{stamp}-{safe_name}-{log_id}.err.log"
    # user:“启动后台任务时会弹命令行窗，能不能隐藏掉？”+(后台命令同样不许弹窗；
    # 输出仍写 .out.log/.err.log 文件，日志与退出码读取完全不变)。
    from lamtools_core.win_spawn import creation_flags, startup_info

    creationflags = creation_flags(new_process_group=True)
    startupinfo = startup_info()
    # user:“旧执行不能继续产生未经授权的副作用”+(后台命令同样受代际守卫约束)。
    ensure_spawn_allowed()
    stdout_handle = stdout_path.open("w", encoding="utf-8", errors="replace")
    stderr_handle = stderr_path.open("w", encoding="utf-8", errors="replace")
    try:
        process = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=env,
            shell=isinstance(argv, str),
            stdout=stdout_handle,
            stderr=stderr_handle,
            stdin=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            startupinfo=startupinfo,
            start_new_session=sys.platform != "win32",
        )
        if sys.platform != "win32":
            process._sunday_owned_posix_group = True
    except Exception as exc:
        stdout_handle.close()
        stderr_handle.close()
        return _CommandExecution(
            exit_code=1,
            duration_seconds=time.monotonic() - started_at,
            error=f"Cannot start background command: {_exception_summary(exc)}",
            error_type=type(exc).__name__,
        )
    finally:
        try:
            stdout_handle.close()
        finally:
            stderr_handle.close()

    register_process(process, label=command[:200])
    if cancel_event is not None and cancel_event.wait(0.5):
        _terminate_process_tree(process)
        return _CommandExecution(
            exit_code=-1,
            background=True,
            duration_seconds=time.monotonic() - started_at,
            error="Command cancelled by user",
            error_type="CancelledError",
            metadata={"pid": process.pid},
        )
    if cancel_event is None:
        time.sleep(0.5)
    def exited_result() -> _CommandExecution:
        # user:“该修修，该重构重构，有必要就重新设计架构或者迁到 Rust”+(后台日志同样限制预览内存，完整日志仍保留在磁盘)。
        stdout = _read_command_log(stdout_path)
        stderr = _read_command_log(stderr_path)
        error_type = "BackgroundExited"
        metadata = {
            "pid": process.pid,
            "stdout_log": str(stdout_path),
            "stderr_log": str(stderr_path),
        }
        if http_probe is not None:
            metadata.update({
                "server_probe_url": http_probe.url,
                "server_probe_path": http_probe.path,
                **({"server_port": http_probe.port} if http_probe.port is not None else {}),
                "readiness_text_checked": bool(http_probe.expected_text),
            })
            classified = _classify_background_start_failure(stderr=stderr, port=http_probe.port)
            if classified is not None:
                error_type, classified_metadata = classified
                metadata.update(classified_metadata)
        return _CommandExecution(
            exit_code=int(process.returncode or 0),
            stdout=stdout,
            stderr=stderr,
            background=True,
            duration_seconds=time.monotonic() - started_at,
            error=f"Background command exited early with code {process.returncode}",
            error_type=error_type,
            metadata=metadata,
        )

    if process.poll() is not None:
        return exited_result()

    if http_probe is not None:
        probe_result = _wait_for_background_http_probe(
            http_probe, cancel_event=cancel_event, process=process,
        )
        # An HTTP response can belong to another process, and an owned process
        # may exit while its readiness request is in flight.
        if not (cancel_event is not None and cancel_event.is_set()) and process.poll() is not None:
            return exited_result()
        if not probe_result.ok:
            _terminate_process_tree(process)
            stdout = _read_command_log(stdout_path)
            stderr = _read_command_log(stderr_path)
            return _CommandExecution(
                exit_code=1,
                stdout=stdout,
                stderr=stderr,
                background=True,
                duration_seconds=time.monotonic() - started_at,
                error=probe_result.error,
                error_type=probe_result.error_type,
                metadata={
                    "pid": process.pid,
                    "stdout_log": str(stdout_path),
                    "stderr_log": str(stderr_path),
                    "server_probe_url": http_probe.url,
                    "server_probe_path": http_probe.path,
                    **({"server_port": http_probe.port} if http_probe.port is not None else {}),
                    "readiness_text_checked": bool(http_probe.expected_text),
                    **probe_result.metadata,
                },
            )

    if cancel_event is not None and cancel_event.is_set():
        _terminate_process_tree(process)
        return _CommandExecution(
            exit_code=-1,
            background=True,
            duration_seconds=time.monotonic() - started_at,
            error="Command cancelled by user",
            error_type="CancelledError",
            metadata={"pid": process.pid},
        )

    if process_registry is not None:
        try:
            process_registry.register(
                process,
                session_id=session_id,
                run_id=run_id,
                work_root=cwd,
                persistent=persistent,
                command=command,
                stdout_log=str(stdout_path),
                stderr_log=str(stderr_path),
            )
        except Exception as exc:
            if process.poll() is not None:
                return exited_result()
            _terminate_process_tree(process)
            return _CommandExecution(
                exit_code=1,
                background=True,
                duration_seconds=time.monotonic() - started_at,
                error=f"Cannot register background process ownership: {_exception_summary(exc)}",
                error_type="BackgroundOwnershipRegistrationFailed",
                metadata={"pid": process.pid},
            )

    return _CommandExecution(
        exit_code=0,
        background=True,
        duration_seconds=time.monotonic() - started_at,
        stdout=(
            f"Background process started (pid {process.pid})."
            + (f"\nHTTP probe passed: {http_probe.url}" if http_probe is not None else "")
        ),
        metadata={
            "pid": process.pid,
            "stdout_log": str(stdout_path),
            "stderr_log": str(stderr_path),
            "persistent": bool(persistent),
            **({
                "server_probe_url": http_probe.url,
                "server_probe_path": http_probe.path,
                **({"server_port": http_probe.port} if http_probe.port is not None else {}),
                **({"url": f"http://127.0.0.1:{http_probe.port}/"} if http_probe.port is not None else {}),
                "readiness_text_checked": bool(http_probe.expected_text),
            } if http_probe is not None else {}),
        },
    )


async def _run_background_subprocess(
    argv: list[str] | str,
    *,
    cwd: Path,
    command: str,
    env: dict[str, str] | None = None,
    http_probe: _BackgroundHttpProbe | None = None,
    process_registry: Any | None = None,
    session_id: str = "",
    run_id: str = "",
    persistent: bool = False,
) -> _CommandExecution:
    cancel_event = threading.Event()
    future = asyncio.create_task(
        asyncio.to_thread(
            _run_background_subprocess_blocking,
            argv,
            cwd=cwd,
            command=command,
            env=env,
            http_probe=http_probe,
            process_registry=process_registry,
            session_id=session_id,
            run_id=run_id,
            persistent=persistent,
            cancel_event=cancel_event,
        )
    )
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        cancel_event.set()
        async def drain_and_cleanup() -> None:
            # The thread may still be registering its spawn handle. Never
            # clean up before it has actually settled.
            with contextlib.suppress(Exception):
                await future
            cleanup_run = getattr(process_registry, "cleanup_run", None)
            if callable(cleanup_run):
                await asyncio.to_thread(cleanup_run, session_id, run_id)

        cleanup = asyncio.create_task(drain_and_cleanup())
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                # A second cancel must not abandon ownership cleanup.
                continue
        cleanup.result()
        raise

def _looks_like_python_http_server(command: str) -> bool:
    lowered = command.strip().lower()
    return bool(re.search(r"\b(?:python|py)\s+(?:-[\w.]+\s+)*-m\s+http\.server\b", lowered))


def _extract_local_server_port(command: str) -> int | None:
    lowered = command.strip().lower()
    match = re.search(r"\b(?:python|py)\s+(?:-[\w.]+\s+)*-m\s+http\.server\s+(\d{2,5})\b", lowered)
    if match:
        try:
            port = int(match.group(1))
        except (TypeError, ValueError):
            return None
        return port if 1 <= port <= 65535 else None
    if _looks_like_python_http_server(command):
        return 8000
    return None


def _is_local_tcp_port_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def _local_server_error_metadata(
    *,
    error_kind: str,
    recommended_action: str,
    retryable: bool = True,
    port: int | None = None,
    probe_url: str = "",
    probe_path: str = "",
) -> dict[str, Any]:
    return {
        "error_kind": error_kind,
        "retryable": retryable,
        "recommended_action": recommended_action,
        **({"server_port": port} if port is not None else {}),
        **({"server_probe_url": probe_url} if probe_url else {}),
        **({"server_probe_path": probe_path} if probe_path else {}),
    }


def _classify_background_start_failure(
    *,
    stderr: str,
    port: int | None,
) -> tuple[str, dict[str, Any]] | None:
    lowered = stderr.lower()
    port_failure_markers = (
        "address already in use",
        "only one usage of each socket address",
        "winerror 10013",
        "permissionerror",
        "errno 98",
    )
    if port is not None and any(marker in lowered for marker in port_failure_markers):
        return (
            "PortInUse",
            _local_server_error_metadata(
                error_kind="port_in_use",
                recommended_action="choose_free_port",
                port=port,
            ),
        )
    return None


def _validate_readiness_url(value: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("readiness_url must use http:// or https://")
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("readiness_url must target localhost/127.0.0.1")
    return value


def _make_background_http_probe(work_root: Path, port: int) -> _BackgroundHttpProbe:
    token = f"lamtools-http-probe-{uuid.uuid4().hex}"
    filename = f".lamtools-http-probe-{uuid.uuid4().hex}.txt"
    path = work_root / filename
    path.write_text(token, encoding="utf-8")
    return _BackgroundHttpProbe(
        url_value=f"http://127.0.0.1:{port}/{filename}",
        expected_text=token,
        port=port,
        path=filename,
        file_path=path,
    )


def _make_readiness_http_probe(url: str, expected_text: str = "") -> _BackgroundHttpProbe:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    port = parsed.port
    if port is None and parsed.scheme == "http":
        port = 80
    elif port is None and parsed.scheme == "https":
        port = 443
    return _BackgroundHttpProbe(
        url_value=url,
        expected_text=expected_text,
        port=port,
    )


def _cleanup_background_http_probe(probe: _BackgroundHttpProbe | None) -> None:
    if probe is None:
        return
    try:
        if probe.file_path is not None and probe.file_path.is_file():
            probe.file_path.unlink()
    except OSError:
        pass


def _wait_for_background_http_probe(
    probe: _BackgroundHttpProbe,
    *,
    cancel_event: threading.Event | None = None,
    process: subprocess.Popen | None = None,
) -> _BackgroundProbeResult:
    import urllib.error
    import urllib.request

    # Readiness URLs are restricted to localhost by the caller.  Bypass
    # machine/user proxy configuration explicitly: a loopback probe routed to
    # a stale or overloaded proxy can hang even though the spawned server is
    # already listening, producing a false startup failure.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + probe.timeout_seconds
    last_error = ""
    last_error_type = "LocalServerUnreachable"
    last_metadata = _local_server_error_metadata(
        error_kind="probe_unreachable",
        recommended_action="check_server_startup_or_choose_free_port",
        port=probe.port,
        probe_url=probe.url,
        probe_path=probe.path,
    )
    while time.monotonic() < deadline:
        if cancel_event is not None and cancel_event.is_set():
            return _BackgroundProbeResult(
                ok=False,
                error="Command cancelled by user",
                error_type="CancelledError",
                metadata={"error_kind": "cancelled", "retryable": False},
            )
        if process is not None and process.poll() is not None:
            return _BackgroundProbeResult(
                ok=False,
                error=f"Background command exited early with code {process.returncode}",
                error_type="BackgroundExited",
            )
        try:
            with opener.open(probe.url, timeout=0.75) as response:
                body = response.read().decode("utf-8", errors="replace")
                if not probe.expected_text or probe.expected_text in body:
                    return _BackgroundProbeResult(ok=True)
                if probe.file_path is not None:
                    last_error_type = "LocalServerWrongRoot"
                    last_error = (
                        f"HTTP probe reached {probe.url}, but response did not match the current work_root probe. "
                        "The port may be serving a different directory or process."
                    )
                    last_metadata = _local_server_error_metadata(
                        error_kind="wrong_server",
                        recommended_action="serve_current_work_root_or_choose_free_port",
                        port=probe.port,
                        probe_url=probe.url,
                        probe_path=probe.path,
                    )
                else:
                    last_error_type = "ReadinessTextMissing"
                    last_error = f"HTTP probe reached {probe.url}, but readiness_text was not present."
                    last_metadata = _local_server_error_metadata(
                        error_kind="readiness_text_missing",
                        recommended_action="check_readiness_text_or_server_output",
                        port=probe.port,
                        probe_url=probe.url,
                        probe_path=probe.path,
                    )
        except urllib.error.HTTPError as exc:
            if probe.file_path is not None:
                last_error_type = "LocalServerWrongRoot"
                last_error = (
                    f"HTTP probe {probe.url} returned {exc.code}; "
                    "the server did not serve the current work_root probe."
                )
                last_metadata = _local_server_error_metadata(
                    error_kind="wrong_server",
                    recommended_action="serve_current_work_root_or_choose_free_port",
                    port=probe.port,
                    probe_url=probe.url,
                    probe_path=probe.path,
                )
            else:
                last_error_type = "ReadinessHttpError"
                last_error = f"HTTP probe {probe.url} returned {exc.code}."
                last_metadata = _local_server_error_metadata(
                    error_kind="probe_http_error",
                    recommended_action="check_readiness_url_or_server_route",
                    port=probe.port,
                    probe_url=probe.url,
                    probe_path=probe.path,
                )
        except OSError as exc:
            last_error_type = "LocalServerUnreachable"
            last_error = f"HTTP probe {probe.url} failed: {exc}"
            last_metadata = _local_server_error_metadata(
                error_kind="probe_unreachable",
                recommended_action="check_server_startup_or_choose_free_port",
                port=probe.port,
                probe_url=probe.url,
                probe_path=probe.path,
            )
        if cancel_event is not None:
            cancel_event.wait(0.2)
        else:
            time.sleep(0.2)
    return _BackgroundProbeResult(
        ok=False,
        error=last_error or f"HTTP probe {probe.url} did not become reachable.",
        error_type=last_error_type,
        metadata=last_metadata,
    )


def _resolve_skill_script_paths(command: str, work_root: Path, skill_roots: set[Path]) -> str:
    """Rewrite skill script relative paths to absolute paths when the file does
    not exist under *work_root* but does exist under a loaded skill root.

    Skill SKILL.md files instruct the agent to run commands like
    ``node .agents/skills/impeccable/scripts/context.mjs`` using a relative path.
    When the skill lives in ``~/.agents/`` (not ``<work_root>/.agents/``), the
    relative path resolves to a non-existent location under *work_root*, causing
    ``MODULE_NOT_FOUND`` or similar errors.  This function detects such cases and
    rewrites the path to the real location inside the matching skill root.
    """
    if not skill_roots:
        return command

    for skill_root in skill_roots:
        if skill_root.parent.name != "skills" or skill_root.parent.parent.name not in (".agents", ".codex", ".claude"):
            continue
        dir_name = skill_root.parent.parent.name
        rel_prefix = f"{dir_name}/skills/{skill_root.name}/"
        abs_prefix = str(skill_root).replace("\\", "/") + "/"
        idx = 0
        while True:
            pos = command.find(rel_prefix, idx)
            if pos == -1:
                break
            if pos > 0 and command[pos - 1] not in (" ", "\t", "'", '"', "=", ";", "|", "&", "(", "{", "`"):
                idx = pos + len(rel_prefix)
                continue
            end = pos + len(rel_prefix)
            after = command[end:]
            tail_match = re.match(r"([^\s'\",;|&)}`]+)", after)
            if not tail_match:
                idx = end
                continue
            tail = tail_match.group(1)
            rel_path = rel_prefix + tail
            work_root_candidate = (work_root / rel_path).resolve()
            if work_root_candidate.is_file():
                idx = pos + len(rel_path)
                continue
            abs_path = abs_prefix + tail
            if Path(abs_path).is_file():
                command = command[:pos] + abs_path + command[pos + len(rel_path):]
                idx = pos + len(abs_path)
                continue
            idx = end
    return command


def _normalize_windows_shell_command(command: str) -> str:
    """Remove a redundant outer cmd wrapper before passing to Windows PowerShell."""
    stripped = command.strip()
    lowered = stripped.lower()
    for prefix in ("cmd.exe /d /c ", "cmd /d /c ", "cmd.exe /c ", "cmd /c "):
        if lowered.startswith(prefix):
            return stripped[len(prefix):].strip()
    return stripped


@dataclass(frozen=True)
class CommandShell:
    name: str
    executable: str
    kind: str

    def argv(self, command: str) -> list[str]:
        if self.kind == "wsl":
            # The caller supplies --cd separately through argv_for; keep argv()
            # useful for callers that do not need cwd forwarding.
            return [self.executable, "--exec", "bash", "-lc", command]
        if self.kind == "git-bash":
            return [self.executable, "--noprofile", "--norc", "-lc", command]
        if self.kind == "pwsh":
            return _powershell_argv(command, executable=self.executable)
        return _powershell_argv(command, executable=self.executable)

    def argv_for(self, command: str, *, cwd: str | Path | None = None) -> list[str]:
        if self.kind == "wsl":
            argv = [self.executable]
            if cwd is not None:
                argv.extend(("--cd", str(cwd)))
            argv.extend(("--exec", "bash", "-lc", command))
            return argv
        return self.argv(command)

    def prepare_environment(
        self,
        env: dict[str, str] | None = None,
        *,
        forward_names: tuple[str, ...] | list[str] | set[str] = (),
    ) -> dict[str, str] | None:
        from lamtools_core.config.network import has_routing, subprocess_env, wsl_forward_names

        routed = has_routing()
        if self.kind != "wsl":
            return env
        # Ordinary run_command has no explicit per-call environment; leave the
        # inherited process environment and WSLENV untouched in that case.
        if env is None and not forward_names and not routed:
            return None
        values = subprocess_env(dict(os.environ if env is None else env), wsl=True)
        requested = list(forward_names)
        if routed:
            # wsl.exe only relays names listed in WSLENV, so the routing
            # variables have to be named there to reach the Linux-side tool.
            requested.extend(wsl_forward_names(values))
        # Add only workflow env entries and INPUT_* bindings. Exclude Windows
        # PATH from these generated WSLENV entries so it cannot replace Linux
        # PATH; the ordinary run_command path leaves inherited WSLENV untouched.
        names = [
            str(name) for name in requested
            if str(name).casefold() not in {"path", "wslenv"} and str(name) in values
        ]
        existing = [part for part in values.get("WSLENV", "").split(":") if part]
        entries = [part for part in existing if part.split("/", 1)[0].casefold() != "path"]
        seen = {part.split("/", 1)[0].casefold() for part in entries}
        entries.extend(name for name in names if name.casefold() not in seen)
        values["WSLENV"] = ":".join(entries)
        return values


def _git_bash_path() -> Path | None:
    candidates: list[Path] = []
    explicit = os.environ.get("LAMTOOLS_GIT_BASH", "").strip()
    if explicit:
        candidates.append(Path(explicit))

    for executable in ("bash.exe", "bash"):
        resolved = shutil.which(executable)
        if resolved:
            candidates.append(Path(resolved))

    git = shutil.which("git.exe") or shutil.which("git")
    if git:
        git_root = Path(git).resolve().parent.parent
        candidates.extend(
            (git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe")
        )

    for env_name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env_name, "").strip()
        if base:
            candidates.extend(
                (
                    Path(base) / "Git" / "bin" / "bash.exe",
                    Path(base) / "Programs" / "Git" / "bin" / "bash.exe",
                )
            )

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).casefold()
        if key in seen:
            continue
        seen.add(key)
        if "windows\\system32" in key.replace("/", "\\"):
            continue
        if candidate.is_file():
            return candidate.resolve()
    return None


def _python_http_server_root(command: str, work_root: Path) -> Path:
    """Resolve http.server's served directory for a same-root readiness probe."""
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()
    directory = ""
    for index, token in enumerate(tokens):
        if token == "--directory" and index + 1 < len(tokens):
            directory = tokens[index + 1]
        elif token.startswith("--directory="):
            directory = token.split("=", 1)[1]
    if not directory:
        return work_root.resolve()
    candidate = (work_root / directory).resolve()
    try:
        candidate.relative_to(work_root.resolve())
    except ValueError:
        return work_root.resolve()
    return candidate


def _wsl_path() -> str | None:
    return shutil.which("wsl.exe") or shutil.which("wsl")


@functools.lru_cache(maxsize=1)
def _wsl_available() -> bool:
    from lamtools_core import win_spawn

    executable = _wsl_path()
    if not executable:
        return False
    try:
        completed = subprocess.run(
            [executable, "--exec", "bash", "-lc", "exit 0"],
            capture_output=True,
            timeout=4,
            check=False,
            # user:“启动后台任务时会弹命令行窗，能不能隐藏掉？”+(探测 wsl 也不许弹窗)。
            creationflags=win_spawn.creation_flags(),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    # Listing a registered distro is insufficient: its first launch can still
    # fail or stall. A bounded no-op confirms the default distro can execute.
    return completed.returncode == 0


def _legacy_shell_preference() -> str | None:
    raw = os.environ.get("LAMTOOLS_COMMAND_SHELL", "").strip().lower()
    aliases = {
        "git-bash": "git-bash", "gitbash": "git-bash", "bash": "git-bash",
        "pwsh": "pwsh", "powershell7": "pwsh", "powershell-7": "pwsh",
        "powershell": "powershell", "windows-powershell": "powershell",
        "powershell5": "powershell", "powershell-5.1": "powershell",
    }
    return aliases.get(raw)


def _stored_shell_preference() -> str | None:
    try:
        value = get_setting("core.commandShell")
    except Exception:
        return None
    preference = value.get("preference") if isinstance(value, dict) else None
    return preference if preference in {"auto", "wsl", "git-bash", "powershell"} else None


def resolve_command_shell() -> CommandShell:
    if sys.platform != "win32":
        return CommandShell(name="Direct POSIX execution (system sh for compound commands)", executable="", kind="direct")
    preference = _stored_shell_preference()
    # Preserve the old environment override only while there is no persisted
    # preference; a saved selection always wins.
    if preference is None:
        preference = _legacy_shell_preference() or "auto"
    if preference == "pwsh":
        pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh")
        if pwsh:
            return CommandShell(name="PowerShell 7", executable=pwsh, kind="pwsh")
        preference = "auto"
    if preference == "wsl" and _wsl_available():
        return CommandShell(name="WSL", executable=_wsl_path() or "wsl.exe", kind="wsl")
    if preference == "git-bash":
        git_bash = _git_bash_path()
        if git_bash is not None:
            return CommandShell(name="Git Bash", executable=str(git_bash), kind="git-bash")
    if preference == "powershell":
        return CommandShell(name="Windows PowerShell 5.1", executable="powershell.exe", kind="powershell")

    # Automatic selection, and manual selections whose shell is unavailable,
    # use the product's Windows priority order.
    if _wsl_available():
        return CommandShell(name="WSL", executable=_wsl_path() or "wsl.exe", kind="wsl")
    git_bash = _git_bash_path()
    if git_bash is not None:
        return CommandShell(name="Git Bash", executable=str(git_bash), kind="git-bash")
    return CommandShell(name="Windows PowerShell 5.1", executable="powershell.exe", kind="powershell")


def warm_command_shell() -> CommandShell:
    """Resolve the command shell once at start-up and return it.

    Windows automatic selection probes WSL with a bounded no-op, which costs
    seconds when the default distro is cold.  The result is cached per process,
    but the first ``resolve_command_shell`` caller still pays that probe — and
    on the model-request path that caller is the user's first turn.  Warming the
    probe while the process starts keeps the shell decision single-sourced and
    stable while leaving the first request free of it.
    """
    return resolve_command_shell()


def command_shell_prompt() -> str:
    shell = resolve_command_shell()
    platform = "Windows" if sys.platform == "win32" else "POSIX"
    return (
        f"[Command Shell]\n"
        f"Current platform: {platform}.\n"
        f"Current shell: {shell.name} ({shell.executable})."
    )


def _powershell_argv(command: str, *, executable: str = "powershell.exe") -> list[str]:
    wrapped = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
        "$ErrorActionPreference = 'Stop'; "
        f"try {{ $__lamtools_output = & {{ {command} }}; "
        "$__lamtools_exit_ok = $?; "
        "$__lamtools_exit_code = $LASTEXITCODE; } "
        "catch { Write-Error $_; exit 1 }; "
        "if ($null -ne $__lamtools_output) { "
        "$__lamtools_output | Out-String -Width 4096 | Write-Output "
        "}; "
        "if ($null -ne $__lamtools_exit_code) { exit $__lamtools_exit_code }; "
        "if ($__lamtools_exit_ok) { exit 0 } else { exit 1 }"
    )
    return [
        executable,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        wrapped,
    ]


def _windows_shell_argv(command: str) -> list[str]:
    """Compatibility wrapper for callers that explicitly require Windows PowerShell."""
    return _powershell_argv(command)
