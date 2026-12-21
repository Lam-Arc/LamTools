//! One warm WebView for the entire tray surface; the main workbench remains
//! the owner of session, realtime and network actions.
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Mutex,
};
use std::time::{Duration, Instant};

use crate::{
    pet,
    tray_layout::{self, Layout, WorkArea},
};
use tauri::{AppHandle, Emitter, Manager, WebviewUrl, WebviewWindow};

pub const TRAY_PANEL_LABEL: &str = "tray-panel";
const VISIBLE: &str = "sunday:tray-visible";
const THEME: &str = "sunday:tray-theme";

#[derive(Clone, Copy)]
struct Open {
    anchor: (i32, i32),
    at: Instant,
    warm: bool,
}

#[derive(Default)]
pub struct TrayPanelState {
    creating: Mutex<()>,
    desired: Mutex<Option<Open>>,
    ready: AtomicBool,
    visible: AtomicBool,
    theme: Mutex<Option<String>>,
    browser_scale: Mutex<Option<f64>>,
    auto_hidden: Mutex<Option<Instant>>,
    focused: AtomicBool,
    epoch: std::sync::atomic::AtomicU64,
    last_layout: Mutex<Option<(i32, i32, i32, i32)>>,
}

fn panel_state(app: &AppHandle) -> tauri::State<'_, TrayPanelState> {
    app.state()
}

pub fn open_requested() -> bool {
    std::env::args().any(|arg| arg == "--tray-panel")
        || std::env::var("SUNDAY_TRAY_PANEL_OPEN").ok().as_deref() == Some("1")
}

fn ensure_panel(app: &AppHandle) -> Result<(), String> {
    let state = panel_state(app);
    let _building = state.creating.lock().map_err(|error| error.to_string())?;
    if app.get_webview_window(TRAY_PANEL_LABEL).is_some() {
        return Ok(());
    }
    state.ready.store(false, Ordering::Release);
    let window = crate::shell_window(app, TRAY_PANEL_LABEL, WebviewUrl::App("tray.html".into()))
        .title("Sunday tray")
        .inner_size(tray_layout::PRIMARY_W + 20.0, tray_layout::PRIMARY_H + 20.0)
        .decorations(false)
        .resizable(false)
        .maximizable(false)
        .minimizable(false)
        .focused(false)
        .visible(false)
        .transparent(true)
        .background_color(tauri::window::Color(0, 0, 0, 0))
        .shadow(false)
        .always_on_top(true)
        .skip_taskbar(true)
        .additional_browser_args(&pet::browser_args_from_env())
        .build()
        .map_err(|error| error.to_string())?;

    let handle = app.clone();
    window.on_window_event(move |event| {
        if let tauri::WindowEvent::Focused(focused) = event {
            let state = panel_state(&handle);
            if *focused {
                state.focused.store(true, Ordering::Release);
            } else if state.focused.load(Ordering::Acquire) && state.visible.load(Ordering::Acquire)
            {
                if let Ok(mut last) = state.auto_hidden.lock() {
                    *last = Some(Instant::now());
                }
                close(&handle);
            }
        }
    });
    Ok(())
}

/// Called after backend startup. Creating the window never blocks the main
/// UI or the tray click callback; a first click can share the in-flight build.
pub fn prewarm(app: &AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        if let Err(error) = ensure_panel(&app).and_then(|_| show_if_ready(&app)) {
            eprintln!("[tray-panel] warm-up failed: {error}");
        }
    });
}

pub fn press(app: &AppHandle) {
    if panel_state(app).visible.load(Ordering::Acquire) {
        if let Ok(mut last) = panel_state(app).auto_hidden.lock() {
            *last = Some(Instant::now());
        }
        close(app);
    }
}

pub fn toggle_at(app: &AppHandle, anchor: (i32, i32)) {
    let state = panel_state(app);
    if state.desired.lock().is_ok_and(|slot| slot.is_some()) {
        close(app);
        return;
    }
    // Explorer may remove focus before reporting the same button-up.
    if state
        .auto_hidden
        .lock()
        .ok()
        .and_then(|mut slot| slot.take())
        .is_some_and(|time| time.elapsed() < Duration::from_millis(250))
    {
        return;
    }
    request_open(app, anchor);
}

fn request_open(app: &AppHandle, anchor: (i32, i32)) {
    let state = panel_state(app);
    if let Ok(mut desired) = state.desired.lock() {
        *desired = Some(Open {
            anchor,
            at: Instant::now(),
            warm: state.ready.load(Ordering::Acquire),
        });
    }
    prewarm(app);
}

fn show_if_ready(app: &AppHandle) -> Result<(), String> {
    let state = panel_state(app);
    if !state.ready.load(Ordering::Acquire) || state.visible.swap(true, Ordering::AcqRel) {
        return Ok(());
    }
    let Some(open) = state.desired.lock().ok().and_then(|slot| *slot) else {
        state.visible.store(false, Ordering::Release);
        return Ok(());
    };
    let epoch = state.epoch.fetch_add(1, Ordering::AcqRel) + 1;
    let result = (|| {
        let window = app
            .get_webview_window(TRAY_PANEL_LABEL)
            .ok_or("tray panel missing")?;
        let dpr = state.browser_scale.lock().ok().and_then(|value| *value);
        let shape = geometry(&window, open.anchor, None, dpr);
        place(&window, &shape)?;
        if let Ok(mut slot) = state.last_layout.lock() {
            *slot = Some(bounds_key(&shape));
        }
        window
            .emit(VISIBLE, true)
            .map_err(|error| error.to_string())?;
        state.focused.store(false, Ordering::Release);
        window.show().map_err(|error| error.to_string())?;
        #[cfg(windows)]
        if let Ok(hwnd) = window.hwnd() {
            // Same native focus used by previous tray, only after explicit opening.
            activate(hwnd.0 as isize);
        }
        let _ = window.set_focus();
        #[cfg(windows)]
        watch_focus(app, &window, epoch);
        if std::env::var_os("SUNDAY_TRAY_TIMING").is_some() {
            eprintln!(
                "[tray-panel] show warm={} intent-to-show-ms={:.2}",
                open.warm,
                open.at.elapsed().as_secs_f64() * 1000.0
            );
        }
        Ok(())
    })();
    if result.is_err() {
        close(app);
    }
    result
}

fn close(app: &AppHandle) {
    let state = panel_state(app);
    if let Ok(mut desired) = state.desired.lock() {
        *desired = None;
    }
    state.visible.store(false, Ordering::Release);
    state.epoch.fetch_add(1, Ordering::AcqRel);
    if let Some(window) = app.get_webview_window(TRAY_PANEL_LABEL) {
        let _ = window.emit(VISIBLE, false);
        let _ = window.hide();
    }
}

fn geometry(
    window: &WebviewWindow,
    anchor: (i32, i32),
    sub: Option<(f64, f64)>,
    dpr: Option<f64>,
) -> Layout {
    let (work, target) = work_area(anchor);
    let current = window
        .outer_position()
        .ok()
        .map(|p| {
            // Inspect slightly within the popup, not the border between monitors.
            let p = (p.x.saturating_add(16), p.y.saturating_add(16));
            work_area(p).1
        })
        .unwrap_or(target);
    let scale = tray_layout::css_scale(dpr.unwrap_or(f64::NAN), current, target);
    tray_layout::layout(anchor, work, scale, sub)
}

fn bounds_key(value: &Layout) -> (i32, i32, i32, i32) {
    (value.x, value.y, value.width, value.height)
}

fn place(window: &WebviewWindow, value: &Layout) -> Result<(), String> {
    pet::place_overlay(
        window,
        &pet::OverlayBounds {
            x: value.x,
            y: value.y,
            width: value.width,
            height: value.height,
            scale: 1.0,
        },
    )
}

#[tauri::command]
pub fn tray_panel_open(app: AppHandle, x: Option<i32>, y: Option<i32>) {
    request_open(
        &app,
        x.zip(y)
            .or_else(|| pet::platform::cursor_position().ok())
            .unwrap_or((0, 0)),
    );
}

#[tauri::command]
pub async fn tray_panel_ready(
    app: AppHandle,
    window: WebviewWindow,
    dpr: f64,
) -> Result<Option<String>, String> {
    if window.label() != TRAY_PANEL_LABEL {
        return Err("not the tray window".into());
    }
    if let Ok(mut value) = panel_state(&app).browser_scale.lock() {
        *value = Some(dpr);
    }
    panel_state(&app).ready.store(true, Ordering::Release);
    show_if_ready(&app)?;
    let theme = panel_state(&app)
        .theme
        .lock()
        .ok()
        .and_then(|slot| slot.clone());
    Ok(theme)
}

#[tauri::command]
pub async fn tray_panel_layout(
    app: AppHandle,
    window: WebviewWindow,
    row: Option<f64>,
    height: f64,
    dpr: f64,
) -> Result<serde_json::Value, String> {
    if window.label() != TRAY_PANEL_LABEL {
        return Err("not the tray window".into());
    }
    let anchor = panel_state(&app)
        .desired
        .lock()
        .ok()
        .and_then(|slot| slot.map(|open| open.anchor));
    let anchor = anchor
        .or_else(|| pet::platform::cursor_position().ok())
        .unwrap_or((0, 0));
    if let Ok(mut value) = panel_state(&app).browser_scale.lock() {
        *value = Some(dpr);
    }
    let shape = geometry(&window, anchor, row.map(|y| (y, height)), Some(dpr));
    let state = panel_state(&app);
    if state.visible.load(Ordering::Acquire) {
        let key = bounds_key(&shape);
        let unchanged = state
            .last_layout
            .lock()
            .is_ok_and(|slot| *slot == Some(key));
        if !unchanged {
            place(&window, &shape)?;
            if let Ok(mut slot) = state.last_layout.lock() {
                *slot = Some(key);
            }
        }
    }
    Ok(serde_json::json!({
        "primaryX":shape.primary_x,"primaryY":shape.primary_y,"primaryWidth":shape.primary_width,
        "secondaryX":shape.secondary_x,"secondaryY":shape.secondary_y,"secondaryWidth":shape.secondary_width,
        "maxHeight":shape.max_height,"side":shape.side,
    }))
}

#[tauri::command]
pub fn tray_panel_request(
    app: AppHandle,
    window: WebviewWindow,
    payload: serde_json::Value,
) -> Result<(), String> {
    if window.label() != TRAY_PANEL_LABEL {
        return Err("not the tray window".into());
    }
    app.emit_to("main", "sunday:tray-request", payload)
        .map_err(|error| error.to_string())
}

#[tauri::command]
pub fn tray_panel_reply(
    app: AppHandle,
    window: WebviewWindow,
    payload: serde_json::Value,
) -> Result<(), String> {
    if window.label() != "main" {
        return Err("not the main window".into());
    }
    app.emit_to(TRAY_PANEL_LABEL, "sunday:tray-reply", payload)
        .map_err(|error| error.to_string())
}

#[tauri::command]
pub fn tray_panel_theme(
    app: AppHandle,
    window: WebviewWindow,
    theme: String,
) -> Result<(), String> {
    if window.label() != "main" {
        return Err("not the main window".into());
    }
    if let Ok(mut slot) = panel_state(&app).theme.lock() {
        *slot = Some(theme.clone());
    }
    if let Some(window) = app.get_webview_window(TRAY_PANEL_LABEL) {
        let _ = window.emit(THEME, theme);
    }
    Ok(())
}

#[tauri::command]
pub fn tray_panel_close(app: AppHandle) {
    close(&app);
}
#[tauri::command]
pub fn tray_panel_reveal_main(app: AppHandle) {
    close(&app);
    crate::reveal_main_window(&app);
}
#[tauri::command]
pub fn tray_panel_quit(app: AppHandle) {
    close(&app);
    crate::request_quit(&app);
}

#[cfg(windows)]
fn work_area(anchor: (i32, i32)) -> (WorkArea, f64) {
    use std::mem::{size_of, zeroed};
    use windows_sys::Win32::{
        Foundation::POINT,
        Graphics::Gdi::{GetMonitorInfoW, MonitorFromPoint, MONITORINFO, MONITOR_DEFAULTTONEAREST},
        UI::HiDpi::{GetDpiForMonitor, MDT_EFFECTIVE_DPI},
    };
    unsafe {
        let monitor = MonitorFromPoint(
            POINT {
                x: anchor.0,
                y: anchor.1,
            },
            MONITOR_DEFAULTTONEAREST,
        );
        let mut info: MONITORINFO = zeroed();
        info.cbSize = size_of::<MONITORINFO>() as u32;
        if !monitor.is_null() && GetMonitorInfoW(monitor, &mut info) != 0 {
            let r = info.rcWork;
            let (mut x, mut y) = (96, 96);
            let dpi = if GetDpiForMonitor(monitor, MDT_EFFECTIVE_DPI, &mut x, &mut y) >= 0 {
                x.max(48)
            } else {
                96
            };
            return (
                WorkArea {
                    x: r.left,
                    y: r.top,
                    width: r.right - r.left,
                    height: r.bottom - r.top,
                },
                f64::from(dpi) / 96.0,
            );
        }
    }
    fallback_area(anchor)
}
#[cfg(not(windows))]
fn work_area(anchor: (i32, i32)) -> (WorkArea, f64) {
    fallback_area(anchor)
}
fn fallback_area(anchor: (i32, i32)) -> (WorkArea, f64) {
    (
        WorkArea {
            x: anchor.0 - 1910,
            y: anchor.1 - 1070,
            width: 1920,
            height: 1080,
        },
        1.0,
    )
}

#[cfg(windows)]
fn activate(hwnd: isize) {
    use windows_sys::Win32::{
        Foundation::HWND,
        System::Threading::{AttachThreadInput, GetCurrentThreadId},
        UI::WindowsAndMessaging::{
            BringWindowToTop, GetForegroundWindow, GetWindowThreadProcessId, SetForegroundWindow,
        },
    };
    unsafe {
        let window = hwnd as HWND;
        let old = GetForegroundWindow();
        let here = GetCurrentThreadId();
        let there = if old.is_null() {
            0
        } else {
            GetWindowThreadProcessId(old, std::ptr::null_mut())
        };
        let attached = there != 0 && there != here && AttachThreadInput(here, there, 1) != 0;
        let _ = SetForegroundWindow(window);
        if attached {
            let _ = BringWindowToTop(window);
            let _ = AttachThreadInput(here, there, 0);
        }
    }
}

/// Some WebView2 controllers do not send WindowEvent::Focused on popup menu
/// dismissal. Observe only this visible window, and stop at its next epoch.
#[cfg(windows)]
fn watch_focus(app: &AppHandle, window: &WebviewWindow, epoch: u64) {
    use windows_sys::Win32::UI::WindowsAndMessaging::GetForegroundWindow;
    let Ok(hwnd) = window.hwnd() else {
        return;
    };
    let hwnd = hwnd.0 as isize;
    let handle = app.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_millis(80));
        let state = panel_state(&handle);
        if !state.visible.load(Ordering::Acquire) || state.epoch.load(Ordering::Acquire) != epoch {
            break;
        }
        let current = unsafe { GetForegroundWindow() } as isize;
        if current == hwnd {
            state.focused.store(true, Ordering::Release);
        } else if current != 0 && state.focused.load(Ordering::Acquire) {
            if let Ok(mut last) = state.auto_hidden.lock() {
                *last = Some(Instant::now());
            }
            close(&handle);
            break;
        }
    });
}
