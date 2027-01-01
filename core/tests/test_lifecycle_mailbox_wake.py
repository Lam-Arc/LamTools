"""Lifecycle audit notifications are not automatically new model turns."""
import json
import sqlite3
import time

import pytest

from lamtools_core.sub_agent_supervisor import (
    SubAgentRecord, SubAgentSupervisor, drain_parent_mailbox,
    list_threads_with_pending_wakes, migrate_pending_member_events_to_wake,
    peek_wake_messages,
)


class _Runner:
    work_root = ""


@pytest.fixture
def mailbox(tmp_path):
    sup = SubAgentSupervisor(
        parent_thread_id="parent", runner=_Runner(),
        database_path=tmp_path / "state.sqlite3",
    )
    yield sup
    sup.release_db()


@pytest.mark.parametrize("event,status,wake", [
    ("member_paused", "paused", False),
    ("member_resumed", "running", False),
    ("member_closed", "closed", False),
    ("member_interrupted", "interrupted", False),
    ("member_finished", "completed", True),
    ("member_failed", "failed", True),
])
def test_live_event_and_repeated_migration(mailbox, event, status, wake):
    record = SubAgentRecord(
        parent_thread_id="parent", name="worker", type="execute",
        model_id="test", reasoning_level="medium", status=status,
        summary="result", execution_token="token",
    )
    assert mailbox._write_member_event(record, event, detail="test detail")
    path = mailbox.database_path
    assert bool(list_threads_with_pending_wakes(path)) == wake
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT wake FROM sub_agent_mailbox").fetchone()[0] == int(wake)
    migrate_pending_member_events_to_wake(path)
    assert migrate_pending_member_events_to_wake(path) == 0
    assert bool(list_threads_with_pending_wakes(path)) == wake
    assert len(peek_wake_messages(path, "parent")) == int(wake)
    messages = drain_parent_mailbox(path, "parent", mark_delivered=False)
    assert len(messages) == 1
    assert "result" in messages[0]["body"]


@pytest.mark.parametrize("event,wake", [
    ("member_paused", False), ("member_resumed", False),
    ("member_closed", False), ("member_interrupted", False),
    ("member_finished", True), ("member_failed", True),
])
def test_legacy_audit_event_migration(mailbox, event, wake):
    path = mailbox.database_path
    payload = {"event": event, "name": "worker", "summary": "legacy body"}
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO sub_agent_events(id,parent_thread_id,name,payload,event_key,created_at) VALUES(?,?,?,?,?,?)",
            ("legacy", "parent", "worker", json.dumps(payload), "legacy-key", time.time()),
        )
    assert migrate_pending_member_events_to_wake(path) == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT wake FROM sub_agent_mailbox").fetchone()[0] == int(wake)
    assert migrate_pending_member_events_to_wake(path) == 0
    assert bool(list_threads_with_pending_wakes(path)) == wake
    messages = drain_parent_mailbox(path, "parent", mark_delivered=False)
    assert len(messages) == 1 and "legacy body" in messages[0]["body"]


def test_ignore_legacy_lifecycle_wake_flags_not_real_messages(mailbox):
    path = mailbox.database_path
    # Simulate a database from the old writer after audit delivery.
    for event in ("member_paused", "member_resumed", "member_closed", "member_interrupted"):
        mailbox._mail("worker", "child_to_parent", event, message_key=f"wake:{event}", tags=event, wake=1)
    mailbox._mail("worker", "child_to_parent", "question", message_key="q", tags="question", wake=1)
    mailbox._mail("worker", "child_to_parent", "message", message_key="m", tags="message", wake=1)
    mailbox._mail("worker", "child_to_parent", "done", message_key="wake:done", tags="member_finished", wake=1)
    migrate_pending_member_events_to_wake(path)
    migrate_pending_member_events_to_wake(path)
    assert {m["tags"] for m in peek_wake_messages(path, "parent")} == {
        "question", "message", "member_finished"
    }
    assert len(drain_parent_mailbox(path, "parent", mark_delivered=False)) == 7
