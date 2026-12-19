//! Passive desktop text surface; shares the shell's transparent-window machinery,
//! but has no annotation controls, focus, or input capture.
use std::{
    sync::{Arc, Mutex},
    thread,
    time::Duration,
};
use tauri::{AppHandle, Emitter, Manager, Monitor, WebviewUrl, WebviewWindow};
const LABEL: &str = "desktop-text-presets";

fn monitor_for(app: &AppHandle, target: Option<&serde_json::Value>) -> Option<Monitor> {
    if let Some(target) = target {
        let x = target["x"].as_i64()?;
        let y = target["y"].as_i64()?;
        let w = target["width"].as_u64()?;
        let h = target["height"].as_u64()?;
        return app.available_monitors().ok()?.into_iter().find(|monitor| {
            i64::from(monitor.position().x) == x && i64::from(monitor.position().y) == y
                && u64::from(monitor.size().width) == w && u64::from(monitor.size().height) == h
        });
    }
    app.get_webview_window("main")
        .and_then(|w| w.current_monitor().ok().flatten())
        .or_else(|| app.primary_monitor().ok().flatten())
}

fn make_window(app: &AppHandle, monitor: &Monitor) -> Result<WebviewWindow, String> {
    let surface = crate::shell_window(app, LABEL, WebviewUrl::App("desktop-text.html".into()))
        .title("Sunday desktop text")
        .decorations(false)
        .resizable(false)
        .minimizable(false)
        .maximizable(false)
        .closable(false)
        .focused(false)
        .focusable(false)
        .visible(false)
        .skip_taskbar(true)
        .transparent(true)
        .background_color(tauri::window::Color(0, 0, 0, 0))
        .shadow(false)
        .always_on_top(true)
        .build()
        .map_err(|e| e.to_string())?;
    let setup = surface
        .set_ignore_cursor_events(true)
        .and_then(|_| surface.set_position(*monitor.position()))
        .and_then(|_| surface.set_size(*monitor.size()));
    if let Err(error) = setup {
        let _ = surface.destroy();
        return Err(error.to_string());
    }
    Ok(surface)
}

pub fn start(app: AppHandle) {
    const REMOVE: &str = "desktop-presets://dismiss-canvas";
    let active_canvas = Arc::new(Mutex::new(None::<String>));
    let dismissed_canvas = Arc::new(Mutex::new(None::<String>));
    let key_app = app.clone();
    let key_active = active_canvas.clone();
    let key_dismissed = dismissed_canvas.clone();

    // Read only one Escape edge while a canvas is active. No registration,
    // swallowing, keyboard capture, or model access to this key observation.
    thread::spawn(move || {
        use windows_sys::Win32::UI::Input::KeyboardAndMouse::GetAsyncKeyState;
        let mut was_down = false;
        loop {
            thread::sleep(Duration::from_millis(28));
            if key_app
                .state::<crate::BackendState>()
                .quitting
                .load(std::sync::atomic::Ordering::SeqCst)
            {
                return;
            }
            let active = key_active.lock().ok().and_then(|slot| slot.clone());
            let Some(id) = active else {
                was_down = false;
                continue;
            };
            let down = unsafe { (GetAsyncKeyState(0x1b) as u16 & 0x8000) != 0 };
            if down && !was_down {
                if let Ok(mut slot) = key_dismissed.lock() {
                    *slot = Some(id.clone());
                }
                let _ = key_app.emit_to(LABEL, REMOVE, &id);
            }
            was_down = down;
        }
    });

    thread::spawn(move || {
        let http: ureq::Agent = ureq::Agent::config_builder()
            .proxy(None)
            .timeout_global(Some(Duration::from_millis(650)))
            .build()
            .into();
        loop {
            thread::sleep(Duration::from_millis(330));
            let state = app.state::<crate::BackendState>();
            if state.quitting.load(std::sync::atomic::Ordering::SeqCst) {
                return;
            }
            let base = state.api_base.lock().ok().and_then(|slot| slot.clone());
            let data = base
                .filter(|base| base.starts_with("http://127.0.0.1:"))
                .and_then(|base| {
                    http.get(format!("{base}/api/core/overlay/presets"))
                        .call()
                        .ok()
                })
                .and_then(|mut response| response.body_mut().read_json::<serde_json::Value>().ok());
            let canvas = data.as_ref().and_then(|row| row["canvas"]["id"].as_str());
            let dismissed = dismissed_canvas.lock().ok().and_then(|slot| slot.clone());
            let mut show_canvas = None;
            if let Some(id) = canvas {
                if dismissed.as_deref() == Some(id) {
                    // Recover an event delivered before a new WebView registered.
                    let _ = app.emit_to(LABEL, REMOVE, id);
                } else {
                    show_canvas = Some(id.to_owned());
                }
            }
            if let Ok(mut slot) = active_canvas.lock() {
                *slot = show_canvas.clone();
            }
            let active = show_canvas.is_some()
                || data
                    .as_ref()
                    .is_some_and(|row| !row["subtitle"].is_null() || !row["danmaku"].is_null()
                        || row["realtime_sharing"].is_object() || row["realtime_intro"].is_object());
            let existing = app.get_webview_window(LABEL);
            let target_monitor = show_canvas.as_ref().and_then(|_| {
                data.as_ref()?.pointer("/canvas/projection/monitor")
            }).or_else(|| data.as_ref()?.pointer("/realtime_sharing/monitor").filter(|value| value.is_object()));
            let monitor = if active { monitor_for(&app, target_monitor) } else { None };
            if let Some(monitor) = monitor {
                if let Some(surface) = existing.or_else(|| make_window(&app, &monitor).ok()) {
                    let ready = (surface.outer_position().ok() == Some(*monitor.position())
                        || surface.set_position(*monitor.position()).is_ok())
                        && (surface.outer_size().ok() == Some(*monitor.size())
                            || surface.set_size(*monitor.size()).is_ok());
                    let visible = surface.is_visible().unwrap_or(false);
                    if ready && !visible {
                        let _ = surface.show();
                    } else if !ready && visible {
                        let _ = surface.hide();
                    }
                }
            } else if let Some(surface) = existing {
                if surface.is_visible().unwrap_or(false) {
                    let _ = surface.hide();
                }
            }
        }
    });
}
