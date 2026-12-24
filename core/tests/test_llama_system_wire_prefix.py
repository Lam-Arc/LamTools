
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig

def client(runtime):
    return CoreHttpLLMClient(config=LLMConfig(provider_name="Test",provider_id="p",
        provider_api_type="openai-compatible",base_url="http://127.0.0.1:54321/v1",
        api_key="",model_record_id="m",model_id="m",display_name="Test",
        provider_extra={"local_runtime":runtime,"local_ref":"stable"} if runtime else {},
        capability="text"),adapter_profile={"protocol":"openai-chat-completions"},
        thinking_enabled=False,thinking_budget=0,max_tokens=32,temperature=.2)

def test_managed_llama_single_system_prefix_preserves_all_instructions_and_history():
    source=[ChatMessage(role="system",content="general"),
            ChatMessage(role="user",content="old user"),
            ChatMessage(role="assistant",content="old answer"),
            ChatMessage(role="system",content="current context"),
            ChatMessage(role="user",content="latest"),
            ChatMessage(role="system",content="tail instructions")]
    request=LLMRequest(messages=source,model="m")
    actual=client("llama")._assemble_request(request,stream=True)["payload"]["messages"]
    assert actual[0]["role"]=="system"
    assert actual[0]["content"]=="general\n\ncurrent context\n\ntail instructions"
    assert [m["role"] for m in actual]==["system","user","assistant","user"]
    assert [m["content"] for m in actual[1:]]==["old user","old answer","latest"]
    assert [m.role for m in source]==["system","user","assistant","system","user","system"]
    assert client("llama")._assemble_request(request,stream=True)["payload"]["chat_template_kwargs"]["enable_thinking"] is False
    normal=client("")._assemble_request(request,stream=True)["payload"]["messages"]
    assert [m["role"] for m in normal]==[m.role for m in source]
