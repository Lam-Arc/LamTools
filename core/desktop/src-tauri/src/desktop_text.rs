//! Passive desktop text surface; shares the shell's transparent-window machinery,
//! but has no annotation controls, focus, or input capture.
use std::{
    sync::{Arc, Mutex},
    thread,
    time::Duration,
};
use tauri::{AppHandle, Emitter, Manager, Monitor, WebviewUrl, WebviewWindow};
const LABEL: &str = "desktop-text-presets";

pub fn hover_space(surface: &WebviewWindow, rect: [f64; 4]) -> Option<bool> {
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{GetAsyncKeyState, VK_SPACE};
    if surface.label() != LABEL || !surface.is_visible().ok()? {
        return None;
    }
    let origin = surface.inner_position().ok()?;
    let scale = surface.scale_factor().ok()?;
    let (x, y) = crate::pet::platform::cursor_position().ok()?;
    let x = (f64::from(x) - f64::from(origin.x)) / scale;
    let y = (f64::from(y) - f64::from(origin.y)) / scale;
    let [left, top, right, bottom] = rect;
    // Only sample the current Space level when the cursor is actually over
    // the line. The high bit is passive: no shortcut, hook or intercepted event.
    ((left..right).contains(&x) && (top..bottom).contains(&y))
        .then(|| unsafe { GetAsyncKeyState(i32::from(VK_SPACE)) as u16 & 0x8000 != 0 })
}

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
    // Without an explicit profile override, this window shares the main
    // window's WebView2 user-data directory. Their environment options must
    // match, or WebView2 can reject the native surface after Tauri queues it.
    let surface = crate::shell_window(app, LABEL, WebviewUrl::App("desktop-text.html".into()))
        .additional_browser_args(&crate::pet::browser_args_from_env())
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
        let mut last_surface_fault: Option<&'static str> = None;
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
                .as_ref()
                .filter(|base| base.starts_with("http://127.0.0.1:"))
                .and_then(|base| {
                    http.get(format!("{base}/api/core/overlay/presets"))
                        .call()
                        .ok()
                })
                .and_then(|mut response| response.body_mut().read_json::<serde_json::Value>().ok())
                .filter(|row| row.is_object());
            // A timeout is not a confirmed end of the overlay. Keep the entire
            // native surface, monitor and canvas state unchanged while its Core
            // process still exists; a valid inactive snapshot or Core exit may
            // hide it. Otherwise the WebView can remain correct while the host
            // briefly hides the entire transparent window.
            let backend_running = state.child.lock().map(|child| child.is_some()).unwrap_or(true);
            if preserve_surface_on_missing_snapshot(data.is_none(), backend_running) {
                continue;
            }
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
            let surface_fault = if let Some(monitor) = monitor {
                let surface = existing.map(Ok).unwrap_or_else(|| make_window(&app, &monitor));
                match surface {
                    Ok(surface) => position_and_show_surface(&surface, &monitor).err(),
                    Err(_) => Some("create-rejected"),
                }
            } else {
                if let Some(surface) = existing {
                    if surface.is_visible().unwrap_or(false) {
                        let _ = surface.hide();
                    }
                }
                active.then_some("monitor-unavailable")
            };
            if record_surface_fault(&mut last_surface_fault, surface_fault) {
                if let Some(fault) = surface_fault {
                    crate::append_shell_log(&format!("desktop-text surface unavailable: {fault}"));
                }
            }
        }
    });
}

fn position_and_show_surface(surface: &WebviewWindow, monitor: &Monitor) -> Result<(), &'static str> {
    // Native creation is queued when called off the Tauri event loop. A
    // position read confirms there is a real window, not just a label.
    let position = surface.outer_position().map_err(|_| "native-window-unavailable")?;
    let size = surface.outer_size().map_err(|_| "native-window-size-unavailable")?;
    let ready = (position == *monitor.position()
        || surface.set_position(*monitor.position()).is_ok())
        && (size == *monitor.size() || surface.set_size(*monitor.size()).is_ok());
    let visible = surface.is_visible().map_err(|_| "visibility-unavailable")?;
    if !ready {
        if visible {
            let _ = surface.hide();
        }
        return Err("monitor-bounds-rejected");
    }
    if !visible {
        surface.show().map_err(|_| "show-rejected")?;
    }
    Ok(())
}

fn preserve_surface_on_missing_snapshot(snapshot_missing: bool, backend_running: bool) -> bool {
    snapshot_missing && backend_running
}

fn record_surface_fault(previous: &mut Option<&'static str>, fault: Option<&'static str>) -> bool {
    std::mem::replace(previous, fault) != fault && fault.is_some()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn missing_snapshot_does_not_hide_a_live_native_overlay() {
        assert!(preserve_surface_on_missing_snapshot(true, true));
        // Both a confirmed inactive snapshot and a confirmed Core exit
        // proceed through normal visibility reconciliation.
        assert!(!preserve_surface_on_missing_snapshot(false, true));
        assert!(!preserve_surface_on_missing_snapshot(true, false));
        assert!(!preserve_surface_on_missing_snapshot(false, false));
    }

    #[test]
    fn diagnostics_do_not_repeat_and_restart_after_recovery() {
        let mut previous = None;
        assert!(!record_surface_fault(&mut previous, None));
        assert!(record_surface_fault(&mut previous, Some("native-window-unavailable")));
        assert!(!record_surface_fault(&mut previous, Some("native-window-unavailable")));
        assert!(record_surface_fault(&mut previous, Some("show-rejected")));
        assert!(!record_surface_fault(&mut previous, None));
        assert!(record_surface_fault(&mut previous, Some("show-rejected")));
    }
}
