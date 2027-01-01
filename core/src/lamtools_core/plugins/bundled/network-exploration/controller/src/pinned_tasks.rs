//! State transitions operating on the Download Center's existing persisted rows.
use serde_json::{json, Value};

fn is_http(row: &Value) -> bool {
    row["backend"] == "pinned_http"
}

fn invalidate(row: &mut Value) {
    row["generation"] = json!(row["generation"].as_u64().unwrap_or(0).saturating_add(1));
}

fn public(row: &Value) -> Value {
    let mut output = row.clone();
    if let Some(map) = output.as_object_mut() {
        map.remove("recipe");
    }
    output
}

pub fn reserve(rows: &mut Vec<Value>, spec: &Value, gid: String) -> Result<Value, String> {
    let filename = spec["filename"].as_str().ok_or("缺少文件名")?;
    let directory = spec["directory"].as_str().ok_or("缺少下载目录")?;
    let hash = spec["sha256"].as_str().ok_or("缺少固定校验值")?;
    let source = spec["source"].as_str().ok_or("缺少来源")?;
    let expected = spec["expected_bytes"].as_u64();
    let maximum = spec["max_bytes"].as_u64().or(expected).ok_or("缺少原下载大小上限")?;
    if hash.len() != 64 || !hash.bytes().all(|x| x.is_ascii_hexdigit()) || maximum == 0
        || expected.is_some_and(|n| n == 0 || n > maximum)
        || !matches!(source, "model" | "speech" | "plugin" | "update") {
        return Err("固定下载描述无效".into());
    }
    if filename.is_empty() || filename == "." || filename == ".." || filename.contains(['/', '\\', ':', '\0'])
        || !std::path::Path::new(directory).is_absolute()
        || !spec["kind"].as_str().is_some_and(|x| !x.is_empty())
        || !spec["key"].as_str().is_some_and(|x| !x.is_empty()) {
        return Err("固定下载目标无效".into());
    }
    for row in rows.iter_mut().filter(|row| {
        row["filename"].as_str().is_some_and(|n| n.eq_ignore_ascii_case(filename))
            && row["directory"].as_str().is_some_and(|d| d.eq_ignore_ascii_case(directory))
    }) {
        if is_http(row) && row["sha256"] == hash && row["source"] == source {
            // Only an explicit new reserve can reuse the original identity
            // for a missing output (e.g. a consumed temporary voice archive)
            // or a verified invalid completion. A stale repair request must
            // not reset a newer generation of this same download.
            let repair = spec["repair_generation"].as_u64()
                .is_some_and(|generation| row["generation"].as_u64() == Some(generation));
            if row["status"] == "complete" && (repair || !std::path::Path::new(directory).join(filename).is_file()) {
                invalidate(row);
                row["status"] = json!("waiting");
                row["completedLength"] = json!("0");
                row.as_object_mut().unwrap().remove("fingerprint");
            }
            if matches!(row["status"].as_str(), Some("error" | "removed" | "waiting" | "paused" | "recoverable")) {
                if spec["origin_route"].is_string() {
                    row["recipe"]["origin_route"] = spec["origin_route"].clone();
                }
            }
            return Ok(public(row));
        }
        if !matches!(row["status"].as_str(), Some("removed" | "complete")) {
            return Err("同一目标文件已有下载任务".into());
        }
    }
    let row = json!({"gid":gid, "backend":"pinned_http", "source":source,
        "filename":filename, "directory":directory, "sha256":hash,
        "expected_bytes":expected, "max_bytes":maximum, "status":"waiting", "generation":0,
        "totalLength":expected.map(|n| n.to_string()), "completedLength":"0",
        "recipe":{"kind":spec["kind"], "key":spec["key"], "origin_route":spec["origin_route"],"storage":spec["storage"]},
        "title":spec.get("title")});
    let result = public(&row);
    rows.push(row);
    Ok(result)
}

pub fn recover(rows: &mut [Value]) -> bool {
    let mut changed = false;
    for row in rows.iter_mut().filter(|row| is_http(row)
        && matches!(row["status"].as_str(), Some("waiting" | "active"))) {
        invalidate(row);
        row["status"] = json!("recoverable");
        changed = true;
    }
    changed
}

pub fn act(row: &mut Value, action: &str) -> Result<Value, String> {
    let state = row["status"].as_str().unwrap_or("");
    let next = match (action, state) {
        ("pause", "waiting" | "active" | "recoverable") => "paused",
        ("cancel", "waiting" | "active" | "paused" | "recoverable" | "error") => "removed",
        ("resume", "paused" | "recoverable") | ("retry", "error" | "removed") => "waiting",
        _ => return Err("此下载当前不支持该操作".into()),
    };
    invalidate(row);
    row["status"] = json!(next);
    row.as_object_mut().unwrap().remove("errorText");
    Ok(public(row))
}

// Return the previous single row so the controller can undo an uncommitted
// claim without copying the whole download queue on each polling tick.
pub fn claim_with_undo(rows: &mut [Value], limit: usize) -> Option<(usize, Value)> {
    let occupied = rows.iter().filter(|row| row["status"] == "active").count();
    if occupied >= limit { return None; }
    let index = rows.iter().position(|row| is_http(row) && row["status"] == "waiting")?;
    let row = &mut rows[index];
    let before = row.clone();
    invalidate(row);
    row["status"] = json!("active");
    Some((index, before))
}

#[cfg(test)]
fn claim(rows: &mut [Value], limit: usize) -> Option<Value> {
    let (index, _) = claim_with_undo(rows, limit)?;
    Some(rows[index].clone())
}

pub fn report(rows: &mut [Value], update: &Value) -> Result<Value, String> {
    let row = rows.iter_mut().find(|row| is_http(row) && row["gid"] == update["gid"])
        .ok_or("下载任务不存在")?;
    if row["status"] != "active" || row["generation"] != update["generation"] {
        return Ok(json!({"accepted":false}));
    }
    let bytes = update["bytes"].as_u64().ok_or("缺少实际传输字节")?;
    let upper = row["max_bytes"].as_u64().unwrap_or(0);
    if bytes > upper { return Err("下载体超出原先上限".into()); }
    match update["event"].as_str() {
        Some("progress") => {}
        Some("complete") if row["sha256"] == update["sha256"]
            && row["expected_bytes"].as_u64().is_none_or(|n| n == bytes) => {
            row["status"] = json!("complete");
            if update["fingerprint"].is_array() {
                row["fingerprint"] = update["fingerprint"].clone();
            }
            row["totalLength"] = json!(bytes.to_string());
        }
        Some("error") => {
            row["status"] = json!("error");
            let reason = if update["code"] == "integrity" { "资源校验未通过" } else if update["code"] == "internal" { "下载服务内部错误，可重试" } else { "下载中断，可重试" };
            row["errorText"] = json!(reason);
            row["canRetry"] = json!(true);
        }
        _ => return Err("下载完成记录与固定描述不符".into()),
    }
    row["completedLength"] = json!(bytes.to_string());
    Ok(json!({"accepted":true,"task":public(row)}))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn spec() -> Value {
        json!({"filename":"模型.gguf","directory":std::env::temp_dir().join("sunday-pinned-task-fixture"),"sha256":"a".repeat(64),"source":"model",
               "kind":"hf","key":"fixture-pin","expected_bytes":null,"max_bytes":100})
    }
    #[test]
    fn one_original_id_and_late_progress_cannot_unpause() {
        let mut rows=vec![];
        reserve(&mut rows,&spec(),"first".into()).unwrap();
        assert_eq!(reserve(&mut rows,&spec(),"second".into()).unwrap()["gid"],"first");
        let old=claim(&mut rows,1).unwrap()["generation"].clone();
        assert!(claim(&mut rows,1).is_none());
        act(&mut rows[0],"pause").unwrap();
        assert_eq!(report(&mut rows,&json!({"gid":"first","generation":old,
                   "event":"progress","bytes":31})).unwrap()["accepted"],false);
        assert_eq!(rows[0]["status"],"paused");
        act(&mut rows[0],"resume").unwrap();
        let latest=claim(&mut rows,1).unwrap();
        assert_ne!(latest["generation"],old);
        assert_eq!(latest["gid"],"first");
    }
    #[test]
    fn unknown_length_not_fabricated_and_reports_require_original_pin() {
        let mut rows=vec![];
        reserve(&mut rows,&spec(),"first".into()).unwrap();
        assert!(rows[0]["totalLength"].is_null());
        let generation=claim(&mut rows,1).unwrap()["generation"].clone();
        assert!(report(&mut rows,&json!({"gid":"first","generation":generation,
                    "event":"progress","bytes":101})).is_err());
        assert!(report(&mut rows,&json!({"gid":"first","generation":generation,
                    "event":"complete","bytes":70,"sha256":"wrong"})).is_err());
        assert_eq!(rows[0]["status"],"active");
        assert!(report(&mut rows,&json!({"gid":"first","generation":generation,
                    "event":"complete","bytes":70,"sha256":"a".repeat(64)})).unwrap()["accepted"]==true);
        assert_eq!(rows[0]["totalLength"],"70");
    }
    #[test]
    fn restart_keeps_existing_row_and_waits_for_existing_resume_action() {
        let mut rows=vec![];
        reserve(&mut rows,&spec(),"old-task".into()).unwrap();
        let old=claim(&mut rows,1).unwrap()["generation"].clone();
        assert!(recover(&mut rows));
        assert!(claim(&mut rows,1).is_none());
        assert_eq!(rows[0]["status"],"recoverable");
        act(&mut rows[0],"resume").unwrap();
        // Repeating the same resume (e.g. after a lost receipt) cannot enqueue a
        // second transfer or change its original GID, destination or content pin.
        assert!(act(&mut rows[0],"resume").is_err());
        let next=claim(&mut rows,1).unwrap();
        assert_eq!(next["gid"],"old-task");
        assert_eq!(next["directory"],spec()["directory"]);
        assert_eq!(next["filename"],spec()["filename"]);
        assert_eq!(next["sha256"],spec()["sha256"]);
        assert_ne!(next["generation"],old);
        assert_eq!(rows.len(),1);
        assert!(claim(&mut rows,1).is_none());
        assert_eq!(report(&mut rows,&json!({"gid":"old-task","generation":old,
                    "event":"complete","bytes":40,"sha256":"a".repeat(64)})).unwrap()["accepted"],false);
        assert!(report(&mut rows,&json!({"gid":"old-task","generation":next["generation"],
                    "event":"complete","bytes":40,"sha256":"wrong"})).is_err());
        assert_eq!(rows[0]["status"],"active");
    }
}
