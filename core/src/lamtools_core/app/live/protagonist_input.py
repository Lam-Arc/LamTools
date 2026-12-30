"""Sunday personal messages supersede only Sunday's current turn."""
from __future__ import annotations

import uuid
from typing import Any

from lamtools_core.async_tasks import finish_on_cancel
from ..live_protocol import INVALID_REQUEST, rpc_error
from ..queue_state import latest_active_turn_id
from ..session_architecture import validate_live_role
from ..turn_acceptance import TURN_ACCEPTED_METHODS
from .context import CoreLiveContext, CoreLiveOperationOutcome
from .terminal_state import _paused_turn_id, _persist_cancelled_terminal
from .turn_cancel import handle_turn_cancel_operation
from .turn_start import handle_turn_start_operation


async def submit_protagonist_input(*, request_id: int | str | None,
                                   params: dict[str, Any], context: CoreLiveContext,
                                   thread_id: str) -> CoreLiveOperationOutcome:
    """Serialize personal message admission, not the lifetime of delegated projects."""
    client_id = str(params.get("client_message_id") or params.get("clientMessageId") or uuid.uuid4().hex)
    params = {**params, "thread_id": thread_id, "client_message_id": client_id}

    async def submit() -> CoreLiveOperationOutcome:
        async def start():
            return await context.host.session_actors.run(
                f"session:{thread_id}",
                lambda: handle_turn_start_operation(request_id=request_id, params=params, context=context),
            )

        # A transport replay must not interrupt the turn that it already started.
        async with context.session_factory() as db:
            known = await context.persistence.find_client_event(
                db, thread_id=thread_id, client_message_id=client_id, methods=TURN_ACCEPTED_METHODS,
            )
            snapshot = None if known else await context.persistence.load_metadata(db, thread_id)
        if known is not None:
            return await start()
        registry = context.host.runtime_task_registry
        active = latest_active_turn_id(snapshot) or _paused_turn_id(snapshot)
        active = active or registry.active_turn_id(thread_id) or registry.active_run_id(thread_id)
        if active:
            try:
                items = params.get("input")
                if not isinstance(items, list) or not items:
                    raise ValueError("input is required")
                await validate_live_role(context, thread_id, params)
                # Bad attachments / invalid input must not stop the current turn.
                await context.host.member_hooks.prepare_turn_input(
                    thread_id=thread_id, params=params, input_items=items,
                )
            except ValueError as exc:
                return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
            # Existing cancellation owns cleanup, interaction closure and provider
            # abort. Do not cancel N, which owns independent thread IDs.
            outcome = await handle_turn_cancel_operation(
                request_id=None, params={"thread_id": thread_id, "turn_id": active},
                context=context, terminate=True, wait_for_settle=True,
            )
            if outcome.response.get("error"):
                return outcome
            if (outcome.response.get("result") or {}).get("status") != "stale_target":
                # A detached terminal publisher can trail the cancellation task.
                # This helper is idempotent and scoped to the exact old turn.
                await _persist_cancelled_terminal(context=context, thread_id=thread_id, turn_id=active)
        return await start()

    # The cancellation finalizer needs the normal session actor; never wait for
    # it while holding that actor. New personal messages use this separate gate.
    return await finish_on_cancel(
        context.host.session_actors.run(f"protagonist-input:{thread_id}", submit),
        name=f"protagonist-input:{thread_id}",
    )
