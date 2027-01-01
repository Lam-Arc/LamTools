import pytest

from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.sidebar_order import merge_sidebar_order, NAMESPACE


@pytest.mark.asyncio
async def test_two_clients_share_order_without_overwriting_other_project(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path))
    desktop = build_config_operation_catalog()
    phone = build_config_operation_catalog()

    async def call(client, method, value=None):
        payload = {"namespace": NAMESPACE}
        if value is not None:
            payload["value"] = value
        return (await client.execute(method, payload)).payload

    initial = {"projectIds": ["p2", "p1"], "sessionOrders": {"p1": ["b", "a"]}, "pinnedSessions": ["b"]}
    assert (await call(desktop, "settings.update", initial))["value"] == initial
    assert (await call(phone, "settings.get"))["value"] == initial
    await call(phone, "settings.update", {"sessionOrders": {"p2": ["d", "c"]}})
    await call(desktop, "settings.update", {"sessionOrders": {"p1": ["a", "b"]}})
    saved = (await call(phone, "settings.get"))["value"]
    assert saved == {**initial, "sessionOrders": {"p1": ["a", "b"], "p2": ["d", "c"]}}
    assert (await call(phone, "settings.update", {"initialize": True, "projectIds": ["p1"]}))["value"] == saved
    assert "error" in await call(phone, "settings.update", {"sessionOrders": {"p1": [None]}})
    assert (await call(desktop, "settings.get"))["value"] == saved


def test_sidebar_order_is_idempotent_and_validated():
    assert merge_sidebar_order({}, {"initialize": True, "projectIds": ["a", "a", "b"]}) == {"projectIds": ["a", "b"]}
    assert merge_sidebar_order({"projectIds": ["a"]}, {"initialize": True, "projectIds": ["b"]}) == {"projectIds": ["a"]}
    with pytest.raises(ValueError):
        merge_sidebar_order({}, {"projectIds": "bad"})
