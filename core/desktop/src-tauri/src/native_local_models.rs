// (只有主界面可管理本地引擎；不把令牌、命令行或任意可执行路径交给前端。)
use serde_json::{json, Value};
mod drop;
mod http;
use http::request;
pub(crate) use http::token;
use tauri::Manager;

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
            "action": action, "ticket": ticket, "model": model, "mirror": mirror.unwrap_or(false)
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
        "deploy" => json!({"action": action, "ticket": ticket, "mirror": mirror.unwrap_or(false)}),
        "tide_select" => {
            let Some(file) = rfd::AsyncFileDialog::new()
                .set_title("选择 Compact v3 主文件")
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
