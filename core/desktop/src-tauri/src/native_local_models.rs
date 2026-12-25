// (只有主界面可管理本地引擎；不把令牌、命令行或任意可执行路径交给前端。)
use serde_json::{json, Value};
mod drop;
mod http;
use http::request;
pub(crate) use http::token;

pub(crate) fn drain_usage_before_quit(base: &str) -> Result<(), String> {
    http::request_owned(base, "/api/core/native-usage-drain", json!({}),
                        std::time::Duration::from_secs(20)).map(|_| ())
}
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
    request_data: Option<Value>,
) -> Result<Value, String> {
    if webview.label() != "main" {
        return Err("请使用 Sunday 主窗口管理模型。".into());
    }
    let base = crate::get_api_base(state)?;
    if action == "tide_drop_zone" || action == "library_drop_zone" {
        return drop::open(webview.app_handle().clone(), base, action == "library_drop_zone").await;
    }
    let payload = match action.as_str() {
        "catalog_search" | "catalog_detail" | "catalog_link" | "catalog_revisions" | "library_download" | "library_import" | "library_configure" | "library_save_configuration" | "tide_vision_config" | "library_transfer" | "library_remove" | "library_connect" => {
            let mut fields = request_data.and_then(|value| value.as_object().cloned())
                .ok_or_else(|| "missing catalogue request".to_owned())?;
            fields.insert("action".into(), json!(action));
            Value::Object(fields)
        }
        "library_status" | "library_discover" => json!({"action": action}),
        "library_move" => {
            let Some(folder) = rfd::AsyncFileDialog::new().pick_folder().await else {
                return Ok(json!({"cancelled": true}));
            };
            json!({"action":"library_move","directory":folder.path(),"ref":reference})
        },
        "library_pick_files" => {
            let Some(files) = rfd::AsyncFileDialog::new()
                .add_filter("Model files", &["gguf", "strata", "safetensors", "onnx", "bin", "pt", "pth"])
                .pick_files().await else { return Ok(json!({"cancelled": true})); };
            json!({"action":"library_import", "paths":files.iter().map(|f| f.path()).collect::<Vec<_>>()})
        }
        "library_pick_folder" | "library_scan_folder" => {
            let Some(folder) = rfd::AsyncFileDialog::new().pick_folder().await else {
                return Ok(json!({"cancelled": true}));
            };
            if action == "library_scan_folder" { json!({"action":"library_discover","path":folder.path()}) }
            else { json!({"action":"library_import","paths":[folder.path()]}) }
        }
        // (目录只接受系统文件夹选择器的返回值，工具自检不接收脚本或任意提示词。)
        "status" | "stop" | "verify" | "retry" => json!({"action": action}),
        // (只转发公开条目 ID 和资源计划，不允许自定义链接或命令。)
        "tide_deploy" => json!({"action":action,"visionEnabled":request_data.as_ref().and_then(|v| v.get("visionEnabled")).and_then(Value::as_bool).unwrap_or(true)}),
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
        "prepare" | "start_saved" | "switch_saved" | "pause_transfer" | "resume_transfer" => json!({"action": action, "ref": reference}),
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
        "gguf_projector_pick" => {
            let Some(file) = rfd::AsyncFileDialog::new()
                .set_title("选择匹配的 GGUF 视觉权重（mmproj）")
                .add_filter("GGUF", &["gguf"]).pick_file().await
            else { return Ok(json!({"cancelled": true})); };
            json!({"action":"gguf_projector","ticket":ticket,"path":file.path()})
        }
        "gguf_projector_clear" => json!({"action":"gguf_projector","ticket":ticket}),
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
    tauri::async_runtime::spawn_blocking(move || {
        if matches!(action.as_str(), "catalog_detail" | "catalog_link" | "library_download" | "library_pick_folder" | "library_scan_folder" | "library_discover" | "library_import" | "library_move" | "library_status") {
            http::request_with_timeout(&base, payload, std::time::Duration::from_secs(40))
        } else {
            request(&base, payload)
        }
    })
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

#[tauri::command]
pub async fn native_sunday_api(
    webview: tauri::Webview,
    state: tauri::State<'_, crate::BackendState>,
    action: String,
) -> Result<Value, String> {
    if webview.label() != "main" || !matches!(action.as_str(), "status" | "reveal" | "rotate" | "export_skills") {
        return Err("Invalid Sunday API settings request".into());
    }
    let base = crate::get_api_base(state)?;
    let destination = if action == "export_skills" {
        let Some(file) = rfd::AsyncFileDialog::new().set_file_name("sunday-api-skills.zip")
            .add_filter("ZIP", &["zip"]).save_file().await else {
            return Ok(json!({"cancelled": true}));
        };
        Some(file.path().to_owned())
    } else { None };
    tauri::async_runtime::spawn_blocking(move || {
        let mut result = http::request_owned(
            &base, "/api/core/sunday-api-settings", json!({"action": action}),
            std::time::Duration::from_secs(15),
        )?;
        if let Some(destination) = destination {
            use base64::Engine as _;
            use std::io::Write;
            let raw = result.get("zip_base64").and_then(Value::as_str).ok_or("Invalid skill archive")?;
            let data = base64::engine::general_purpose::STANDARD.decode(raw).map_err(|e| e.to_string())?;
            let mut file = std::fs::OpenOptions::new().write(true).create_new(true)
                .open(&destination).map_err(|e| e.to_string())?;
            file.write_all(&data).map_err(|e| e.to_string())?;
            file.sync_all().map_err(|e| e.to_string())?;
            result = json!({"saved":destination.to_string_lossy()});
        }
        result["base_url"] = json!(base);
        Ok(result)
    }).await.map_err(|_| "Sunday API unavailable".to_owned())?
}
