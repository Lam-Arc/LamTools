from __future__ import annotations

from typing import Any

NAMESPACE = "core.sidebarOrder"
_FIELDS = {"projectIds", "sessionOrders", "pinnedProjects", "pinnedSessions"}


def _ids(value: Any) -> list[str]:
    if not isinstance(value, list) or len(value) > 100_000:
        raise ValueError("Invalid sidebar ID list")
    if any(not isinstance(item, str) or not item or len(item) > 256 for item in value):
        raise ValueError("Invalid sidebar ID")
    return list(dict.fromkeys(value))


def _patch(value: dict[str, Any]) -> dict[str, Any]:
    if not value or value.keys() - _FIELDS:
        raise ValueError("Invalid sidebar order fields")
    result = {key: _ids(value[key]) for key in _FIELDS - {"sessionOrders"} if key in value}
    if "sessionOrders" in value:
        orders = value["sessionOrders"]
        if not isinstance(orders, dict) or len(orders) > 10_000:
            raise ValueError("Invalid session orders")
        if any(not isinstance(key, str) or not key or len(key) > 256 for key in orders):
            raise ValueError("Invalid sidebar project ID")
        result["sessionOrders"] = {key: _ids(ids) for key, ids in orders.items()}
    return result


def merge_sidebar_order(current: Any, incoming: dict[str, Any]) -> dict[str, Any]:
    # A legacy client can seed its stored drag ordering only while the Core
    # has no authoritative order. Subsequent reads never write preferences.
    initialize = incoming.get("initialize", False)
    if type(initialize) is not bool:
        raise ValueError("Invalid sidebar initialization flag")
    patch = _patch({key: value for key, value in incoming.items() if key != "initialize"})
    previous = _patch(current) if isinstance(current, dict) and current else {}
    if initialize:
        # Seed only missing fields; a phone may already have saved its pins
        # when the desktop first supplies a legacy manual order.
        merged = {**patch, **previous}
        if "sessionOrders" in patch:
            merged["sessionOrders"] = {**patch["sessionOrders"], **previous.get("sessionOrders", {})}
        return merged
    merged = {**previous, **patch}
    if "sessionOrders" in patch:
        merged["sessionOrders"] = {**previous.get("sessionOrders", {}), **patch["sessionOrders"]}
    return merged
