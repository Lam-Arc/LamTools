"""Persist user preferences for the standalone realtime mode."""

from functools import lru_cache
from pathlib import Path

from .settings_store import get_setting, settings_path

REALTIME_NAMESPACE = "core.realtime"
REALTIME_CONSTRAINTS_MAX = 2000


def validated_constraints(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > REALTIME_CONSTRAINTS_MAX:
        return None
    if any(ord(c) < 32 and c not in "\t\n\r" for c in value):
        return None
    return value


def realtime_constraints() -> str:
    current = get_setting(REALTIME_NAMESPACE)
    text = validated_constraints(current.get("constraints")) if isinstance(current, dict) else None
    return text or ""

@lru_cache(maxsize=1)
def _read_subtitle_backdrop(path: Path, mtime_ns: int, size: int) -> bool:
    current = get_setting(REALTIME_NAMESPACE, path=path)
    return isinstance(current, dict) and current.get("subtitle_backdrop") is True


def realtime_subtitle_backdrop() -> bool:
    """Reload after an edit without parsing settings on every overlay poll."""
    path = settings_path()
    try:
        info = path.stat()
        return _read_subtitle_backdrop(path, info.st_mtime_ns, info.st_size)
    except OSError:
        return False
