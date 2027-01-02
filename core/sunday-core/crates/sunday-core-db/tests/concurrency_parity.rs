use serde_json::json;
use std::sync::Arc;
use std::thread;
use sunday_core_db::pool::DbEngine;
use sunday_core_db::runtime::{
    agent_run_list, agent_run_upsert, runtime_append_history, runtime_get, runtime_get_history,
    runtime_save,
};
use sunday_core_db::sessions::list_session_summaries;
use sunday_core_db::snapshots::load_snapshot_page;
use tempfile::tempdir;

fn init_schema(conn: &rusqlite::Connection) {
    conn.execute_batch(
        "CREATE TABLE core_thread_snapshots (
            thread_id TEXT PRIMARY KEY,
            snapshot_seq INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 0,
            active_turn_id TEXT,
            workspace_pin_order INTEGER,
            workspace_session_order INTEGER,
            snapshot_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE core_thread_snapshot_items (
            thread_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            seq INTEGER NOT NULL DEFAULT 0,
            item_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (thread_id, item_id)
        );
        CREATE TABLE core_turn_interactions (
            interaction_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            run_id TEXT NOT NULL DEFAULT '',
            scope TEXT NOT NULL DEFAULT 'main',
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            tool_call_id TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            body TEXT NOT NULL DEFAULT '',
            context_text TEXT NOT NULL DEFAULT '',
            options_json TEXT NOT NULL DEFAULT '[]',
            expires_at_ms INTEGER NOT NULL DEFAULT 0,
            answer_json TEXT,
            created_seq INTEGER NOT NULL DEFAULT 0,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE core_runtime_sessions (
            thread_id TEXT PRIMARY KEY,
            revision INTEGER NOT NULL DEFAULT 1,
            runtime_state_json TEXT NOT NULL DEFAULT '{}',
            history_json TEXT NOT NULL DEFAULT '[]',
            pending_approval_json TEXT NOT NULL DEFAULT '{}',
            last_event_seq INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE core_history_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0,
            message_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (thread_id, seq)
        );
        CREATE TABLE core_agent_runs (
            agent_run_id TEXT PRIMARY KEY,
            parent_thread_id TEXT NOT NULL,
            parent_turn_id TEXT NOT NULL DEFAULT '',
            parent_run_id TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            type TEXT NOT NULL DEFAULT 'execute',
            model_id TEXT NOT NULL DEFAULT '',
            reasoning_level TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'idle',
            lease_until_ms INTEGER NOT NULL DEFAULT 0,
            sub_session_id TEXT NOT NULL DEFAULT '',
            source_call_id TEXT NOT NULL DEFAULT '',
            source_run_id TEXT NOT NULL DEFAULT '',
            source_turn_id TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            started_at_ms INTEGER NOT NULL DEFAULT 0,
            completed_at_ms INTEGER NOT NULL DEFAULT 0,
            elapsed_ms INTEGER NOT NULL DEFAULT 0,
            payload_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE core_app_events (
            event_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            turn_id TEXT,
            item_id TEXT,
            parent_item_id TEXT,
            client_message_id TEXT,
            method TEXT NOT NULL,
            payload_json TEXT NOT NULL DEFAULT '{}',
            workspace_id TEXT NOT NULL DEFAULT '',
            entity_type TEXT NOT NULL DEFAULT 'thread.event',
            entity_id TEXT NOT NULL DEFAULT '',
            event_seq INTEGER NOT NULL DEFAULT 0,
            revision INTEGER NOT NULL DEFAULT 0,
            event_type TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE core_sync_changes (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            change_id TEXT NOT NULL UNIQUE,
            workspace_id TEXT NOT NULL DEFAULT '',
            entity_type TEXT NOT NULL,
            event_type TEXT NOT NULL DEFAULT '',
            operation TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            thread_id TEXT NOT NULL DEFAULT '',
            revision INTEGER NOT NULL DEFAULT 0,
            entity_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        );",
    )
    .unwrap();
}

#[test]
fn multithreaded_sessions_and_agents_rw() {
    let dir = tempdir().unwrap();
    let db_path = dir.path().join("rust_conc.db");
    let engine = Arc::new(DbEngine::open(&db_path).unwrap());
    engine
        .write_tx(|conn| {
            init_schema(conn);
            for i in 0..4 {
                conn.execute(
                    "INSERT INTO core_thread_snapshots (thread_id, snapshot_seq, revision, snapshot_json, updated_at) \
                     VALUES (?1, 1, 1, ?2, '2026-11-17 10:00:00.000000')",
                    rusqlite::params![
                        format!("t-{i}"),
                        json!({"thread_id": format!("t-{i}"), "status": "idle", "core": {"resource_usage_version": 1}}).to_string()
                    ],
                )?;
            }
            Ok(())
        })
        .unwrap();

    let mut handles = Vec::new();
    for w in 0..4 {
        let eng = Arc::clone(&engine);
        handles.push(thread::spawn(move || {
            let sid = format!("t-{w}");
            let mut rev: Option<i64> = None;
            for step in 0..30 {
                let res = runtime_save(
                    &eng,
                    &json!({
                        "session_id": sid,
                        "expected_revision": rev,
                        "state_payload": {"session_id": sid, "status": "running", "metadata": {"step": step}},
                        "pending_payload": {},
                        "last_event_seq": step,
                        "now_str": "2026-11-17 10:01:00.000000"
                    }),
                )
                .unwrap();
                rev = res["revision"].as_i64();
                runtime_append_history(
                    &eng,
                    &json!({
                        "session_id": sid,
                        "messages": [{"role": "user", "content": format!("hi {step}")}],
                        "now_str": "2026-11-17 10:01:00.000000"
                    }),
                )
                .unwrap();
                agent_run_upsert(
                    &eng,
                    &json!({
                        "agent_run_id": format!("ar-{w}"),
                        "parent_thread_id": sid,
                        "name": format!("sub-{w}"),
                        "status": "running",
                        "summary": format!("step {step}"),
                        "now_str": "2026-11-17 10:01:00.000000"
                    }),
                )
                .unwrap();
            }
        }));
    }
    for _ in 0..4 {
        let eng = Arc::clone(&engine);
        handles.push(thread::spawn(move || {
            for i in 0..40 {
                let _ = list_session_summaries(&eng).unwrap();
                let tid = format!("t-{}", i % 4);
                let _ = load_snapshot_page(&eng, &tid, None, None, 100_000).unwrap();
                let _ = runtime_get(&eng, &tid).unwrap();
                let _ = agent_run_list(&eng, None, Some(&tid), false).unwrap();
            }
        }));
    }
    for h in handles {
        h.join().unwrap();
    }

    for w in 0..4 {
        let hist = runtime_get_history(&engine, &format!("t-{w}"), 0).unwrap();
        assert_eq!(hist.as_array().unwrap().len(), 30);
    }
    engine.close();
}

#[test]
fn memory_terminal_lookup_excludes_partial_frames_and_other_attempts() {
    use sunday_core_db::runtime::events_find_turn_event;
    let dir = tempdir().unwrap();
    let engine = DbEngine::open(&dir.path().join("terminal.db")).unwrap();
    let statuses = ["completed", "failed", "cancelled", "skipped", "error", "interrupted",
                    "waiting", "running", "paused", "stopping", "queued"];
    engine.write_tx(|db| {
        init_schema(db);
        for status in statuses {
            for (i, run, kind, typ) in [(1, "new", "status", "turn"), (2, "old", "status", "turn"),
                                         (3, "new", "tool_result", "dynamicToolCall")] {
                let record = json!({"turn_id":status,"run_id":run,"kind":kind,"status":status,
                                    "payload":{"type":typ,"status":status}}).to_string();
                db.execute("INSERT INTO core_app_events(event_id,thread_id,seq,turn_id,method,payload_json,created_at)
                            VALUES(?1,'thread',?2,?3,'core/runItem',?4,'2026-12-04 10:00:00')",
                           rusqlite::params![format!("{status}-{i}"), i, status, record])?;
            }
        }
        for (seq, method) in [(4, "turn/started"), (5, "turn/steered")] {
            db.execute("INSERT INTO core_app_events(event_id,thread_id,seq,turn_id,method,payload_json,created_at)
                        VALUES(?1,'thread',?2,'completed',?3,'{}','2026-12-04 10:00:00')",
                       rusqlite::params![method, seq, method])?;
        }
        Ok(())
    }).unwrap();
    let start = events_find_turn_event(&engine, "thread", "completed", false, None, Some("turn/started")).unwrap();
    assert_eq!(start["seq"], 4);
    for (i, status) in statuses.iter().enumerate() {
        let result = events_find_turn_event(&engine, "thread", status, true, Some("new"), None).unwrap();
        if i < 6 {
            assert_eq!(result["seq"], 1, "{status}");
        } else {
            assert!(result.is_null(), "{status}");
        }
    }
}

#[test]
fn sync_snapshot_and_delta_have_consistent_read_points() {
    use sunday_core_db::sync_ops::sync_run;
    use std::sync::atomic::{AtomicBool, Ordering};
    let dir = tempdir().unwrap();
    let engine = Arc::new(DbEngine::open(&dir.path().join("sync_consistency.db")).unwrap());
    engine.write_tx(|conn| {
        init_schema(conn);
        conn.execute("INSERT INTO core_thread_snapshots (thread_id, revision, snapshot_json, updated_at) VALUES ('t', 1, ?1, '2026-12-29 00:00:00')", [json!({"session":{"title":"1"}}).to_string()])?;
        conn.execute("INSERT INTO core_sync_changes (change_id, workspace_id, entity_type, operation, entity_id, revision, created_at) VALUES ('1','w','thread','update','t',1,'2026-12-29 00:00:00')", [])?;
        Ok(())
    }).unwrap();
    let stop = Arc::new(AtomicBool::new(false));
    let writer = {
        let engine = Arc::clone(&engine);
        let stop = Arc::clone(&stop);
        thread::spawn(move || {
            let mut revision = 2_i64;
            while !stop.load(Ordering::Relaxed) {
                engine.write_tx(|conn| {
                    conn.execute("UPDATE core_thread_snapshots SET revision=?1, snapshot_json=?2 WHERE thread_id='t'", rusqlite::params![revision, json!({"session":{"title":revision.to_string()}}).to_string()])?;
                    conn.execute("INSERT INTO core_sync_changes (change_id, workspace_id, entity_type, operation, entity_id, revision, created_at) VALUES (?1,'w','thread','update','t',?2,'2026-12-29 00:00:00')", rusqlite::params![revision.to_string(), revision])?;
                    Ok(())
                }).unwrap();
                revision += 1;
                thread::yield_now();
            }
        })
    };
    let result = (0..300).find_map(|_| {
        let snapshot = sync_run(&engine, &json!({"workspace_id":"w"})).unwrap();
        let row = &snapshot["threads"][0];
        if snapshot["cursor"] != snapshot["workspace_revision"] ||
            row["title"].as_str().and_then(|s| s.parse::<i64>().ok()) != row["revision"].as_i64() ||
            row["revision"] != snapshot["cursor"] {
            return Some(format!("incoherent snapshot: {snapshot}"));
        }
        let delta = sync_run(&engine, &json!({"workspace_id":"w","cursor":snapshot["cursor"],"limit":10})).unwrap();
        if delta["cursor"].as_i64() > delta["workspace_revision"].as_i64() {
            return Some(format!("incoherent delta: {delta}"));
        }
        None
    });
    stop.store(true, Ordering::Relaxed);
    writer.join().unwrap();
    assert!(result.is_none(), "{result:?}");
}

#[test]
fn sync_snapshot_uses_requested_workspace_cursor() {
    use sunday_core_db::sync_ops::sync_run;
    let dir = tempdir().unwrap();
    let engine = DbEngine::open(&dir.path().join("workspace_cursor.db")).unwrap();
    engine.write_tx(|conn| {
        init_schema(conn);
        conn.execute_batch("INSERT INTO core_sync_changes (change_id, workspace_id, entity_type, operation, entity_id, created_at) VALUES
          ('one','first','thread','update','t','2026-12-29 00:00:00'),
          ('two','second','thread','update','u','2026-12-29 00:00:00');")?;
        Ok(())
    }).unwrap();
    let snapshot = sync_run(&engine, &json!({"workspace_id":"first"})).unwrap();
    assert_eq!(snapshot["cursor"], 1);
    assert_eq!(snapshot["snapshotVersion"], 1);
    assert_eq!(snapshot["workspace_revision"], 1);
    let delta = sync_run(&engine, &json!({"workspace_id":"first","cursor":1})).unwrap();
    assert_eq!(delta["cursor"], 1);
    assert_eq!(delta["has_more"], false);
    assert_eq!(delta["changes"], json!([]));
}

#[test]
fn sync_cursor_ahead_of_restored_database_requires_snapshot() {
    use sunday_core_db::sync_ops::sync_run;
    let dir = tempdir().unwrap();
    let engine = DbEngine::open(&dir.path().join("rewound.db")).unwrap();
    engine.write_tx(|conn| {
        init_schema(conn);
        conn.execute_batch("INSERT INTO core_sync_changes (change_id, workspace_id, entity_type, operation, entity_id, created_at) VALUES
            ('one','restored','thread','update','t','2026-12-29 00:00:00');")?;
        Ok(())
    }).unwrap();
    for (ws, cursor) in [("restored", 1), ("empty", 0)] {
        let stale = sync_run(&engine, &json!({"workspace_id":ws,"cursor":cursor + 1})).unwrap();
        assert_eq!(stale["error"], "SYNC_CURSOR_EXPIRED");
        assert_eq!(stale["cursor"], cursor);
        let snap = sync_run(&engine, &json!({"workspace_id":ws})).unwrap();
        assert_eq!(snap["mode"], "snapshot");
        assert_eq!(snap["cursor"], cursor);
        let delta = sync_run(&engine, &json!({"workspace_id":ws,"cursor":cursor})).unwrap();
        assert_eq!(delta["mode"], "delta");
        assert_eq!(delta["changes"], json!([]));
    }
}
