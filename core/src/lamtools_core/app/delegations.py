"""Durable Sunday-to-project coordination receipts, derived from the live journal.

A request is recorded before delivery and its deterministic message ID binds it
to exactly one destination receipt, even after interruption or restart. No
separate task runner or inference loop is created.
"""
from hashlib import sha256
from sqlalchemy import case, func, select, or_, and_
from sqlalchemy.orm import aliased
from fastapi import HTTPException
from .core_db import CoreAppEvent, CoreTurnControl, CoreThreadSnapshot, CoreThreadSnapshotTurn
from .event_store import AppEventInput
from .session_architecture import protagonist_ids, session_role
from .steering import GUIDANCE_CONSUMED_METHOD, GUIDANCE_HANDOFF_IDS

REQUEST_METHOD = "conversation/delegationRequested"
OUTCOME_METHOD = "conversation/delegationOutcome"
RECEIPT_METHODS = {"turn/accepted", "turn/started", "turn/steered", "queue/itemAccepted"}
TERMINAL_STATUSES = {"completed", "failed", "cancelled", "skipped"}


def home_thread_id(context):
    workspace = getattr(getattr(context.host, "sync_journal", None), "workspace_id", "")
    if not workspace:
        raise HTTPException(status_code=503, detail="Sunday protagonist not ready")
    return protagonist_ids(workspace)[1]


async def register_delegation(context, *, source, target, target_title, text, client_id):
    # Installation-wide API authority permits explicitly submitting on behalf of
    # Sunday. Source is attribution, NOT a separate authentication boundary.
    if source != home_thread_id(context) or session_role(target) != "project":
        raise HTTPException(status_code=422, detail="Delegation must be from Sunday to a project conversation")
    if await context.host.session_store.get(source) is None:
        raise HTTPException(status_code=503, detail="Sunday protagonist not ready")
    key = sha256((source + "\0" + client_id).encode()).hexdigest()
    # Keep IDs <= 64 characters, including event IDs. The destination ID has
    # its own namespace, so a normal message cannot accidentally deduplicate it.
    target_client_id = "d:" + key[:60]
    payload = {"target_thread_id": target, "target_title": target_title,
               "summary": " ".join(text.split())[:120],
               "text_digest": sha256(text.encode()).hexdigest(),
               "target_client_message_id": target_client_id}
    event_input = AppEventInput(thread_id=source, method=REQUEST_METHOD,
                                event_id=key, client_message_id=key, payload=payload)
    events = await context.persistence.append_batch_atomic(app_events=[event_input], only_new=True)
    if events:
        await context.hub.publish(events[0])
    async with context.session_factory() as db:
        prior = await context.persistence.find_client_event(db, thread_id=source,
            client_message_id=key, methods={REQUEST_METHOD})
    if not prior or any(prior.payload.get(k) != payload[k] for k in ("target_thread_id", "text_digest")):
        raise HTTPException(status_code=409, detail="Delegation ID already used for different work")
    return key, target_client_id


async def delegation_request(context, *, source, delegation_id):
    if source != home_thread_id(context):
        raise HTTPException(status_code=422, detail="Sunday protagonist required")
    async with context.session_factory() as db:
        row = await db.get(CoreAppEvent, delegation_id)
        if not row or row.thread_id != source or row.method != REQUEST_METHOD:
            raise HTTPException(status_code=404, detail="Delegation not found")
        return dict(row.payload_json)


def _outcome_record(row):
    return {"id": row.event_id, "delegation_id": row.item_id,
            "created_at": row.created_at.isoformat(), **row.payload_json}


async def confirm_outcome(context, *, source, delegation_id, kind, summary, stage, client_id):
    """One durable fact, projected by both the ledger and the conversation."""
    request = await delegation_request(context, source=source, delegation_id=delegation_id)
    if kind not in ("stage_completed", "completed") or not summary.strip():
        raise HTTPException(status_code=422, detail="A verified outcome and valid kind are required")
    if kind == "stage_completed" and not stage.strip():
        raise HTTPException(status_code=422, detail="Stage name required for a milestone")
    if kind == "completed" and stage.strip():
        raise HTTPException(status_code=422, detail="Final completion must not specify a stage")
    if len(summary) > 4000 or len(stage) > 200:
        raise HTTPException(status_code=422, detail="Outcome summary or stage is too long")
    final_id = sha256((source + "\0" + delegation_id + "\0completed").encode()).hexdigest()
    event_id = final_id if kind == "completed" else sha256(
        (source + "\0" + delegation_id + "\0stage\0" + client_id).encode()).hexdigest()
    payload = {"kind": kind, "summary": summary.strip(), "stage": stage.strip(),
               "thread_id": request["target_thread_id"], "title": request["summary"] or request["target_title"]}

    async def record():
        async with context.session_factory() as db:
            prior = await db.get(CoreAppEvent, event_id)
            if prior:
                if prior.payload_json != payload or prior.method != OUTCOME_METHOD:
                    raise HTTPException(status_code=409, detail="Outcome already recorded with different contents")
                return {"ok": True, "receipt": _outcome_record(prior), "duplicate": True}
            if await db.get(CoreAppEvent, final_id):
                raise HTTPException(status_code=409, detail="Task outcome already confirmed")
        events = await context.persistence.append_batch_atomic(app_events=[
            AppEventInput(thread_id=source, method=OUTCOME_METHOD, event_id=event_id,
                          item_id=delegation_id, client_message_id=event_id, payload=payload)], only_new=True)
        if events:
            await context.hub.publish(events[0])
        async with context.session_factory() as db:
            row = await db.get(CoreAppEvent, event_id)
            if not row or row.payload_json != payload:
                raise HTTPException(status_code=409, detail="Conflicting outcome receipt")
            return {"ok": True, "receipt": _outcome_record(row), "duplicate": not bool(events)}

    return await context.host.session_actors.run("delegation-outcome:" + delegation_id, record)


def _guidance_handoff_query(thread_id, client_id, after_seq):
    # Several late guides may be combined into one subsequent turn/queue item.
    # Only the first one is the new client_message_id; the journal array is the
    # authoritative mapping for every other guide in that batch.
    handoff = aliased(CoreAppEvent)
    ids = func.json_each(handoff.payload_json, f"$.{GUIDANCE_HANDOFF_IDS}").table_valued("value", joins_implicitly=True)
    return select(handoff.event_id).where(
        handoff.thread_id == thread_id, handoff.seq > after_seq,
        handoff.method.in_(("turn/accepted", "queue/itemAccepted")), ids.c.value == client_id,
    ).order_by(handoff.seq).limit(1)


async def _older_active_candidates(db, *, source, boundary):
    """Skip known terminal history in SQL, then resolve the remaining receipts
    through the same exact journal path as the visible page. No extra runner,
    history download, or full per-row Python/Rust RPC for old completed work.
    """
    request, original, receipt, dispatch, deletion = [aliased(CoreAppEvent) for _ in range(5)]
    lookup = aliased(CoreAppEvent)
    target = request.payload_json["target_thread_id"].as_string()
    message_id = request.payload_json["target_client_message_id"].as_string()
    first_receipt = select(lookup.event_id).where(
        lookup.thread_id == target, lookup.client_message_id == message_id,
        lookup.method.in_(RECEIPT_METHODS),
    ).order_by(lookup.seq).limit(1).correlate(request).scalar_subquery()
    consumed = select(lookup.event_id).where(
        lookup.thread_id == original.thread_id, lookup.client_message_id == original.client_message_id,
        lookup.method == GUIDANCE_CONSUMED_METHOD,
    ).correlate(original).exists()
    handoff_id = case((and_(original.method == "turn/steered", ~consumed),
        _guidance_handoff_query(original.thread_id, original.client_message_id, original.seq).correlate(original).scalar_subquery()),
        else_=None)
    dispatched_receipt = select(lookup.event_id).where(
        lookup.thread_id == receipt.thread_id,
        lookup.client_message_id == ("dispatch:" + receipt.item_id),
        lookup.method == "turn/accepted",
    ).order_by(lookup.seq).limit(1).correlate(receipt).scalar_subquery()
    last_deletion = select(lookup.event_id).where(
        lookup.thread_id == receipt.thread_id, lookup.item_id == receipt.item_id,
        lookup.method == "queue/itemDeleted",
    ).order_by(lookup.seq.desc()).limit(1).correlate(receipt).scalar_subquery()
    effective_turn = case(
        (receipt.method == "queue/itemAccepted", func.coalesce(dispatch.turn_id, deletion.turn_id)),
        else_=receipt.turn_id,
    )
    status = func.coalesce(CoreTurnControl.status, CoreThreadSnapshotTurn.status, "accepted")
    target_available = select(CoreThreadSnapshot.thread_id).where(
        CoreThreadSnapshot.thread_id == target).correlate(request).exists()
    query = select(request.seq, request.event_id, request.payload_json, request.created_at,
                   target_available.label("target_available")).outerjoin(
        original, original.event_id == first_receipt,
    ).outerjoin(receipt, receipt.event_id == func.coalesce(handoff_id, original.event_id)
    ).outerjoin(dispatch, and_(receipt.method == "queue/itemAccepted", dispatch.event_id == dispatched_receipt)
    ).outerjoin(deletion, and_(receipt.method == "queue/itemAccepted", deletion.event_id == last_deletion)
    ).outerjoin(CoreTurnControl, and_(CoreTurnControl.thread_id == target, CoreTurnControl.turn_id == effective_turn)
    ).outerjoin(CoreThreadSnapshotTurn, and_(CoreThreadSnapshotTurn.thread_id == target, CoreThreadSnapshotTurn.turn_id == effective_turn)
    ).where(request.thread_id == source, request.method == REQUEST_METHOD, request.seq < boundary, target_available,
        ~select(lookup.event_id).where(lookup.thread_id == source,
            lookup.item_id == request.event_id, lookup.method == OUTCOME_METHOD,
            lookup.payload_json["kind"].as_string() == "completed").correlate(request).exists(),
        # A queue converted into guidance can belong to a later turn than its
        # deletion event. Keep those candidates for the exact journal lookup
        # below instead of excluding work based on the original turn.
        or_(~status.in_({"failed", "cancelled", "skipped"}),
            and_(dispatch.event_id.is_(None), deletion.payload_json["status"].as_string() == "sent",
                 deletion.turn_id.is_not(None))),
        # Deleted queued work is terminal unless it was handed to a turn.
        or_(deletion.event_id.is_(None), dispatch.event_id.is_not(None),
            and_(deletion.payload_json["status"].as_string() == "sent", deletion.turn_id.is_not(None))),
    ).order_by(request.seq.desc())
    return (await db.execute(query)).all()


async def list_delegations(context, *, source, before=None, limit=50):
    if source != home_thread_id(context):
        raise HTTPException(status_code=422, detail="Sunday protagonist required")
    limit = max(1, min(100, limit))
    model = CoreAppEvent
    target_available = select(CoreThreadSnapshot.thread_id).where(
        CoreThreadSnapshot.thread_id == model.payload_json["target_thread_id"].as_string()).correlate(model).exists()
    query = select(model.seq, model.event_id, model.payload_json, model.created_at,
                   target_available.label("target_available")).where(
        model.thread_id == source, model.method == REQUEST_METHOD)
    if before is not None:
        query = query.where(model.seq < before)
    async with context.session_factory() as db:
        rows = (await db.execute(query.order_by(model.seq.desc()).limit(limit + 1))).all()
        visible = rows[:limit]
        older = await _older_active_candidates(db, source=source, boundary=visible[-1].seq) if before is None and len(rows) > limit else []
        tasks = []
        for row in [*visible, *older]:
            payload = row.payload_json
            target = payload["target_thread_id"]
            receipt = await context.persistence.find_client_event(db, thread_id=target,
                client_message_id=payload["target_client_message_id"], methods=RECEIPT_METHODS)
            turn_id = ""
            status = "unconfirmed"
            mode = ""
            queue_item_id = ""
            if receipt is not None:
                pending_guide = False
                # Follow the actual acceptance chain. A user may convert queued
                # work into guidance with a different client message ID; that
                # guide can itself be handed into another turn or queue item.
                # Each link advances the durable journal sequence.
                while True:
                    turn_id = str(receipt.turn_id or "")
                    mode = "steered" if receipt.method == "turn/steered" else "started"
                    status = "accepted"
                    if receipt.method == "turn/steered":
                        consumed = await context.persistence.find_client_event(db, thread_id=target,
                            client_message_id=receipt.client_message_id, methods={GUIDANCE_CONSUMED_METHOD})
                        if not consumed:
                            handoff = await db.scalar(select(model).where(model.event_id ==
                                _guidance_handoff_query(target, receipt.client_message_id, receipt.seq).scalar_subquery()))
                            if handoff is not None:
                                receipt = handoff
                                continue
                            pending_guide = True
                    elif receipt.method == "queue/itemAccepted":
                        mode, status = "queued", "queued"
                        queue_item_id = str(receipt.item_id or "")
                        dispatched = await context.persistence.find_client_event(db, thread_id=target,
                            client_message_id=f"dispatch:{queue_item_id}", methods={"turn/accepted"})
                        if dispatched and dispatched.seq > receipt.seq:
                            turn_id = str(dispatched.turn_id or "")
                        else:
                            deletion = await db.scalar(select(model).where(
                                model.thread_id == target, model.item_id == queue_item_id,
                                model.method == "queue/itemDeleted", model.seq > receipt.seq
                            ).order_by(model.seq.desc()).limit(1))
                            if deletion:
                                if deletion.payload_json.get("status") == "sent" and deletion.turn_id:
                                    turn_id, mode = str(deletion.turn_id), "steered"
                                    guide = await context.persistence.find_client_event(db, thread_id=target,
                                        client_message_id=deletion.client_message_id, methods={"turn/steered"}) if deletion.client_message_id else None
                                    if guide and receipt.seq < guide.seq < deletion.seq and guide.turn_id == deletion.turn_id:
                                        receipt = guide
                                        continue
                                else:
                                    status, turn_id = "cancelled", ""
                    break
                if turn_id:
                    # A specific turn, not the current status of the whole N.
                    control = (await db.execute(select(CoreTurnControl.status, CoreTurnControl.active_run_id).where(
                        CoreTurnControl.thread_id == target, CoreTurnControl.turn_id == turn_id))).first()
                    status = control.status if control else None
                    # The terminal notification is published after the journal append,
                    # but before the coordinator's control projection is settled.
                    # Consult the exact terminal item (indexed by thread + item),
                    # not the entire session or a stale previous execution attempt.
                    if status not in TERMINAL_STATUSES:
                        terminal = await db.scalar(select(model.payload_json).where(
                            model.thread_id == target, model.turn_id == turn_id,
                            model.item_id == f"{turn_id}:terminal",
                            model.method == "core/runItem").order_by(model.seq.desc()).limit(1))
                        if terminal and terminal.get("kind") == "status":
                            end_status = terminal.get("status")
                            run_id = terminal.get("run_id")
                            if (end_status in TERMINAL_STATUSES
                                and (not control or not control.active_run_id or run_id == control.active_run_id)):
                                status = end_status
                    if not status:
                        status = await db.scalar(select(CoreThreadSnapshotTurn.status).where(
                            CoreThreadSnapshotTurn.thread_id == target,
                            CoreThreadSnapshotTurn.turn_id == turn_id)) or "accepted"
                    if pending_guide and status == "completed":
                        # The old turn ended before consuming guidance. Keep it
                        # visible until Core commits its next-turn handoff.
                        status = "accepted"
            outcomes = (await db.execute(select(model).where(model.thread_id == source,
                model.item_id == row.event_id, model.method == OUTCOME_METHOD).order_by(model.seq))).scalars().all()
            outcome_status = "confirmed" if any(o.payload_json.get("kind") == "completed" for o in outcomes) else (
                "stage_completed" if outcomes else "pending")
            # Deleting a destination erases its turn journal, but the Sunday
            # request and verified outcomes survive. It cannot remain active.
            # Derive availability from the durable snapshot, not the prunable
            # sync journal; a restored destination will be resolved normally.
            if not row.target_available:
                status = "completed" if outcome_status == "confirmed" else "cancelled"
            tasks.append({"id": row.event_id, "thread_id": target, "target_available": bool(row.target_available),
                "outcome_status": outcome_status, "outcomes": [dict(_outcome_record(o), target_available=bool(row.target_available)) for o in outcomes],
                "title": payload["target_title"], "summary": payload["summary"],
                "created_at": row.created_at.isoformat(), "mode": mode,
                "status": status, "turn_id": turn_id, "queue_item_id": queue_item_id})
        outcome_target_available = select(CoreThreadSnapshot.thread_id).where(
            CoreThreadSnapshot.thread_id == model.payload_json["thread_id"].as_string()).correlate(model).exists()
        recent_outcomes = (await db.execute(select(model, outcome_target_available).where(model.thread_id == source,
            model.method == OUTCOME_METHOD).order_by(model.seq.desc()).limit(100))).all() if before is None else []
    result = {"tasks": tasks[:len(visible)], "next_before": rows[limit-1].seq if len(rows) > limit else None}
    if before is None:
        result["active_tasks"] = [task for task in tasks if task["outcome_status"] != "confirmed"
                                  and task["status"] not in {"failed", "cancelled", "skipped"}]
        result["recent_outcomes"] = [dict(_outcome_record(o), target_available=bool(available)) for o, available in recent_outcomes]
    return result


async def handle_thread_delegations(*, request_id, params, context):
    from .live.context import CoreLiveOperationOutcome
    from .live_protocol import INVALID_REQUEST, rpc_error, rpc_result
    source = str(params.get("thread_id") or "")
    before, limit = params.get("before"), params.get("limit", 50)
    if (before is not None and (type(before) is not int or before <= 0)) or type(limit) is not int or not 1 <= limit <= 100:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message="Invalid delegation page"))
    try:
        result = await list_delegations(context, source=source, before=before, limit=limit)
    except HTTPException as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc.detail)))
    return CoreLiveOperationOutcome(response=rpc_result(request_id, result))
