//! Standalone model-usage writer, isolated from the large Core event database.
use rusqlite::{params, Connection};
use serde::Deserialize;
use std::{path::Path, sync::Mutex, time::Duration};

const SCHEMA: &str = "CREATE TABLE IF NOT EXISTS model_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, day TEXT NOT NULL,
    model_record_id TEXT NOT NULL DEFAULT '', model_id TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL DEFAULT '', provider_name TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '', input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0, cached_tokens INTEGER NOT NULL DEFAULT 0,
    calls INTEGER NOT NULL DEFAULT 1, usage_available INTEGER NOT NULL DEFAULT 1);
    CREATE INDEX IF NOT EXISTS idx_model_usage_ts ON model_usage(ts);
    CREATE INDEX IF NOT EXISTS idx_model_usage_day ON model_usage(day);
    CREATE INDEX IF NOT EXISTS idx_model_usage_model ON model_usage(model_record_id);";

#[derive(Deserialize)]
pub struct UsageRow {
    ts: String,
    day: String,
    model_record_id: String,
    model_id: String,
    provider_id: String,
    provider_name: String,
    session_id: String,
    input_tokens: i64,
    output_tokens: i64,
    cached_tokens: i64,
    usage_available: bool,
}

// One persistent serialized writer per process. Reuse the WAL connection;
// the read path and portable on-disk format remain compatible with Python.
static WRITER: Mutex<Option<(String, Connection)>> = Mutex::new(None);

fn connect(path: &str) -> Result<Connection, String> {
    if let Some(parent) = Path::new(path).parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let db = Connection::open(path).map_err(|e| e.to_string())?;
    db.busy_timeout(Duration::from_secs(2))
        .map_err(|e| e.to_string())?;
    db.execute_batch("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;")
        .map_err(|e| e.to_string())?;
    db.execute_batch(SCHEMA).map_err(|e| e.to_string())?;
    Ok(db)
}

pub fn record(path: &str, row: UsageRow) -> Result<(), String> {
    let mut writer = WRITER.lock().map_err(|e| e.to_string())?;
    if writer.as_ref().map(|(p, _)| p.as_str()) != Some(path) {
        *writer = None;
        *writer = Some((path.to_owned(), connect(path)?));
    }
    let (_, db) = writer.as_ref().ok_or("usage writer unavailable")?;
    db.execute(
        "INSERT INTO model_usage (ts,day,model_record_id,model_id,provider_id,provider_name,
        session_id,input_tokens,output_tokens,cached_tokens,calls,usage_available)
        VALUES (?1,?2,?3,?4,?5,?6,?7,?8,?9,?10,1,?11)",
        params![
            row.ts,
            row.day,
            row.model_record_id,
            row.model_id,
            row.provider_id,
            row.provider_name,
            row.session_id,
            row.input_tokens,
            row.output_tokens,
            row.cached_tokens,
            row.usage_available as i64
        ],
    )
    .map(|_| ())
    .map_err(|e| e.to_string())
}

pub fn close() {
    if let Ok(mut writer) = WRITER.lock() {
        *writer = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn writes_compatible_rows_and_preserves_tokens() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("usage.db");
        for available in [true, false] {
            record(
                path.to_str().unwrap(),
                UsageRow {
                    ts: "2026-12-25T10:00:00+08:00".into(),
                    day: "2026-12-25".into(),
                    model_record_id: "m".into(),
                    model_id: "model".into(),
                    provider_id: "p".into(),
                    provider_name: "provider".into(),
                    session_id: "s".into(),
                    input_tokens: 7,
                    output_tokens: 3,
                    cached_tokens: 2,
                    usage_available: available,
                },
            )
            .unwrap();
        }
        let db = Connection::open(&path).unwrap();
        let totals: (i64, i64, i64, i64, i64) = db
            .query_row(
                "SELECT COUNT(*),SUM(input_tokens),
            SUM(output_tokens),SUM(cached_tokens),SUM(usage_available) FROM model_usage",
                [],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?, r.get(4)?)),
            )
            .unwrap();
        assert_eq!(totals, (2, 14, 6, 4, 1));
        drop(db);
        close();
    }
}
