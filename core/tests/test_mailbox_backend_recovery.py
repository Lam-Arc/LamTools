import sqlite3
from types import SimpleNamespace

import pytest

from lamtools_core.app import rust_db
from lamtools_core import sub_agent_supervisor as mailbox


def test_native_mail_receipt_does_not_open_python(tmp_path, monkeypatch):
    path = tmp_path / "mailbox.db"
    owner = mailbox.SubAgentSupervisor(parent_thread_id="parent", runner=None, database_path=path)
    try:
        if owner._active_rust_db() is None:
            pytest.skip("native library unavailable")
        inserted, receipt = owner._mail_with_id("child", "child_to_parent", "first", message_key="one", tags="conversation", wake=1)
        assert inserted and receipt
        owner._mail("child", "child_to_parent", "second", message_key="two", tags="conversation", wake=1)
        def forbid(*args, **kwargs):
            raise AssertionError("Python sqlite opened native mailbox")
        monkeypatch.setattr(sqlite3, "connect", forbid)
        assert owner.mail_receipt_matches(receipt, name="child", direction="child_to_parent", message_key="one", body="first", tags="conversation", wake=1)
        assert not owner.mail_receipt_matches(receipt, name="child", direction="child_to_parent", message_key="one", body="changed", tags="conversation", wake=1)
        mailbox.mark_mailbox_wake_delivered(path, "parent", [receipt])
        assert [row["body"] for row in mailbox.peek_wake_messages(path, "parent")] == ["second"]
    finally:
        owner.release_db()


def test_cold_mailbox_native_lease_does_not_open_python(tmp_path, monkeypatch):
    path = tmp_path / "mailbox.db"
    owner = mailbox.SubAgentSupervisor(parent_thread_id="parent", runner=None, database_path=path)
    try:
        if owner._active_rust_db() is None:
            pytest.skip("native library unavailable")
        owner._mail("child", "child_to_parent", "first", message_key="one", tags="question", wake=1)
        owner._mail("child", "child_to_parent", "second", message_key="two", tags="conversation", wake=1)
    finally:
        owner.release_db()
    assert rust_db.borrow_rust_db_for_path(path) is None
    def forbid(*args, **kwargs):
        raise AssertionError("Python sqlite opened cold native mailbox")
    monkeypatch.setattr(sqlite3, "connect", forbid)
    assert mailbox.list_threads_with_pending_wakes(path) == ["parent"]
    rows = mailbox.peek_wake_messages(path, "parent")
    first = next(row for row in rows if row["body"] == "first")
    assert mailbox.bump_wake_counts(path, "parent", [first["id"]]) == 1
    mailbox.mark_mailbox_wake_delivered(path, "parent", [first["id"]])
    assert [row["body"] for row in mailbox.drain_parent_mailbox(path, "parent", mark_delivered=False)] == ["second"]
    assert rust_db.borrow_rust_db_for_path(path) is None


def test_failed_native_open_is_not_python_fallback(tmp_path, monkeypatch):
    path = tmp_path / "mailbox.db"
    path.touch()
    monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    monkeypatch.setattr(rust_db, "_load_native_library", lambda: SimpleNamespace(sunday_core_db_open=lambda _:0))
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("native open failure silently fell back"))
    with pytest.raises(rust_db.RustDbError, match="open"):
        mailbox.peek_wake_messages(path, "parent")


def test_corrupt_python_file_is_not_empty_mailbox(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    path = tmp_path / "mailbox.db"
    path.write_bytes(b"x" * 4096)
    with pytest.raises(sqlite3.DatabaseError):
        mailbox.peek_wake_messages(path, "parent")


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_recovery_reads_exact_delivered_history(tmp_path, monkeypatch, backend):
    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    path = tmp_path / "mailbox.db"
    owner = mailbox.SubAgentSupervisor(parent_thread_id="parent", runner=None, database_path=path)
    try:
        if backend == "rust" and owner._active_rust_db() is None:
            pytest.skip("native library unavailable")
        assert (owner._active_rust_db() is not None) == (backend == "rust")
        owner._save(mailbox.SubAgentRecord("parent", "execute", "child", "model", "off", "idle"))
        for key, body in [("one", "same"), ("two", "same"), ("three", "unread")]:
            owner._mail("child", "parent_to_child", body, message_key=key)
        rows = owner.pending_guidance("child")
        owner.acknowledge_guidance("child", [row["id"] for row in rows if row["body"] == "same"])
        owner._mail("other", "parent_to_child", "other", message_key="four")
        owner.acknowledge_guidance("other", [row["id"] for row in owner.pending_guidance("other")])
        if backend == "rust":
            monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: pytest.fail("Python SQLite read native recovery database"))
        assert mailbox.list_mailbox_parent_threads(path) == ["parent"]
        assert owner.delivered_guidance_bodies("child") == ["same", "same"]
        assert [row["body"] for row in owner.pending_guidance("child")] == ["unread"]
    finally:
        owner.release_db()


@pytest.mark.parametrize("backend", ["python", "rust"])
def test_missing_schema_distinct_from_invalid_schema(tmp_path, monkeypatch, backend):
    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
        probe = rust_db.RustCoreDb.try_open(tmp_path / "probe.db")
        if probe is None:
            pytest.skip("native library unavailable")
        probe.close()
    path = tmp_path / "mailbox.db"
    # Create fixture and close all Python handles before any native access.
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE unrelated(x)")
    db.close()
    assert mailbox.peek_wake_messages(path, "parent") == []
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sub_agent_mailbox(id TEXT)")
    db.close()
    expected = sqlite3.OperationalError if backend == "python" else rust_db.RustDbError
    with pytest.raises(expected, match="column"):
        mailbox.peek_wake_messages(path, "parent")
