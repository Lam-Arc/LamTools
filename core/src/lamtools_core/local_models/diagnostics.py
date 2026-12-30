"""Bounded, reviewed startup diagnostics; never include raw process output or env."""
from __future__ import annotations
import errno
import re
from datetime import datetime, timezone

_SECRET = re.compile(r'''(?i)(\b[\w-]*(?:api[-_ ]?key|token|password|secret|authorization|ticket)[\w-]*["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\S+)''')
_PATH = re.compile(r'''(?i)(?:\b[A-Z]:[\\/]|\\\\|/(?:home|Users|tmp|var|mnt)/)[^\r\n"'<>|]*''')
_ERROR_LINE = re.compile(r"error|fail|exception|fatal|cannot|could not|not found|out of memory|denied|unsupported|invalid|traceback|winerror|cuda device unavailable|\bexited\b", re.I)

def redact_line(message: str, secrets=()) -> str:
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[hidden]")
    message = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [hidden]", message)
    message = _SECRET.sub(r"\1[hidden]", message)
    message = re.sub(r"(?i)https?://\S+", "[URL hidden]", message)
    message = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[IP hidden]", message)
    message = _PATH.sub("[path hidden]", message)
    message = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[email hidden]", message)
    message = re.sub(r"\b(?:sun_|sk-|ghp_|github_pat_)[A-Za-z0-9_-]+|\b[A-Za-z0-9_-]{32,}\b", "[token hidden]", message)
    return re.sub(r"[\x00-\x1f\x7f]", " ", message).strip()[:500]


def redacted_error_lines(output: bytes, secrets=(), *, limit: int = 8192) -> list[str]:
    """Select bounded, useful error excerpts without exposing unreviewed worker logs."""
    data = bytes(output or b"")
    start = max(0, len(data) - limit)
    # A sliced record may start inside a path or secret, making exact redaction
    # impossible. Skip that incomplete line rather than displaying its tail.
    if (start and data[start - 1:start] != b"\n") or len(data) == limit:
        newline = data.find(b"\n", start)
        start = newline + 1 if newline >= 0 else len(data)
    text = data[start:].decode("utf-8", "replace")
    return [redact_line(line, secrets) for line in text.splitlines() if _ERROR_LINE.search(line)][-8:]


def _application_frames(error):
    # Source identifiers only: never traceback filenames, source lines, locals,
    # exception arguments or arbitrary third-party module identifiers.
    frames = []
    tb = error.__traceback__
    while tb is not None:
        module = tb.tb_frame.f_globals.get("__name__", "")
        name = tb.tb_frame.f_code.co_name
        if (re.fullmatch(r"lamtools_core\.local_models(?:\.[a-zA-Z_][a-zA-Z_0-9]*)+", module)
                and re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name)):
            frames.append(f"{module.rsplit('.', 1)[-1]}.{name}:{tb.tb_lineno}")
        tb = tb.tb_next
    return " > ".join(frames[-6:])


def startup_report(*, phase, loading, device, error=None, job=None, exit_code=None, reason=None, facts=None) -> str:
    fields = [f"Time (UTC): {datetime.now(timezone.utc).isoformat()}", f"Stage: {phase or 'unknown'}"]
    if reason:
        fields.append(f"Reason: {reason}")
    for key, value in (facts or {}).items():
        if key in ("ram_free_mib", "commit_free_mib", "min_ram_mib", "min_commit_mib") and isinstance(value, int):
            fields.append(f"{key}: {value}")
    for key in ("engine", "backend", "context"):
        value = (loading or {}).get(key)
        if value is not None:
            fields.append(f"{key}: {redact_line(str(value))}")
    if (loading or {}).get("tide"):
        fields.append("Runtime: Tide")
    for key in ("gpu", "ramMiB", "ramFreeMiB", "vramMiB", "vramFreeMiB", "commitFreeMiB"):
        value = (device or {}).get(key)
        if isinstance(value, (str, int, float)):
            fields.append(f"{key}: {redact_line(str(value))}")
    if exit_code is not None:
        fields.append(f"Process exit code: {exit_code} (0x{exit_code & 0xffffffff:08X})")
    secrets = getattr(job, "diagnostic_secrets", ())
    if error is not None:
        fields.append(f"Exception: {type(error).__name__}: {redact_line(str(error), secrets)}")
        cause = error.__cause__
        if cause is not None:
            fields.append(f"Cause: {type(cause).__name__}: {redact_line(str(cause), secrets)}")
        locations = _application_frames(error)
        if locations:
            fields.append(f"Operation: {locations}")
        if cause is not None:
            locations = _application_frames(cause)
            if locations:
                fields.append(f"Cause operation: {locations}")
        for key in ("winerror", "errno"):
            value = getattr(error, key, None) or getattr(cause, key, None)
            if isinstance(value, int):
                fields.append(f"{key}: {value}")
    for stream in (("stderr",) if reason in ("worker_exit", "job_empty", "low_memory") else ("stderr", "stdout")):
        lines = redacted_error_lines(getattr(job, stream, b""), secrets)
        if lines:
            fields.extend([f"{stream} (redacted error excerpts):", *lines])
    return "\n".join(fields)[:3500]


def startup_error_message(error: Exception) -> str:
    # NativeSpawnError retains the exact Windows operation and error number.
    code = getattr(error, "winerror", None)
    operation = ""
    if type(error).__name__ == "NativeSpawnError":
        match = re.fullmatch(r"(CreateProcessW|UpdateProcThreadAttribute\(JOB_LIST\)|CreatePipe\(\w+\)) failed: (\d+)", str(error))
        if match:
            operation, code = match[1], int(match[2])
    if code in (39, 112) or getattr(error, "errno", None) == errno.ENOSPC:
        return "本地组件启动失败：磁盘空间不足。请释放运行组件和临时目录所在磁盘的空间。"
    if code in (2, 3, 126):
        return f"本地组件启动失败：启动程序或依赖文件缺失（Windows 错误 {code}）。请重试或重新获取组件。"
    if code in (5, 32, 33):
        return f"本地组件启动失败：文件被占用或访问被拒绝（Windows 错误 {code}）。请检查目录权限及系统拦截。"
    if isinstance(error, PermissionError) and getattr(error, "errno", None) in (errno.EACCES, errno.EPERM):
        return "本地组件启动失败：文件访问被拒绝或暂时被占用。请检查组件及模型目录权限，关闭占用文件的程序后重试。"
    if code in (193, 216):
        return f"本地组件启动失败：可执行文件格式或系统架构不兼容（Windows 错误 {code}）。"
    if operation:
        return f"本地组件启动失败：{operation}（Windows 错误 {code}）。请提交反馈以定位具体原因。"
    return f"本地组件启动失败 ({type(error).__name__})。请提交反馈以定位具体原因。"
