"""Persist ordinary user guidance for the standalone realtime mode."""

from .settings_store import get_setting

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
