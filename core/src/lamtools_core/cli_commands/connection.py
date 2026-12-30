"""Live command connection lifecycle and shared argument validation."""
from __future__ import annotations

# user:“拆分后依旧很大”+(按业务职责分组，保留兼容入口，避免大文件再次集中。)

import argparse
import json
import os
from typing import Any
from lamtools_core.app.live_client import CoreAppServerClient


def _add_live_connection_args(parser: argparse.ArgumentParser) -> None:
    """The app-server connection trio a live command needs.

    Older groups spell these three out one by one; new groups call this so the
    defaults stay in step.
    """

    parser.add_argument("--base-url", default=os.environ.get("LAMTOOLS_CORE_API_URL", "http://127.0.0.1:5172"))
    parser.add_argument("--ws-path", default=os.environ.get("LAMTOOLS_CORE_WS_PATH", "/api/core/app-server"))
    parser.add_argument("--token", default=os.environ.get("LAMTOOLS_CORE_TOKEN", ""))


_add_live_connection_arguments = _add_live_connection_args


async def _invoke_live(
    args: argparse.Namespace, operation: Any, *, thread_id: str | None = None,
) -> dict[str, Any]:
    client = CoreAppServerClient(args.base_url, path=args.ws_path, token=args.token)
    try:
        if thread_id is None:
            await client.connect()
        else:
            await client.connect(thread_id=thread_id)
        return await operation(client)
    finally:
        await client.close()


def _print_live_result(args: argparse.Namespace, result: dict[str, Any], message: str) -> None:
    if args.raw:
        print(json.dumps(result, ensure_ascii=False), flush=True)
    else:
        print(message, flush=True)


def _print_queue_receipt(
    args: argparse.Namespace, result: dict[str, Any], *, method: str, success: str,
) -> int:
    reason = str(result.get("reason") or "")
    if reason in {"already_applied", "unchanged"} or result.get("replayed") is True:
        _print_live_result(args, result, "unchanged" if reason == "unchanged" else "already applied")
        return 0
    events = result.get("events") or []
    arrived = any(isinstance(event, dict) and event.get("method") == method for event in events)
    accepted = bool(result.get("accepted") is True or result.get("applied") is True
                    or (result.get("applied") is not False and arrived))
    _print_live_result(args, result, success if accepted else f"not applied: {reason or 'receipt missing'}")
    return 0 if accepted else 1


def _positive_timeout_or_none(value: str) -> float | None:
    timeout = float(value)
    return timeout if timeout > 0 else None


def _office_positive_float(value: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("must be a positive number") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return number


def _office_positive_int(value: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number
