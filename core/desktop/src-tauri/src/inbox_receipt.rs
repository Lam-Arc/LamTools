//! (自选文件夹内只有实际收到的文件可加入项目，不能把整目录当作资料源)。
use super::ReceivedFile;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{fs, io::Write, path::Path, time::UNIX_EPOCH};
use sunday_p2p_status::inbox;

/// 旧版按日期的回执不变；自选目录按需签发本地凭条，不把绝对路径发给 Web 或写入项目。
pub(super) fn issue(state: &Path, entry: &ReceivedFile) -> Result<Value, String> {
    let path = Path::new(&entry.path);
    if !path.is_absolute() || path.file_name().and_then(|p| p.to_str()) != Some(&entry.name) {
        return Err("收件记录与文件不符".into());
    }
    if let Ok(relative) = path.strip_prefix(inbox::default_dir(state)) {
        if let Some(day) = relative.parent().and_then(|p| p.to_str()) {
            if day.len() == 10
                && day.bytes().enumerate().all(|(i, b)| {
                    if matches!(i, 4 | 7) {
                        b == b'-'
                    } else {
                        b.is_ascii_digit()
                    }
                })
            {
                return Ok(json!({"relative":format!("{day}/{}",entry.name)}));
            }
        }
    }
    let unavailable = "找不到原收件，可能已移动或删除";
    let meta = fs::symlink_metadata(path).map_err(|_| unavailable)?;
    if !meta.is_file() || meta.len() != entry.size {
        return Err("原收件已变更".into());
    }
    let mtime = meta
        .modified()
        .map_err(|_| unavailable)?
        .duration_since(UNIX_EPOCH)
        .map_err(|_| unavailable)?
        .as_nanos();
    let raw = serde_json::to_vec(&json!({
        "id":entry.transfer_id,"peer":entry.peer,"path":entry.path,"name":entry.name,
        "size":entry.size,"mtime_ns":mtime,
    }))
    .map_err(|_| "无法生成收件回执")?;
    let key = format!("{:x}", Sha256::digest(&raw));
    let directory = state.join("inbox-imports-v1");
    let failed = "无法保存本机回执";
    fs::create_dir_all(&directory).map_err(|_| failed)?;
    let record = directory.join(&key);
    match fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&record)
    {
        Ok(mut f) => {
            if f.write_all(&raw).and_then(|_| f.sync_all()).is_err() {
                drop(f);
                let _ = fs::remove_file(&record);
                return Err(failed.into());
            }
        }
        Err(err)
            if err.kind() == std::io::ErrorKind::AlreadyExists
                && fs::read(&record).is_ok_and(|v| v == raw) => {}
        Err(_) => return Err(failed.into()),
    }
    Ok(json!({"desktop_key":key}))
}
