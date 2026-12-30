"""User-only short-lived AI tool. No thread, agent loop, file or memory writes."""
import asyncio
from contextlib import aclosing
from typing import Callable
from uuid import uuid4
import json
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from ..llm import ChatMessage, LLMRequest

class QuickAsk(BaseModel):
    text: str = Field(min_length=1, max_length=50000)
    image_url: str | None = Field(default=None, max_length=32000000)

def quick_tool_router(client, catalog: Callable, default_model: Callable[[], str]):
    router = APIRouter()
    @router.post("/quick/ask")
    async def ask(body: QuickAsk):
        if body.image_url and not body.image_url.startswith("data:image/png;base64,"):
            raise HTTPException(422, "截图格式无效，需要 PNG 图像。")
        # Configuration files and local model metadata can be slow to read.
        # Resolve the exact record before testing eligibility: a duplicate
        # provider-facing model name must never redirect a screenshot.
        def resolve():
            model_ref = default_model()
            rows = catalog()
            return next((m for m in rows if m["model_record_id"] == model_ref), None), rows

        selected, rows = await asyncio.to_thread(resolve)
        if not rows:
            raise HTTPException(422, "没有可用的兼容模型，请先在模型与供应商中启用文本或多模态模型。")
        if selected is None:
            raise HTTPException(422, "当前聊天模型不可用，请在模型与供应商中重新选择。")
        if selected.get("output_type") != "text":
            raise HTTPException(422, "当前聊天模型不支持文本回复，请切换聊天模型。")
        if not (selected.get("has_api_key") or selected.get("key_optional")):
            raise HTTPException(422, "当前聊天模型未配置 API Key，请检查供应商设置。")
        if body.image_url and selected.get("capability") != "multimodal":
            raise HTTPException(422, "当前聊天模型不支持此请求。请切换到支持图像的聊天模型后重试。")
        content = body.text
        if body.image_url:
            content = [{"type":"text", "text":body.text}, {"type":"image_url", "image_url":{"url":body.image_url}}]
        request = LLMRequest(model=selected["model_record_id"], messages=[
            ChatMessage(role="system", content="Answer the user's immediate question directly and concisely. Use the provided screenshot only as context. Do not run tools or retain memory."),
            ChatMessage(role="user", content=content),
        ], metadata={"_runtime_session_id":"sunday-quick:" + uuid4().hex, "thinking_enabled":False})
        def line(value):
            return json.dumps(value, ensure_ascii=False) + "\n"
        async def stream():
            terminal = False
            try:
                async with aclosing(client.stream(request)) as events:
                    async for event in events:
                        if event.kind == "content_delta" and event.content:
                            yield line({"delta":event.content})
                        if event.kind == "error":
                            yield line({"error":"模型请求失败"})
                            return
                        if event.finish_reason or event.kind in {"finish", "done"}:
                            terminal = True
                yield line({"done":True} if terminal else {"error":"模型连接提前结束，未收到完整回复。"})
            except Exception as exc:
                yield line({"error":f"模型请求失败: {type(exc).__name__}"})
        return StreamingResponse(stream(), media_type="application/x-ndjson", headers={"Cache-Control":"no-store"})
    return router
