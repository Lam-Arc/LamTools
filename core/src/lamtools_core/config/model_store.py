"""File-backed model definitions (jsonc).

Model definitions live as one jsonc file per model under:

* Project:  ``{work_root}/.lam/config/models/<model_id>.jsonc``
* Global:   ``~/.lam/config/models/<model_id>.jsonc``
* Built-in: the app-shipped ``core/config/resources/models/`` directory.

Resolution merges all scopes with **project overriding global overriding
built-in** on a per-``model_id`` basis (so a project can specialise a single
model without forking the whole set). Provider connection info (base_url,
api_key, api_type) stays in the shared config DB; each model references its
provider by ``provider`` name (or ``provider_id``).

This mirrors the file-backed resource-store pattern used by bundled plugins.
discovery pattern: lazy scan + mtime signature cache. Parsing uses
:func:`lamtools_core.llm.profiles.load_jsonc` (comment- and trailing-comma
tolerant) — never plain ``json.loads``.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import re
import sys
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .id_validation import validate_config_id
from .provider_store import atomic_create_config, config_filename_taken
from typing import Any

from lamtools_core.llm.model_capabilities import Capability, resolve_capability
from lamtools_core.config.root import (
    core_config_dir, file_signatures, legacy_user_config_dir, writable_config_source,
)
from lamtools_core.llm.profiles import load_jsonc

MODELS_SUBDIR = "models"
MODEL_FILENAME_SUFFIX = ".jsonc"

#: 模型能直接产出什么。``capability`` 描述输入模态（能不能看图），
#: 这里描述输出模态，直调台据此切换输入与结果形态。
OUTPUT_TYPES = ("text", "image", "video", "audio")


def normalize_output_type(value: Any) -> str:
    """把 jsonc/RPC 里的输出类型收敛到四种已知值，未知值按文本处理。

    user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
    +(不认识的类型不能带进调用台，否则界面会去执行一个不存在的调用路径。)
    """
    normalized = str(value or "").strip().lower()
    return normalized if normalized in OUTPUT_TYPES else "text"


@dataclass
class ModelConfig:
    """A single model definition loaded from jsonc."""

    id: str = ""                  # stable safe record id / file stem
    model_id: str = ""
    display_name: str = ""
    provider: str = ""            # provider name (resolved against the DB)
    provider_id: str = ""        # alternative: explicit provider DB id
    context_window: int = 0
    max_output_tokens: int = 4096
    temperature: float = 0.2
    thinking_supported: bool = False
    thinking_budget: int = 10000
    reasoning_effort: str = ""
    reasoning: dict[str, Any] = field(default_factory=dict)
    adapter_profile_id: str = ""  # reference to a shared adapter profile
    request_body: dict[str, Any] = field(default_factory=dict)  # per-model override
    adapter_profile_override: dict[str, Any] = field(default_factory=dict)
    capability: str = ""          # "text" | "multimodal" | "" (→ builtin table)
    # user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
    # +(输出类型决定直调台给哪种输入表单、把结果渲染成文本/图片/视频/音频)。
    output_type: str = "text"     # "text" | "image" | "video" | "audio"
    notes: str = ""               # free-form notes/remarks (optional, user-facing)
    is_default: bool = False
    # user:“能不能启停模型？”+(停用只从可选列表里下线，不删除配置；已有会话仍可继续跑。)
    enabled: bool = True
    # Explicit preference for a managed model shown once even if old records
    # differ. None lets pre-migration records retain any previous enabled state.
    managed_catalog_enabled: bool | None = None
    # user:“展示模型能力、连接状态、调用用量、Token 消耗、费用与额度”+(价格随模型定义保存，
    # 用量聚合时按它折算费用；未配置价格就只报 token，不编造金额。)
    pricing: dict[str, Any] = field(default_factory=dict)
    source_path: str = ""         # which file this came from (for debugging/UI)

    @property
    def resolved_capability(self) -> Capability:
        # jsonc capability is the single source of truth; model_id plays no role.
        return resolve_capability(jsonc_capability=self.capability)

    def to_extra(self) -> dict[str, Any]:
        """Materialise the model_extra dict consumed by the adapter profile resolver.

        ``adapter_profile_id`` and a per-model ``request_body`` override are
        surfaced through the existing ``model_extra`` plumbing
        (``adapter_profile_id`` / ``adapter_profile_override``).
        """
        extra: dict[str, Any] = {}
        if self.adapter_profile_id:
            extra["adapter_profile_id"] = self.adapter_profile_id
        override = copy.deepcopy(self.adapter_profile_override)
        if self.request_body:
            # The profile resolver reads ``adapter_profile_override.request.body``.
            request = override.get("request") if isinstance(override.get("request"), dict) else {}
            body = request.get("body") if isinstance(request.get("body"), dict) else {}
            request["body"] = _deep_merge(body, self.request_body)
            override["request"] = request
        if override:
            extra["adapter_profile_override"] = override
        if self.reasoning:
            extra["reasoning"] = copy.deepcopy(self.reasoning)
        if self.capability:
            extra["capability"] = self.capability
        return extra


def _repo_resource_models_dir() -> Path:
    """Built-in shipped models dir: <repo>/core/config/resources/models.

    Resolved relative to this file in dev; from ``_MEIPASS/config/resources``
    when frozen (PyInstaller).
    """
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return meipass / "config" / "resources" / MODELS_SUBDIR
    return Path(__file__).resolve().parent.parent.parent.parent / "config" / "resources" / MODELS_SUBDIR


class ModelStore:
    """Discovers, parses, and writes per-model jsonc definition files."""

    def __init__(self, *, explicit_roots: Iterable[str | Path] = ()) -> None:
        self._explicit_roots = tuple(Path(item).resolve() for item in explicit_roots)
        self._cached_signature: tuple[tuple[str, int, int, int], ...] | None = None
        self._cached_models: dict[str, ModelConfig] | None = None
        self._cached_default: str = ""
        self._cache_lock = threading.RLock()

    # -- discovery --------------------------------------------------------

    def _candidate_dirs(self, work_root: str | None) -> list[Path]:
        """Return model dirs in ascending precedence (built-in → legacy → unified → project).

        The unified config directory is where new writes land, so it must
        override the legacy ``{lam_home}/config/models`` read fallback — a
        model edited/created in the unified directory would otherwise be
        shadowed by a stale legacy file with the same ``model_id``.
        """
        dirs: list[Path] = []
        builtin = _repo_resource_models_dir()
        dirs.append(builtin)
        legacy = legacy_user_config_dir() / MODELS_SUBDIR
        if legacy != core_config_dir() / MODELS_SUBDIR:
            dirs.append(legacy)
        # Unified config directory (user-modifiable after packaging).
        unified = core_config_dir() / MODELS_SUBDIR
        dirs.append(unified)
        for root in self._explicit_roots:
            candidate = root / "config" / MODELS_SUBDIR
            dirs.append(candidate)
        if work_root:
            project_dir = Path(work_root).resolve() / ".lam" / "config" / MODELS_SUBDIR
            dirs.append(project_dir)
        return dirs

    def _candidate_files(self, work_root: str | None) -> list[Path]:
        from .change_notice import observe_config_directory_files

        return observe_config_directory_files("model", self._candidate_dirs(work_root))

    @staticmethod
    def _scope_config_dir(scope: str, work_root: str | None) -> Path:
        if scope == "global":
            return core_config_dir()
        if scope == "project" and work_root:
            return Path(work_root).resolve() / ".lam" / "config"
        raise ValueError("project scope requires a work root; scope must be project or global")

    def _default_path(self, scope: str, work_root: str | None) -> Path:
        return self._scope_config_dir(scope, work_root) / "models-default.jsonc"

    @staticmethod
    def _read_default_path(path: Path) -> str | None:
        try:
            value = load_jsonc(path)
        except (OSError, ValueError):
            return None
        raw_default = value.get("model_record_id") if isinstance(value, dict) else None
        return raw_default.strip() if isinstance(raw_default, str) else None

    def set_default(
        self, model_record_id: str, *, scope: str, work_root: str | None, selected: bool = True,
    ) -> Path:
        import json
        from .change_notice import mark_self_written
        from .root import atomic_write_text

        path = self._default_path(scope, work_root)
        visible_root = work_root if scope == "project" else None
        with self._cache_lock:
            models = self._load_map(visible_root)
            model = models.get(model_record_id.strip())
            if model is None:
                raise ValueError(f"model record not found in {scope}: {model_record_id}")
            if selected and not model.enabled:
                raise ValueError("不能将已停用的模型设为默认")
            if not selected and self._cached_default != model.id:
                return path
            atomic_write_text(path, json.dumps({"model_record_id": model.id if selected else ""}) + "\n")
            mark_self_written(path)
            self._cached_signature = None
        return path

    def record_for_edit(
        self, record_id: str, *, work_root: str | None, scope: str = "",
    ) -> tuple[ModelConfig, str]:
        """Look up an exact record, but never copy another scope when editing."""
        if scope:
            self._scope_config_dir(scope, work_root)
        model = self.get_by_id(record_id, work_root=None if scope == "global" else work_root)
        if model is None:
            raise ValueError(f"model record not found: {record_id}")
        path, actual_scope = self.deletion_target(model, work_root=work_root, requested_scope=scope)
        raw = self._parse(path)
        if raw is None or raw.id != model.id:
            raise ValueError("配置记录已经变化，请刷新后重试")
        return raw, actual_scope

    # -- parse -----------------------------------------------------------

    @staticmethod
    def _parse(path: Path) -> ModelConfig | None:
        try:
            data = load_jsonc(path)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        record_id = str(data.get("id") or path.stem).strip()
        try:
            validate_config_id("model record", record_id)
        except ValueError:
            return None
        model_id = str(data.get("model_id") or record_id).strip()
        if not model_id:
            return None
        thinking = data.get("thinking")
        if not isinstance(thinking, dict):
            thinking = {}
        request_body = data.get("request_body")
        if not isinstance(request_body, dict):
            request_body = {}
        profile_override = data.get("adapter_profile_override")
        if not isinstance(profile_override, dict):
            profile_override = {}
        reasoning = data.get("reasoning")
        if not isinstance(reasoning, dict):
            reasoning = {}
        pricing = normalize_pricing(data.get("pricing"))
        return ModelConfig(
            id=record_id,
            model_id=model_id,
            display_name=str(data.get("display_name") or "").strip(),
            provider=str(data.get("provider") or "").strip(),
            provider_id=str(data.get("provider_id") or "").strip(),
            context_window=int(data.get("context_window") or 0),
            max_output_tokens=int(data.get("max_output_tokens") or 4096),
            # user:“温度/推理预算填 0 要能保存”+(0 是合法值，解析时不能被默认值吞掉。)
            temperature=(
                0.2 if data.get("temperature") is None else float(data.get("temperature"))
            ),
            thinking_supported=bool(thinking.get("supported", data.get("thinking_supported") or False)),
            thinking_budget=(
                10000
                if thinking.get("budget", data.get("thinking_budget")) is None
                else int(thinking.get("budget", data.get("thinking_budget")))
            ),
            reasoning_effort=str(data.get("reasoning_effort") or "").strip(),
            reasoning=copy.deepcopy(reasoning),
            adapter_profile_id=str(data.get("adapter_profile_id") or "").strip(),
            request_body=request_body,
            adapter_profile_override=copy.deepcopy(profile_override),
            capability=str(data.get("capability") or "").strip().lower(),
            output_type=normalize_output_type(data.get("output_type")),
            notes=str(data.get("notes") or "").strip(),
            is_default=bool(data.get("is_default") or False),
            enabled=bool(data.get("enabled", True)),
            managed_catalog_enabled=data.get("managed_catalog_enabled") if isinstance(data.get("managed_catalog_enabled"), bool) else None,
            pricing=pricing,
            source_path=str(path),
        )

    # -- async API -------------------------------------------------------

    async def list(self, *, work_root: str | None = None) -> list[ModelConfig]:
        return await asyncio.to_thread(self.list_sync, work_root=work_root)

    def list_sync(self, *, work_root: str | None = None) -> list[ModelConfig]:
        models = self._load_map(work_root)
        return sorted(models.values(), key=lambda m: (m.display_name or m.model_id or m.id).casefold())

    async def get(self, model_ref: str, *, work_root: str | None = None) -> ModelConfig | None:
        return await asyncio.to_thread(self.get_sync, model_ref, work_root=work_root)

    def get_by_id(self, record_id: str, *, work_root: str | None = None) -> ModelConfig | None:
        return self._load_map(work_root).get(str(record_id or "").strip())

    def get_sync(self, model_ref: str, *, work_root: str | None = None) -> ModelConfig | None:
        if not model_ref:
            return None
        ref = model_ref.strip()
        models = self._load_map(work_root)
        if ref in models:
            return models[ref]
        # External model ids are not filesystem ids and may contain '/'.  They
        # remain accepted as an unambiguous convenience lookup.
        lowered = ref.lower()
        exact = [model for model in models.values() if model.model_id == ref or model.display_name.lower() == lowered]
        if len(exact) == 1:
            return exact[0]
        # Substring match on display_name as a last resort.
        for model in models.values():
            if lowered and lowered in model.display_name.lower():
                return model
        return None

    async def default_model_id(self, *, work_root: str | None = None) -> str:
        return await asyncio.to_thread(self.default_model_id_sync, work_root=work_root)

    def default_model_id_sync(self, *, work_root: str | None = None) -> str:
        with self._cache_lock:
            self._load_map(work_root)
            return self._cached_default

    # -- internal: cached load ------------------------------------------

    def _load_map(self, work_root: str | None) -> dict[str, ModelConfig]:
        with self._cache_lock:
            files = self._candidate_files(work_root)
            global_default = self._default_path("global", None)
            project_default = self._default_path("project", work_root) if work_root else None
            markers = [global_default] + ([project_default] if project_default is not None else [])
            tracked = [*files, *markers]
            from .change_notice import observe_config_files

            for marker in markers:
                observe_config_files("model", [marker], scope=f"file:{marker.resolve()}")
            sig = file_signatures(tracked)
            if self._cached_signature == sig and self._cached_models is not None:
                return self._cached_models

            # Files shadow one another only by stable model record ID.
            models: dict[str, ModelConfig] = {}
            for path in files:
                model = self._parse(path)
                if model is not None:
                    models[model.id] = model

            project_dir = project_default.parent / MODELS_SUBDIR if project_default is not None else None
            project_legacy = ""
            inherited_legacy = ""
            for model in models.values():
                if not (model.enabled and model.is_default):
                    continue
                if project_dir is not None and Path(model.source_path).parent == project_dir:
                    project_legacy = project_legacy or model.id
                else:
                    inherited_legacy = inherited_legacy or model.id

            default_id = ""
            for candidate in (
                (self._read_default_path(project_default) if project_default is not None else None),
                project_legacy or None,
                self._read_default_path(global_default),
                inherited_legacy or None,
            ):
                if candidate == "":
                    break
                if candidate in models and models[candidate].enabled:
                    default_id = candidate
                    break
            for model in models.values():
                model.is_default = model.id == default_id

            self._cached_signature = sig
            self._cached_models = models
            self._cached_default = default_id
            return models

    # -- write -----------------------------------------------------------

    def deletion_target(
        self, record: ModelConfig, *, work_root: str | None, requested_scope: str = "",
    ) -> tuple[Path, str]:
        path, scope = writable_config_source(record.source_path, MODELS_SUBDIR, work_root)
        if requested_scope and requested_scope != scope:
            raise ValueError("配置位于不同的作用域，未删除")
        current = self._parse(path)
        if current is None or current.id != record.id:
            raise ValueError("配置记录已经变化，请刷新后重试")
        return path, scope

    @staticmethod
    def write_path(model_id: str, *, scope: str, work_root: str | None) -> Path:
        validate_config_id("model record", model_id)
        return ModelStore._scope_config_dir(scope, work_root) / MODELS_SUBDIR / f"{model_id}{MODEL_FILENAME_SUFFIX}"

    def available_id(
        self, base: str, *, scope: str, work_root: str | None, include_aliases: bool = False,
    ) -> str:
        # user:“优化现有的，但是不加新功能”+(保留旧入口的别名避让规则，同时避开同名或损坏的文件。)
        taken = {key.casefold() for key in self._load_map(work_root)}
        candidate, suffix = base, 2
        while (
            candidate.casefold() in taken
            or config_filename_taken(self.write_path(candidate, scope=scope, work_root=work_root))
            or (include_aliases and self.get_sync(candidate, work_root=work_root) is not None)
        ):
            tail = f"-{suffix}"
            candidate = f"{base[:min(124, 128 - len(tail))]}{tail}"
            suffix += 1
        return candidate

    def write_managed(
        self, model: ModelConfig, *, scope: str, work_root: str | None,
        original: ModelConfig | None = None, default_selection: bool | None = None,
    ) -> Path:
        if default_selection is True and not model.enabled:
            raise ValueError("不能将已停用的模型设为默认")
        with self._cache_lock:
            path = self.write(model, scope=scope, work_root=work_root, original=original, create_only=original is None)
            if default_selection is not None:
                self.set_default(model.id, scope=scope, work_root=work_root, selected=default_selection)
            return path

    def write(
        self, model: ModelConfig, *, scope: str, work_root: str | None,
        original: ModelConfig | None = None, create_only: bool = False,
    ) -> Path:
        if not model.id:
            try:
                model.id = validate_config_id("model record", model.model_id)
            except ValueError:
                model.id = make_model_record_id(model.provider_id or model.provider, model.model_id)
        validate_config_id("model record", model.id)
        if original is None:
            path = self.write_path(model.id, scope=scope, work_root=work_root)
        else:
            path, _ = self.deletion_target(original, work_root=work_root, requested_scope=scope)
            if model.id != original.id or self._parse(path) != original:
                raise ValueError("配置记录已经变化，请刷新后重试")
        path.parent.mkdir(parents=True, exist_ok=True)
        from lamtools_core.config.root import atomic_write_text

        if create_only or (original is None and not path.exists() and not path.is_symlink()):
            if config_filename_taken(path):
                raise ValueError("模型配置文件已经存在，请刷新后重试")
            atomic_create_config(path, self._serialize(model))
        else:
            if original is None:
                current = None if path.is_symlink() else self._parse(path)
                if current is None or current.id != model.id:
                    raise ValueError("模型配置文件已经变化，请刷新后重试")
            atomic_write_text(path, self._serialize(model))
        from .change_notice import mark_self_written

        mark_self_written(path)
        with self._cache_lock:
            self._cached_signature = None
            self._cached_models = None
        return path

    @staticmethod
    def _serialize(model: ModelConfig) -> str:
        import json

        data: dict[str, Any] = {
            "id": model.id,
            "model_id": model.model_id,
            "display_name": model.display_name,
            "provider": model.provider,
            "context_window": model.context_window,
            "max_output_tokens": model.max_output_tokens,
            "temperature": model.temperature,
            "thinking": {"supported": model.thinking_supported, "budget": model.thinking_budget},
            "adapter_profile_id": model.adapter_profile_id,
            "capability": model.capability,
            "output_type": normalize_output_type(model.output_type),
            "notes": model.notes,
            "is_default": model.is_default,
            "enabled": model.enabled,
        }
        if model.managed_catalog_enabled is not None:
            data["managed_catalog_enabled"] = model.managed_catalog_enabled
        if model.provider_id:
            data["provider_id"] = model.provider_id
        if model.reasoning_effort:
            data["reasoning_effort"] = model.reasoning_effort
        if model.reasoning:
            data["reasoning"] = copy.deepcopy(model.reasoning)
        if model.request_body:
            data["request_body"] = copy.deepcopy(model.request_body)
        if model.adapter_profile_override:
            data["adapter_profile_override"] = copy.deepcopy(model.adapter_profile_override)
        if model.pricing:
            data["pricing"] = copy.deepcopy(model.pricing)
        return json.dumps(data, ensure_ascii=False, indent=2)


def retain_managed_catalog_preference(
    model: ModelConfig, original: ModelConfig | None, enabled: object, work_root: str | Path | None,
) -> None:
    if original is None:
        return
    from lamtools_core.local_models.binding import managed_identity
    from .provider_store import ProviderStore

    provider = ProviderStore().resolve_model_provider(original.provider_id, original.provider, work_root=work_root)
    if provider and managed_identity(provider.base_url, provider.extra):
        model.managed_catalog_enabled = enabled if isinstance(enabled, bool) else original.managed_catalog_enabled


PRICING_KEYS = ("input_per_1m", "output_per_1m", "cache_read_per_1m", "cache_write_per_1m")


def normalize_pricing(value: Any) -> dict[str, Any]:
    """Keep only finite non-negative per-million-token prices.

    user:“展示模型能力、连接状态、调用用量、Token 消耗、费用与额度”+(价格是可选配置；
    缺失或非法值一律丢弃，免得把错误数字乘进费用。)
    """
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    for key in PRICING_KEYS:
        raw = value.get(key)
        if raw is None or raw == "":
            continue
        try:
            price = float(raw)
        except (TypeError, ValueError):
            continue
        if price < 0 or price != price or price in (float("inf"), float("-inf")):
            continue
        result[key] = price
    currency = str(value.get("currency") or "").strip().upper()
    if currency:
        result["currency"] = currency[:8]
    return result


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(result.get(key), dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


__all__ = [
    "MODELS_SUBDIR",
    "MODEL_FILENAME_SUFFIX",
    "OUTPUT_TYPES",
    "ModelConfig",
    "ModelStore",
    "make_model_record_id",
    "normalize_output_type", "normalize_pricing",
]


def make_model_record_id(provider_id: str, model_id: str) -> str:
    """Return a deterministic safe record id without changing upstream model_id."""
    raw = f"{provider_id}-{model_id}".strip("-")
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-.").lower()
    if not slug or not slug[0].isalnum():
        slug = f"model-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:12]}"
    if len(slug) > 128:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]
        slug = f"{slug[:115].rstrip('-.')}-{digest}"
    return validate_config_id("model record", slug)


def resolve_model_capability(model_id: str, *, work_root: str | None = None) -> str:
    """Resolve a model's modality by reading its jsonc ``capability``.

    Saved capability is the declaration unless an owned local deployment
    reports its current capability. A bare external model ID is not enough —
    this looks up the model's jsonc definition (project over global over
    built-in) and returns its resolved capability, defaulting to ``"text"``
    when the model has no definition or no declared``capability``.
    """
    try:
        model = ModelStore().get_sync(model_id, work_root=work_root)
    except Exception:
        return "text"
    if model is None:
        return "text"
    from .provider_store import ProviderStore
    from lamtools_core.local_models.binding import managed_model_capability
    try:
        providers = ProviderStore()
        provider = providers.resolve_model_provider(model.provider_id, model.provider, work_root=work_root)
        if provider:
            confirmed = managed_model_capability(provider.base_url, provider.extra, model.model_id)
            if confirmed is not None:
                return confirmed
    except (OSError, ValueError):
        pass
    return model.resolved_capability
