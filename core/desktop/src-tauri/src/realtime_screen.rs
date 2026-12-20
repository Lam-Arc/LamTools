//! Windows selects the current entire monitor in the trusted main WebView.
//! Core owns a single physical capture stream for both perception and input.

use serde_json::Value;
use tauri::{State, Webview};

#[tauri::command]
pub async fn realtime_screen_start(
    view: Webview,
    state: State<'_, crate::BackendState>,
    id: String,
    model_record: String,
) -> Result<Value, String> {
    crate::browser::url_policy::require_main(&view).map_err(|error| error.message)?;
    #[cfg(windows)]
    {
        let monitor = view
            .window()
            .current_monitor()
            .map_err(|_| "无法定位当前显示器。")?
            .ok_or("无法定位当前显示器。")?;
        let position = monitor.position();
        let size = monitor.size();
        let source = crate::pet::platform::monitor_at(position.x, position.y)
            .map_err(|_| "无法读取当前显示器。")?;
        // Tauri and Win32 both report physical coordinates. Don't default to
        // some other monitor if the display topology is changing at startup.
        if (
            source.x,
            source.y,
            source.width as u32,
            source.height as u32,
        ) != (position.x, position.y, size.width, size.height)
        {
            return Err("显示器设置已变化，请重新进入实时模式。".into());
        }
        let base = crate::get_api_base(state)?;
        let payload = serde_json::json!({
            "action": "start", "id": id, "modelRecord": model_record,
            "nativeDisplay": {"name": source.id, "bounds": [source.x, source.y, source.width, source.height]}
        });
        tauri::async_runtime::spawn_blocking(move || {
            crate::native_local_models::realtime_start(&base, payload)
        })
        .await
        .map_err(|_| "本机实时屏幕共享启动失败。".to_owned())?
    }
    #[cfg(not(windows))]
    {
        let _ = (view, state, id, model_record);
        Err("此平台不支持 Windows 原生屏幕共享。".into())
    }
}
