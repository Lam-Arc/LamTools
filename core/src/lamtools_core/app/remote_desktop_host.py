"""Local CrossDesk registration for the existing Sunday device connection."""

import hmac
from pathlib import Path
from threading import RLock

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from lamtools_core.plugin_system.secrets import PluginSecretStore


class HostConnection(BaseModel):
    deviceId: str = Field(pattern=r"^[0-9]{9}$")
    password: str = Field(min_length=6, max_length=6)


class SavedHostConnection(HostConnection):
    needsPasswordRotation: bool = False


def create_remote_desktop_host_router(data_dir: Path, local_token: str) -> APIRouter:
    router = APIRouter(prefix="/remote-desktop")
    store = PluginSecretStore(data_dir / "remote-desktop").view("crossdesk")
    registration = RLock()

    def read() -> SavedHostConnection | None:
        saved = store.get("host")
        return SavedHostConnection.model_validate_json(saved) if saved else None

    def require_local_setup(token: str) -> None:
        if not local_token or not hmac.compare_digest(token.encode(), local_token.encode()):
            raise HTTPException(403, "请在被控电脑上设置本机远控")

    @router.get("/host")
    def identity():
        connection = read()
        status = {"deviceId": connection.deviceId if connection else None}
        if connection and connection.needsPasswordRotation:
            status["needsPasswordRotation"] = True
        return status

    @router.put("/host")
    def register(connection: HostConnection, x_sunday_local_host: str = Header(default="")):
        require_local_setup(x_sunday_local_host)
        with registration:
            existing = read()
            if (existing and existing.needsPasswordRotation
                    and hmac.compare_digest(connection.password.encode(), existing.password.encode())):
                raise HTTPException(409, "请先在 CrossDesk 更换本机连接密码，再回到 Sunday 登记新密码")
            store.set("host", connection.model_dump_json())
        return {"deviceId": connection.deviceId}

    @router.delete("/host", status_code=204)
    def unregister(x_sunday_local_host: str = Header(default="")):
        require_local_setup(x_sunday_local_host)
        with registration:
            existing = read()
            if existing and existing.needsPasswordRotation:
                raise HTTPException(409, "请先在 CrossDesk 更换本机连接密码")
            store.delete("host")

    # Sunday can stop issuing the shared credential, but only the CrossDesk host
    # can end its existing sessions and invalidate its old password.
    @router.post("/host/revoke")
    def revoke(x_sunday_local_host: str = Header(default="")):
        require_local_setup(x_sunday_local_host)
        with registration:
            connection = read()
            if connection and not connection.needsPasswordRotation:
                connection.needsPasswordRotation = True
                store.set("host", connection.model_dump_json())
            return {"deviceId": connection.deviceId if connection else None,
                    "needsPasswordRotation": bool(connection)}

    # user:“这些配对不是单独的，整个 Sunday 的配对体系是统一的”+(跟现有配对传输走同一个 Core 通道)。
    @router.get("/connect")
    def connect(response: Response):
        with registration:
            connection = read()
            if connection is None:
                raise HTTPException(404, "这台电脑尚未在 Sunday 设置远控")
            if connection.needsPasswordRotation:
                raise HTTPException(423, "这台电脑已暂停配对远控，请在电脑上更换 CrossDesk 密码后重新登记")
            response.headers["Cache-Control"] = "no-store"
            return connection.model_dump(exclude={"needsPasswordRotation"})

    return router
