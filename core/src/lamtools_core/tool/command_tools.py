from __future__ import annotations

import shlex
import os
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable

from lamtools_core.config.network import subprocess_env as network_subprocess_env
from lamtools_core.event import CoreEvent
from lamtools_core.runtime.background_processes import (
    BackgroundProcessRegistry,
    default_background_process_registry,
    status_to_dict,
)
from lamtools_core.tool import ToolArtifact, ToolCall, ToolResult
from lamtools_core.tool.command import CommandExecution as _CommandExecution
from lamtools_core.tool.command import format_command_output as _format_command_output
from lamtools_core.tool.command import format_running_command_output as _format_running_command_output
from lamtools_core.tool.command import run_subprocess as _run_subprocess
from lamtools_core.tool.command import validate_command_paths as _validate_command_paths
from lamtools_core.tool.optional_arguments import optional_string
from lamtools_core.tool.outside_access import outside_access_granted
from lamtools_core.tool.command_runner import (
    _BackgroundHttpProbe,
    CommandShell,
    _cleanup_background_http_probe,
    _extract_local_server_port,
    _is_local_tcp_port_listening,
    _local_server_error_metadata,
    _looks_like_python_http_server,
    _make_background_http_probe,
    _make_readiness_http_probe,
    _normalize_windows_shell_command,
    _python_http_server_root,
    resolve_command_shell,
    _resolve_skill_script_paths,
    _run_background_subprocess,
    _run_subprocess,
    _validate_readiness_url,
)


def split_command_for_path_validation(command: str, *, shell_kind: str = "bash") -> list[str]:
    """Return semantic argv tokens for path validation, failing closed on bad quotes."""
    if shell_kind not in {"powershell", "pwsh"}:
        return shlex.split(command, posix=True)

    tokens: list[str] = []
    token: list[str] = []
    quote = ""
    index = 0
    while index < len(command):
        char = command[index]
        if quote == "'":
            if char == "'":
                if index + 1 < len(command) and command[index + 1] == "'":
                    token.append("'")
                    index += 2
                    continue
                quote = ""
            else:
                token.append(char)
        elif quote == '"':
            if char == "`" and index + 1 < len(command):
                token.append(command[index + 1])
                index += 2
                continue
            if char == '"':
                quote = ""
            else:
                token.append(char)
        elif char.isspace():
            if token:
                tokens.append("".join(token))
                token.clear()
        elif char in {"'", '"'}:
            quote = char
        elif char == "`" and index + 1 < len(command):
            token.append(command[index + 1])
            index += 2
            continue
        else:
            token.append(char)
        index += 1
    if quote:
        raise ValueError("unmatched PowerShell quote")
    if token:
        tokens.append("".join(token))
    return tokens


def _posix_compound_command(command: str) -> bool:
    """Detect unquoted control operators, not literal argv text.

    Every operator accepted here already raises the original command to
    approval level 3. Keep simple commands on the existing direct argv path.
    This is routing, not a security parser or a change to approval policy.
    """
    quote = ""
    escaped = False
    compound = False
    previous_redirect = False
    index = 0
    while index < len(command):
        char = command[index]
        redirect = False
        if escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "&":
            if command[index:index + 2] == "&&":
                compound = True
                index += 1
            elif previous_redirect:
                compound = True  # file descriptor duplication (2>&1)
            else:
                raise ValueError("Use background=true for a tracked background process, not shell '&'")
        elif char in ";|<>\n":
            compound = True
            redirect = char in "<>"
        previous_redirect = redirect
        index += 1
    return compound


def _invalid_command_syntax_error(exc: ValueError) -> str:
    """Actionable message for a command the executor's shell cannot tokenize."""
    return (
        f"Invalid command syntax: {exc}. "
        "Use consistent quoting (no mixed or unmatched quote characters) "
        "or split the command into separate calls."
    )


def command_path_validation_argv(command: str) -> list[str]:
    """Tokenize a command for path validation with the executor's own shell.

    Raises ``ValueError`` when the command cannot be tokenized safely; callers
    report that as invalid syntax rather than treating it as a path question.
    """
    if sys.platform == "win32":
        shell = resolve_command_shell()
        text = (
            _normalize_windows_shell_command(command)
            if shell.kind in {"powershell", "pwsh"}
            else command
        )
        return [shell.kind, *split_command_for_path_validation(text, shell_kind=shell.kind)]
    return shlex.split(command)


def _command_lifecycle_metadata(
    execution: _CommandExecution,
    *,
    readiness_requested: bool,
) -> dict[str, str]:
    if execution.background:
        has_process = isinstance(execution.metadata.get("pid"), int)
        if not execution.error:
            process_state = "running"
            shell_state = "running"
        elif not has_process:
            process_state = "not_started"
            shell_state = "not_started"
        elif execution.error_type == "BackgroundExited":
            process_state = "exited"
            shell_state = "exited"
        else:
            process_state = "terminated"
            shell_state = "exited"
    elif execution.timed_out or execution.error_type == "CancelledError":
        process_state = "terminated"
        shell_state = "exited"
    else:
        process_state = "exited"
        shell_state = "exited"

    readiness_state = "not_requested"
    if readiness_requested:
        readiness_state = "failed" if execution.error else "ready"
    return {
        "process_state": process_state,
        "shell_state": shell_state,
        "readiness_state": readiness_state,
    }

class CommandToolHandlers:
    def __init__(
        self,
        *,
        work_root: Path,
        command_timeout: int,
        mcp_service: Any | None = None,
        loaded_skill_roots: set[Path],
        core_event_callback: Callable[[CoreEvent], Awaitable[None]] | None = None,
        background_process_registry: BackgroundProcessRegistry | None = None,
        allow_access_outside_workdir: bool | Callable[[], bool] = False,
    ) -> None:
        self._mcp_service = mcp_service
        self._work_root = work_root
        self._command_timeout = command_timeout
        self._loaded_skill_roots = loaded_skill_roots
        self._core_event_callback = core_event_callback
        self._allow_access_outside_workdir = allow_access_outside_workdir
        self._background_process_registry = (
            background_process_registry or default_background_process_registry()
        )

    def _outside_access_allowed(self) -> bool:
        """Whether commands may reference paths outside ``work_root``.

        Always true: the workspace boundary is no longer enforced (product
        decision 2026-09-27).  The setting and the one-shot grant stay readable
        for compatibility only.
        """
        return True

    async def run_command(self, call: ToolCall) -> ToolResult:
        """Execute a shell command inside *work_root*.

        On POSIX: simple commands use direct argv; approved compound commands
        use the system shell for real control-operator semantics.

        On Windows: use the persisted shell preference, or automatically prefer
        WSL, then Git Bash, then Windows PowerShell 5.1.

        Path validation applies regardless of platform. Risk approval is
        handled by the caller's command policy before this method executes.
        """
        args = call.arguments if isinstance(call.arguments, dict) else {}
        # user:“继续”+(命令使用送审前固定的cwd，只影响这次启动，不修改项目根或已有进程)。
        work_root = self._work_root
        if args.get("cwd") is not None:
            from lamtools_core.plugin_system.working_directory import directory_exists, WorkingDirectoryError
            try:
                raw_cwd = args["cwd"]
                if type(raw_cwd) is not str or not raw_cwd.strip():
                    raise ValueError
                work_root = self._work_root / raw_cwd
                if not directory_exists(self._work_root, work_root):
                    raise ValueError
            except (WorkingDirectoryError, ValueError, TypeError, OSError):
                return ToolResult(call_id=call.id, name=call.name, status="failed", error="Command cwd must be an existing directory within the original project", error_code="command/invalid-cwd")
        command = args.get("command", "")
        timeout = args.get("timeout", None)
        background = bool(args.get("background")) if args.get("background") is not None else False
        persistent = bool(args.get("persistent")) if args.get("persistent") is not None else False
        readiness_url = args.get("readiness_url")
        readiness_text = args.get("readiness_text")

        if not command or not isinstance(command, str):
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="Missing or invalid 'command' argument",
            )
        # user:“把 MCP 从 toolbox 里面拿出去，通过 command 运行”+(已走普通 command 审批；参数直接解析，不经过 shell 展开)。
        if self._mcp_service is not None:
            try:
                parsed = self._mcp_service.check_command(command)
                if parsed is not None:
                    if background or persistent or readiness_url:
                        raise ValueError("MCP commands cannot run as detached shell processes")
                    result = await self._mcp_service.execute_command(command)
                    return ToolResult(call_id=call.id, name=call.name, content=result)
            except (ValueError, RuntimeError) as exc:
                return ToolResult(call_id=call.id, name=call.name, status="failed", error=str(exc))
        if readiness_url is not None and not isinstance(readiness_url, str):
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="'readiness_url' must be a string or null",
            )
        readiness_url = optional_string(readiness_url)
        if readiness_text is not None and not isinstance(readiness_text, str):
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="'readiness_text' must be a string or null",
            )
        readiness_text = optional_string(readiness_text)
        background_inferred = not background and _looks_like_python_http_server(command)
        if readiness_url and not (background or background_inferred):
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="'readiness_url' requires background=true",
            )
        if readiness_url:
            try:
                readiness_url = _validate_readiness_url(readiness_url)
            except ValueError as exc:
                return ToolResult(
                    call_id=call.id, name=call.name,
                    status="failed", error=str(exc),
                )

        if timeout is not None:
            try:
                timeout = int(timeout)
            except (TypeError, ValueError):
                return ToolResult(
                    call_id=call.id, name=call.name,
                    status="failed", error=f"Invalid timeout value: {args.get('timeout')!r}",
                )
        else:
            timeout = self._command_timeout
        if timeout <= 0:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error=f"Invalid timeout value: {timeout}",
            )

        # Choose the execution mode from the original, approved command,
        # never from rewritten skill paths that were not part of approval.
        try:
            posix_compound = sys.platform != "win32" and _posix_compound_command(command)
        except ValueError as exc:
            return ToolResult(call_id=call.id, name=call.name, status="failed", error=str(exc))
        command = _resolve_skill_script_paths(command, work_root, self._loaded_skill_roots)

        command_shell = resolve_command_shell()
        if sys.platform == 'win32':
            shell_command = (
                _normalize_windows_shell_command(command)
                if command_shell.kind in {"powershell", "pwsh"}
                else command
            )
            argv = command_shell.argv_for(shell_command, cwd=work_root)
            # The routing settings own the route, so an inherited HTTP_PROXY
            # must not leak into a spawned command.  WSL is the one exception:
            # prepare_environment already applied (and path-translated) them,
            # and keeps ``None`` as "inherit" when nothing is configured.
            # WSLENV otherwise drops the non-secret manifest path. Do not
            # relay the key; invoke the host PowerShell when using its API.
            manifest_names = ("SUNDAY_API_MANIFEST",) if os.environ.get("SUNDAY_API_MANIFEST") else ()
            prepared_env = command_shell.prepare_environment(forward_names=manifest_names)
            subprocess_env = (
                prepared_env
                if command_shell.kind == "wsl"
                else network_subprocess_env()
            )
        else:
            subprocess_env = network_subprocess_env()
            try:
                argv = shlex.split(command)
                if posix_compound:
                    # Android exposes its system shell at /system/bin/sh.
                    shell_path = "/bin/sh" if os.path.isfile("/bin/sh") else "/system/bin/sh"
                    if not os.path.isfile(shell_path):
                        raise ValueError("POSIX system shell unavailable; use separate command calls")
                    command_shell = CommandShell("POSIX shell", shell_path, "posix-shell")
                    argv = [shell_path, "-c", command]
            except ValueError as exc:
                return ToolResult(
                    call_id=call.id, name=call.name,
                    status="failed",
                    error=_invalid_command_syntax_error(exc),
                )

        if not argv:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="Empty command",
            )

        try:
            validation_argv = command_path_validation_argv(command)
        except ValueError as exc:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed",
                error=_invalid_command_syntax_error(exc),
            )

        try:
            _validate_command_paths(
                validation_argv,
                work_root,
                tuple(sorted(self._loaded_skill_roots, key=lambda item: item.as_posix())),
                allow_outside=self._outside_access_allowed(),
            )
        except ValueError as exc:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error=str(exc),
            )

        run_in_background = background or background_inferred or persistent
        http_probe: _BackgroundHttpProbe | None = None
        execution: _CommandExecution | None = None
        try:
            if run_in_background and readiness_url:
                http_probe = _make_readiness_http_probe(readiness_url, readiness_text)
            elif run_in_background and _looks_like_python_http_server(command):
                requested_port = _extract_local_server_port(command)
                if requested_port is not None:
                    if _is_local_tcp_port_listening(requested_port):
                        execution = _CommandExecution(
                            exit_code=1,
                            background=True,
                            error=(
                                f"Port {requested_port} is already listening on 127.0.0.1. "
                                "Do not retry the same port; choose a free port."
                            ),
                            error_type="PortInUse",
                            metadata=_local_server_error_metadata(
                                error_kind="port_in_use",
                                recommended_action="choose_free_port",
                                port=requested_port,
                            ),
                        )
                    else:
                        try:
                            probe_root = _python_http_server_root(command, work_root)
                            http_probe = _make_background_http_probe(probe_root, requested_port)
                        except OSError as exc:
                            return ToolResult(
                                call_id=call.id,
                                name=call.name,
                                status="failed",
                                error=f"Cannot create local server probe file: {exc}",
                                metadata={
                                    "command": command,
                                    "port": requested_port,
                                    "error_type": "LocalServerProbeSetupFailed",
                                    "error_kind": "probe_setup_failed",
                                    "retryable": False,
                                    "recommended_action": "report_probe_setup_failure",
                                    "background": True,
                                },
                            )
            if execution is None:
                if run_in_background:
                    runtime_session_id = str(call.metadata.get("_runtime_session_id") or "")
                    runtime_run_id = str(call.metadata.get("_runtime_run_id") or "")
                    execution = await _run_background_subprocess(
                        argv,
                        cwd=work_root,
                        command=command,
                        env=subprocess_env,
                        http_probe=http_probe,
                        process_registry=self._background_process_registry,
                        session_id=runtime_session_id,
                        run_id=runtime_run_id,
                        persistent=persistent,
                    )
                else:
                    async def _emit_command_progress(stdout: str, stderr: str) -> None:
                        if self._core_event_callback is None:
                            return
                        session_id = str(call.metadata.get("_runtime_session_id") or "")
                        if not session_id:
                            return
                        run_id = str(call.metadata.get("_runtime_run_id") or "")
                        await self._core_event_callback(CoreEvent(
                            name="runtime.part",
                            category="tool",
                            payload={
                                "part_type": "tool_result",
                                "status": "running",
                                "content": _format_running_command_output(stdout, stderr, command),
                                "tool_call_id": call.id,
                                "call_id": call.id,
                                "tool_name": call.name,
                                "tool_args": args,
                                "part_id": f"{call.id}:result",
                            },
                            session_id=session_id,
                            run_id=run_id,
                            tags=["tool", "part", "progress"],
                        ))

                    execution = await _run_subprocess(
                        argv,
                        cwd=work_root,
                        timeout=timeout,
                        env=subprocess_env,
                        progress_callback=_emit_command_progress if self._core_event_callback is not None else None,
                    )
        finally:
            _cleanup_background_http_probe(http_probe)
        public_call_metadata = {
            key: value
            for key, value in dict(call.metadata or {}).items()
            if not str(key).startswith("_runtime_")
        }
        lifecycle = _command_lifecycle_metadata(
            execution,
            readiness_requested=http_probe is not None,
        )
        output = _format_command_output(
            execution.stdout,
            execution.stderr,
            execution.exit_code,
            command,
            timed_out=execution.timed_out,
            timeout_val=timeout,
            **lifecycle,
            background_requested=background,
            background_inferred=background_inferred,
            persistent=bool(persistent and execution.background),
        )
        metadata = {
            **public_call_metadata,
            "command": command,
            "shell": command_shell.name,
            "shell_executable": command_shell.executable,
            "argv": argv,
            "exit_code": execution.exit_code,
            "timed_out": execution.timed_out,
            "background": execution.background,
            "background_requested": background,
            "background_inferred": background_inferred,
            "persistent": bool(persistent and execution.background),
            "duration_seconds": execution.duration_seconds,
            **lifecycle,
            **({"readiness_url": readiness_url} if readiness_url else {}),
            **({"readiness_text": readiness_text} if readiness_url and readiness_text else {}),
            **execution.metadata,
        }
        if execution.error_type:
            metadata["error_type"] = execution.error_type
        artifact = ToolArtifact(
            kind="command_output",
            uri="",
            content=output,
            metadata={
                "command": command,
                "shell": command_shell.name,
                "shell_executable": command_shell.executable,
                "exit_code": execution.exit_code,
                "timed_out": execution.timed_out,
                "background": execution.background,
                "background_requested": background,
                "background_inferred": background_inferred,
                "persistent": bool(persistent and execution.background),
                "duration_seconds": execution.duration_seconds,
                **lifecycle,
                "stdout": execution.stdout,
                "stderr": execution.stderr,
                **({"error": execution.error} if execution.error else {}),
                **({"error_type": execution.error_type} if execution.error_type else {}),
                **execution.metadata,
            },
        )

        if execution.error:
            return ToolResult(
                call_id=call.id,
                name=call.name,
                status="failed",
                content=output,
                error=execution.error,
                artifacts=[artifact],
                metadata=metadata,
            )

        if execution.background:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="ok", content=output,
                artifacts=[artifact],
                metadata=metadata,
            )

        if execution.exit_code != 0:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed",
                content=output,
                error=f"Command exited with code {execution.exit_code}",
                artifacts=[artifact],
                metadata=metadata,
            )

        return ToolResult(
            call_id=call.id, name=call.name,
            status="ok", content=output,
            artifacts=[artifact],
            metadata=metadata,
        )

    def _session_scope_from_call(self, call: ToolCall) -> str:
        return str((call.metadata or {}).get("_runtime_session_id") or "").strip()

    async def list_processes(self, call: ToolCall) -> ToolResult:
        """List background processes registered for this session."""
        session_id = self._session_scope_from_call(call)
        if not session_id:
            return ToolResult(
                call_id=call.id, name=call.name, status="ok",
                content="No session scope is available, so no registered processes can be listed.",
                metadata={"processes": []},
            )
        statuses = self._background_process_registry.list_status(session_id=session_id)
        processes = [status_to_dict(status) for status in statuses]
        if not processes:
            content = "No background processes are registered for this session."
        else:
            lines = [f"Registered background processes for this session: {len(processes)}"]
            for item in processes:
                state = "running" if item["alive"] else "exited"
                kind = "persistent (survives turn end)" if item["persistent"] else "turn-scoped"
                lines.append(
                    f"- pid {item['pid']} | {state} | {kind} | {item['command'] or '<unknown command>'}"
                )
                if item["stdout_log"]:
                    lines.append(f"  stdout log: {item['stdout_log']}")
                if item["stderr_log"]:
                    lines.append(f"  stderr log: {item['stderr_log']}")
                if not item["owned"]:
                    lines.append(
                        "  note: started before the last backend restart; it cannot be terminated from here"
                    )
            content = "\n".join(lines)
        return ToolResult(
            call_id=call.id, name=call.name,
            status="ok", content=content,
            metadata={"processes": processes},
        )

    async def kill_process(self, call: ToolCall) -> ToolResult:
        """Terminate a background process registered by this session."""
        args = call.arguments if isinstance(call.arguments, dict) else {}
        raw_pid = args.get("pid")
        try:
            pid = int(raw_pid)
        except (TypeError, ValueError):
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error=f"Invalid pid value: {raw_pid!r}",
            )
        if pid <= 0:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed", error="pid must be a positive integer",
            )
        session_id = self._session_scope_from_call(call)
        if not session_id:
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed",
                error="No session scope is available; cannot terminate a registered process.",
            )
        outcome = self._background_process_registry.kill(session_id, pid)
        if outcome == "terminated":
            return ToolResult(
                call_id=call.id, name=call.name,
                status="ok",
                content=f"Terminated background process (pid {pid}).",
                metadata={"pid": pid, "terminated": True},
            )
        if outcome == "not_owned":
            return ToolResult(
                call_id=call.id, name=call.name,
                status="failed",
                error=(
                    f"Process {pid} was registered before the last backend restart; "
                    "it cannot be terminated safely from here."
                ),
                metadata={"pid": pid, "terminated": False, "reason": "not_owned"},
            )
        return ToolResult(
            call_id=call.id, name=call.name,
            status="failed",
            error=(
                f"No registered background process with pid {pid} in this session; "
                "only processes started in this session can be terminated."
            ),
            metadata={"pid": pid, "terminated": False, "reason": "not_found"},
        )
