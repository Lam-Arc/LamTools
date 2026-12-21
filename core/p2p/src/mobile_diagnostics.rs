use std::{
    fs,
    path::PathBuf,
    sync::Mutex,
    time::{Duration, SystemTime, UNIX_EPOCH},
};

use anyhow::{bail, Result};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

use crate::{Client, PathKind};

const HISTORY_LIMIT: usize = 500;
const BATCH_SIZE: usize = 50;

#[derive(Serialize, Deserialize)]
struct Journal {
    stream: String,
    next_id: u64,
    entries: Vec<Value>,
}

/// user:“同步”+(原生 P2P 按配对目标持久化脱敏记录，重连接上后补传)。
pub struct MobileDiagnostics {
    root: PathBuf,
    files: Mutex<()>,
    uploading: tokio::sync::Mutex<()>,
}

impl MobileDiagnostics {
    pub fn new(root: PathBuf) -> Self {
        Self {
            root,
            files: Mutex::new(()),
            uploading: tokio::sync::Mutex::new(()),
        }
    }

    fn path(&self, peer: &str) -> Result<PathBuf> {
        if peer.len() != 64 || !peer.bytes().all(|byte| byte.is_ascii_hexdigit()) {
            bail!("invalid diagnostics target");
        }
        Ok(self.root.join(format!("{peer}.json")))
    }

    fn read(&self, peer: &str) -> Result<Journal> {
        match fs::read(self.path(peer)?) {
            Ok(data) => Ok(serde_json::from_slice(&data)?),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(Journal {
                stream: stream_id(),
                next_id: 1,
                entries: Vec::new(),
            }),
            Err(error) => Err(error.into()),
        }
    }

    pub fn record(&self, peer: &str, state: &str, route: PathKind) -> Result<()> {
        let _lock = self.files.lock().unwrap_or_else(|error| error.into_inner());
        let mut journal = self.read(peer)?;
        let at = SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis() as u64;
        let mut entry =
            json!({ "id": journal.next_id, "at": at, "event": "state", "state": state });
        if route != PathKind::Unknown {
            entry["route"] = json!(route.as_str());
        }
        journal.entries.push(entry);
        journal.next_id += 1;
        let excess = journal.entries.len().saturating_sub(HISTORY_LIMIT);
        journal.entries.drain(..excess);
        fs::create_dir_all(&self.root)?;
        let path = self.path(peer)?;
        let pending = path.with_extension("tmp");
        fs::write(&pending, serde_json::to_vec(&journal)?)?;
        fs::rename(pending, path)?;
        Ok(())
    }

    pub async fn upload(&self, client: &Client) -> Result<()> {
        let _upload = self.uploading.lock().await;
        let journal = {
            let _lock = self.files.lock().unwrap_or_else(|error| error.into_inner());
            self.read(&client.peer)?
        };
        if journal.entries.is_empty() {
            return Ok(());
        }
        let send = |entries: &[Value]| {
            let params = json!({ "stream": journal.stream, "entries": entries });
            async move {
                let reply = client
                    .call_with_timeout(
                        "diagnostics/mobile-connection",
                        params,
                        Duration::from_secs(4),
                    )
                    .await?;
                reply["cursor"]
                    .as_u64()
                    .ok_or_else(|| anyhow::anyhow!("invalid diagnostics cursor"))
            }
        };
        let cursor = send(&[]).await?;
        let pending = journal
            .entries
            .partition_point(|entry| entry["id"].as_u64().unwrap_or(0) <= cursor);
        for batch in journal.entries[pending..].chunks(BATCH_SIZE) {
            if send(batch).await?
                < batch
                    .last()
                    .and_then(|entry| entry["id"].as_u64())
                    .unwrap_or(0)
            {
                bail!("diagnostics not acknowledged");
            }
        }
        Ok(())
    }
}

fn stream_id() -> String {
    iroh::SecretKey::generate().to_bytes()[..16]
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mobile_diagnostics_native_retains_redacted_records_per_peer() -> Result<()> {
        let dir = std::env::temp_dir().join(format!("sunday-diagnostics-{}", stream_id()));
        let a = "a".repeat(64);
        let b = "b".repeat(64);
        let recorder = MobileDiagnostics::new(dir.clone());
        recorder.record(&a, "disconnected", PathKind::Relay)?;
        recorder.record(&b, "connected", PathKind::Direct)?;
        let restarted = MobileDiagnostics::new(dir.clone());
        restarted.record(&a, "connected", PathKind::Direct)?;
        let journal = restarted.read(&a)?;
        assert_eq!(journal.entries.len(), 2);
        assert_eq!(journal.entries[0]["state"], "disconnected");
        assert_eq!(journal.entries[1]["id"], 2);
        assert_eq!(journal.entries[1]["route"], "direct");
        assert_eq!(restarted.read(&b)?.entries.len(), 1);
        assert!(!serde_json::to_string(&journal)?.contains(&a));
        fs::remove_file(restarted.path(&a)?)?;
        fs::remove_file(restarted.path(&b)?)?;
        fs::remove_dir(dir)?;
        Ok(())
    }
}
