//! Isolated Android-to-PC candidate, not wired into the shipped app.
//! The caller supplies only a file selected into private host staging. The
//! live authenticated Client is looked up anew per block, then pinned for
//! the call. No connection creation, attachment endpoint, or new file protocol.
use sunday_p2p::transfer::{
    as_anyhow, send_file_with_id, InterruptedCall, ProgressSink, SentFile, METHOD_CANCEL,
};
use anyhow::{anyhow, Result};
use serde_json::{json, Value};
use std::{
    future::Future,
    path::Path,
    sync::atomic::{AtomicBool, Ordering},
};

pub struct ActivePeer<T> {
    pub peer: String,
    pub client: T,
}

pub(crate) fn require_original_picker_client<T>(
    before: &std::sync::Arc<T>,
    current: &std::sync::Arc<T>,
) -> std::result::Result<(), String> {
    if std::sync::Arc::ptr_eq(before, current) { Ok(()) } else {
        Err("工作设备连接已变化，请重新选择文件".to_owned())
    }
}

pub enum FileCallError {
    LinkInterrupted(anyhow::Error),
    Refused(anyhow::Error),
}

// The callback must resolve to a handle for the same exact Client whose
// authenticated peer was read. Do not pass the mutable P2pState as the handle.
pub async fn send_selected_to_peer<T, Find, Resolve, Call, Reply>(
    staged_file: &Path,
    display_name: Option<&str>,
    transfer_id: &str,
    expected_peer: &str,
    stopped: &AtomicBool,
    progress: &ProgressSink,
    find: Find,
    call: Call,
) -> Result<SentFile>
where
    Find: Fn() -> Resolve,
    Resolve: Future<Output = Option<ActivePeer<T>>>,
    Call: Fn(T, String, Value) -> Reply,
    Reply: Future<Output = std::result::Result<Value, FileCallError>>,
{
    // Discard a picker result if the active device changed before upload starts.
    let peer = find().await.ok_or_else(|| anyhow!("电脑已经断开"))?;
    if peer.peer != expected_peer {
        return Err(anyhow!("工作设备已切换，请重新选择文件"));
    }
    let call_once = |method: String, params: Value| {
        let find = &find;
        let call = &call;
        async move {
            let active = find().await;
            if stopped.load(Ordering::Acquire) {
                // Cancel only the pinned recipient; don't close its workbench Client.
                if let Some(active) = active.filter(|active| active.peer == expected_peer) {
                    let _ = call(active.client, METHOD_CANCEL.into(), json!({
                        "id": transfer_id, "reason": "发送方取消了传输",
                    })).await;
                }
                return Err(anyhow!("[file_cancelled] 已取消"));
            }
            let active = active.ok_or_else(|| InterruptedCall(anyhow!("电脑连接已中断")))?;
            if active.peer != expected_peer {
                return Err(anyhow!("工作设备已切换，文件未发送到新设备"));
            }
            match call(active.client, method, params).await {
                Ok(reply) => Ok(reply),
                Err(FileCallError::LinkInterrupted(err)) => Err(InterruptedCall(err).into()),
                Err(FileCallError::Refused(err)) => Err(err),
            }
        }
    };
    send_file_with_id(call_once, staged_file, display_name, Some(transfer_id), progress)
        .await
        .map_err(as_anyhow)
}
