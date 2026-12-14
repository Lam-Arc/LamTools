//! (只从本机主窗口唤起系统文件夹选择器；不用重启服务)。
use super::{data_dir, local_password_origin as local_main_window, P2pHostState, ReceivedFile};
use serde_json::Value;
use std::path::PathBuf;
use sunday_p2p_status::inbox::{self, View};

#[path = "inbox_receipt.rs"]
mod receipt;

fn from_host(window: &tauri::WebviewWindow) -> Result<(), String> {
    local_main_window(window)
        .then_some(())
        .ok_or_else(|| "请在电脑的 Sunday 主窗口中操作".into())
}

async fn disk<T: Send + 'static>(
    f: impl FnOnce() -> Result<T, String> + Send + 'static,
) -> Result<T, String> {
    tauri::async_runtime::spawn_blocking(f)
        .await
        .map_err(|_| "无法操作接收文件夹".to_string())?
}

#[tauri::command]
pub async fn p2p_inbox_get(window: tauri::WebviewWindow) -> Result<View, String> {
    from_host(&window)?;
    disk(|| inbox::read(&data_dir())).await
}

#[tauri::command]
pub async fn p2p_inbox_choose(window: tauri::WebviewWindow) -> Result<Option<View>, String> {
    from_host(&window)?;
    let selected = rfd::AsyncFileDialog::new()
        .set_title("选择 Sunday 接收文件夹")
        .pick_folder()
        .await;
    let Some(folder) = selected else {
        return Ok(None);
    };
    from_host(&window)?;
    disk(move || inbox::choose(&data_dir(), Some(folder.path())).map(Some)).await
}

#[tauri::command]
pub async fn p2p_inbox_reset(window: tauri::WebviewWindow) -> Result<View, String> {
    from_host(&window)?;
    disk(|| inbox::choose(&data_dir(), None)).await
}

#[tauri::command]
pub async fn p2p_inbox_open(window: tauri::WebviewWindow, path: PathBuf) -> Result<(), String> {
    from_host(&window)?;
    disk(move || {
        let dir = inbox::folder_to_open(&data_dir(), &path)?;
        open::that(dir).map_err(|_| "无法打开接收文件夹".to_string())
    })
    .await
}

#[tauri::command]
pub async fn p2p_inbox_receipt(
    window: tauri::WebviewWindow,
    state: tauri::State<'_, P2pHostState>,
    id: String,
    expected_peer: String,
) -> Result<Value, String> {
    from_host(&window)?;
    // 只认本机收到的记录，不能让 UI 提交一个路径或拿其他设备的同号回执。
    let entry = {
        let book = state
            .transfers
            .lock()
            .map_err(|_| "无法读取收件记录".to_string())?;
        let mut list = book
            .received
            .iter()
            .filter(|e| e.transfer_id == id && e.peer == expected_peer);
        let item = list
            .next()
            .ok_or_else(|| "找不到这条收件记录".to_string())?;
        if list.next().is_some() {
            return Err("这台设备有多条重号收件，请重新发送".into());
        }
        item.clone()
    };
    disk(move || receipt::issue(&data_dir(), &entry)).await
}
