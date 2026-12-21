"""Test desktop cloud provider wire contracts without real accounts or network."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from lamtools_core.config.provider_probe import probe_provider
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig

@pytest.fixture(autouse=True)
def disable_forensics(monkeypatch):
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")


AZURE = "https://sun.openai.azure.com/openai/v1"
VERTEX = "https://us-central1-aiplatform.googleapis.com/v1/projects/sun/locations/us-central1/publishers/google"
MANTLE = "https://bedrock-mantle.us-east-1.api.aws/v1"
RUNTIME = "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1"
GOOGLE = "https://generativelanguage.googleapis.com"
GEMINI = {"protocol": "gemini-generative-language", "endpoint": "/v1beta/models/{model}:generateContent",
          "stream_endpoint": "/v1beta/models/{model}:streamGenerateContent?alt=sse"}
VERTEX_PROFILE = {**GEMINI, "auth": "bearer", "endpoint": "/models/{model}:generateContent",
                  "stream_endpoint": "/models/{model}:streamGenerateContent?alt=sse"}
MOCK_KEY = "synthetic-token"
CHAT = {"choices": [{"message": {"content": "done"}}]}
GENERATE = {"candidates": [{"content": {"parts": [{"text": "done"}]}}]}


@pytest.mark.parametrize(("base", "profile", "model", "path", "header", "value", "body"), [
    (AZURE, {"auth": "api-key"}, "my-deployment", "/chat/completions", "api-key", MOCK_KEY, CHAT),
    (VERTEX, VERTEX_PROFILE, "gemini-2.5-flash", "/models/gemini-2.5-flash:generateContent",
     "authorization", "Bearer " + MOCK_KEY, GENERATE),
    (MANTLE, {}, "model-id", "/chat/completions", "authorization", "Bearer " + MOCK_KEY, CHAT),
    (RUNTIME, {}, "model-id", "/chat/completions", "authorization", "Bearer " + MOCK_KEY, CHAT),
    (GOOGLE, GEMINI, "gemini-2.5-flash", "/v1beta/models/gemini-2.5-flash:generateContent",
     "x-goog-api-key", MOCK_KEY, GENERATE),
])
def test_complete_uses_cloud_wire_contract(base, profile, model, path, header, value, body):
    client_factory = httpx.AsyncClient
    seen = []
    def handle(request):
        seen.append(request)
        assert request.method == "POST"
        assert request.url == httpx.URL(base + path)
        assert request.headers[header] == value
        for other in {"api-key", "x-goog-api-key", "x-api-key", "authorization"} - {header}:
            assert other not in request.headers
        if body is CHAT:
            assert json.loads(request.content)["model"] == model
        return httpx.Response(200, json=body)
    config = LLMConfig("Fixture", "provider", "openai", base, MOCK_KEY, "record", model, "Fixture")
    with patch("lamtools_core.llm.http_client.httpx_client_kwargs", return_value={}), \
            patch("lamtools_core.config.provider_probe.httpx_client_kwargs", return_value={}), \
            patch.object(httpx, "AsyncClient", lambda **opts:
            client_factory(transport=httpx.MockTransport(handle), **opts)):
        client = CoreHttpLLMClient(config=config, adapter_profile=profile, thinking_enabled=False,
                                   thinking_budget=0, max_tokens=32, temperature=0)
        result = asyncio.run(client.complete(LLMRequest(messages=[ChatMessage(role="user", content="hello")], model=model)))
    assert len(seen) == 1 and result.content == "done"


@pytest.mark.parametrize(("base", "profile", "path", "header", "value"), [
    (AZURE, {"auth": "api-key"}, "/models", "api-key", MOCK_KEY),
    (MANTLE, {}, "/models", "authorization", "Bearer " + MOCK_KEY),
    (GOOGLE, {}, "/v1beta/models", "x-goog-api-key", MOCK_KEY),
    ("https://example.invalid/proxy", {"protocol": "gemini"}, "/v1beta/models", "x-goog-api-key", MOCK_KEY),
    ("https://example.invalid/proxy/v1beta", {"protocol": "gemini"}, "/models", "x-goog-api-key", MOCK_KEY),
    ("https://example.invalid/anthropic", {"protocol": "anthropic-messages", "auth": "x-api-key",
                                           "endpoint": "/v1/messages"}, "/v1/models", "x-api-key", MOCK_KEY),
    (VERTEX, VERTEX_PROFILE, None, None, None),
    ("https://us-south.ml.cloud.ibm.com/ml/v1", {"transport": "watsonx-chat"}, None, None, None),
    ("https://sap.example.invalid/v2/inference/deployments/sample", {"transport": "sap-responses"}, None, None, None),
    (VERTEX.replace("/publishers/google", "/publishers/anthropic"),
     {"protocol": "anthropic-messages", "transport": "vertex-anthropic", "auth": "bearer"}, None, None, None),
    (RUNTIME, {}, None, None, None),
])
def test_probe_uses_list_contract_or_skips_unsupported_list(base, profile, path, header, value):
    async_client = httpx.AsyncClient
    observations = []
    def handle(request):
        observations.append(request)
        assert path is not None
        assert request.url == httpx.URL(base + path)
        assert request.headers[header] == value
        return httpx.Response(200, json={"models": [{"id": "only-model"}]})
    with patch("lamtools_core.llm.http_client.httpx_client_kwargs", return_value={}), \
            patch("lamtools_core.config.provider_probe.httpx_client_kwargs", return_value={}), \
            patch.object(httpx, "AsyncClient", lambda **opts:
            async_client(transport=httpx.MockTransport(handle), **opts)):
        result = asyncio.run(probe_provider(SimpleNamespace(base_url=base, api_type="openai", api_key=MOCK_KEY,
                                                            adapter_profile_override=profile)))
    if path is None:
        assert result["state"] == "no_model_list" and result["reason"] == "unsupported_list"
        assert observations == []
    else:
        assert result["state"] == "ok" and result["model_count"] == 1
        assert len(observations) == 1


def test_desktop_config_route_streams_vertex_with_bearer():
    from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient

    model = "gemini-2.5-flash"
    cfg = LLMConfig("Vertex", "vertex", "openai", VERTEX, MOCK_KEY, "record", model, "Fixture",
                    provider_extra={"adapter_profile_id": "gemini", "adapter_profile_override": VERTEX_PROFILE})
    adapter_dir = Path(__file__).resolve().parents[1] / "config" / "llm_adapters"
    raw = {"candidates": [{"content": {"parts": [{"text": "done"}]}, "finishReason": "STOP"}]}
    seen = []
    async_client = httpx.AsyncClient
    def handle(req):
        seen.append(req.url)
        assert req.headers["authorization"] == "Bearer " + MOCK_KEY
        assert "x-goog-api-key" not in req.headers
        assert json.loads(req.content)["contents"][0]["parts"] == [{"text": "hello"}]
        return httpx.Response(200, text="data: " + json.dumps(raw) + "\n\n",
                              headers={"Content-Type": "text/event-stream"})
    async def route():
        client = CoreConfigRoutingLLMClient(default_model_ref="record", adapter_dirs=(adapter_dir,))
        req = LLMRequest(messages=[ChatMessage(role="user", content="hello")])
        return [event async for event in client.stream(req)]
    with patch("lamtools_core.app.http_agent_app.load_llm_config", return_value=cfg), \
            patch("lamtools_core.llm.http_client.httpx_client_kwargs", return_value={}), \
            patch("lamtools_core.llm.http_client.CoreHttpLLMClient._record_usage"), \
            patch.object(httpx, "AsyncClient", lambda **opts:
                         async_client(transport=httpx.MockTransport(handle), **opts)):
        events = asyncio.run(route())
    assert seen == [httpx.URL(VERTEX + "/models/gemini-2.5-flash:streamGenerateContent?alt=sse")]
    assert [event.content for event in events if event.kind == "content_delta"] == ["done"]


def test_azure_probe_does_not_forward_key_across_redirect_origin():
    async_client = httpx.AsyncClient
    seen = []
    def handle(req):
        seen.append(req.url)
        assert req.headers["api-key"] == MOCK_KEY
        return httpx.Response(302, headers={"Location": "https://other.test/models"})
    with patch("lamtools_core.config.provider_probe.httpx_client_kwargs", return_value={}), \
            patch.object(httpx, "AsyncClient", lambda **opts:
                         async_client(transport=httpx.MockTransport(handle), **opts)):
        result = asyncio.run(probe_provider(SimpleNamespace(base_url=AZURE, api_type="openai", api_key=MOCK_KEY,
                                                            adapter_profile_override={"auth": "api-key"})))
    assert seen == [httpx.URL(AZURE + "/models")]
    assert result["reason"] == "redirect"
