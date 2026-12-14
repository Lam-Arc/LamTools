"""The 主动记忆 (Memory) switch — one setting, two behaviours.

The switch gates automatic memory prompt injection and the background
Dreaming pass; it never touches the stored files, the ``memory`` tool or any
manual read/edit surface.

The namespace lives in the shared ``settings.jsonc`` (``core.memory``) so the
desktop settings UI and the mobile client read the same value.  An absent
namespace means "on" — the feature is on by default and the file only records
a deliberate choice.
"""

from __future__ import annotations

from contextlib import contextmanager
from threading import RLock
from typing import Any, Iterator

from lamtools_core.config.settings_store import get_setting, set_setting

MEMORY_NAMESPACE = "core.memory"
_MEMORY_SWITCH_LOCK = RLock()
_enable_generation = 0


def memory_settings() -> dict[str, Any]:
    """The raw namespace value (empty when never written)."""
    value = get_setting(MEMORY_NAMESPACE)
    return dict(value) if isinstance(value, dict) else {}


def memory_enabled() -> bool:
    """Whether 主动记忆 is on (default: on)."""
    return _enabled(memory_settings())


def _enabled(settings: dict[str, Any]) -> bool:
    value = settings.get("enabled")
    return True if value is None else bool(value)


def update_memory_settings(incoming: dict[str, Any]) -> dict[str, Any]:
    """Apply the shared UI/direct setting change and retire old in-process work."""
    global _enable_generation
    if "enabled" in incoming and not isinstance(incoming["enabled"], bool):
        raise ValueError("core.memory.enabled 必须是布尔值")
    with _MEMORY_SWITCH_LOCK:
        current = memory_settings()
        merged = {**current, **incoming}
        set_setting(MEMORY_NAMESPACE, merged)
        if _enabled(current) != _enabled(merged):
            _enable_generation += 1
        return merged


def set_memory_enabled(enabled: bool) -> None:
    """Persist the switch; the next model request sees the new value."""
    update_memory_settings({"enabled": bool(enabled)})


def memory_enable_generation() -> int | None:
    """Return the current in-process generation, or None while disabled."""
    with _MEMORY_SWITCH_LOCK:
        return _enable_generation if memory_enabled() else None


@contextmanager
def guard_memory_generation(generation: int) -> Iterator[bool]:
    """Serialize a short synchronous commit with the supported setting writer."""
    with _MEMORY_SWITCH_LOCK:
        yield generation == _enable_generation and memory_enabled()


__all__ = [
    "MEMORY_NAMESPACE", "guard_memory_generation", "memory_enable_generation",
    "memory_enabled", "memory_settings", "set_memory_enabled", "update_memory_settings",
]
