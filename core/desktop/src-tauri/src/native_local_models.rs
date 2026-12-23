// (只有主界面可管理本地引擎；不把令牌、命令行或任意可执行路径交给前端。)
use serde_json::{json, Value};
mod drop;
mod http;
use http::request;
pub(crate) use http::token;
#[cfg(windows)]
pub(crate) use http::realtime_start;
use tauri::Manager;
pub(crate) mod read_aloud;

// user:“本地轻量语音识别功能”+(仅主窗口可以将短 PCM 帧交给受令牌保护的本机进程；无路径、URL 或命令入口)。
#[derive(serde::Deserialize, serde::Serialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum DictationRequest {
    Status,
    Install { pack: String },
    InstallTurns,
    CancelInstall,
    Begin {
        pack: String,
        id: String,
        #[serde(default)]
        turns: bool,
        #[serde(default, rename = "boundarySource", skip_serializing_if = "Option::is_none")]
        boundary_source: Option<String>,
    },
    Feed {
        id: String,
        seq: u32,
        rate: u32,
        pcm: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        chunks: Option<Vec<usize>>,
    },
    Finish { id: String, seq: u32 },
    Abort { id: String },
}

#[tauri::command]
pub async fn native_dictation(
    webview: tauri::Webview,
    state: tauri::State<'_, crate::BackendState>,
    request: DictationRequest,
) -> Result<Value, String> {
    if webview.label() != "main"
        || matches!(&request, DictationRequest::Feed { pcm, .. } if pcm.len() > 87_384)
    {
        return Err("invalid dictation request".into());
    }
    let base = crate::get_api_base(state)?;
    let starting = matches!(&request, DictationRequest::Begin { .. });
    let payload = json!({"action": "dictation", "request": request});
    tauri::async_runtime::spawn_blocking(move || {
        if starting {
            http::request_with_timeout(&base, payload, std::time::Duration::from_secs(35))
        } else {
            http::request(&base, payload)
        }
    })
    .await
    .map_err(|_| "local dictation unavailable".to_owned())?
}

#[tauri::command]
pub async fn native_local_models(
    webview: tauri::Webview,
    state: tauri::State<'_, crate::BackendState>,
    action: String,
    backend: Option<String>,
    model: Option<String>,
    ticket: Option<String>,
    mirror: Option<bool>,
    reference: Option<String>,
    port: Option<u16>,
    context: Option<u32>,
) -> Result<Value, String> {
    if webview.label() != "main" {
        return Err("请使用 Sunday 主窗口管理模型。".into());
    }
    let base = crate::get_api_base(state)?;
    if action == "tide_drop_zone" {
        return drop::open(webview.app_handle().clone(), base).await;
    }
    let payload = match action.as_str() {
        // (目录只接受系统文件夹选择器的返回值，工具自检不接收脚本或任意提示词。)
        "status" | "stop" | "verify" | "tide_deploy" => json!({"action": action}),
        // (只转发公开条目 ID 和资源计划，不允许自定义链接或命令。)
        "hub_status" => {
            json!({"action": action, "model": model, "mirror": mirror.unwrap_or(false)})
        }
        "hub_refresh" => json!({"action": action, "backend": backend}),
        "hub_deploy" => json!({
            "action": action, "ticket": ticket, "model": model, "mirror": mirror.unwrap_or(false), "context": context
        }),
        "storage" => {
            let Some(folder) = rfd::AsyncFileDialog::new()
                .set_title("选择本机模型目录")
                .pick_folder()
                .await
            else {
                return Ok(json!({"cancelled": true}));
            };
            json!({"action": action, "path": folder.path()})
        }
        "discover" => json!({"action": action, "port": port}),
        "plan" => json!({"action": action, "model": model}),
        "prepare" => json!({"action": action, "ref": reference}),
        "deploy" => {
            let mut payload = json!({"action": action, "ticket": ticket, "mirror": mirror.unwrap_or(false)});
            if let Some(context) = context {
                payload["context"] = json!(context);
            }
            payload
        }
        "tide_select" => {
            let Some(file) = rfd::AsyncFileDialog::new()
                .set_title("选择 Tide 兼容的 .strata 文件")
                .add_filter("Strata", &["strata"])
                .pick_file()
                .await
            else {
                return Ok(json!({"cancelled": true}));
            };
            json!({"action": "tide_import", "path": file.path()})
        }
        "import" => {
            let Some(file) = rfd::AsyncFileDialog::new()
                .set_title("选择本机模型")
                .add_filter("GGUF", &["gguf"])
                .pick_file()
                .await
            else {
                return Ok(json!({"cancelled": true}));
            };
            json!({"action": action, "backend": backend, "path": file.path()})
        }
        _ => return Err("不支持的模型操作。".into()),
    };
    tauri::async_runtime::spawn_blocking(move || request(&base, payload))
        .await
        .map_err(|_| "本机模型服务请求失败".to_owned())?
}

#[cfg(test)]
mod dictation_tests {
    use super::*;

    #[test]
    fn realtime_dictation_begin_preserves_the_requested_boundary_source() {
        let mut begin = json!({"kind": "begin", "pack": "mixed", "id": "s", "turns": true});
        let ordinary: DictationRequest = serde_json::from_value(begin.clone()).unwrap();
        assert_eq!(serde_json::to_value(ordinary).unwrap(), begin);
        begin["boundarySource"] = json!("stt_native_punctuation");
        let realtime: DictationRequest = serde_json::from_value(begin.clone()).unwrap();
        assert_eq!(serde_json::to_value(realtime).unwrap(), begin);
    }
}
