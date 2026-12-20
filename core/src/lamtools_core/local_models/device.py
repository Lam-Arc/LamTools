"""Read-only hardware hints. Missing readings are not zeroes or compatibility verdicts."""
# (显示本机真实的显存和内存，不用推测的跑分。)
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import subprocess
import sys


def parse_nvidia(output: str) -> dict:
    for row in output.splitlines():
        try:
            name, total, free = row.rsplit(",", 2)
            size, available = int(total), int(free)
        except ValueError:
            continue
        if name.strip() and 0 <= available <= size and size > 0:
            return {"gpu": name.strip()[:100], "vramMiB": size, "vramFreeMiB": available}
    return {}


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("physical", "available", "commit", "commit_free", "virtual", "unused", "ext")
    ]


def memory_snapshot() -> dict:
    """Available physical pages and available commitment are different limits on Windows."""
    if sys.platform != "win32":
        return {}
    memory = _MemoryStatus()
    memory.length = ctypes.sizeof(memory)
    if not ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(memory)):
        return {}
    return {"ramMiB": memory.physical >> 20, "ramFreeMiB": memory.available >> 20,
            "commitFreeMiB": memory.commit_free >> 20}


def device_snapshot() -> dict:
    if sys.platform != "win32":
        return {}
    info = memory_snapshot()
    kernel = ctypes.WinDLL("kernel32")
    # Only the system copy of nvidia-smi. Never search a project or the user's PATH.
    buf = ctypes.create_unicode_buffer(32768)
    if not 0 < kernel.GetSystemDirectoryW(buf, len(buf)) < len(buf):
        return info
    base = Path(buf.value)
    # (加载器仅表示可以尝试 Vulkan，不代替实际启动验证。)
    info.update(vulkan=(base / "vulkan-1.dll").is_file(), threads=os.cpu_count() or 4)
    tool = base / "nvidia-smi.exe"
    if tool.is_file():
        try:
            reply = subprocess.run(
                [str(tool), "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                cwd=base, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"}},
                timeout=2, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if reply.returncode == 0:
                info.update(parse_nvidia(reply.stdout.decode("utf-8", "replace")))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return info



def parse_cuda_playback_device(output: str) -> dict:
    """Match CUDA0 after the worker sets CUDA_DEVICE_ORDER=PCI_BUS_ID."""
    devices = []
    for row in output.splitlines():
        try:
            bus, capability, driver, total, free = (part.strip() for part in row.split(","))
            domain, slot, function = bus.lower().split(":")
            device, sub = function.split(".")
            pci = tuple(int(part, 16) for part in (domain, slot, device, sub))
        except ValueError:
            return {}
        devices.append((pci, capability, driver, total, free))
    if not devices:
        return {}
    _, capability, driver, total, free = min(devices)
    try:
        major, minor = map(int, capability.split("."))
        total_mib, free_mib = int(total), int(free)
        version = tuple(map(int, driver.split(".")))
    except ValueError:
        return {}
    if not 0 <= minor <= 9 or not 0 <= free_mib <= total_mib or len(version) not in (2, 3):
        return {}
    return {"capability": 10 * major + minor, "driver": (version + (0,))[:3],
            "vramMiB": total_mib, "vramFreeMiB": free_mib}


def cuda_playback_device() -> dict:
    if sys.platform != "win32":
        return {}
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        kernel = ctypes.WinDLL("kernel32")
        if not 0 < kernel.GetSystemDirectoryW(buffer, len(buffer)) < len(buffer):
            return {}
        system = Path(buffer.value)
        tool = system / "nvidia-smi.exe"
        if not tool.is_file():
            return {}
        check = subprocess.run(
            [str(tool), "--query-gpu=pci.bus_id,compute_cap,driver_version,memory.total,memory.free",
             "--format=csv,noheader,nounits"], cwd=system, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)"}},
            timeout=2, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return parse_cuda_playback_device(check.stdout.decode("utf-8", "replace")) if check.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired):
        return {}

# (通过只读卷属性估计寻道延迟，不根据盘符猜测 SSD。)
def disk_media(folder: Path) -> str:
    if sys.platform != "win32" or len(folder.drive) != 2 or not folder.drive.endswith(":"):
        return "unknown"
    kernel = ctypes.WinDLL("kernel32")
    open_drive = kernel.CreateFileW
    open_drive.restype = ctypes.c_void_p
    open_drive.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                          ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    handle = open_drive("\\\\.\\" + folder.drive, 0, 7, None, 3, 0, None)
    if handle == ctypes.c_void_p(-1).value:
        return "unknown"
    try:
        # IOCTL_STORAGE_QUERY_PROPERTY, StorageDeviceSeekPenaltyProperty, PropertyStandardQuery.
        query = (ctypes.c_uint32 * 3)(7, 0, 0)
        result = (ctypes.c_ubyte * 32)()
        size = ctypes.c_uint32()
        ok = kernel.DeviceIoControl(ctypes.c_void_p(handle), 0x2D1400, ctypes.byref(query),
                                    ctypes.sizeof(query), ctypes.byref(result), ctypes.sizeof(result),
                                    ctypes.byref(size), None)
        if ok and size.value >= 9 and result[8] in (0, 1):
            return "hdd" if result[8] else "ssd"
        return "unknown"
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))
