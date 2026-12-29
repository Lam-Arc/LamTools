"""Bounded user preferences over the existing settings operation owner.

Do not expose generic settings.get/update: the same store also contains secrets,
runtime permission controls and internal values. The alias deliberately maps
only public user preference fields; it never writes configuration files itself.
"""
from __future__ import annotations

import math
import re
from typing import Any, Callable

Validator = Callable[[Any], bool]


def _boolean(value: Any) -> bool:
    return isinstance(value, bool)


def _number(low: float, high: float, *, integer: bool = False) -> Validator:
    def valid(value: Any) -> bool:
        if type(value) not in (int, float) or (integer and type(value) is not int):
            return False
        return low <= value <= high and math.isfinite(value)
    return valid


def _choice(*values: str) -> Validator:
    return lambda v: isinstance(v, str) and v in values


def _text(length: int) -> Validator:
    return lambda v: isinstance(v, str) and len(v) <= length and all(
        ord(c) >= 32 or c in "\t\n\r" for c in v
    )


def _color(value: Any) -> bool:
    return isinstance(value, str) and (value == "" or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None)


# Stable, low-risk preferences. New domains must opt in field-by-field.
# Do not add permission/approval/credentials/hook trust namespaces here.
FIELDS: dict[str, dict[str, Validator]] = {
    "core.language": {"locale": _choice("zh-CN", "zh-TW", "ja", "en")},
    "core.sendBehavior": {"mode": _choice("guide", "queue")},
    "core.assistantDisplay": {
        "name": _text(40), "bubblesEnabled": _boolean, "splitEnabled": _boolean,
        "avatarSize": _number(16, 72, integer=True), "avatarRoundness": _number(0, 100, integer=True),
        "bubbleShape": _choice("card", "capsule"), "bubbleGlass": _boolean,
        "bubbleUserColor": _color, "bubbleAssistantColor": _color,
    },
    "core.keepAwake": {"enabled": _boolean, "display_while_working": _boolean},
    "core.memoryResume": {"enabled": _boolean, "threshold_gb": _number(0.5, 1024)},
    "core.realtime": {"subtitle_backdrop": _boolean},
}

ALIASES = {"config.preferences.get": "settings.get", "config.preferences.update": "settings.update"}


def validate_request(operation: str, body: dict[str, Any]) -> dict[str, Any]:
    update = operation == "config.preferences.update"
    if operation not in ALIASES or set(body) != ({"namespace", "value"} if update else {"namespace"}):
        raise ValueError("Invalid preference request fields")
    namespace = body.get("namespace")
    if not isinstance(namespace, str) or namespace not in FIELDS:
        raise ValueError("Unsupported preference namespace")
    if update:
        value = body["value"]
        if not isinstance(value, dict) or not value:
            raise ValueError("A nonempty preference patch is required")
        fields = FIELDS[namespace]
        if any(key not in fields or not fields[key](raw) for key, raw in value.items()):
            raise ValueError("Invalid or unsupported preference field")
    return body


def project_response(namespace: str, result: Any) -> dict[str, Any]:
    """Return only requested public fields, never the entire settings record."""
    if not isinstance(result, dict) or result.get("namespace") != namespace or not isinstance(result.get("value"), dict):
        raise ValueError("Settings owner returned an invalid preference response")
    fields = FIELDS[namespace]
    return {
        "namespace": namespace,
        "value": {key: value for key, value in result["value"].items()
                  if key in fields and fields[key](value)},
    }
