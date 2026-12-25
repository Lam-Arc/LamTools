use rusqlite::{params, Connection};
use serde_json::{json, Value};
use sunday_core_db::pool::DbEngine;
use sunday_core_db::runtime::{events_list_after, events_list_after_with_replay_hint};
use tempfile::tempdir;

fn schema(conn: &Connection) {
    conn.execute_batch(
        "CREATE TABLE core_app_events (
            event_id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, seq INTEGER NOT NULL,
            turn_id TEXT, item_id TEXT, parent_item_id TEXT, client_message_id TEXT,
            payload_json TEXT NOT NULL, method TEXT NOT NULL, workspace_id TEXT NOT NULL,
            entity_type TEXT NOT NULL, entity_id TEXT NOT NULL, event_seq INTEGER NOT NULL,
            revision INTEGER NOT NULL, event_type TEXT NOT NULL, created_at TEXT
        );
        CREATE UNIQUE INDEX idx_event_seq ON core_app_events(thread_id, seq);",
    )
    .unwrap();
}

fn insert(conn: &Connection, thread: &str, seq: i64, payload: &str) {
    conn.execute(
        "INSERT INTO core_app_events VALUES (?1,?2,?3,NULL,NULL,NULL,NULL,?4,
         'core/runItem','workspace','thread.event',?2,?3,?3,'core/runItem','2026-12-25 02:00:00')",
        params![format!("{thread}-{seq}"), thread, seq, payload],
    )
    .unwrap();
}

fn seqs(value: &Value) -> Vec<i64> {
    value.as_array().unwrap().iter().map(|row| row["seq"].as_i64().unwrap()).collect()
}

#[test]
fn replay_hint_keeps_crossing_row_and_preserves_small_or_unhinted_pages() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("events.db");
    let conn = Connection::open(&path).unwrap();
    schema(&conn);
    for i in 1..=33 {
        insert(&conn, "large", i, &json!({"result": "x".repeat(32 * 1024)}).to_string());
        insert(&conn, "small", i, &json!({"result": "ok", "numeric": [0, 1.2e-9, null, true]}).to_string());
    }
    drop(conn);
    let engine = DbEngine::open(&path).unwrap();
    let full = events_list_after(&engine, "large", 0, 33).unwrap();
    assert_eq!(seqs(&full), (1..=33).collect::<Vec<_>>());
    let bounded = events_list_after_with_replay_hint(&engine, "large", 0, 33, Some(256 * 1024)).unwrap();
    // Eight decoded values exactly equal the lower bound; include the ninth.
    assert_eq!(bounded.as_array().unwrap(), &full.as_array().unwrap()[..9]);
    let small = events_list_after(&engine, "small", 0, 33).unwrap();
    assert_eq!(events_list_after_with_replay_hint(&engine, "small", 0, 33, Some(256 * 1024)).unwrap(), small);
    assert_eq!(events_list_after_with_replay_hint(&engine, "large", 0, 5, Some(256 * 1024)).unwrap(),
               events_list_after(&engine, "large", 0, 5).unwrap());
}

#[test]
fn hint_counts_decoded_nested_string_values_not_storage_bytes_or_other_json() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("events.db");
    let conn = Connection::open(&path).unwrap();
    schema(&conn);
    // Non-object pairs, keys, numeric and null contribute zero; escaped Unicode
    // is counted by decoded UTF-8 bytes. Gaps stay visible to the Python caller.
    insert(&conn, "probe", 1, r#"[["x","duplicate"],["x","value"]]"#);
    insert(&conn, "probe", 3, r#" { "very long key": [ null, 1.2e-9, {"value":"\u4e2d\\\n\""} ] } "#);
    insert(&conn, "probe", 4, r#" {"value":"x"} "#);
    insert(&conn, "probe", 5, r#"{"value":"ignored tail"}"#);
    insert(&conn, "oversize", 1, &json!({"result": "x".repeat(65537)}).to_string());
    insert(&conn, "oversize", 2, "{}");
    drop(conn);
    let engine = DbEngine::open(&path).unwrap();
    let full = events_list_after(&engine, "probe", 0, 5).unwrap();
    assert_eq!(seqs(&full), vec![1, 3, 4, 5]);
    // 中 is three bytes, backslash/newline/quote one each = six, not escaped storage length.
    let bounded = events_list_after_with_replay_hint(&engine, "probe", 0, 5, Some(6)).unwrap();
    assert_eq!(seqs(&bounded), vec![1, 3, 4]);
    assert_eq!(bounded.as_array().unwrap(), &full.as_array().unwrap()[..3]);
    let oversize = events_list_after_with_replay_hint(&engine, "oversize", 0, 3, Some(65536)).unwrap();
    assert_eq!(seqs(&oversize), vec![1]);
}
