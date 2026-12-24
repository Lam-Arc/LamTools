from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.sunday_api import SundayApiKey
from lamtools_core.app.sunday_model_gateway import create_model_gateway
from lamtools_core.llm import LLMResponse, LLMStreamEvent, LLMToolCall, LLMUsage


def test_gateway_enabled_model_catalog_and_stream(tmp_path):
    key = SundayApiKey(tmp_path / "key")
    seen = []

    class Client:
        async def complete(self, req):
            seen.append(req)
            return LLMResponse(content="ok", tool_calls=[LLMToolCall("call_1", "lookup", {"q": 42})],
                               usage=LLMUsage(3, 5), finish_reason="tool_calls")

        async def stream(self, req):
            seen.append(req)
            yield LLMStreamEvent(kind="thinking_delta", content="thought")
            yield LLMStreamEvent(kind="content_delta", content="answer")
            yield LLMStreamEvent(kind="tool_call_delta", metadata={"tool_calls_delta": [
                {"index": 0, "id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]})
            yield LLMStreamEvent(kind="finish", finish_reason="tool_calls", usage=LLMUsage(3, 5))

    records = [
        {"model_record_id": "record-a", "model_id": "duplicate", "provider_id": "provider-a",
         "display_name": "A", "output_type": "text", "capability": "vision", "context_window": 64000},
        {"model_record_id": "record-b", "model_id": "duplicate", "provider_id": "provider-b",
         "display_name": "B", "output_type": "text", "capability": "text"},
        {"model_record_id": "audio-a", "model_id": "audio", "provider_id": "provider-b",
         "display_name": "Audio", "output_type": "audio", "capability": "audio"},
    ]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key, service=lambda: SimpleNamespace(catalog=lambda: {"models": records}), client=Client()))
    auth = {"Authorization": "Bearer " + key.read()}
    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 401
        models = client.get("/v1/models", headers=auth).json()["data"]
        assert [m["id"] for m in models] == ["record-a", "record-b", "audio-a"]
        data = {"model": "record-a", "messages": [{"role": "user", "content": [
            {"type": "text", "text": "Describe"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}],
            "tools": [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}],
            "max_tokens": 128, "temperature": 0.3}
        res = client.post("/v1/chat/completions", headers=auth, json=data)
        assert res.status_code == 200, res.text
        assert res.json()["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] == '{"q": 42}'
        assert seen[-1].model == "record-a" and seen[-1].messages[0].content == data["messages"][0]["content"]
        assert seen[-1].tools == data["tools"] and seen[-1].max_tokens == 128
        res = client.post("/v1/chat/completions", headers=auth, json={**data, "stream": True, "stream_options": {"include_usage": True}})
        assert "reasoning_content" in res.text and "answer" in res.text and "tool_calls" in res.text
        assert "total_tokens" in res.text and res.text.endswith("data: [DONE]\n\n")
        for model, code in [("duplicate", 409), ("disabled", 404), ("audio-a", 422)]:
            assert client.post("/v1/chat/completions", headers=auth, json={**data, "model": model}).status_code == code

def test_project_scope_is_selected_without_changing_global_model(tmp_path):
    key = SundayApiKey(tmp_path / "key")
    scopes = []
    class Client:
        def __init__(self, root=None):
            self.root = root
        def with_runtime_options(self, *, work_root):
            return Client(work_root)
        async def complete(self, req):
            scopes.append((self.root, req.model))
            return LLMResponse(content="ok")
    def catalog(*, work_root=None):
        model = "project-model" if work_root == "E:/Project" else "global-model"
        return {"models": [{"model_record_id": model, "model_id": model, "provider_id": "p",
                            "display_name": model, "output_type": "text", "capability": "text"}]}
    async def project(id_):
        return SimpleNamespace(work_root="E:/Project") if id_ == "project-1" else None
    app = FastAPI()
    app.include_router(create_model_gateway(key=key,
        service=lambda: SimpleNamespace(catalog=catalog), client=Client(),
        project_store=lambda: SimpleNamespace(get=project)))
    auth = {"Authorization": "Bearer " + key.read()}
    with TestClient(app) as http:
        assert http.get("/v1/models", headers=auth).json()["data"][0]["id"] == "global-model"
        assert http.get("/v1/models?project_id=project-1", headers=auth).json()["data"][0]["id"] == "project-model"
        request = {"model": "project-model", "messages": [{"role": "user", "content": "test"}]}
        assert http.post("/v1/chat/completions", headers=auth, json=request).status_code == 404
        response = http.post("/v1/chat/completions", headers=auth, json={**request, "project_id": "project-1"})
        assert response.status_code == 200, response.text
        assert scopes == [("E:/Project", "project-model")]
        assert http.get("/v1/models?project_id=not-found", headers=auth).status_code == 404
