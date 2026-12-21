"""Render Office documents using an isolated LibreOffice profile."""

from collections import OrderedDict
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from threading import Lock
from uuid import uuid4

OFFICE_SUFFIXES = frozenset({
    ".doc", ".docx", ".docm", ".rtf", ".odt",
    ".xls", ".xlsx", ".xlsm", ".ods",
    ".ppt", ".pptx", ".pptm", ".odp",
})
MAX_OFFICE_BYTES = 64 * 1024 * 1024


def _find_office() -> Path | None:
    if os.name == "nt":
        programs = (os.environ.get("ProgramW6432"), os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"))
        for directory in filter(None, programs):
            executable = Path(directory) / "LibreOffice/program/soffice.com"
            if executable.is_file():
                return executable
    found = shutil.which("soffice")
    return Path(found) if found else None


def open_office_editor(source: Path) -> bool:
    if source.suffix.lower() not in OFFICE_SUFFIXES or not (engine := _find_office()):
        return False
    app = engine.with_suffix(".exe") if engine.suffix.lower() == ".com" else engine
    # user:“你自行处理，易用/美观/简洁”+(关闭 Sunday 后保留正在编辑的 Office 窗口)。
    flags = subprocess.CREATE_BREAKAWAY_FROM_JOB if os.name == "nt" else 0
    subprocess.Popen(
        [str(app), str(source)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags,
    )
    return True


class OfficePreview:
    # user:“你自行处理，易用/美观/简洁”+(预览在后台转换，文件没改时复用 PDF，原件一直可编辑)。
    def __init__(self) -> None:
        self._directory: tempfile.TemporaryDirectory | None = None
        self._lock = Lock()
        self._convert = Lock()
        self._files: OrderedDict[str, tuple[tuple, Path, int]] = OrderedDict()

    def prepare(self, source: Path) -> dict[str, str | int]:
        if source.suffix.lower() not in OFFICE_SUFFIXES:
            raise ValueError("该格式不支持 Office 预览")
        engine = _find_office()
        if not engine:
            return {"code": "unavailable"}
        with self._convert:
            stat = source.stat()
            if stat.st_size > MAX_OFFICE_BYTES:
                raise ValueError("文件过大，请打开原件")
            revision = (source, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            with self._lock:
                for token, (key, path, size) in self._files.items():
                    if key == revision and path.is_file():
                        self._files.move_to_end(token)
                        return {"id": token, "size": size}
            if self._directory is None:
                self._directory = tempfile.TemporaryDirectory(prefix="sunday-office-")
            directory = Path(self._directory.name)
            token = uuid4().hex
            with tempfile.TemporaryDirectory(dir=directory) as scratch:
                work = Path(scratch)
                output = work / (source.stem + ".pdf")
                try:
                    result = subprocess.run(
                        [str(engine), f"-env:UserInstallation={(work / 'profile').as_uri()}",
                         "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(work), str(source)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        timeout=45, creationflags=0x08000000 if os.name == "nt" else 0,
                    )
                except subprocess.TimeoutExpired as exc:
                    raise ValueError("Office 预览生成超时，请打开原件") from exc
                if result.returncode or not output.is_file():
                    raise ValueError("无法生成 Office 预览，请打开原件")
                size = output.stat().st_size
                if not 0 < size <= MAX_OFFICE_BYTES:
                    raise ValueError("预览过大，请打开原件")
                pdf = directory / f"{token}.pdf"
                output.replace(pdf)
            with self._lock:
                self._files[token] = (revision, pdf, size)
                while len(self._files) > 32 or sum(entry[2] for entry in self._files.values()) > 256 * 1024 * 1024:
                    _, (_, expired, _) = self._files.popitem(last=False)
                    try:
                        expired.unlink(missing_ok=True)
                    except OSError:
                        pass  # Windows may still be using an open response handle.
            return {"id": token, "size": size}

    def pdf(self, token: str) -> Path:
        with self._lock:
            entry = self._files.get(token)
            if not entry or not entry[1].is_file():
                raise FileNotFoundError("预览已过期，请重新打开原件预览")
            self._files.move_to_end(token)
            return entry[1]
