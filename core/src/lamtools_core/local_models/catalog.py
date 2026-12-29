"""One visible option per managed deployment and model, with legacy IDs intact."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from lamtools_core.config.provider_store import resolve_provider_identity

from .binding import managed_identity, managed_provider_order

if TYPE_CHECKING:
    from lamtools_core.config.model_store import ModelConfig
    from lamtools_core.config.provider_store import ProviderConfig


@dataclass(frozen=True)
class ManagedCatalogEntry:
    canonical_id: str
    enabled: bool


def managed_catalog_index(
    models: list[ModelConfig], provider_map: dict[str, ProviderConfig],
) -> dict[str, ManagedCatalogEntry]:
    groups: dict[tuple[str, str, str], list[ModelConfig]] = {}
    for model in models:
        provider = resolve_provider_identity(provider_map, model.provider_id, model.provider)
        identity = managed_identity(provider.base_url, provider.extra) if provider else None
        if identity:
            groups.setdefault((*identity, model.model_id), []).append(model)
    result = {}
    for group in groups.values():
        canonical = min(group, key=lambda item: (
            managed_provider_order(item.provider_id), managed_provider_order(item.id),
        ))
        explicit = canonical.managed_catalog_enabled
        enabled = explicit if explicit is not None else any(model.enabled for model in group)
        result.update({model.id: ManagedCatalogEntry(canonical.id, enabled) for model in group})
    return result
