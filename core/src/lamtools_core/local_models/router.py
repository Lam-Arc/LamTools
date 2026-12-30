"""Desktop-only model manager. No public RPC methods or arbitrary executable arguments."""
# (服务控制经独立的桌面临时令牌进行，不对浏览器和配对设备开放。)
from __future__ import annotations

from collections.abc import Callable
import json
import secrets

from fastapi import APIRouter, HTTPException, Request
import httpx

from .runtime import DesktopModels
from .speech_download import SpeechTransferManager, managed_speech_scope


def create_router(models: DesktopModels, token: str, *,
                  speech_transfers: Callable[[], SpeechTransferManager | None] | None = None) -> APIRouter:
    router = APIRouter()

    @router.post("/local-models")
    async def command(request: Request) -> dict:
        if (not token or not request.client or request.client.host != "127.0.0.1"
                or not secrets.compare_digest(token.encode(), request.headers.get("X-Sunday-Models", "").encode())):
            raise HTTPException(status_code=403)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise TypeError
            with managed_speech_scope(speech_transfers() if speech_transfers else None):
                return await models.action(body)
        except (TypeError, KeyError, json.JSONDecodeError, UnicodeDecodeError):
            return {"error": "无法读取本地服务的响应。"}
        except (httpx.HTTPError, TimeoutError, OSError):
            return {"error": "本机服务没有响应，请检查端口、服务状态和文件访问权限。"}
        except ValueError as e:
            return {"error": str(e)}

    return router
