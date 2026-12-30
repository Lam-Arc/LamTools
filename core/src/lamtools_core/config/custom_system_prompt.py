"""Get the global user-authored system prompt from ordinary Core settings."""

from .settings_store import get_setting

CUSTOM_SYSTEM_PROMPT_NAMESPACE = "core.customSystemPrompt"


def custom_system_prompt_preference() -> dict[str, bool | str]:
    value = get_setting(CUSTOM_SYSTEM_PROMPT_NAMESPACE)
    value = value if isinstance(value, dict) else {}
    text = value.get("text")
    return {"enabled": value.get("enabled") is True, "text": text if isinstance(text, str) else ""}


def active_custom_system_prompt() -> str | None:
    preference = custom_system_prompt_preference()
    return str(preference["text"]) if preference["enabled"] else None
