"""Tests for the jsonc ProviderStore (providers/*.jsonc)."""
from __future__ import annotations

from pathlib import Path

import pytest

from lamtools_core.config.provider_store import (
    MASKED_API_KEY,
    ProviderConfig,
    ProviderStore,
    mask_api_key,
    slugify,
)


def _write_provider(config_root: Path, provider_id: str, *, name: str = "", api_key: str = "", base_url: str = "", is_default: bool = False, extra: str | None = None) -> None:
    name = name or provider_id
    content = (
        "{\n"
        f'  "id": "{provider_id}",\n'
        f'  "name": "{name}",\n'
        f'  "api_type": "openai",\n'
        f'  "base_url": "{base_url}",\n'
        f'  "api_key": "{api_key}",\n'
        f'  "is_default": {str(is_default).lower()}'
    )
    if extra:
        content += ",\n" + extra
    content += "\n}\n"
    path = config_root / "providers" / f"{provider_id}.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_slugify_keeps_ascii_cjk_and_collapses_rest() -> None:
    assert slugify("OpenCode Zen") == "OpenCode-Zen"
    assert slugify("讯飞 MaaS") == "讯飞-MaaS"
    assert slugify("a/b:c") == "a-b-c"
    assert slugify("   ") == "provider"


def test_mask_api_key() -> None:
    assert mask_api_key("sk-secret") == MASKED_API_KEY
    assert mask_api_key("") == ""


def test_provider_store_lists_and_gets_by_id_and_name(isolated_config_root: Path) -> None:
    _write_provider(
        isolated_config_root, "opencode-zen", name="OpenCode Zen",
        api_key="sk-zen", base_url="https://opencode.ai/zen/v1",
        extra='  "adapter_profile_id": "openai-chat"',
    )
    store = ProviderStore()
    providers = store.list_sync()
    assert len(providers) == 1

    provider = providers[0]
    assert provider.id == "opencode-zen"
    assert provider.name == "OpenCode Zen"
    assert provider.api_key == "sk-zen"
    assert provider.adapter_profile_id == "openai-chat"

    assert store.get_sync("opencode-zen").name == "OpenCode Zen"
    assert store.get_sync("OpenCode Zen").id == "opencode-zen"
    assert store.get_sync("missing") is None


def test_provider_store_default_and_single_fallback(isolated_config_root: Path) -> None:
    _write_provider(isolated_config_root, "a", name="Provider A", api_key="k1")
    assert ProviderStore().default_sync().id == "a"  # single provider fallback

    _write_provider(isolated_config_root, "b", name="Provider B", api_key="k2", is_default=True)
    assert ProviderStore().default_sync().id == "b"  # explicit default wins

    _write_provider(isolated_config_root, "c", name="Provider C", api_key="k3")
    assert ProviderStore().default_sync().id == "b"


def test_provider_store_write_round_trip_and_scope(isolated_config_root: Path, tmp_path: Path) -> None:
    store = ProviderStore()
    provider = ProviderConfig(
        id="custom",
        name="Custom",
        api_type="anthropic",
        base_url="https://custom.test/v1",
        api_key="sk-custom",
    )
    path = store.write(provider, scope="global", work_root=None)
    assert path == isolated_config_root / "providers" / "custom.jsonc"
    assert path.is_file()

    written = store.get_sync("custom")
    assert written.api_type == "anthropic"
    assert written.base_url == "https://custom.test/v1"
    assert written.api_key == "sk-custom"

    project_path = store.write(provider, scope="project", work_root=tmp_path / "project")
    assert project_path == tmp_path / "project" / ".lam" / "config" / "providers" / "custom.jsonc"
    assert project_path.is_file()

    # Project scope overrides global on read.
    project_provider = store.get_sync("custom", work_root=tmp_path / "project")
    assert project_provider.source_path == str(project_path)


def test_provider_store_canonical_adapter_customization_roundtrips(isolated_config_root: Path) -> None:
    store = ProviderStore()
    provider = ProviderConfig(
        id="custom-profile",
        name="Custom Profile",
        base_url="https://custom.test/v1",
        adapter_profile_id="openai-chat",
        request_body={"provider_flag": True},
        adapter_profile_override={"request": {"unsupported_fields": ["temperature"]}},
        reasoning={"off_supported": False},
    )

    path = store.write(provider, scope="global", work_root=None)
    loaded = ProviderStore().get_sync(provider.id)

    assert loaded is not None
    assert loaded.request_body == {"provider_flag": True}
    assert loaded.reasoning == {"off_supported": False}
    assert loaded.to_extra()["adapter_profile_override"]["request"]["body"] == {"provider_flag": True}
    raw = path.read_text(encoding="utf-8")
    assert '"request_body"' in raw
    assert '"reasoning"' in raw


# user:“该修就修”+(验证失败不写配置，同一次保存重试拿到同一份供应商和模型。)
@pytest.mark.asyncio
async def test_onboarding_provider_save_checks_credentials_and_is_idempotent(
    isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    from lamtools_core.config import provider_probe
    from lamtools_core.config.operations import build_config_operation_catalog

    probe = AsyncMock(side_effect=[{"state": "unauthorized"}, {"state": "ok"}])
    monkeypatch.setattr(provider_probe, "probe_provider", probe)
    catalog = build_config_operation_catalog()
    payload = {
        "onboarding_request_id": "201a858c-8894-4569-aa1b-d71b29289a14",
        "name": "Example", "base_url": "https://example.test/v1", "api_key": "key",
        "models": [{"model_id": "chat", "is_default": True}],
    }
    rejected = await catalog.execute("config.provider.create", payload)
    assert rejected.status == "error"
    assert not ProviderStore().list_sync()

    created = await catalog.execute("config.provider.create", payload)
    replayed = await catalog.execute("config.provider.create", payload)
    assert created.status == replayed.status == "ok"
    assert created.payload == replayed.payload
    assert len(ProviderStore().list_sync()) == 1
    assert len(replayed.payload["models"]) == 1
    assert probe.await_count == 2


@pytest.mark.asyncio
async def test_onboarding_provider_check_uses_same_proxy_as_chat(
    isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from lamtools_core.config.network import NETWORK_NAMESPACE
    from lamtools_core.config.operations import build_config_operation_catalog
    from lamtools_core.config.settings_store import set_setting

    requests: list[bytes] = []

    async def respond(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request = await reader.readuntil(b"\r\n\r\n")
        requests.append(request)
        body = b'{"data":[{"id":"test-model"}]}'
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                     + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                     + body)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    # No real service is contacted: the local proxy only emits one fixture.
    # An inherited process proxy must never override Sunday settings.
    proxy = await asyncio.start_server(respond, "127.0.0.1", 0)
    try:
        port = proxy.sockets[0].getsockname()[1]
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "")
        set_setting(NETWORK_NAMESPACE, {"proxy": f"http://127.0.0.1:{port}"})
        result = await build_config_operation_catalog().execute("config.provider.create", {
            "onboarding_request_id": "da5ef443-c21d-4541-81e3-0e355103fa62",
            "name": "Local fixture", "base_url": "http://models.invalid/v1/",
            "api_key": "test-only",
            "models": [{"model_id": "test-model"}],
        })
        assert result.status == "ok", result.payload
        assert len(ProviderStore().list_sync()) == 1
        assert len(requests) == 1
        assert requests[0].startswith(b"GET http://models.invalid/v1/models HTTP/1.1\r\n")
        assert b"authorization: bearer test-only" in requests[0].lower()
    finally:
        proxy.close()
        await proxy.wait_closed()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("http_status", "body", "expected_reason"),
    [
        (200, b'{"data":[]}', None),
        (200, b"<html>sign in</html>", "API"),
        (401, b"do-not-echo-this-body", "API Key"),
        (403, b"do-not-echo-this-body", "API Key"),
        (404, b"route unsupported", None),
        (405, b"route unsupported", None),
        (429, b"do-not-echo-this-body", "429"),
        (503, b"do-not-echo-this-body", "503"),
    ],
)
async def test_onboarding_provider_check_normalizes_inference_urls_and_reports_status(
    isolated_config_root: Path, http_status: int, body: bytes, expected_reason: str | None,
) -> None:
    import asyncio

    from lamtools_core.config.operations import build_config_operation_catalog

    requests: list[bytes] = []

    async def respond(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        requests.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(f"HTTP/1.1 {http_status} Fixture\r\nContent-Length: {len(body)}\r\n"
                     "Connection: close\r\n\r\n".encode() + body)
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    try:
        port = server.sockets[0].getsockname()[1]
        base_url = f"http://127.0.0.1:{port}/prefix/v1"
        result = await build_config_operation_catalog().execute("config.provider.create", {
            "onboarding_request_id": "e184b3d8-beb8-4fff-b6e7-cce606466117",
            "name": "Local fixture", "base_url": base_url + "/chat/completions/",
            "api_key": "test-only",
            "models": [{"model_id": "test-model"}],
        })
        assert len(requests) == 1
        assert requests[0].startswith(b"GET /prefix/v1/models HTTP/1.1\r\n")
        if expected_reason is None:
            assert result.status == "ok", result.payload
            assert ProviderStore().list_sync()[0].base_url == base_url
        else:
            assert result.status == "error"
            error = result.payload["error"]
            assert expected_reason in error
            assert "do-not-echo-this-body" not in error
            assert not ProviderStore().list_sync()
    finally:
        server.close()
        await server.wait_closed()


def test_onboarding_model_validation_through_desktop_websocket(
    tmp_path: Path, isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from fastapi.testclient import TestClient

    from lamtools_core.app.http_agent_app import create_core_agent_http_app

    requests: list[str] = []

    class FixtureHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append(self.path)
            status = 429 if len(requests) == 1 else 200
            body = b"never expose upstream content" if status == 429 else b'{"data":[{"id":"fixture-chat"}]}'
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    app = create_core_agent_http_app(
        model_id="", core_db=tmp_path / "core.db", data_dir=tmp_path / "data",
        work_root=tmp_path / "workspace",
    )

    def rpc(socket, serial: int, method: str, params: dict) -> dict:
        socket.send_json({"id": serial, "method": method, "params": params})
        while True:
            res = socket.receive_json()
            if res.get("id") == serial:
                return res

    with ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler) as service:
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            port = service.server_address[1]
            draft = {
                "onboarding_request_id": "da5ef443-c21d-4549-81e3-0e355103fa62",
                "name": "Desktop fixture", "base_url": f"http://127.0.0.1:{port}/custom/v1/responses/",
                "api_key": "dummy-secret", "models": [{"model_id": "fixture-chat", "is_default": True}],
            }
            with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as socket:
                assert rpc(socket, 0, "initialize", {"clientInfo": {"name": "validation-test"}})["result"]
                failed = rpc(socket, 1, "config.provider.create", draft)
                assert "429" in failed["error"]["message"]
                assert "never expose upstream content" not in str(failed)
                assert not ProviderStore().list_sync()
                accepted = rpc(socket, 2, "config.provider.create", draft)
                replayed = rpc(socket, 3, "config.provider.create", draft)
                assert accepted["result"] == replayed["result"]
                assert accepted["result"]["provider"]["base_url"] == f"http://127.0.0.1:{port}/custom/v1"
                assert accepted["result"]["models"][0]["model_id"] == "fixture-chat"
                assert "dummy-secret" not in str(accepted)
                assert requests == ["/custom/v1/models", "/custom/v1/models"]
        finally:
            service.shutdown()
            thread.join(timeout=2)


@pytest.mark.asyncio
async def test_provider_operations_promote_customization_from_ui_extra(isolated_config_root: Path) -> None:
    from lamtools_core.config.operations import build_config_operation_catalog

    catalog = build_config_operation_catalog()
    created = await catalog.execute("config.provider.create", {
        "id": "ui-extra",
        "name": "UI Extra",
        "base_url": "https://example.test/v1",
        "api_key": "secret",
        "extra": {
            "adapter_profile_id": "openai-chat",
            "request_body": {"provider_flag": True},
            "adapter_profile_override": {"request": {"unsupported_fields": ["temperature"]}},
            "reasoning": {"off_supported": False},
        },
    })
    assert created.status == "ok", created.payload
    provider = ProviderStore().get_sync("ui-extra")
    assert provider is not None
    assert provider.request_body == {"provider_flag": True}
    assert provider.reasoning == {"off_supported": False}

    updated = await catalog.execute("config.provider.update", {
        "provider_id": provider.id,
        "extra": {
            "adapter_profile_id": "qwen",
            "request_body": {"provider_flag": False},
            "reasoning": {"off_supported": True},
        },
    })
    assert updated.status == "ok", updated.payload
    provider = ProviderStore().get_sync("ui-extra")
    assert provider is not None
    assert provider.adapter_profile_id == "qwen"
    assert provider.request_body == {"provider_flag": False}
    assert provider.reasoning == {"off_supported": True}

def test_provider_store_serialization_keeps_masked_key_out_of_listing(isolated_config_root: Path) -> None:
    _write_provider(isolated_config_root, "p1", name="P1", api_key="super-secret-key")
    providers = ProviderStore().list_sync()
    assert providers[0].masked().api_key == MASKED_API_KEY
    assert providers[0].api_key == "super-secret-key"


def test_unified_config_dir_overrides_legacy_providers(isolated_config_root: Path, monkeypatch) -> None:
    """Regression: the unified config dir is where new writes land, so it must
    override the legacy {lam_home}/config/providers fallback.
    """
    import os

    legacy_providers = Path(os.environ["LAMTOOLS_HOME"]) / "config" / "providers"
    legacy_providers.mkdir(parents=True, exist_ok=True)
    (legacy_providers / "stale.jsonc").write_text(
        '{\n'
        '  "id": "stale",\n'
        '  "name": "Stale Provider",\n'
        '  "api_type": "openai",\n'
        '  "base_url": "https://stale.test/v1",\n'
        '  "api_key": "stale-key"\n'
        '}\n',
        encoding="utf-8",
    )
    _write_provider(
        isolated_config_root, "stale", name="Fresh Provider",
        api_key="fresh-key", base_url="https://fresh.test/v1",
    )

    provider = ProviderStore().get_sync("stale")
    assert provider is not None
    assert provider.name == "Fresh Provider"
    assert provider.api_key == "fresh-key"
    assert provider.base_url == "https://fresh.test/v1"
