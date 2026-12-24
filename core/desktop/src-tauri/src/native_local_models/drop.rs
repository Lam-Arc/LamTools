//
// (Separate native drop surface; the main WebView's existing upload behavior never changes.)
use serde_json::json;
use std::path::{Path, PathBuf};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent};

const LABEL: &str = "tide-model-drop";
const EVENT: &str = "sunday-tide-model";
const BAD_FILE: &str = "请拖入一个 Tide 兼容的 .strata 模型文件，不要拖文件夹。";

fn single_strata(paths: &[PathBuf]) -> Option<&Path> {
    match paths {
        [file]
            if file.is_absolute()
                && file
                    .extension()
                    .and_then(|x| x.to_str())
                    .is_some_and(|x| x.eq_ignore_ascii_case("strata")) =>
        {
            Some(file.as_path())
        }
        _ => None,
    }
}

pub(super) async fn open(app: AppHandle, base: String, library: bool) -> Result<serde_json::Value, String> {
    let label = if library { "library-model-drop" } else { LABEL };
    if let Some(current) = app.get_webview_window(label) {
        let _ = current.set_focus();
        return Ok(json!({"cancelled": true}));
    }
    let parent = app
        .get_webview_window("main")
        .ok_or("请使用 Sunday 主窗口管理模型。")?;
    let drop_window =
        WebviewWindowBuilder::new(&app, label, WebviewUrl::App("tide-model-drop.html".into()))
            .title("Sunday · 拖入本机模型")
            .inner_size(480.0, 258.0)
            .resizable(false)
            .skip_taskbar(true)
            .center()
            .visible(false)
            .parent(&parent)
            .map_err(|_| "无法关联模型导入窗口。")?
            .build()
            .map_err(|_| "无法打开模型导入窗口。")?;
    let busy = Arc::new(AtomicBool::new(false));
    let w = drop_window.clone();
    // Tauri 2 routes native drops from a WebviewWindow to WindowEvent, not WebviewEvent.
    drop_window.on_window_event(move |event| {
        let WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) = event else {
            return;
        };
        let arg = if library {
            if paths.is_empty() || paths.iter().any(|p| !p.is_absolute()) {
                let _ = w.eval("document.getElementById('detail').textContent='请选择模型文件或文件夹。'");
                return;
            }
            json!({"action":"library_import","paths":paths})
        } else if let Some(path) = single_strata(paths).and_then(|p| p.to_str()) {
            json!({"action":"tide_import","path":path})
        } else {
            let msg = serde_json::to_string(BAD_FILE).expect("static message");
            let _ = w.eval(format!(
                "document.getElementById('detail').textContent={msg}"
            ));
            return;
        };
        if busy.swap(true, Ordering::AcqRel) {
            return;
        }
        let _ = w.eval("document.getElementById('detail').textContent='正在检查本机文件…'");

        let base = base.clone();
        let app = app.clone();
        let target = w.clone();
        let busy = busy.clone();
        tauri::async_runtime::spawn(async move {
            let result =
                tauri::async_runtime::spawn_blocking(move || super::request(&base, arg)).await;
            match result {
                Ok(Ok(value)) if !library || value["imported"].as_array().is_some_and(|rows| !rows.is_empty()) => {
                    let _ = app.emit_to("main", if library { "sunday-model-library" } else { EVENT }, ());
                    let _ = target.close();
                }
                other => {
                    busy.store(false, Ordering::Release);
                    let detail = match other {
                        Ok(Err(e)) => e,
                        Ok(Ok(value)) => value["errors"].to_string(),
                        _ => "模型文件未导入，请重试。".into(),
                    };
                    if let Ok(msg) = serde_json::to_string(&detail) {
                        let _ = target.eval(format!(
                            "document.getElementById('detail').textContent={msg}"
                        ));
                    }
                }
            }
        });
    });
    drop_window.show().map_err(|_| "无法显示模型导入窗口。")?;
    if library {
        let _ = drop_window.eval("document.querySelector('h1').textContent='拖入模型文件或文件夹';document.getElementById('detail').textContent='GGUF / Strata / Safetensors / ONNX';document.querySelector('p:last-child').textContent='保留原文件，不自动启动模型。'");
    }
    let _ = drop_window.set_focus();
    Ok(json!({"cancelled": true}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_only_one_strata_path() {
        #[cfg(target_os = "windows")]
        let good = PathBuf::from(r"C:\Downloads\Compact-重命名.STRATA");
        #[cfg(not(target_os = "windows"))]
        let good = PathBuf::from("/models/Compact-重命名.STRATA");
        assert_eq!(single_strata(&[good.clone()]), Some(good.as_path()));
        assert!(single_strata(&[good.clone(), good]).is_none());
        assert!(single_strata(&[PathBuf::from("untrusted.strata")]).is_none());
        assert!(single_strata(&[]).is_none());
    }
}
