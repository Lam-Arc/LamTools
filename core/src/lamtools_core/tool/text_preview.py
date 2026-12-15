"""Bounded UTF-8 previews. Never use a preview as executable tool input."""

from __future__ import annotations


def utf8_prefix(text: str, limit: int) -> tuple[str, bool]:
    """Return a valid UTF-8 prefix and whether the original text was shortened."""
    # At most limit code points can fit, so don't encode the full argument.
    prefix = text[:limit]
    data = prefix.encode("utf-8", errors="replace")
    return data[:limit].decode("utf-8", errors="ignore"), len(prefix) < len(text) or len(data) > limit


def bounded_text(text: str, limit: int) -> str:
    prefix, truncated = utf8_prefix(text, limit)
    if not truncated:
        return prefix
    marker = " ... [truncated]"
    return utf8_prefix(prefix, limit - len(marker))[0] + marker
