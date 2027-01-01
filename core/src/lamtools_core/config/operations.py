"""jsonc-backed config operations (providers / models / settings).

Every operation here reads and writes jsonc files only — the former shared
config DB (``llm_providers`` / ``llm_models`` / ``app_settings`` tables) is
gone. RPC names and payload shapes are preserved so existing frontends keep
working unchanged:

* ``config.providers.list`` / ``config.provider.create|update|delete``
* ``config.models.list`` / ``config.model.create|update|delete``
* ``settings.get`` / ``settings.update`` / ``config.import_env``
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging

import os
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from lamtools_core.app.operation_catalog import OperationCatalog, OperationRequest, OperationResult
from lamtools_core.context_compaction_budget import (
    CONTEXT_COMPACTION_NAMESPACE,
    MAX_RETAINED_STEPS,
)

from lamtools_core.mem.settings import MEMORY_NAMESPACE, update_memory_settings
from lamtools_core.local_models.binding import (
    MANAGED_PROVIDER_ID, is_local, local_key, managed_endpoint, managed_identity, managed_provider_order, managed_model_capability,
)

from .automation import ASK_AUTO_CONTINUE_NAMESPACE, merge_ask_auto_continue
from .imagegen_store import IMAGEGEN_NAMESPACE, load_imagegen_config, save_imagegen_config
from .model_store import ModelConfig, ModelStore, make_model_record_id, normalize_pricing, retain_managed_catalog_preference
from .model_group_store import ModelGroupRefreshError, ModelGroupRevisionConflict, ModelGroupStore
from .network import NETWORK_NAMESPACE, merge_network
from .provider_store import (
    MASKED_API_KEY,
    ApiKeyValidationError,
    ProviderConfig,
    ProviderStore,
    mask_api_key,
    provider_id_from_name,
    resolve_provider_identity,
    validate_api_key_text,
)
from .settings_store import get_setting, set_setting
from .realtime_preferences import REALTIME_NAMESPACE, validated_constraints
from .custom_system_prompt import CUSTOM_SYSTEM_PROMPT_NAMESPACE, custom_system_prompt_preference

KEEP_AWAKE_NAMESPACE = "core.keepAwake"
MEMORY_RESUME_NAMESPACE = "core.memoryResume"


def build_config_operation_catalog(
    *,
    work_root: str | Path | None = None,
    data_dir: str | Path | None = None,
    set_work_display: Callable[[bool], None] | None = None,
    publish_preference_change: Callable[[str], Awaitable[None]] | None = None,
) -> OperationCatalog:
    """Build an OperationCatalog of jsonc-backed config RPCs.

    ``work_root`` is the project root used for project-scoped model/provider
    resolution; writes default to the global scope.
    ``data_dir`` routes the imagegen namespace to the plugin config location
    (D5 共识：配置迁入插件配置，旧位置自动迁移)。
    """
    catalog = OperationCatalog()
    root = str(work_root) if work_root else None

    def _providers() -> ProviderStore:
        return ProviderStore()

    def _models() -> ModelStore:
        return ModelStore()

    def _groups() -> ModelGroupStore:
        return ModelGroupStore()

    def _provider_response(provider: ProviderConfig) -> dict[str, Any]:
        return {
            "id": provider.id,
            "name": provider.name,
            "api_type": provider.api_type,
            "base_url": provider.base_url,
            "api_key": mask_api_key(provider.api_key),
            "has_api_key": bool(provider.api_key),
            # (让首次引导能区分本机免填和普通供应商缺密钥。)
            **({"key_optional": True} if is_local(provider.base_url, provider.extra) else {}),
            **({"catalog_provider_id": MANAGED_PROVIDER_ID} if managed_identity(provider.base_url, provider.extra) else {}),
            "is_default": provider.is_default,
            "extra": provider.to_extra(),
        }

    def _model_response(model: ModelConfig) -> dict[str, Any]:
        return {
            "id": model.id,
            "model_record_id": model.id,
            "provider_id": model.provider_id,
            "model_id": model.model_id,
            "display_name": model.display_name,
            "context_window": model.context_window,
            "max_output_tokens": model.max_output_tokens,
            "thinking_supported": model.thinking_supported,
            "thinking_budget": model.thinking_budget,
            "temperature": model.temperature,
            "capability": model.capability, "output_type": model.output_type,
            "notes": model.notes,
            "is_default": model.is_default,
            "enabled": model.enabled,
            "pricing": dict(model.pricing),
            "extra": model.to_extra(),
        }

    def _find_provider(ref: str, *, store: ProviderStore) -> ProviderConfig | None:
        if not ref:
            return None
        return store.get_sync(ref, work_root=root)

    async def providers_list(request: OperationRequest) -> OperationResult:
        limit = _bounded_int(request.payload.get("limit"), default=200, minimum=1, maximum=500)
        providers = _providers().list_sync(work_root=root)
        return OperationResult(
            name=request.name,
            payload={"providers": [_provider_response(p) for p in providers[:limit]]},
        )

    async def providers_status(request: OperationRequest) -> OperationResult:
        """Return the last known connection state of every provider."""
        from .provider_probe import load_cached_status, matching_status

        cached = load_cached_status()
        records: dict[str, Any] = {}
        for provider in _providers().list_sync(work_root=root):
            record = cached["providers"].get(provider.id) if isinstance(cached.get("providers"), dict) else None
            record = matching_status(provider, record)
            state = str(record.get("state") or "unknown")
            if managed_identity(provider.base_url, provider.extra):
                try:
                    managed_endpoint(provider.base_url, provider.extra)
                    state, record = "ok", {"detail": "本地模型已启动", "model_count": 1}
                except ValueError as exc:
                    state, record = "unreachable", {"detail": str(exc)}
            elif not is_local(provider.base_url, provider.extra) and not provider.api_key:
                # A cached "ok" from before the key was removed is not a fact
                # about the provider any more.
                state = "missing_key"
            records[provider.id] = {
                "state": state,
                "detail": str(record.get("detail") or ""),
                "latency_ms": int(record.get("latency_ms") or 0),
                "http_status": int(record.get("http_status") or 0),
                "model_count": int(record.get("model_count") or 0),
                "checked_at": str(record.get("checked_at") or ""),
            }
        return OperationResult(
            name=request.name,
            payload={"providers": records, "updated_at": str(cached.get("updated_at") or "")},
        )

    async def providers_probe(request: OperationRequest) -> OperationResult:
        """Actively probe providers (cached results are reused unless forced)."""
        from .provider_probe import probe_providers

        raw_ids = request.payload.get("provider_ids")
        wanted = {str(item) for item in raw_ids} if isinstance(raw_ids, list) else None
        store = _providers()
        providers = [
            provider for provider in store.list_sync(work_root=root)
            if wanted is None or provider.id in wanted
        ]
        result = await probe_providers(
            providers, force=bool(request.payload.get("force")),
            refresh_providers=lambda: store.list_sync(work_root=root),
        )
        return OperationResult(name=request.name, payload=result)

    async def models_usage(request: OperationRequest) -> OperationResult:
        """Aggregate ledger usage and fold in per-model pricing."""
        import asyncio

        from lamtools_core.usage.ledger import read_usage

        raw_range = str(request.payload.get("range") or "30d").strip().lower()
        days = {"24h": 1, "7d": 7, "30d": 30, "all": None}.get(raw_range, 30)
        summary = await asyncio.to_thread(read_usage, days=days)
        model_map = {model.id: model for model in _models().list_sync(work_root=root)}
        provider_list = _providers().list_sync(work_root=root)
        provider_map = {provider.id: provider for provider in provider_list}
        provider_by_name: dict[str, ProviderConfig | None] = {}
        for provider in provider_list:
            name = provider.name.casefold()
            provider_by_name[name] = None if name in provider_by_name else provider

        def provider_key(bucket: dict[str, Any]) -> tuple[str, str]:
            if bucket.get("provider_id"):
                return ("id", str(bucket["provider_id"]))
            name = str(bucket.get("provider_name") or "").casefold()
            by_name = provider_by_name.get(name)
            if by_name is not None:
                return ("id", by_name.id)
            return ("name", name)

        def cost_of(model: ModelConfig | None, bucket: dict[str, Any]) -> float | None:
            if model is None:
                return None
            key = provider_key(bucket)
            provider = resolve_provider_identity(provider_map, model.provider_id, model.provider)
            bound_id = model.provider_id or (provider.id if provider else "")
            # Current prices cannot be attributed to a different historic provider.
            if not bound_id or key != ("id", bound_id):
                return None
            pricing = dict(model.pricing or {})
            if not pricing or str(pricing.get("currency") or "USD").upper() != "USD":
                return None
            in_price = float(pricing.get("input_per_1m") or 0)
            out_price = float(pricing.get("output_per_1m") or 0)
            cache_price = pricing.get("cache_read_per_1m")
            if not in_price and not out_price and cache_price is None:
                return None
            cached = int(bucket.get("cached_tokens") or 0)
            billable_input = max(0, int(bucket.get("input_tokens") or 0) - (cached if cache_price is not None else 0))
            total = billable_input / 1_000_000 * in_price
            total += int(bucket.get("output_tokens") or 0) / 1_000_000 * out_price
            if cache_price is not None:
                total += cached / 1_000_000 * float(cache_price)
            return round(total, 6)

        model_cost: dict[str, float] = {}
        provider_acc: dict[tuple[str, str], dict[str, Any]] = {}
        total_cost = 0.0
        unpriced_tokens = 0
        def provider_bucket(key: tuple[str, str], name: str) -> dict[str, Any]:
            provider = provider_map.get(key[1]) if key[0] == "id" else None
            return provider_acc.setdefault(key, {
                "provider_id": key[1] if key[0] == "id" else "",
                "provider_name": provider.name if provider else name,
                "calls": 0, "input_tokens": 0, "output_tokens": 0,
                "cached_tokens": 0, "tokens": 0, "cost": 0.0,
                "priced_tokens": 0, "unpriced_tokens": 0,
            })

        def budget_of(provider: ProviderConfig | None) -> float | None:
            raw = provider.to_extra().get("monthly_budget_usd") if provider else None
            try:
                budget = float(raw)
                return budget if 0 < budget < float("inf") else None
            except (TypeError, ValueError):
                return None

        for entry in summary.get("by_model_provider", []):
            record_id = str(entry.get("model_record_id") or "")
            cost = cost_of(model_map.get(record_id), entry)
            if cost is None:
                unpriced_tokens += int(entry.get("tokens") or 0)
            else:
                total_cost += cost
                model_cost[record_id] = round(model_cost.get(record_id, 0.0) + cost, 6)
            key = provider_key(entry)
            acc = provider_bucket(key, str(entry.get("provider_name") or ""))
            for field in ("calls", "input_tokens", "output_tokens", "cached_tokens", "tokens"):
                acc[field] += int(entry.get(field) or 0)
            if cost is None:
                acc["unpriced_tokens"] += int(entry.get("tokens") or 0)
            else:
                acc["cost"] = round(float(acc["cost"]) + cost, 6)
                acc["priced_tokens"] += int(entry.get("tokens") or 0)

        by_model = []
        for bucket in summary.get("by_model", []):
            cost = model_cost.get(str(bucket.get("model_record_id") or ""))
            by_model.append({**bucket, "cost": cost, "priced": cost is not None})

        month_cost: dict[tuple[str, str], float] = {}
        month_tokens: dict[tuple[str, str], int] = {}
        for bucket in summary.get("month_by_model", []):
            key = provider_key(bucket)
            provider_bucket(key, str(bucket.get("provider_name") or ""))
            month_tokens[key] = month_tokens.get(key, 0) + int(bucket.get("tokens") or 0)
            cost = cost_of(model_map.get(str(bucket.get("model_record_id") or "")), bucket)
            if cost is not None:
                month_cost[key] = round(month_cost.get(key, 0.0) + cost, 6)

        # The selected range controls usage totals, not calendar-month budgets.
        for provider in provider_list:
            if budget_of(provider) is not None:
                provider_bucket(("id", provider.id), provider.name)
        by_provider: list[dict[str, Any]] = []
        for key, acc in provider_acc.items():
            provider = provider_map.get(key[1]) if key[0] == "id" else None
            acc["budget_usd"] = budget_of(provider)
            acc["month_cost"] = month_cost.get(key, 0.0)
            acc["month_tokens"] = month_tokens.get(key, 0)
            by_provider.append(acc)

        totals = dict(summary.get("totals") or {})
        totals["cost"] = round(total_cost, 6)
        totals["unpriced_tokens"] = unpriced_tokens
        totals["currency"] = "USD"
        return OperationResult(
            name=request.name,
            payload={
                "range": raw_range,
                "days": days,
                "totals": totals,
                "by_model": by_model,
                "by_provider": by_provider,
                "daily": summary.get("daily") or [],
                "series": summary.get("series") or {},
                "tracking_since": summary.get("tracking_since") or "",
                "since": summary.get("since") or "",
            },
        )

    async def provider_create(request: OperationRequest) -> OperationResult:
        params = request.payload
        # (只为明确标记的本机地址免填密钥；托管模型必须与当前进程和模型 ID 同时匹配。)
        local = _dict_value(params, "extra")
        required = ("name", "base_url", "api_key")
        if local.get("local_runtime"):
            if (params.get("api_key") or params.get("api_type") != "openai-compatible"
                    or any(source.get("adapter_profile_id") not in ("openai-compatible", None, "")
                           or source.get("adapter_profile_override") for source in (params, local))):
                return _error(request, "本地模型请使用无密钥的兼容接口；有密钥的服务请通过「供应商」添加。")
            try:
                rows = params.get("models")
                if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict) or not rows[0].get("model_id"):
                    return _error(request, "请选择一个已加载的本机模型。")
                local_key(str(params.get("base_url") or ""), local, str(rows[0]["model_id"]))
                required = ("name", "base_url")
            except ValueError as exc:
                return _error(request, str(exc))
        missing = [key for key in required if not str(params.get(key) or "")]
        if missing:
            return _error(request, "name, base_url and api_key are required")
        name = str(params.get("name") or "").strip()
        try:
            api_key = validate_api_key_text(str(params.get("api_key") or ""))
        except ApiKeyValidationError as exc:
            return _error(request, str(exc))
        provider_id = str(params.get("id") or params.get("preset_id") or "").strip() or provider_id_from_name(name)
        # user:“该修就修”+(首屏保存先检查连接，同一次请求重试复用已写入的供应商和模型。)
        onboarding_id = params.get("onboarding_request_id")
        base_url = str(params.get("base_url") or "").strip()
        if onboarding_id is not None:
            try:
                provider_id = f"onboarding-{UUID(str(onboarding_id)).hex}"
            except ValueError:
                return _error(request, "Invalid onboarding request ID")
            try:
                base_url = _normalize_provider_base_url(base_url, allow_model_endpoint=True)
            except ValueError:
                return _error(request, "请填写服务商提供的 HTTP(S) API 基础地址，不要在地址中附带密钥、参数或片段。")
        # Ensure a unique provider id when the slug/preset id is already taken.
        store = _providers()
        existing = store.list_sync(work_root=root)
        identity = managed_identity(base_url, local)
        managed_providers = sorted(
            (p for p in existing if identity is not None
             and managed_identity(p.base_url, p.extra) == identity),
            key=lambda p: managed_provider_order(p.id),
        )
        managed_saved = next(
            (p for p in managed_providers if not _is_project_source(p.source_path, root)), None,
        )
        if identity and managed_saved is None:
            provider_id = provider_id_from_name(f"sunday-local-{identity[0]}-{identity[1]}")
        try:
            # user:“优化现有的，但是不加新功能”+(两个新增入口均避开大小写变体及损坏文件。)
            candidate = (store.available_id(provider_id, work_root=root)
                         if identity is not None or onboarding_id is None else provider_id)
        except (ValueError, OSError) as exc:
            return _error(request, str(exc))
        provider_extra = params.get("extra") if isinstance(params.get("extra"), dict) else {}
        provider = ProviderConfig(
            id=candidate,
            name=name,
            api_type=str(params.get("api_type") or "openai").strip(),
            base_url=base_url,
            api_key=api_key,
            adapter_profile_id=str(
                params.get("adapter_profile_id")
                or provider_extra.get("adapter_profile_id")
                if provider_extra
                else params.get("adapter_profile_id") or ""
            ).strip(),
            request_body=(
                dict(params["request_body"])
                if isinstance(params.get("request_body"), dict)
                else dict(provider_extra["request_body"])
                if isinstance(provider_extra.get("request_body"), dict)
                else {}
            ),
            adapter_profile_override=(
                dict(params["adapter_profile_override"])
                if isinstance(params.get("adapter_profile_override"), dict)
                else dict(provider_extra["adapter_profile_override"])
                if isinstance(provider_extra.get("adapter_profile_override"), dict)
                else {}
            ),
            reasoning=(
                dict(params["reasoning"])
                if isinstance(params.get("reasoning"), dict)
                else dict(provider_extra["reasoning"])
                if isinstance(provider_extra.get("reasoning"), dict)
                else {}
            ),
            extra=dict(provider_extra),
        )
        if onboarding_id is not None and identity is None:
            from .provider_probe import probe_provider

            saved_provider = store.get_by_id(provider.id, work_root=root)
            if saved_provider is None:
                result = await probe_provider(provider)
                if result.get("state") not in {"ok", "no_model_list"}:
                    return _error(request, _onboarding_probe_error(result))
                # A retry may have committed while this request was probing.
                saved_provider = store.get_by_id(provider.id, work_root=root)
            if saved_provider is not None:
                if (saved_provider.name, saved_provider.base_url, saved_provider.api_key, saved_provider.api_type) != (
                    provider.name, provider.base_url, provider.api_key, provider.api_type,
                ):
                    return _error(request, "该配置请求已保存，请重新打开配置后再添加。")
                provider = saved_provider
            else:
                try:
                    store.write(provider, scope="global", work_root=root, create_only=True)
                except (ValueError, OSError) as exc:
                    return _error(request, str(exc))
        elif managed_saved is not None:
            provider = replace(managed_saved, base_url=base_url)
            if managed_saved.base_url != base_url:
                try:
                    store.write(provider, scope="global", work_root=root)
                except (ValueError, OSError) as exc:
                    return _error(request, str(exc))
        else:
            try:
                store.write(provider, scope="global", work_root=root, create_only=True)
            except (ValueError, OSError) as exc:
                return _error(request, str(exc))
        # Nested models[] (UI preset creations) become per-model jsonc files.
        #
        # Adding a provider must NOT change which model is currently in use:
        # the payload's ``is_default`` (the preset's intended model) is no
        # longer written as a global default, and no other model's flag is
        # cleared.  It is only used as a *first-run seed* for the main-chat
        # scene when no model has ever been used there — i.e. when there is
        # nothing to inherit from at all.
        models_raw = params.get("models")
        created_models: list[ModelConfig] = []
        seed_candidate = ""
        if isinstance(models_raw, list):
            model_store = _models()
            reusable = {}
            if identity is not None or onboarding_id is not None:
                matching_ids = {p.id for p in managed_providers} | {provider.id}
                for saved in sorted(model_store.list_sync(work_root=root), key=lambda m: (
                    managed_provider_order(m.provider_id), managed_provider_order(m.id),
                )):
                    if saved.provider_id in matching_ids:
                        reusable.setdefault(saved.model_id, saved)
            for raw in models_raw:
                if not isinstance(raw, dict) or not str(raw.get("model_id") or ""):
                    continue
                if identity is not None:
                    raw = {**raw, "provider_id": provider.id, "provider_name": provider.name}
                model = _model_config_from_payload(raw, fallback_provider=provider)
                saved_model = reusable.get(model.model_id)
                confirmed = managed_model_capability(base_url, local, model.model_id) if identity is not None else None
                if confirmed is not None:
                    model.capability = confirmed
                if (identity is not None and saved_model and
                        (confirmed is not None or model.resolved_capability == "multimodal") and
                        saved_model.resolved_capability != model.resolved_capability):
                    original = saved_model
                    scope = "project" if _is_project_source(original.source_path, root) else "global"
                    saved_model = replace(original, capability=model.resolved_capability)
                    model_store.write(saved_model, scope=scope, work_root=root, original=original)
                try:
                    model.id = saved_model.id if saved_model else _unique_model_record_id(model, model_store, root)
                    # user:“优选一些模型启用，其他默认不启用”+(只给空场景播种，重试时以用户已保存的启停为准。)
                    if model.is_default and (saved_model or model).enabled and not seed_candidate:
                        seed_candidate = model.id
                    model.is_default = False  # never a global default anymore
                    if saved_model is None:
                        model_store.write(model, scope="global", work_root=root, create_only=True)
                        if identity is not None or onboarding_id is not None:
                            reusable[model.model_id] = model
                except (OSError, ValueError) as exc:
                    return _error(request, str(exc))
                created_models.append(saved_model or model)
        if seed_candidate:
            # First-run seed for scenes that have nothing remembered yet (the
            # preset's intended model). Never touches a scene that already has
            # a model, so adding a provider cannot change what is in use.
            from .model_selection import seed_scenes_with_model

            seed_scenes_with_model(seed_candidate)
        return OperationResult(
            name=request.name,
            payload={
                "provider": _provider_response(provider),
                "models": [_model_response(model) for model in created_models],
            },
        )

    async def provider_update(request: OperationRequest) -> OperationResult:
        params = request.payload
        provider_id = str(params.get("provider_id") or params.get("providerId") or params.get("id") or "")
        if not provider_id:
            return _error(request, "provider_id is required")
        store = _providers()
        provider = store.get_by_id(provider_id, work_root=root)
        if provider is None:
            return _error(request, f"provider not found: {provider_id}")
        try:
            update = _provider_update_fields(provider, params)
            if provider.extra.get("local_runtime") or update.extra.get("local_runtime"):
                if (not is_local(update.base_url, update.extra) or update.base_url != provider.base_url
                        or update.extra.get("local_runtime") != provider.extra.get("local_runtime")
                        or update.extra.get("local_ref") != provider.extra.get("local_ref")
                        or update.api_key or update.api_type != "openai-compatible"):
                    return _error(request, "请在「本地模型」中管理本机连接。")
        except ApiKeyValidationError as exc:
            return _error(request, str(exc))
        scope = _scope(params, root)
        if scope == "global" and _is_project_source(provider.source_path, root):
            # Writing a global copy would be shadowed by the project file —
            # the update would "succeed" without effect (audit 09 S3).
            scope = "project"
        try:
            store.write(update, scope=scope, work_root=root)
        except (ValueError, OSError) as exc:
            return _error(request, str(exc))
        return OperationResult(name=request.name, payload={"provider": _provider_response(store.get_sync(update.id, work_root=root) or update)})

    async def provider_delete(request: OperationRequest) -> OperationResult:
        provider_id = str(request.payload.get("provider_id") or request.payload.get("providerId") or request.payload.get("id") or "")
        if not provider_id:
            return _error(request, "provider_id is required")
        store = _providers()
        provider = store.get_by_id(provider_id, work_root=root)
        if provider is None:
            return _error(request, f"provider not found: {provider_id}")
        requested_scope = str(request.payload.get("scope") or "").strip()
        try:
            path, actual_scope = store.deletion_target(provider, work_root=root, requested_scope=requested_scope)
        except (OSError, ValueError) as exc:
            return _error(request, str(exc))

        # Cascade only explicit bindings in the same writable scope.
        model_store = _models()
        linked: list[tuple[str, Path]] = []
        for model in model_store.list_sync(work_root=root):
            if model.provider_id != provider.id:
                continue
            try:
                model_path, _ = model_store.deletion_target(
                    model, work_root=root, requested_scope=actual_scope,
                )
            except (OSError, ValueError):
                continue
            linked.append((model.id, model_path))

        path.unlink()
        store._cached_signature = None
        store._cached_providers = None
        # A lower-priority record with the same ID can become visible after removal.
        # Keep its models in place.
        if store.get_by_id(provider.id, work_root=root) is None:
            for _, model_path in linked:
                model_path.unlink(missing_ok=True)
            model_store._cached_signature = None
            model_store._cached_models = None
            if actual_scope == "global":
                _groups().remove_model_ids(
                    model_id
                    for model_id, _ in linked
                    if model_store.get_by_id(model_id, work_root=None) is None
                )
        return OperationResult(name=request.name, payload={"ok": True})

    async def models_list(request: OperationRequest) -> OperationResult:
        from lamtools_core.cli import list_llm_model_configs

        models = list_llm_model_configs(work_root=root)
        return OperationResult(name=request.name, payload={"models": models})

    async def background_model(request: OperationRequest) -> OperationResult:
        # user:“改，然后再搞一套兜底逻辑，兜到当前/最新聊天模型，能做到吗？”+
        # (设置页可保存后台模型，也可清空选择以始终跟随聊天模型。)
        from .model_selection import (
            ModelResolutionError,
            background_model_preference,
            set_background_model_preference,
        )

        if "model_id" in request.payload:
            model_id = request.payload["model_id"]
            if not isinstance(model_id, str):
                return _error(request, "model_id must be a string")
            try:
                set_background_model_preference(model_id.strip())
            except ModelResolutionError as exc:
                return _error(request, str(exc))
        return OperationResult(name=request.name, payload={"model_id": background_model_preference()})

    async def model_create(request: OperationRequest) -> OperationResult:
        params = request.payload
        missing = [key for key in ("provider_id", "model_id") if not str(params.get(key) or "")]
        if missing:
            return _error(request, "provider_id and model_id are required")
        provider = _find_provider(str(params.get("provider_id") or ""), store=_providers())
        if provider is None:
            return _error(request, f"provider not found: {params.get('provider_id')}")
        model = _model_config_from_payload(params, fallback_provider=provider)
        model_store = _models()
        scope = str(params.get("scope") or "global")
        try:
            model.id = _unique_model_record_id(model, model_store, root, scope=scope)
            model_store.write_managed(
                model, scope=scope, work_root=root,
                default_selection=True if model.is_default else None,
            )
        except (OSError, ValueError) as exc:
            return _error(request, str(exc))
        return OperationResult(name=request.name, payload={"model": _model_response(model)})

    async def model_update(request: OperationRequest) -> OperationResult:
        params = request.payload
        model_record_id = str(params.get("model_record_id") or params.get("id") or "")
        if not model_record_id:
            return _error(request, "model_record_id is required")
        model_store = _models()
        try:
            model, scope = model_store.record_for_edit(
                model_record_id, scope=str(params.get("scope") or "").strip(), work_root=root,
            )
            provider_id = str(params.get("provider_id") or "").strip()
            if provider_id and provider_id != model.provider_id:
                fallback = _providers().get_by_id(provider_id, work_root=root if scope == "project" else None)
            else:
                fallback = _fallback_provider(model)
            parsed = _model_config_from_payload(params, fallback_provider=fallback)
            updated = merge_model_update(model, parsed, params)
            retain_managed_catalog_preference(updated, model, params.get("enabled"), root)
            selected = params.get("is_default")
            model_store.write_managed(
                updated, scope=scope, work_root=root, original=model,
                default_selection=selected if isinstance(selected, bool) else None,
            )
        except (OSError, ValueError) as exc:
            return _error(request, str(exc))
        return OperationResult(name=request.name, payload={"model": _model_response(updated)})

    async def model_delete(request: OperationRequest) -> OperationResult:
        model_record_id = str(request.payload.get("model_record_id") or request.payload.get("id") or request.payload.get("model_id") or "")
        if not model_record_id:
            return _error(request, "model_record_id is required")
        model_store = _models()
        requested_scope = str(request.payload.get("scope") or "").strip()
        model = model_store.get_by_id(model_record_id, work_root=None if requested_scope == "global" else root)
        if model is None:
            return _error(request, f"model not found: {model_record_id}")
        try:
            path, actual_scope = model_store.deletion_target(model, work_root=root, requested_scope=requested_scope)
            path.unlink()
        except (OSError, ValueError) as exc:
            return _error(request, str(exc))
        model_store._cached_signature = None
        model_store._cached_models = None
        if actual_scope == "global" and model_store.get_by_id(model.id, work_root=None) is None:
            _groups().remove_model_ids([model.id])
        return OperationResult(name=request.name, payload={"ok": True})

    async def model_groups_list(request: OperationRequest) -> OperationResult:
        models = _models().list_sync(work_root=root)
        return OperationResult(
            name=request.name,
            payload=_groups().snapshot(available_model_ids=(model.id for model in models)),
        )

    async def model_group_create(request: OperationRequest) -> OperationResult:
        try:
            model_ids = _validated_existing_model_ids(request.payload.get("model_ids"), _models(), root)
            payload = _groups().create(
                str(request.payload.get("name") or ""),
                model_ids=model_ids,
                expected_revision=_optional_int(request.payload.get("expected_revision")),
            )
            return OperationResult(name=request.name, payload=payload)
        except (ValueError, LookupError, ModelGroupRevisionConflict) as exc:
            return _error(request, str(exc))

    async def model_group_update(request: OperationRequest) -> OperationResult:
        try:
            payload = _groups().update(
                str(request.payload.get("group_id") or request.payload.get("id") or ""),
                name=str(request.payload.get("name") or ""),
                expected_revision=_optional_int(request.payload.get("expected_revision")),
            )
            return OperationResult(name=request.name, payload=payload)
        except (ValueError, LookupError, ModelGroupRevisionConflict) as exc:
            return _error(request, str(exc))

    async def model_group_delete(request: OperationRequest) -> OperationResult:
        try:
            payload = _groups().delete(
                str(request.payload.get("group_id") or request.payload.get("id") or ""),
                expected_revision=_optional_int(request.payload.get("expected_revision")),
            )
            return OperationResult(name=request.name, payload=payload)
        except (ValueError, LookupError, ModelGroupRevisionConflict) as exc:
            return _error(request, str(exc))

    async def model_group_members_set(request: OperationRequest) -> OperationResult:
        try:
            model_ids = _validated_existing_model_ids(request.payload.get("model_ids"), _models(), root)
            payload = _groups().set_members(
                str(request.payload.get("group_id") or ""),
                model_ids,
                expected_revision=_optional_int(request.payload.get("expected_revision")),
            )
            return OperationResult(name=request.name, payload=payload)
        except (ValueError, LookupError, ModelGroupRevisionConflict) as exc:
            return _error(request, str(exc))

    async def model_groups_reorder(request: OperationRequest) -> OperationResult:
        try:
            raw_ids = request.payload.get("group_ids")
            if not isinstance(raw_ids, list):
                raise ValueError("group_ids must be an array")
            payload = _groups().reorder(
                [str(item) for item in raw_ids],
                expected_revision=_optional_int(request.payload.get("expected_revision")),
            )
            return OperationResult(name=request.name, payload=payload)
        except (ValueError, LookupError, ModelGroupRevisionConflict) as exc:
            return _error(request, str(exc))

    async def model_create_with_provider(request: OperationRequest) -> OperationResult:
        params = request.payload
        model_raw = params.get("model")
        provider_raw = params.get("provider")
        if not isinstance(model_raw, dict) or not isinstance(provider_raw, dict):
            return _error(request, "model and provider objects are required")
        model_id = str(model_raw.get("model_id") or "").strip()
        if not model_id:
            return _error(request, "model.model_id is required")
        group_id = str(params.get("group_id") or "").strip()
        group_snapshot = _groups().snapshot()
        group = next((item for item in group_snapshot["groups"] if item["id"] == group_id), None)
        if group is None:
            return _error(request, f"model group not found: {group_id}")
        try:
            expected_revision = _optional_int(params.get("expected_revision"))
            if expected_revision is not None and expected_revision != int(group_snapshot["revision"]):
                raise ModelGroupRevisionConflict(
                    f"model group revision conflict: expected {expected_revision}, current {group_snapshot['revision']}"
                )
            base_url = _normalize_provider_base_url(provider_raw.get("base_url"))
            mode = str(provider_raw.get("mode") or "").strip().lower()
            provider_store = _providers()
            created_provider = False
            if mode == "existing":
                provider = _find_provider(str(provider_raw.get("provider_id") or ""), store=provider_store)
                if provider is None:
                    raise LookupError(f"provider not found: {provider_raw.get('provider_id')}")
                if _normalize_provider_base_url(provider.base_url) != base_url:
                    raise ValueError("base_url does not match the selected provider")
            elif mode == "new":
                name = str(provider_raw.get("name") or "").strip()
                if not name:
                    raise ValueError("provider.name is required for mode=new")
                base_id = str(provider_raw.get("id") or "").strip() or provider_id_from_name(name)
                candidate = provider_store.available_id(base_id, work_root=root)
                provider = _provider_config_from_nested(candidate, name, base_url, provider_raw)
                provider_store.write(provider, scope="global", work_root=root, create_only=True)
                created_provider = True
            else:
                raise ValueError("provider.mode must be existing or new")

            model_store = _models()
            model_path = None
            try:
                # user:“优化现有的，但是不加新功能”+(模型参数或分组保存失败时回滚本次新建的配置。)
                model_payload = dict(model_raw)
                model_payload["provider_id"] = provider.id
                model_payload["provider"] = provider.name
                model = _model_config_from_payload(model_payload, fallback_provider=provider)
                model.id = _unique_model_record_id(model, model_store, root)
                model_path = model_store.write(model, scope="global", work_root=root, create_only=True)
                model_ids = [*group["model_ids"], *group["dangling_model_ids"]]
                if model.id not in model_ids:
                    model_ids.append(model.id)
                groups_payload = _groups().set_members(
                    group_id,
                    model_ids,
                    expected_revision=expected_revision,
                )
            except ModelGroupRefreshError:
                raise
            except Exception:
                # user:“优化现有的，但是不加新功能”+(保留被其他写入者改动的模型及其供应商。)
                if model_path is not None and model_path.is_file():
                    if model_path.is_symlink() or model_path.read_bytes() != model_store._serialize(model).encode("utf-8"):
                        raise ValueError("模型配置已经变化，未回滚该文件")
                    model_path.unlink()
                    model_store._cached_signature = None
                    model_store._cached_models = None
                if created_provider and not any(
                    item.provider_id == provider.id for item in model_store.list_sync(work_root=root)
                ):
                    provider_store.rollback_created(provider, scope="global", work_root=root)
                raise
            return OperationResult(
                name=request.name,
                payload={
                    "provider": _provider_response(provider),
                    "model": _model_response(model),
                    "groups": groups_payload,
                    "created_provider": created_provider,
                },
            )
        except (ValueError, LookupError, ModelGroupRevisionConflict, OSError) as exc:
            return _error(request, str(exc))

    def public_imagegen_settings(value: dict[str, Any]) -> dict[str, Any]:
        return {
            "enabled": bool(value.get("enabled")),
            "api_url": value.get("api_url") if isinstance(value.get("api_url"), str) else "",
            "model": value.get("model") if isinstance(value.get("model"), str) else "",
            "api_key": MASKED_API_KEY if value.get("api_key") else "",
            "has_api_key": bool(value.get("api_key")),
        }

    async def custom_system_prompt_get(request: OperationRequest) -> OperationResult:
        return OperationResult(name=request.name, payload=custom_system_prompt_preference())

    async def custom_system_prompt_set(request: OperationRequest) -> OperationResult:
        enabled, text = request.payload.get("enabled"), request.payload.get("text")
        if not isinstance(enabled, bool) or not isinstance(text, str):
            return _error(request, "需要布尔值 enabled 和提示词文本 text")
        preference = {"enabled": enabled, "text": text}
        try:
            set_setting(CUSTOM_SYSTEM_PROMPT_NAMESPACE, preference)
        except OSError:
            return _error(request, "无法保存自定义系统提示词，请检查本机设置目录是否可写")
        return OperationResult(name=request.name, payload=preference)

    async def settings_get(request: OperationRequest) -> OperationResult:
        namespace = str(request.payload.get("namespace") or "").strip()
        if not namespace:
            return _error(request, "namespace is required")
        # core.imagegen lives in its own imagegen.jsonc (frontend contract kept).
        if namespace == IMAGEGEN_NAMESPACE:
            value = public_imagegen_settings(load_imagegen_config(data_dir))
        else:
            value = get_setting(namespace)
        return OperationResult(name=request.name, payload={"namespace": namespace, "value": value if isinstance(value, dict) else {}})

    async def settings_update(request: OperationRequest) -> OperationResult:
        namespace = str(request.payload.get("namespace") or "").strip()
        value = request.payload.get("value")
        if not namespace or not isinstance(value, dict):
            return _error(request, "namespace and object value are required")
        if namespace == IMAGEGEN_NAMESPACE:
            current = load_imagegen_config(data_dir)
            incoming = {key: value[key] for key in ("enabled", "api_url", "model", "api_key") if key in value}
            # Empty or masked api_key keeps the stored key (audit 17 S3).
            submitted_key = incoming.get("api_key")
            if isinstance(submitted_key, str):
                if submitted_key.strip() in {"", MASKED_API_KEY}:
                    incoming.pop("api_key", None)
                else:
                    try:
                        incoming["api_key"] = validate_api_key_text(submitted_key)
                    except ValueError:
                        return _error(request, "invalid image provider credential")
            elif submitted_key is not None:
                return _error(request, "image provider credential must be text")
            merged = {**current, **incoming}
            save_imagegen_config(merged, data_dir)
            return OperationResult(name=request.name, payload={
                "namespace": namespace, "value": public_imagegen_settings(merged),
            })
        elif namespace == "core.runtimeControls":
            # Safety-critical namespace: validate the value domain server-side
            # so a caller cannot smuggle arbitrary permission settings
            # (audit 03 S3 / 12 S2 — this namespace gates auto-approval).
            merged = _merge_runtime_controls(request, get_setting(namespace), dict(value))
            if merged is None:
                return _error(request, "invalid core.runtimeControls value")
            set_setting(namespace, merged)
        elif namespace == "core.sidebarOrder":
            from lamtools_core.config.sidebar_order import merge_sidebar_order

            try:
                merged = merge_sidebar_order(get_setting(namespace), value)
            except ValueError as exc:
                return _error(request, str(exc))
            set_setting(namespace, merged)
        elif namespace == "core.sundayPersonal":
            prompt = value.get("prompt")
            if set(value) != {"prompt"} or not isinstance(prompt, str) or len(prompt) > 16000:
                return _error(request, "Personal instructions must be text, at most 16000 characters.")
            merged = {"prompt": prompt}
            set_setting(namespace, merged)
        elif namespace == CONTEXT_COMPACTION_NAMESPACE:
            merged = _merge_context_compaction(
                get_setting(namespace), dict(value)
            )
            if merged is None:
                return _error(request, "invalid core.contextCompaction value")
            set_setting(namespace, merged)
        elif namespace == REALTIME_NAMESPACE:
            if not value or value.keys() - {"constraints", "subtitle_backdrop"}:
                return _error(request, "无法识别的实时模式设置")
            if "constraints" in value and validated_constraints(value["constraints"]) is None:
                return _error(request, "实时模式全局约束必须是不超过 2000 字的纯文本。")
            if "subtitle_backdrop" in value and not isinstance(value["subtitle_backdrop"], bool):
                return _error(request, "字幕暗底设置必须是布尔值")
            current = get_setting(namespace)
            merged = {**(current if isinstance(current, dict) else {}), **value}
            set_setting(namespace, merged)
        elif namespace == NETWORK_NAMESPACE:
            # Routing settings decide where model / MCP / command egress goes,
            # so the value is validated here rather than blindly merged; the
            # user gets the field-level reason back.
            try:
                merged = merge_network(get_setting(namespace), dict(value))
            except ValueError as exc:
                return _error(request, str(exc))
            set_setting(namespace, merged)
        elif namespace == "core.language":
            from lamtools_core.config.language import merge_language

            try:
                merged = merge_language(get_setting(namespace), dict(value))
            except ValueError as exc:
                return _error(request, str(exc))
            set_setting(namespace, merged)
        elif namespace == KEEP_AWAKE_NAMESPACE:
            from lamtools_core.runtime.power import DISPLAY_WHILE_WORKING, apply_keep_awake, merge_keep_awake

            merged = merge_keep_awake(get_setting(namespace), dict(value))
            if merged is None:
                return _error(request, "防熄屏和保持电脑运行选项必须是布尔值")
            set_setting(namespace, merged)
            # These requests are independent: changing the display preference
            # cannot change the previous system-sleep setting.
            if "enabled" in value:
                apply_keep_awake(bool(merged["enabled"]))
            if set_work_display is not None and DISPLAY_WHILE_WORKING in value:
                set_work_display(merged[DISPLAY_WHILE_WORKING])
        elif namespace == ASK_AUTO_CONTINUE_NAMESPACE:
            merged = merge_ask_auto_continue(get_setting(namespace), dict(value))
            if merged is None:
                return _error(request, "core.askAutoContinue.enabled 必须是布尔值")
            set_setting(namespace, merged)
        elif namespace == MEMORY_NAMESPACE:
            try:
                merged = update_memory_settings(dict(value))
            except ValueError as exc:
                return _error(request, str(exc))
        elif namespace == MEMORY_RESUME_NAMESPACE:
            from lamtools_core.runtime.memory_guard import merge_memory_resume

            merged = merge_memory_resume(get_setting(namespace), dict(value))
            if merged is None:
                return _error(
                    request,
                    "core.memoryResume 需要 enabled（布尔值）与 threshold_gb（0.5–1024 的数字）",
                )
            set_setting(namespace, merged)
        else:
            current = get_setting(namespace)
            merged = {**(current if isinstance(current, dict) else {}), **dict(value)}
            set_setting(namespace, merged)
        if publish_preference_change is not None:
            from lamtools_core.app.sunday_preference_api import FIELDS
            if namespace == "core.sidebarOrder" or (namespace in FIELDS and value.keys() & FIELDS[namespace].keys()):
                try:
                    # Invalidation only: receivers read via their existing authorized RPC.
                    await publish_preference_change(namespace)
                except Exception:
                    logging.getLogger(__name__).warning("Preference notification failed", exc_info=True)
        return OperationResult(name=request.name, payload={"namespace": namespace, "value": merged})

    async def import_environment_operation(request: OperationRequest) -> OperationResult:
        api_key = os.environ.get("LAMTOOLS_LLM_API_KEY", "").strip()
        if not api_key:
            return _error(
                request,
                "LAMTOOLS_LLM_API_KEY is not configured — 请在设置中手动添加供应商/模型"
                "（设置 → 模型与供应商），或在 CLI 中设置环境变量 LAMTOOLS_LLM_API_KEY"
                "（需同时设置 LAMTOOLS_LLM_MODEL_ID）后重试",
            )
        try:
            api_key = validate_api_key_text(api_key)
        except ApiKeyValidationError as exc:
            return _error(request, f"LAMTOOLS_LLM_API_KEY 无效：{exc}")
        base_url = os.environ.get("LAMTOOLS_LLM_BASE_URL", "https://api.openai.com/v1").strip()
        model_id = os.environ.get("LAMTOOLS_LLM_MODEL_ID", "").strip()
        if not model_id:
            return _error(request, "LAMTOOLS_LLM_MODEL_ID is not configured")
        name = os.environ.get("LAMTOOLS_LLM_PROVIDER_NAME", "Default from environment").strip()
        provider = ProviderConfig(
            id=provider_id_from_name(name),
            name=name,
            api_type=os.environ.get("LAMTOOLS_LLM_API_TYPE", "openai").strip(),
            base_url=base_url,
            api_key=api_key,
        )
        store = _providers()
        try:
            # user:“不要改别人要实现的功能”+(重复导入只更新同一全局服务的密钥，不能把项目覆盖写回全局。)
            matches = [
                item for item in store.list_sync(work_root=root)
                if item.id.casefold() == provider.id.casefold() or item.name.casefold() == name.casefold()
            ]
            if len(matches) > 1:
                return _error(request, "存在多个同名供应商，请检查配置后再导入")
            if matches:
                existing = matches[0]
                if (
                    existing.base_url.rstrip("/") != base_url.rstrip("/")
                    or existing.api_type.casefold() != provider.api_type.casefold()
                ):
                    return _error(request, "同名供应商的服务地址或接口类型不同，未导入密钥")
                provider = replace(existing, api_key=api_key)
                store.write(provider, scope="global", work_root=root, original=existing)
            else:
                store.write(provider, scope="global", work_root=root, create_only=True)
        except (ValueError, OSError) as exc:
            return _error(request, str(exc))
        model = ModelConfig(
            model_id=model_id,
            display_name=model_id,
            provider=provider.name,
            provider_id=provider.id,
        )
        # A manual environment import names one model. Never replace edited records
        # (or another ID that happens to slugify to the same filename).
        model_store = _models()
        try:
            previous = next((m for m in model_store.list_sync(work_root=root)
                             if m.provider_id == provider.id and m.model_id == model_id), None)
            if previous is not None:
                model = previous
            else:
                model.id = _unique_model_record_id(model, model_store, root)
                model_store.write(model, scope="global", work_root=root, create_only=True)
        except (OSError, ValueError) as exc:
            return _error(request, str(exc))
        return OperationResult(
            name=request.name,
            payload={"provider": _provider_response(provider), "model": _model_response(model)},
        )

    # ── workspace.search：文件/内容搜索（搜索对话框 UI 直调，与工具
    #    search_files/search_content 同语义的轻量 operation 封装）──
    # 跳过：构建/依赖/版本库等基础设施目录；.lam 为 LamTools 本地配置根，
    # 整体跳过会漏掉用户文档——仅保留 .lam/docs（RAG 插件同名文档根约定），
    # 其余 .lam 子目录（config/plugins/tools/loadtools/…）不进工作区搜索。
    _SEARCH_SKIP_DIRS = frozenset(
        {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build",
         ".lamtools", ".lam", "target", ".acceptance", ".cache"}
    )

    def _keep_dir(dirname: str, dirpath: str) -> bool:
        # .lam 本身放行进入，其子目录仅保留 docs（其余 config/plugins/... 跳过）
        if dirname == ".lam":
            return True
        if Path(dirpath).name == ".lam":
            return dirname == "docs"
        return dirname not in _SEARCH_SKIP_DIRS

    async def workspace_search(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        query = str(payload.get("query") or "").strip()
        if not query:
            return OperationResult(name=request.name, status="error", payload={"error": "query 不能为空"})
        mode = str(payload.get("mode") or "content")
        if mode not in ("files", "content"):
            return OperationResult(name=request.name, status="error", payload={"error": f"mode 无效: {mode}"})
        limit = max(1, min(int(payload.get("limit") or 20), 100))
        search_root = Path(root or ".")  # work_root 闭包

        def _iter_files(base: Path):
            if base.is_file():
                yield base
                return
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames[:] = [d for d in dirnames if _keep_dir(d, dirpath)]
                for fname in filenames:
                    yield Path(dirpath) / fname

        results: list[dict] = []
        try:
            for fpath in _iter_files(search_root):
                if len(results) >= limit:
                    break
                try:
                    rel = fpath.relative_to(search_root).as_posix()
                except ValueError:
                    continue
                if mode == "files":
                    if query.lower() not in fpath.name.lower():
                        continue
                    results.append({"path": rel})
                    continue
                # content：子串行匹配
                try:
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                for line_no, line in enumerate(text.splitlines(), 1):
                    if query in line:
                        results.append({"path": rel, "line": line_no, "content": line.strip()[:200]})
                        if len(results) >= limit:
                            break
        except OSError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": f"搜索失败: {exc}"})
        return OperationResult(
            name=request.name,
            payload={
                "mode": mode,
                "query": query,
                "results": results,
                "total": len(results),
                "truncated": len(results) >= limit,
            },
        )

    async def config_notices_drain(request: OperationRequest) -> OperationResult:
        """Return and clear pending "config changed behind your back" notices.

        The provider/model/settings jsonc files are watched for external edits
        (cloud sync, another editor/instance, restored backup).  The UI drains
        this endpoint and shows each notice, so a reload is never silent.
        """
        from .change_notice import drain_config_change_notices
        from .model_selection import drain_model_notices

        notices = [*drain_config_change_notices(), *drain_model_notices()]
        return OperationResult(
            name=request.name,
            payload={"notices": notices},
        )

    for name, handler in {
        "config.providers.list": providers_list,
        "config.providers.status": providers_status,
        "config.providers.probe": providers_probe,
        "config.models.usage": models_usage,
        "config.provider.create": provider_create,
        "config.provider.update": provider_update,
        "config.notices.drain": config_notices_drain,
        "workspace.search": workspace_search,
        "config.provider.delete": provider_delete,
        "config.models.list": models_list,
        "config.models.background": background_model,
        "config.model.create": model_create,
        "config.model.create_with_provider": model_create_with_provider,
        "config.model.update": model_update,
        "config.model.delete": model_delete,
        "config.model_groups.list": model_groups_list,
        "config.model_group.create": model_group_create,
        "config.model_group.update": model_group_update,
        "config.model_group.delete": model_group_delete,
        "config.model_group.members.set": model_group_members_set,
        "config.model_groups.reorder": model_groups_reorder,
        "config.import_env": import_environment_operation,
        "config.custom_system_prompt.get": custom_system_prompt_get,
        "config.custom_system_prompt.set": custom_system_prompt_set,
        "settings.get": settings_get,
        "settings.update": settings_update,
    }.items():
        catalog.register(name, handler)
    return catalog


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _dict_value(source: dict[str, Any], key: str) -> dict[str, Any]:
    value = source.get(key)
    return dict(value) if isinstance(value, dict) else {}


def _optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _validated_existing_model_ids(value: Any, store: ModelStore, work_root: str | None) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("model_ids must be an array")
    existing = {item.id for item in store.list_sync(work_root=work_root)}
    result: list[str] = []
    for raw in value:
        model_id = str(raw or "").strip()
        if model_id not in existing:
            raise ValueError(f"model not found: {model_id}")
        if model_id not in result:
            result.append(model_id)
    return result


def _onboarding_probe_error(result: dict[str, Any]) -> str:
    state, reason = result.get("state"), result.get("reason")
    status = result.get("http_status")
    if state == "unauthorized":
        return "服务商拒绝了 API Key，请检查密钥和权限。"
    if state == "rate_limited":
        return "模型服务已限流（HTTP 429），请稍后重试或检查服务额度。"
    if state == "invalid":
        return "服务地址无效，请填写服务商提供的 HTTP(S) API 基础地址。"
    if reason == "timeout":
        return "连接模型服务超时，请检查 Sunday 的网络或代理设置后重试。"
    if reason in {"proxy", "network_configuration"}:
        return "无法通过当前网络设置访问模型服务，请检查 Sunday 的代理和证书设置。"
    if reason == "unexpected_response":
        return "服务地址没有返回模型列表。请填写 API 基础地址，而不是服务商网站或登录页。"
    if reason == "redirect":
        return "服务地址重定向，未继续发送 API Key。请填写服务商提供的最终 API 地址。"
    if isinstance(status, int) and 400 <= status <= 599:
        return f"模型服务返回 HTTP {status}，请检查服务状态或 API 地址后重试。"
    return "无法连接模型服务，请检查服务地址和 Sunday 的网络设置后重试。"


def _normalize_provider_base_url(value: Any, *, allow_model_endpoint: bool = False) -> str:
    raw = str(value or "").strip()
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("provider.base_url must be an absolute HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("provider.base_url must not contain credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("provider.base_url must not contain a query or fragment")
    path = parsed.path.rstrip("/")
    # Validate the port even when callers only use the host.
    _ = parsed.port
    if allow_model_endpoint:
        for suffix in ("/chat/completions", "/responses", "/messages", "/models"):
            if path.lower().endswith(suffix):
                path = path[:-len(suffix)]
                break
    elif path.lower().endswith("/chat/completions"):
        raise ValueError("provider.base_url must be an API base URL, not a /chat/completions endpoint")
    if len(raw) > 2048:
        raise ValueError("provider.base_url is too long")
    return urlunsplit((parsed.scheme.lower(), parsed.netloc, path, "", ""))


def _provider_config_from_nested(
    provider_id: str,
    name: str,
    base_url: str,
    payload: dict[str, Any],
) -> ProviderConfig:
    return ProviderConfig(
        id=provider_id,
        name=name,
        api_type=str(payload.get("api_type") or "openai").strip(),
        base_url=base_url,
        api_key=str(payload.get("api_key") or "").strip(),
        adapter_profile_id=str(payload.get("adapter_profile_id") or "").strip(),
        request_body=_dict_value(payload, "request_body"),
        adapter_profile_override=_dict_value(payload, "adapter_profile_override"),
        reasoning=_dict_value(payload, "reasoning"),
        notes=str(payload.get("notes") or "").strip(),
    )


def _unique_model_record_id(
    model: ModelConfig, store: ModelStore, work_root: str | None, *, scope: str = "global",
) -> str:
    requested = str(model.id or "").strip()
    base = requested or make_model_record_id(model.provider_id or model.provider, model.model_id)
    return store.available_id(base, scope=scope, work_root=work_root, include_aliases=True)


def merge_model_update(original: ModelConfig, parsed: ModelConfig, payload: dict[str, Any]) -> ModelConfig:
    """Apply only submitted fields, keeping the parser's handling of explicit resets."""
    # user:“不要改别人要实现的功能”+(只保存明确提交的设置，避免编辑备注或启停时用新建默认值覆盖其他字段。)
    fields = payload.keys() & {
        "model_id", "display_name", "provider", "provider_id", "context_window", "max_output_tokens",
        "temperature", "thinking_supported", "thinking_budget", "reasoning_effort", "reasoning",
        "adapter_profile_id", "adapter_profile_override", "request_body", "capability", "output_type",
        "notes", "is_default", "enabled", "pricing",
    }
    if "provider_name" in payload or ("provider_id" in fields and parsed.provider_id != original.provider_id):
        fields.add("provider")
    thinking = payload.get("thinking")
    if isinstance(thinking, dict):
        fields.update(f"thinking_{key}" for key in ("supported", "budget") if key in thinking)
    extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
    fields |= extra.keys() & {
        "adapter_profile_id", "adapter_profile_override", "request_body", "reasoning", "capability", "pricing",
    }
    updates = {key: getattr(parsed, key) for key in fields}
    if "output_type" not in payload and "output_type" in extra:
        updates["output_type"] = str(extra["output_type"] or "text").strip().lower()
    return replace(original, **updates)


def _model_config_from_payload(params: dict[str, Any], *, fallback_provider: ProviderConfig | None) -> ModelConfig:
    """Build a ModelConfig from an RPC payload (UI shape: model_id, display_name, …).

    ``provider_id``/``provider_name`` in the payload are used when set; the
    ``fallback_provider`` fills both when the payload lacks them (provider
    create with nested models).
    """
    extra = params.get("extra")
    if not isinstance(extra, dict):
        extra = {}
    raw_provider_id = str(params.get("provider_id") or "").strip()
    if raw_provider_id:
        provider_id = raw_provider_id
    elif fallback_provider is not None:
        provider_id = fallback_provider.id
    else:
        provider_id = ""
    provider_name = str(params.get("provider_name") or params.get("provider") or "").strip()
    if not provider_name and fallback_provider is not None:
        provider_name = fallback_provider.name
    thinking = params.get("thinking")
    thinking_supported = bool(thinking.get("supported", params.get("thinking_supported") or False)) if isinstance(thinking, dict) else bool(params.get("thinking_supported") or False)
    # user:“推理预算填 0 要真的关掉预算”+(0 是合法值，不能被 `or 10000` 吞掉。)
    raw_budget = thinking.get("budget") if isinstance(thinking, dict) else None
    if raw_budget is None:
        raw_budget = params.get("thinking_budget")
    thinking_budget = 10000 if raw_budget in (None, "") else int(raw_budget)
    return ModelConfig(
        id=str(params.get("id") or params.get("model_record_id") or "").strip(),
        model_id=str(params.get("model_id") or "").strip(),
        display_name=str(params.get("display_name") or "").strip(),
        provider=provider_name,
        provider_id=provider_id,
        context_window=int(params.get("context_window") or 0),
        max_output_tokens=int(params.get("max_output_tokens") or 4096),
        # user:“温度填 0 要能保存”+(0 是合法温度，默认值只在缺省时生效。)
        temperature=(
            0.2 if params.get("temperature") in (None, "") else float(params.get("temperature"))
        ),
        thinking_supported=thinking_supported,
        thinking_budget=thinking_budget,
        reasoning_effort=str(params.get("reasoning_effort") or "").strip(),
        adapter_profile_id=str(extra.get("adapter_profile_id") or params.get("adapter_profile_id") or "").strip(),
        request_body=(
            dict(extra["request_body"])
            if isinstance(extra.get("request_body"), dict)
            else _dict_value(params, "request_body")
        ),
        adapter_profile_override=(
            dict(extra["adapter_profile_override"])
            if isinstance(extra.get("adapter_profile_override"), dict)
            else _dict_value(params, "adapter_profile_override")
        ),
        reasoning=(
            dict(extra["reasoning"])
            if isinstance(extra.get("reasoning"), dict)
            else _dict_value(params, "reasoning")
        ),
        capability=str(extra.get("capability") or params.get("capability") or "").strip().lower(),
        output_type=str(params.get("output_type", extra.get("output_type")) or "text").strip().lower(),
        notes=str(params.get("notes") or "").strip(),
        is_default=bool(params.get("is_default") or False),
        enabled=bool(params.get("enabled", True)),
        pricing=normalize_pricing(params.get("pricing") or extra.get("pricing")),
    )


def _provider_update_fields(provider: ProviderConfig, params: dict[str, Any]) -> ProviderConfig:
    """Apply an update payload to a provider; masked/empty api keys keep the old value."""
    updates: dict[str, Any] = {}
    for key in ("name", "api_type", "base_url"):
        value = params.get(key)
        if value is not None:
            updates[key] = str(value).strip()
    api_key = params.get("api_key")
    if isinstance(api_key, str) and api_key.strip() and api_key.strip() != MASKED_API_KEY:
        updates["api_key"] = validate_api_key_text(api_key)
    extra = params.get("extra") if isinstance(params.get("extra"), dict) else {}
    if isinstance(params.get("extra"), dict):
        updates["extra"] = dict(extra)
    for key in ("request_body", "adapter_profile_override", "reasoning"):
        value = params.get(key) if isinstance(params.get(key), dict) else extra.get(key)
        if isinstance(value, dict):
            updates[key] = dict(value)
    if params.get("adapter_profile_id") is not None or "adapter_profile_id" in extra:
        updates["adapter_profile_id"] = str(
            params.get("adapter_profile_id") or extra.get("adapter_profile_id") or ""
        ).strip()
    if isinstance(params.get("is_default"), bool):
        updates["is_default"] = params["is_default"]
    return replace(provider, **updates)


def _fallback_provider(model: ModelConfig) -> ProviderConfig | None:
    if not (model.provider or model.provider_id):
        return None
    return ProviderStore().resolve_model_provider(model.provider_id, model.provider)


def _scope(params: dict[str, Any], work_root: str | None) -> str:
    scope = str(params.get("scope") or "global").strip()
    if scope not in ("project", "global"):
        scope = "global"
    return scope


def _is_project_source(source_path: str | None, work_root: str | None) -> bool:
    """True when the entity's source file lives under the project scope.

    An update whose source is project-scoped must write back to the project
    (not a global copy that the project file shadows — the audit 09 S3
    "silent no-op update" trap).
    """
    if not work_root or not source_path:
        return False
    try:
        return Path(source_path).resolve().is_relative_to(Path(work_root).resolve())
    except (OSError, ValueError):
        return False


def _bounded_int(value: object, *, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(minimum, min(maximum, number))


def _error(request: OperationRequest, message: str) -> OperationResult:
    return OperationResult(name=request.name, status="error", payload={"error": message})


_PERMISSION_MODES = ("read_only", "limited_edit", "full_edit")
_DEFAULT_PERMISSION_PRESETS = ("ask", "auto", "full_access")
_RUNTIME_CONTROL_BOOLS = (
    "allow_access_outside_workdir",
)


def _merge_context_compaction(current: Any, incoming: dict[str, Any]) -> dict[str, Any] | None:
    """Merge context-compaction settings with strict retained-step bounds."""
    merged = {**(current if isinstance(current, dict) else {})}
    if "retained_steps" in incoming:
        raw = incoming["retained_steps"]
        if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= MAX_RETAINED_STEPS:
            return None
        merged["retained_steps"] = raw
    return merged


def _merge_runtime_controls(request: OperationRequest, current: Any, incoming: dict[str, Any]) -> dict[str, Any] | None:
    """Merge a ``core.runtimeControls`` update with server-side validation.

    This namespace gates auto-approval and out-of-workdir access, so values
    are validated rather than blindly merged (audit 03 S3 / 12 S2).  Unknown
    keys are ignored; a known key with an out-of-domain value rejects the
    whole update.
    """
    merged = {**(current if isinstance(current, dict) else {})}
    for key, raw in incoming.items():
        if key == "permission_mode":
            if raw not in _PERMISSION_MODES:
                return None
            merged[key] = raw
        elif key == "permission_preset":
            if raw not in _DEFAULT_PERMISSION_PRESETS:
                return None
            merged[key] = raw
        elif key in _RUNTIME_CONTROL_BOOLS:
            if not isinstance(raw, bool):
                return None
            merged[key] = raw
        else:
            # Unknown keys are dropped rather than persisted.
            pass
    return merged


__all__ = ["build_config_operation_catalog"]
