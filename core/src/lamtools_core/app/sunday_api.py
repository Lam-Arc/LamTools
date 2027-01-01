"""Authenticated, versioned shell-facing capability API over the existing Core.

The public transport never starts an additional runtime, plugin, downloader
or Agent. Every operation executes through its existing owner.
"""
from __future__ import annotations

import hmac
import asyncio
import json
import logging
import os
import secrets
import threading
import uuid
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from ..config.root import atomic_write_text
from ..local_models.wav_jobs import WavJobs, WavRequest
from .sunday_native_bridge import NATIVE_OPERATIONS, NativeCapabilityBridge
from .sunday_capability_docs import CONTRACTS, skill_text, skill_bundle
from .sunday_preference_api import ALIASES as PREFERENCE_ALIASES, validate_request as validate_preference, project_response as preference_response
from pydantic import ValidationError

class SundayJSONResponse(JSONResponse):
    # Windows PowerShell 5.1 incorrectly assumes a legacy charset for a JSON
    # response without an explicit declaration, despite JSON being UTF-8.
    media_type = "application/json; charset=utf-8"


API_PREFIX = "/api/sunday/v1"
SUNDAY_API_MANIFEST_ENV = "SUNDAY_API_MANIFEST"
logger = logging.getLogger(__name__)


class SundayApiKey:
    """A single installation-owned key, never returned by capability discovery."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()

    def read(self) -> str:
        with self._lock:
            try:
                key = self.path.read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                key = "sun_" + secrets.token_urlsafe(32)
                try:
                    fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    return self.read()
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    stream.write(key + "\n")
                return key
            if not key.startswith("sun_") or len(key) < 40:
                raise ValueError("Sunday API key is invalid")
            return key

    def rotate(self) -> str:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            key = "sun_" + secrets.token_urlsafe(32)
            atomic_write_text(self.path, key + "\n")
            if os.name != "nt":
                self.path.chmod(0o600)
            return key

    def publish(self, url: str, *, requires_core_bearer: bool = False) -> Path | None:
        if not url:
            return None
        self.read()
        manifest = self.path.with_name("sunday-api.json").absolute()
        atomic_write_text(manifest, json.dumps({
            "version": 1, "base_url": url.rstrip("/"), "model_base_url": url.rstrip("/") + "/v1",
            "capability_base_url": url.rstrip("/") + API_PREFIX,
            "key_file": str(self.path.absolute()), "pid": os.getpid(),
            "requires_core_bearer": requires_core_bearer,
        }, indent=2) + "\n")
        return manifest

    def require(self, request: Request) -> None:
        auth = request.headers.getlist("authorization")
        # The Core listener owns Authorization in LAN mode. A separate
        # installation key is required here; never treat the Core token as it
        # or relax the outer middleware. An explicit malformed/duplicate key
        # must fail instead of silently falling back to the legacy Bearer.
        explicit = request.headers.getlist("x-sunday-api-key")
        if explicit:
            if len(explicit) == 1 and len(auth) <= 1 and hmac.compare_digest(
                explicit[0].encode("utf-8"), self.read().encode("utf-8")
            ):
                return
        elif len(auth) == 1:
            scheme, sep, value = auth[0].partition(" ")
            if sep and scheme.lower() == "bearer" and hmac.compare_digest(
                value.encode("utf-8"), self.read().encode("utf-8")
            ):
                return
        raise HTTPException(status_code=401, detail="Sunday API key required",
                            headers={"WWW-Authenticate": "Bearer"})


@contextmanager
def bind_shell_manifest(key: SundayApiKey, endpoint: str, *, requires_core_bearer: bool = False):
    """Bind this running Core's manifest (not its key) for its existing shell.

    Dev and Constant can coexist with different roots. A stale inherited
    manifest must not silently send an internal Agent's commands to the other
    installation. External agents still configure their own manifest path.
    """
    prior = os.environ.pop(SUNDAY_API_MANIFEST_ENV, None)
    try:
        try:
            key.read()
            manifest = key.publish(endpoint, requires_core_bearer=requires_core_bearer)
            if manifest is not None:
                os.environ[SUNDAY_API_MANIFEST_ENV] = str(manifest)
        except (OSError, ValueError):
            # Capability discovery is optional at startup; the normal UI must
            # remain usable. Do not leave an inherited destination in place.
            logger.warning("Sunday capability API manifest could not be initialized")
        yield
    finally:
        if prior is None:
            os.environ.pop(SUNDAY_API_MANIFEST_ENV, None)
        else:
            os.environ[SUNDAY_API_MANIFEST_ENV] = prior


# Capability groups expose product operations, not private transport controls
# (internal approval grants, permission mutation, raw execution, sync frames).
LIVE_GROUPS = {
    "easynet": "network", "libraryfs": "library", "artifact": "library",
    "attachment": "library", "project": "projects", "direct": "models",
    "config": "configuration", "goal": "automation", "arrange": "automation",
    "observer": "automation", "skill": "skills", "websearch": "network",
    "study": "study", "workflow": "workflow", "profile": "configuration",
    "library": "library", "plugin": "plugins",
}
# Existing host-owned controls retain their original user authorization path.
CONFIG_GROUPS = ("config.model", "config.provider", "config.adapter_profiles.",
                 "config.runtime_capabilities.", "config.resolved.get")
DESKTOP_GROUPS = {
    "models": (
        "status", "library_status", "library_import", "library_discover",
        "library_download", "library_transfer", "library_remove", "library_move",
        "library_connect", "library_configure", "library_save_configuration",
        "catalog_search", "catalog_detail", "catalog_link", "catalog_revisions",
        "hub_status", "hub_refresh", "hub_deploy", "discover", "pause_transfer",
        "resume_transfer", "stop", "verify", "switch_saved", "tide_vision_config",
        "gguf_projector", "retry", "tide_deploy", "tide_import", "storage",
        "deploy", "prepare", "start_saved", "import", "plan",
    ),
    "stt": ("status", "abort", "install", "install_turns", "cancel_install",
            "begin", "feed", "finish"),
    "tts": (
        "preferences_get", "preferences_set", "status", "cancel_install", "install", "start", "stream_start",
        "stream_append", "stream_finish", "export_start", "next", "stop",
        "workshop_import_voice", "workshop_download_status", "workshop_voices",
        "workshop_status", "workshop_transcribe", "workshop_transcript",
        "workshop_prepare", "workshop_download_prepare", "workshop_import_assets",
        "workshop_start", "workshop_cancel", "workshop_cancel_prepare", "workshop_apply",
    ),
}


def _live_group(name: str) -> str | None:
    if name == "workflow.human_task.timeout":  # private scheduler-only hook
        return None
    ns = name.partition(".")[0]
    if ns == "config" and not name.startswith(CONFIG_GROUPS):
        return None
    if ns == "library" and not name.startswith("library.wiki."):
        return None
    if ns == "plugin" and name not in {
        "plugin.list", "plugin.install", "plugin.uninstall", "plugin.update",
        "plugin.enable", "plugin.disable", "plugin.reload", "plugin.deps-status",
        "plugin.config.get", "plugin.config.update",
    }:
        return None
    return LIVE_GROUPS.get(ns)


def _live_names(context: Any) -> set[str]:
    # CORE_WORKBENCH_OPERATION_NAMES contains compatibility names that may
    # have no live executor in this edition. Advertise only executable owners.
    from .live.dispatch import _CORE_LIVE_OPERATION_EXECUTORS
    return (set(context.operations.list()) | set(_CORE_LIVE_OPERATION_EXECUTORS)
            | set(getattr(context.host, "product_operation_executors", {})))


from .conversation_api import OPERATIONS as CONVERSATION_OPERATIONS, execute_conversation


def capability_rows(context: Any, *, desktop_available: bool, native_available: bool = False) -> list[dict[str, Any]]:
    rows = []
    if getattr(context.host, "session_store", None) is not None:
        rows.extend({"name": name, "group": "conversation", "transport": "core", "method": "POST", "path": f"{API_PREFIX}/operations/{name}"} for name in CONVERSATION_OPERATIONS)
    for name in sorted(_live_names(context)):
        group = _live_group(name)
        if group:
            rows.append({"name": name, "group": group, "transport": "core",
                         "method": "POST", "path": f"{API_PREFIX}/operations/{name}"})
    if desktop_available:
        for group, actions in DESKTOP_GROUPS.items():
            for action in actions:
                name = f"{group}.{action}"
                rows.append({"name": name, "group": group, "transport": "desktop",
                             "method": "POST", "path": f"{API_PREFIX}/operations/{name}"})
        for action in ("generate_wav", "export_status", "export_cancel", "export_list"):
            name = f"tts.{action}"
            rows.append({"name": name, "group": "tts", "transport": "desktop",
                         "method": "POST", "path": f"{API_PREFIX}/operations/{name}"})
    for alias, owner in PREFERENCE_ALIASES.items():
        if owner in _live_names(context):
            rows.append({"name": alias, "group": "configuration", "transport": "core",
                         "method": "POST", "path": f"{API_PREFIX}/operations/{alias}"})
    if native_available:
        for name, group in NATIVE_OPERATIONS.items():
            rows.append({"name": name, "group": group, "transport": "native",
                         "method": "POST", "path": f"{API_PREFIX}/operations/{name}"})
    for row in rows:
        row["parameters"] = CONTRACTS.get(row["name"])
    return sorted(rows, key=lambda x: (x["group"], x["name"]))


DesktopAction = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


def create_sunday_router(*, key: SundayApiKey, context: Callable[[], Any],
                         desktop: DesktopAction | None = None,
                         wav_jobs: WavJobs | None = None,
                         native: NativeCapabilityBridge | None = None, mailbox_path: Path | None = None) -> APIRouter:
    router = APIRouter(prefix=API_PREFIX, dependencies=[Depends(key.require)], default_response_class=SundayJSONResponse)
    if wav_jobs is None and desktop is not None:
        wav_jobs = WavJobs(desktop)
        router.add_event_handler("shutdown", wav_jobs.close)

    def get_context() -> Any:
        try:
            return context()
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="Sunday Core is not ready") from exc

    @router.get("/info")
    async def api_info():
        return {"version": 1, "model_path": "/v1", "capability_path": API_PREFIX,
                "authentication": "Bearer", "key_scope": "installation"}

    @router.post("/key/rotate")
    async def rotate_key():
        return {"api_key": key.rotate(), "status": "rotated"}

    @router.get("/capabilities")
    async def capabilities(group: str | None = None):
        rows = capability_rows(get_context(), desktop_available=desktop is not None, native_available=native is not None)
        groups = sorted({row["group"] for row in rows})
        return {"version": "1", "groups": groups,
                "operations": [row for row in rows if group is None or group == row["group"]]}

    @router.get("/skills/bundle.zip")
    async def bundle():
        rows = capability_rows(get_context(), desktop_available=desktop is not None, native_available=native is not None)
        return Response(skill_bundle(rows), media_type="application/zip",
                        headers={"Content-Disposition": "attachment; filename=sunday-api-skills.zip"})

    @router.get("/skills/{group}", response_class=PlainTextResponse)
    async def skill(group: str):
        rows = [row for row in capability_rows(get_context(), desktop_available=desktop is not None, native_available=native is not None)
                if row["group"] == group]
        if not rows:
            raise HTTPException(status_code=404, detail="Capability group unavailable")
        return skill_text(group, rows)

    @router.post("/operations/{name}")
    async def operation(name: str, body: dict[str, Any]):
        group, _, action = name.partition(".")
        if name in NATIVE_OPERATIONS:
            if native is None:
                raise HTTPException(status_code=503, detail="Native desktop host unavailable")
            try:
                result = await native.call(name, body)
                if name == "library.transfer.pairing_ticket":
                    # The intentional response carries a live pairing credential.
                    # Never cache it or put it in discovery/skill output.
                    return SundayJSONResponse(result, headers={"Cache-Control": "no-store"})
                return result
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            except (OSError, TimeoutError, asyncio.IncompleteReadError) as exc:
                raise HTTPException(status_code=503, detail="Native desktop host unavailable") from exc
        if wav_jobs is not None and group == "tts":
            if action == "generate_wav":
                try:
                    request = WavRequest.model_validate(body)
                    return SundayJSONResponse(status_code=202, content=wav_jobs.submit(request))
                except FileExistsError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
                except OSError as exc:
                    raise HTTPException(status_code=507, detail="WAV job storage unavailable") from exc
                except (ValueError, ValidationError) as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
            if action == "export_list":
                return {"jobs": wav_jobs.list()}
            if action in {"export_status", "export_cancel"}:
                job_id = body.get("id")
                if not isinstance(job_id, str) or not job_id:
                    raise HTTPException(status_code=422, detail="WAV export job ID required")
                try:
                    return await wav_jobs.cancel(job_id) if action == "export_cancel" else wav_jobs.get(job_id)
                except KeyError as exc:
                    raise HTTPException(status_code=404, detail="WAV export job not found") from exc
        if desktop is not None and action in DESKTOP_GROUPS.get(group, ()):
            if "kind" in body or "action" in body:
                raise HTTPException(status_code=422, detail="Action is selected by the operation path")
            payload = ({"action": action, **body} if group == "models" else
                       {"action": "dictation" if group == "stt" else "read_aloud",
                        "request": {"kind": action, **body}})
            try:
                return await desktop(payload)
            except (TypeError, KeyError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        ctx = get_context()
        if name in CONVERSATION_OPERATIONS:
            return await execute_conversation(ctx, name, body, mailbox_path)
        owner = PREFERENCE_ALIASES.get(name)
        if owner is not None:
            if owner not in _live_names(ctx):
                raise HTTPException(status_code=404, detail="Capability unavailable")
            try:
                body = validate_preference(name, body)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif not _live_group(name) or name not in _live_names(ctx):
            raise HTTPException(status_code=404, detail="Capability unavailable")
        try:
            result = await ctx.host.execute(owner or name, request_id=uuid.uuid4().hex,
                                            params=body, context=ctx)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        for event in result.publish_events:
            await ctx.hub.publish(event)
        response = result.response
        if "error" in response:
            error = response["error"]
            data = error.get("data") or {}
            code = 409 if data.get("approval") else 422
            return SundayJSONResponse(status_code=code, content={"error": error})
        # This transport exposes domain operations, not the transport-bound
        # runtime-start/approval continuations of the private live protocol.
        if result.runtime_start is not None:
            raise HTTPException(status_code=501, detail="Operation requires a live connection")
        payload = response.get("result", {})
        if owner is not None:
            try:
                return preference_response(body["namespace"], payload)
            except ValueError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
        return payload

    return router
