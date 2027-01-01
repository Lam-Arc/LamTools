"""File-backed provider definitions (jsonc).

Provider connection info (base_url, api_key, api_type) lives as one jsonc
file per provider under:

* Project:  ``{work_root}/.lam/config/providers/<id>.jsonc``
* Global:   ``~/.lam/config/providers/<id>.jsonc``
* Built-in: the app-shipped ``core/config/resources/providers/`` directory.

Resolution merges all scopes with **project overriding global overriding
built-in** on a per-``id`` basis. Models reference their provider by the
``provider`` name (or the optional ``provider_id`` pointing at a provider
file's ``id``).

This is the jsonc-only replacement for the former ``llm_providers`` table —
there is no database, no migration, no fallback parsing.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .id_validation import validate_config_id
from typing import Any

from lamtools_core.config.root import (
    core_config_dir, legacy_user_config_dir, writable_config_source,
)
from lamtools_core.llm.profiles import load_jsonc

PROVIDERS_SUBDIR = "providers"
PROVIDER_FILENAME_SUFFIX = ".jsonc"

# Sentinel used when serialising api keys for display / round-tripping.
MASKED_API_KEY = "********"

#: Human-facing message for a pasted key carrying non-ASCII characters.
NON_ASCII_API_KEY_MESSAGE = (
    "密钥里含非 ASCII 字符（多为复制粘贴带进来的中文/全角字符），请重新粘贴"
)


class ApiKeyValidationError(ValueError):
    """The provider api key cannot be used on the wire as-is."""


def describe_non_ascii(value: str) -> list[str]:
    """Return the distinct non-ASCII characters in ``value``, in first-seen order."""
    seen: list[str] = []
    for char in value:
        if ord(char) > 127 and char not in seen:
            seen.append(char)
    return seen


def validate_api_key_text(api_key: str) -> str:
    """Return the trimmed api key, rejecting non-ASCII content.

    An api key is serialized into an HTTP header, which is an ASCII-only
    byte string.  A key carrying non-ASCII characters (typically a Chinese
    label pasted along with the key) makes every request fail locally while
    looking like a network hiccup, so it is rejected at save time with a
    human-readable message instead.  Masked/empty values are left untouched
    so the existing "keep the stored key" semantics stay intact.
    """
    text = str(api_key or "").strip()
    if not text or text == MASKED_API_KEY:
        return text
    offending = describe_non_ascii(text)
    if offending:
        rendered = " ".join(f"“{char}”" for char in offending[:5])
        raise ApiKeyValidationError(
            f"{NON_ASCII_API_KEY_MESSAGE}（检测到非 ASCII 字符：{rendered}）"
        )
    return text


def slugify(value: str) -> str:
    """Turn an arbitrary provider name into a safe file-name stem.

    Keeps ASCII letters/digits, CJK characters and ``-``/``_``; everything
    else collapses to ``-``. Empty results fall back to ``provider``.
    """
    cleaned = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", str(value or "").strip(), flags=re.UNICODE).strip("-")
    return cleaned or "provider"


def provider_id_from_name(name: str) -> str:
    """Keep existing ASCII slugs and derive a valid stable ID for other names."""
    slug = slugify(name)
    try:
        return validate_config_id("provider", slug)
    except ValueError:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:16]
        return f"provider-{digest}"


def config_filename_taken(path: Path) -> bool:
    if not path.parent.is_dir():
        return False
    return any(entry.name.casefold() == path.name.casefold() for entry in path.parent.iterdir())


def atomic_create_config(path: Path, text: str) -> None:
    """Publish a complete new file without replacing an existing file."""
    # user:“优化现有的，但是不加新功能”+(模型和供应商使用同一种独占创建，避免并发覆盖。)
    fd, temporary = tempfile.mkstemp(prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "nt":
            os.rename(temporary, path)  # Windows rename fails if the target exists.
        else:
            os.link(temporary, path)  # Link creation fails if the target exists.
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def mask_api_key(api_key: str) -> str:
    return MASKED_API_KEY if (api_key or "").strip() else ""


@dataclass
class ProviderConfig:
    """A single provider definition loaded from jsonc."""

    id: str = ""                 # stable id (defaults to the file stem)
    name: str = ""               # display name; what model files reference
    api_type: str = "openai"     # openai | anthropic | ... (adapter protocol)
    base_url: str = ""
    api_key: str = ""
    is_default: bool = False
    adapter_profile_id: str = ""  # reference to a shared adapter profile
    request_body: dict[str, Any] = field(default_factory=dict)
    adapter_profile_override: dict[str, Any] = field(default_factory=dict)
    reasoning: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)  # free-form extension
    notes: str = ""               # free-form notes/remarks (optional, user-facing)
    source_path: str = ""         # which file this came from (for debugging/UI)
    source_file_revision: tuple[str, int, int, int] | None = field(default=None, repr=False, compare=False)

    def to_extra(self) -> dict[str, Any]:
        """Materialise canonical provider adapter customization.

        Legacy values inside ``extra`` remain readable, while first-class
        fields always win and are what new writes serialize.
        """
        extra = copy.deepcopy(self.extra)
        if self.adapter_profile_id:
            extra["adapter_profile_id"] = self.adapter_profile_id
        override = copy.deepcopy(self.adapter_profile_override)
        if self.request_body:
            request = override.get("request") if isinstance(override.get("request"), dict) else {}
            body = request.get("body") if isinstance(request.get("body"), dict) else {}
            request["body"] = _deep_merge(body, self.request_body)
            override["request"] = request
        if override:
            extra["adapter_profile_override"] = override
        if self.reasoning:
            extra["reasoning"] = copy.deepcopy(self.reasoning)
        return extra

    def masked(self) -> "ProviderConfig":
        """Return a copy with the api key masked for display/listing."""
        return replace_for_mask(self)


def replace_for_mask(config: "ProviderConfig") -> "ProviderConfig":
    from dataclasses import replace

    return replace(config, api_key=mask_api_key(config.api_key))


def _repo_resource_providers_dir() -> Path:
    """Built-in shipped providers dir: <repo>/core/config/resources/providers.

    Resolved relative to this file in dev; from ``_MEIPASS/config/resources``
    when frozen (PyInstaller).
    """
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return meipass / "config" / "resources" / PROVIDERS_SUBDIR
    return Path(__file__).resolve().parent.parent.parent.parent / "config" / "resources" / PROVIDERS_SUBDIR


def provider_file_revision(source: str | Path) -> tuple[str, int, int, int] | None:
    """Cheap file identity; no credential content or fingerprint is retained."""
    if not source:
        return None
    try:
        path = Path(source).resolve()
        stat = path.stat()
    except (OSError, ValueError, RuntimeError):
        return None
    return str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino


def resolve_provider_identity(
    providers: dict[str, ProviderConfig], provider_id: str, provider_name: str,
) -> ProviderConfig | None:
    """Resolve saved bindings by identity; names are only for id-less legacy records."""
    if provider_id:
        return providers.get(provider_id)
    if not provider_name:
        return None
    if provider_name in providers:
        return providers[provider_name]
    matches = [provider for provider in providers.values()
               if provider.name.casefold() == provider_name.casefold()]
    return matches[0] if len(matches) == 1 else None


class ProviderStore:
    """Discovers, parses, and writes per-provider jsonc definition files."""

    def __init__(self, *, explicit_roots: Iterable[str | Path] = ()) -> None:
        self._explicit_roots = tuple(Path(item).resolve() for item in explicit_roots)
        self._cached_signature: tuple[tuple[str, int, int, int] | None, ...] | None = None
        self._cached_providers: dict[str, ProviderConfig] | None = None

    # -- discovery --------------------------------------------------------

    def _candidate_dirs(self, work_root: str | None) -> list[Path]:
        """Return provider dirs in ascending precedence (built-in → legacy → unified → project).

        The unified config directory is where new writes land, so it must
        override the legacy ``{lam_home}/config/providers`` read fallback.
        """
        dirs: list[Path] = []
        builtin = _repo_resource_providers_dir()
        dirs.append(builtin)
        legacy = legacy_user_config_dir() / PROVIDERS_SUBDIR
        if legacy != core_config_dir() / PROVIDERS_SUBDIR:
            dirs.append(legacy)
        unified = core_config_dir() / PROVIDERS_SUBDIR
        dirs.append(unified)
        for root in self._explicit_roots:
            candidate = root / "config" / PROVIDERS_SUBDIR
            dirs.append(candidate)
        if work_root:
            project_dir = Path(work_root).resolve() / ".lam" / "config" / PROVIDERS_SUBDIR
            dirs.append(project_dir)
        return dirs

    def _candidate_files(self, work_root: str | None) -> list[Path]:
        from .change_notice import observe_config_directory_files

        return observe_config_directory_files("provider", self._candidate_dirs(work_root))

    # -- parse -----------------------------------------------------------

    @staticmethod
    def _parse(path: Path) -> ProviderConfig | None:
        revision = provider_file_revision(path)
        try:
            data = load_jsonc(path)
        except (OSError, ValueError):
            return None
        if revision != provider_file_revision(path):
            # Do not attach a newer file identity to an older parsed snapshot.
            revision = None
        if not isinstance(data, dict):
            return None
        provider_id = str(data.get("id") or path.stem).strip()
        if not provider_id:
            return None
        extra = data.get("extra")
        if not isinstance(extra, dict):
            extra = {}
        request_body = data.get("request_body", extra.get("request_body"))
        if not isinstance(request_body, dict):
            request_body = {}
        profile_override = data.get("adapter_profile_override", extra.get("adapter_profile_override"))
        if not isinstance(profile_override, dict):
            profile_override = {}
        reasoning = data.get("reasoning", extra.get("reasoning"))
        if not isinstance(reasoning, dict):
            reasoning = {}
        return ProviderConfig(
            id=provider_id,
            name=str(data.get("name") or provider_id).strip(),
            api_type=str(data.get("api_type") or "openai").strip(),
            base_url=str(data.get("base_url") or "").strip(),
            api_key=str(data.get("api_key") or "").strip(),
            is_default=bool(data.get("is_default") or False),
            adapter_profile_id=str(data.get("adapter_profile_id") or extra.get("adapter_profile_id") or "").strip(),
            request_body=copy.deepcopy(request_body),
            adapter_profile_override=copy.deepcopy(profile_override),
            reasoning=copy.deepcopy(reasoning),
            extra=extra,
            notes=str(data.get("notes") or "").strip(),
            source_path=str(path),
            source_file_revision=revision,
        )

    # -- async API -------------------------------------------------------

    async def list(self, *, work_root: str | None = None) -> list[ProviderConfig]:
        return await asyncio.to_thread(self.list_sync, work_root=work_root)

    def list_sync(self, *, work_root: str | None = None) -> list[ProviderConfig]:
        providers = self._load_map(work_root)
        return sorted(providers.values(), key=lambda p: (p.name or p.id).lower())

    async def get(self, provider_ref: str, *, work_root: str | None = None) -> ProviderConfig | None:
        return await asyncio.to_thread(self.get_sync, provider_ref, work_root=work_root)

    def get_by_id(self, record_id: str, *, work_root: str | None = None) -> ProviderConfig | None:
        return self._load_map(work_root).get(str(record_id or "").strip())

    def resolve_model_provider(self, provider_id: str, provider_name: str, *,
                               work_root: str | None = None) -> ProviderConfig | None:
        return resolve_provider_identity(self._load_map(work_root), provider_id, provider_name)

    def get_sync(self, provider_ref: str, *, work_root: str | None = None) -> ProviderConfig | None:
        if not provider_ref:
            return None
        ref = provider_ref.strip()
        providers = self._load_map(work_root)
        if ref in providers:
            return providers[ref]
        lowered = ref.lower()
        for provider in providers.values():
            if provider.name.lower() == lowered:
                return provider
        return None

    def default_sync(self, *, work_root: str | None = None) -> ProviderConfig | None:
        """Return the is_default provider, else the single configured one."""
        providers = self.list_sync(work_root=work_root)
        for provider in providers:
            if provider.is_default:
                return provider
        if len(providers) == 1:
            return providers[0]
        return None

    # -- internal: cached load ------------------------------------------

    def _load_map(self, work_root: str | None) -> dict[str, ProviderConfig]:
        files = self._candidate_files(work_root)
        # Use the identities of the exact enumerated files. Atomic replacements
        # can preserve both size and mtime, but not the live file identity.
        sig = tuple(provider_file_revision(path) for path in files)
        if self._cached_signature == sig and self._cached_providers is not None:
            return self._cached_providers
        # Candidate files are ordered built-in → global → explicit → project,
        # so later entries override earlier ones on a per-id basis.
        providers: dict[str, ProviderConfig] = {}
        stable = True
        for path, revision in zip(files, sig):
            provider = self._parse(path)
            if provider is None:
                if revision is None or revision != provider_file_revision(path):
                    stable = False
                continue
            if revision is None or provider.source_file_revision != revision:
                stable = False
            providers[provider.id] = provider
        # An unstable parse is usable as a snapshot but must not pin the cache.
        self._cached_signature = sig if stable else None
        self._cached_providers = providers if stable else None
        return providers

    # -- write -----------------------------------------------------------

    def deletion_target(
        self, record: ProviderConfig, *, work_root: str | None, requested_scope: str = "",
    ) -> tuple[Path, str]:
        path, scope = writable_config_source(record.source_path, PROVIDERS_SUBDIR, work_root)
        if requested_scope and requested_scope != scope:
            raise ValueError("配置位于不同的作用域，未删除")
        current = self._parse(path)
        if current is None or current.id != record.id:
            raise ValueError("配置记录已经变化，请刷新后重试")
        return path, scope

    @staticmethod
    def write_path(provider_id: str, *, scope: str, work_root: str | None) -> Path:
        validate_config_id("provider", provider_id)
        if scope == "project" and work_root:
            return Path(work_root).resolve() / ".lam" / "config" / PROVIDERS_SUBDIR / f"{provider_id}{PROVIDER_FILENAME_SUFFIX}"
        return core_config_dir() / PROVIDERS_SUBDIR / f"{provider_id}{PROVIDER_FILENAME_SUFFIX}"

    def available_id(self, base: str, *, work_root: str | None) -> str:
        """Choose a new ID without colliding with records or unreadable files."""
        validate_config_id("provider", base)
        taken = {provider.id.casefold() for provider in self.list_sync(work_root=work_root)}
        candidate, suffix = base, 2
        while candidate.casefold() in taken or config_filename_taken(
            self.write_path(candidate, scope="global", work_root=work_root)
        ):
            tail = f"-{suffix}"
            candidate = f"{base[:128 - len(tail)]}{tail}"
            suffix += 1
        return candidate

    def rollback_created(self, provider: ProviderConfig, *, scope: str, work_root: str | None) -> None:
        """Remove only the file this creation wrote, if it has not changed."""
        path = self.write_path(provider.id, scope=scope, work_root=work_root)
        if not path.exists():
            return
        if path.read_bytes() != self._serialize(provider).encode("utf-8"):
            raise ValueError("供应商配置已经变化，未回滚该文件")
        path.unlink()
        self._cached_signature = None
        self._cached_providers = None

    def write(
        self, provider: ProviderConfig, *, scope: str, work_root: str | None, create_only: bool = False,
        original: ProviderConfig | None = None,
    ) -> Path:
        path = self.write_path(provider.id, scope=scope, work_root=work_root)
        if original is not None and Path(original.source_path) != path:
            raise ValueError("供应商来源与目标文件不一致，未写入配置")
        path.parent.mkdir(parents=True, exist_ok=True)
        from lamtools_core.config.root import atomic_write_text

        if create_only:
            # user:“优化现有的，但是不加新功能”+(新增配置不得覆盖同名、大小写变体或无法解析的文件。)
            if config_filename_taken(path):
                raise ValueError("供应商配置文件已经存在，请刷新后重试")
            atomic_create_config(path, self._serialize(provider))
        else:
            # user:“不要改别人要实现的功能”+(目标文件损坏或属于其他记录时保留原文件。)
            if original is not None or path.exists() or path.is_symlink():
                current = None if path.is_symlink() else self._parse(path)
                if current is None or current.id != provider.id or (original is not None and current != original):
                    raise ValueError("供应商配置文件已经变化，请刷新后重试")
            atomic_write_text(path, self._serialize(provider))
        from .change_notice import mark_self_written

        mark_self_written(path)
        self._cached_signature = None  # invalidate cache
        self._cached_providers = None
        return path

    @staticmethod
    def _serialize(provider: ProviderConfig) -> str:
        import json

        data: dict[str, Any] = {
            "id": provider.id,
            "name": provider.name,
            "api_type": provider.api_type,
            "base_url": provider.base_url,
            "api_key": provider.api_key,
            "is_default": provider.is_default,
            "notes": provider.notes,
        }
        if provider.adapter_profile_id:
            data["adapter_profile_id"] = provider.adapter_profile_id
        if provider.request_body:
            data["request_body"] = copy.deepcopy(provider.request_body)
        if provider.adapter_profile_override:
            data["adapter_profile_override"] = copy.deepcopy(provider.adapter_profile_override)
        if provider.reasoning:
            data["reasoning"] = copy.deepcopy(provider.reasoning)
        clean_extra = {
            key: copy.deepcopy(value)
            for key, value in provider.extra.items()
            if key not in {"adapter_profile_id", "request_body", "adapter_profile_override", "reasoning"}
        }
        if clean_extra:
            data["extra"] = clean_extra
        return json.dumps(data, ensure_ascii=False, indent=2)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


__all__ = [
    "PROVIDERS_SUBDIR",
    "PROVIDER_FILENAME_SUFFIX",
    "MASKED_API_KEY",
    "NON_ASCII_API_KEY_MESSAGE",
    "ApiKeyValidationError",
    "ProviderConfig",
    "ProviderStore",
    "describe_non_ascii",
    "mask_api_key",
    "slugify",
    "validate_api_key_text",
]
