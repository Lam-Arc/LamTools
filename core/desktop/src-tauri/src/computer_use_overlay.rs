//! Computer Use 覆盖层：全屏透明窗口，画操作边框、提示条和 Agent 光标。
//!
//! user:“覆盖层说明 Sunday 正在操作你的电脑，esc 或点击此处以停止，覆盖层做成一个
//! 4px 的有流动感的黯彩边框以表明此处被操作中”+(覆盖层只负责显示和两个停止入口，
//! 任务状态和动作都由后端决定，窗口本身不抢焦点、不挡鼠标)。

use std::collections::HashMap;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, Mutex,
};
use std::thread;
use std::time::Duration;

use tauri::{
    AppHandle, Manager, PhysicalPosition, PhysicalSize, WebviewUrl, WebviewWindow,
};

use crate::pet::browser_args_from_env;
use crate::pet::platform;
use crate::pet::OverlayBounds;

const WINDOW_PREFIX: &str = "computer-use-overlay-";
// Only the exact overlay WebView sees this event. Its capsule and Escape share
// one stop request and one confirmed terminal-state check.
#[cfg(any(windows, test))]
const ESCAPE_EVENT: &str = "window.dispatchEvent(new Event('sunday:computer-use-stop'))";

#[derive(Default)]
struct OverlayStates(Mutex<HashMap<String, Arc<OverlayState>>>);

struct OverlayState {
    rects: Mutex<Vec<[f64; 4]>>,
    ignoring: AtomicBool,
    configured: AtomicBool,
}

impl Default for OverlayState {
    fn default() -> Self {
        Self {
            rects: Mutex::new(Vec::new()),
            ignoring: AtomicBool::new(true),
            configured: AtomicBool::new(false),
        }
    }
}

fn window_label(task_id: &str) -> Result<String, String> {
    // An external-only status window has no Agent task. Never put a remote
    // session identifier in its label or pass this UI tag to the Agent API.
    if task_id == "external" {
        return Ok(format!("{WINDOW_PREFIX}external"));
    }
    if task_id.len() != 12
        || !task_id
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
    {
        return Err("invalid computer use task id".to_string());
    }
    Ok(format!("{WINDOW_PREFIX}{task_id}"))
}

fn overlay_state(app: &AppHandle, label: &str) -> Option<Arc<OverlayState>> {
    app.try_state::<OverlayStates>()?
        .0
        .lock()
        .ok()?
        .get(label)
        .cloned()
}

#[tauri::command]
pub async fn computer_use_overlay_open(
    app: AppHandle,
    task_id: String,
) -> Result<OverlayBounds, String> {
    let label = window_label(&task_id)?;
    let bounds = platform::virtual_screen_bounds()?;
    if app.get_webview_window(&label).is_some() {
        return Ok(bounds);
    }
    if app.try_state::<OverlayStates>().is_none() {
        app.manage(OverlayStates::default());
    }
    let state = Arc::new(OverlayState::default());
    let states = app.state::<OverlayStates>();
    {
        let mut all = states
            .0
            .lock()
            .map_err(|_| "computer use state lock failed")?;
        if all.contains_key(&label) {
            return Err("computer use overlay is already opening".to_string());
        }
        all.insert(label.clone(), state.clone());
    }
    let result = build_overlay(&app, &label, &bounds);
    match result {
        Ok(window) => {
            state.configured.store(true, Ordering::SeqCst);
            start_polling(app.clone(), window, state);
            Ok(bounds)
        }
        Err(error) => {
            if let Ok(mut all) = states.0.lock() {
                all.remove(&label);
            }
            Err(error)
        }
    }
}

fn build_overlay(
    app: &AppHandle,
    label: &str,
    bounds: &OverlayBounds,
) -> Result<WebviewWindow, String> {
    let window = crate::shell_window(app, label, WebviewUrl::App("computer-use.html".into()))
        .title("Sunday Computer Use")
        .decorations(false)
        .resizable(false)
        .maximizable(false)
        .minimizable(false)
        .closable(false)
        .focused(false)
        .visible(false)
        .transparent(true)
        .background_color(tauri::window::Color(0, 0, 0, 0))
        .shadow(false)
        .skip_taskbar(true)
        .additional_browser_args(&browser_args_from_env())
        .build()
        .map_err(|error| format!("create computer use overlay failed: {error}"))?;

    let setup = (|| -> tauri::Result<()> {
        window.set_position(PhysicalPosition::new(bounds.x, bounds.y))?;
        window.set_size(PhysicalSize::new(
            bounds.width.max(1) as u32,
            bounds.height.max(1) as u32,
        ))?;
        let _ = window.set_always_on_top(true);
        window.set_ignore_cursor_events(true)
    })();
    if let Err(error) = setup {
        let _ = window.destroy();
        return Err(format!("initialize computer use overlay failed: {error}"));
    }
    #[cfg(windows)]
    if let Err(error) = platform::configure_overlay_window(&window) {
        eprintln!("[computer-use] overlay styling skipped: {error}");
    }

    Ok(window)
}

/// 页面画完首帧之后才显示；原生先设置穿透，保证空白屏幕不能吃点击。
#[tauri::command]
pub async fn computer_use_overlay_ready(app: AppHandle, task_id: String) -> Result<(), String> {
    let label = window_label(&task_id)?;
    let state = overlay_state(&app, &label).ok_or("computer use overlay is not open")?;
    if !state.configured.load(Ordering::SeqCst) {
        return Err("computer use overlay is not configured".to_string());
    }
    let window = app
        .get_webview_window(&label)
        .ok_or("computer use overlay is not open")?;
    window.show().map_err(|error| error.to_string())
}

#[tauri::command]
pub async fn computer_use_overlay_close(app: AppHandle, task_id: String) -> Result<(), String> {
    let label = window_label(&task_id)?;
    if let Some(window) = app.get_webview_window(&label) {
        window.destroy().map_err(|error| error.to_string())?;
    }
    if let Some(states) = app.try_state::<OverlayStates>() {
        states
            .0
            .lock()
            .map_err(|_| "computer use state lock failed")?
            .remove(&label);
    }
    Ok(())
}

/// 页面报上来的可点击区域，以本窗口客户区左上角为原点，单位为物理像素。
#[tauri::command]
pub fn computer_use_overlay_set_rects(
    app: AppHandle,
    task_id: String,
    rects: Vec<[f64; 4]>,
) -> Result<(), String> {
    let label = window_label(&task_id)?;
    let state = overlay_state(&app, &label).ok_or("computer use overlay is not open")?;
    let mut slot = state
        .rects
        .lock()
        .map_err(|_| "computer use rect lock failed")?;
    *slot = rects
        .into_iter()
        .filter(|rect| rect[2] > 0.5 && rect[3] > 0.5)
        .collect();
    Ok(())
}

#[tauri::command]
pub fn computer_use_overlay_heartbeat(app: AppHandle) {
    let _ = app;
}

fn start_polling(app: AppHandle, window: WebviewWindow, state: Arc<OverlayState>) {
    thread::spawn(move || {
        #[cfg(windows)]
        let mut esc_was_down = false;
        loop {
            let Some(current) = overlay_state(&app, window.label()) else {
                break;
            };
            if !Arc::ptr_eq(&current, &state) {
                break;
            }
            if !window.is_visible().unwrap_or(false) {
                thread::sleep(Duration::from_millis(120));
                continue;
            }
            #[cfg(windows)]
            {
                handle_escape(&window, &mut esc_was_down, platform::escape_down());
                update_click_through(&state, &window);
            }
            thread::sleep(Duration::from_millis(90));
        }
    });
}

#[cfg(any(windows, test))]
fn handle_escape(window: &WebviewWindow, was_down: &mut bool, down: bool) {
    if down && !*was_down {
        let _ = window.eval(ESCAPE_EVENT);
    }
    *was_down = down;
}

#[cfg(windows)]
fn update_click_through(state: &OverlayState, window: &WebviewWindow) {
    let rects = state
        .rects
        .lock()
        .map(|value| value.clone())
        .unwrap_or_default();
    // The DOM already scaled its client rects by devicePixelRatio. Win32 returns a global cursor.
    let inside = !rects.is_empty()
        && window
            .inner_position()
            .ok()
            .zip(platform::cursor_position().ok())
            .is_some_and(|(origin, cursor)| {
                cursor_hits_local_rect(&rects, (origin.x, origin.y), cursor)
            });
    let want_ignore = !inside;
    if state.ignoring.load(Ordering::SeqCst) != want_ignore
        && window.set_ignore_cursor_events(want_ignore).is_ok()
    {
        state.ignoring.store(want_ignore, Ordering::SeqCst);
    }
}

#[cfg(any(windows, test))]
fn cursor_hits_local_rect(rects: &[[f64; 4]], origin: (i32, i32), cursor: (i32, i32)) -> bool {
    let x = f64::from(cursor.0) - f64::from(origin.0);
    let y = f64::from(cursor.1) - f64::from(origin.1);
    rects.iter().any(|&[left, top, width, height]| {
        x >= left && x < left + width && y >= top && y < top + height
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn local_rects_match_negative_origin_and_exclude_far_edges() {
        let rects = [[90., 30., 30., 15.]];
        assert!(cursor_hits_local_rect(
            &rects,
            (-1920, -1440),
            (-1830, -1410)
        ));
        assert!(!cursor_hits_local_rect(&rects, (-1920, -1440), (90, 30)));
        assert!(!cursor_hits_local_rect(&rects, (0, 0), (120, 44)));
        assert!(!cursor_hits_local_rect(&rects, (0, 0), (119, 45)));
    }

    #[test]
    fn task_labels_do_not_alias_and_start_click_through() {
        assert_ne!(window_label("000000000001"), window_label("000000000002"));
        assert_eq!(window_label("external").unwrap(), "computer-use-overlay-external");
        assert!(window_label("external-000000000001").is_err());
        assert!(window_label("wrong").is_err());
        let state = OverlayState::default();
        assert!(state.rects.lock().unwrap().is_empty());
        assert!(state.ignoring.load(Ordering::SeqCst));
        assert!(!state.configured.load(Ordering::SeqCst));
    }
}
