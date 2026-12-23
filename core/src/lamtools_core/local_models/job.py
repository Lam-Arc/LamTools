"""The app owns this process tree, not whatever else happens to use the same port."""
# (托管模型跟随 Sunday 退出；只停止本次创建的 Job，不按名称或端口杀进程。)
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
import socket
import struct
from threading import Thread

from lamtools_core.runtime.win_job_spawn import spawn_in_job, CREATE_NO_WINDOW


def _listener_pid(port: int) -> int:
    # AF_INET / TCP_TABLE_OWNER_PID_LISTENER → MIB_TCPTABLE_OWNER_PID.
    get_table = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    size = w.DWORD(0)
    for _ in range(3):
        buf = ctypes.create_string_buffer(size.value) if size.value else None
        rc = get_table(buf, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if rc == 122:  # ERROR_INSUFFICIENT_BUFFER
            continue
        if rc or not buf:
            break
        n = struct.unpack_from("<I", buf)[0]
        for i in range(n):
            _, ip, raw_port, _, _, pid = struct.unpack_from("<I4s4sIII", buf, 4 + i * 24)
            if ip == b"\x7f\x00\x00\x01" and int.from_bytes(raw_port[:2], "big") == port:
                return pid
        break
    return 0


class ModelJob:
    def __init__(self, cmd: list[str], cwd, env: dict[str, str]):
        self.process = spawn_in_job(cmd, cwd=cwd, env=env, creationflags=CREATE_NO_WINDOW, pipes=True)
        self.process.stdin.close()
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.readers = [Thread(target=self._read, args=(s, keep), daemon=True)
                        for s, keep in ((self.process.stdout, True), (self.process.stderr, False))]
        for t in self.readers:
            t.start()

    def _read(self, stream, keep: bool):
        try:
            while chunk := stream.read(64 * 1024):
                if keep:
                    self.stdout.extend(chunk)
                    del self.stdout[:-512 * 1024]
                else:
                    self.stderr.extend(chunk)
                    del self.stderr[:-8192]
        except (OSError, ValueError):
            pass

    def owns(self, port: int) -> bool:
        handle = self.process.job_handle
        pid = _listener_pid(port) if handle else 0
        if not pid:
            return False
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = w.HANDLE
        process = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return False
        try:
            result = w.BOOL()
            ok = kernel.IsProcessInJob(w.HANDLE(process), w.HANDLE(handle), ctypes.byref(result))
            return bool(ok and result.value)
        finally:
            kernel.CloseHandle(w.HANDLE(process))

    def close(self) -> None:
        if self.process.job_handle:
            self.process.terminate_tree()
            self.process.release_job()
            for t in self.readers:
                t.join(timeout=1)
            self.process.close()
