"""Opt-in timing for one local QA run; no media, payloads, or identifiers beyond this run."""
from contextvars import ContextVar
import json
import os
from pathlib import Path
import time

DIRECTORY = os.environ.get("SUNDAY_REALTIME_LATENCY_DIRECTORY")
wire_id: ContextVar[str] = ContextVar("realtime_latency_wire_id", default="")
action_id: ContextVar[int] = ContextVar("realtime_latency_action_id", default=0)

def stamp(layer, event, **fields):
    if not DIRECTORY:
        return
    instant = time.monotonic_ns()
    try:
        # Per-process files keep writes independent across the STT worker, Core, and Tide.
        directory = Path(DIRECTORY).resolve(strict=True)
        path = directory / f"{layer}-{os.getpid()}.jsonl"
        if path.is_symlink():
            return
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"monotonic_ns":instant, "event":event, **fields},
                                    separators=(",", ":")) + "\n")
    except (OSError, ValueError):
        pass


def transport_fields(request, local):
    """Only diagnostic IDs reach the authenticated loopback Tide, never OpenCode."""
    if not DIRECTORY or not (trace_id := request.metadata.get("_qa_realtime_wire")):
        return {}, {}
    async def trace(name, info):
        # httpcore reports completion of the send operation, not remote admission.
        if name in ("http11.send_request_body.complete","http2.send_request_body.complete"):
            stamp("core", "http_body_sent", wire=trace_id, route="loopback_tide" if local else "remote_provider")
        domain, sep, tail = name.partition(".")
        phase, _, boundary = tail.partition(".")
        if (sep and domain in {"connection", "proxy", "http11", "http2"}
                and phase in {"connect_tcp", "start_tls", "send_request_headers", "send_request_body",
                              "receive_response_headers", "receive_response_body"}
                and boundary in {"started", "complete", "failed"}):
            # Keep phase names and clocks only; trace info often contains headers and connection details.
            stamp("core", "transport_phase", wire=trace_id, protocol=domain, phase=phase, boundary=boundary)
    extra = {"extensions":{"trace":trace}}
    return ({"X-Sunday-QA-Latency":trace_id} if local else {}), extra


# One QA run only: hold references to recently serialized JPEG URLs in memory.
# Persist at most six click-proven model images, never whole requests or text.
_GRID_EVIDENCE = os.environ.get("SUNDAY_QA_GRID_CLICK_EVIDENCE_DIRECTORY")
_grid_wire_data = {}
_grid_n = 0


def note_grid_wire(wire, messages):
    if not _GRID_EVIDENCE or not isinstance(wire, str) or not wire:
        return
    if len(_grid_wire_data) >= 3:
        _grid_wire_data.pop(next(iter(_grid_wire_data)))
    _grid_wire_data[wire] = frozenset(
        url for msg in messages if isinstance(msg, dict) and isinstance(msg.get("content"), list)
        for item in msg["content"]
        if isinstance(item, dict) and item.get("type") == "image_url"
        and isinstance(item.get("image_url"), dict)
        and isinstance(url := item["image_url"].get("url"), str)
        and url.startswith("data:image/jpeg;base64,")
    )


def note_grid_click(wire, number, frame_id, jpeg, width, height, x, y):
    global _grid_n
    if not _GRID_EVIDENCE or not wire or type(number) is not int:
        return
    import base64
    import hashlib
    same_image = ("data:image/jpeg;base64," + jpeg) in _grid_wire_data.get(wire, ())
    stamp("core", "click_frame_check", wire=wire, action_number=number, frame_id=frame_id,
          width=width, height=height, x=x if type(x) is int else None,
          y=y if type(y) is int else None, exact_wire_bytes=same_image)
    if not same_image or _grid_n >= 6 or len(jpeg) > 500_000:
        return
    try:
        folder = Path(_GRID_EVIDENCE).resolve(strict=True)
        data = base64.b64decode(jpeg, validate=True)
        digest = hashlib.sha256(data).hexdigest()
        name = f"click-{number:02d}-{digest[:12]}.jpg"
        path = folder / name
        with path.open("xb") as fp:
            fp.write(data)
        _grid_n += 1
        stamp("core", "click_frame_saved", wire=wire, action_number=number,
              image_name=name, image_sha256=digest,
              width=width, height=height, x=x if type(x) is int else None,
              y=y if type(y) is int else None)
    except (OSError, ValueError):
        pass
