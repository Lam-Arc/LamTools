use std::{
    sync::{atomic::Ordering, Arc, Mutex},
    thread,
    time::Duration,
};
use tauri::{
    AppHandle, Emitter, Manager, PhysicalPosition, WebviewUrl, WebviewWindow, WindowEvent,
};

const LABEL: &str = "desktop-play-surface";

#[derive(Default)]
struct PlaySurface {
    dismissed: Arc<Mutex<Option<String>>>,
    current: Arc<Mutex<Option<String>>>,
}

impl PlaySurface {
    fn create(&self, app: &AppHandle) -> Option<WebviewWindow> {
        let monitor = app
            .get_webview_window("main")
            .and_then(|w| w.current_monitor().ok().flatten())
            .or_else(|| app.primary_monitor().ok().flatten())?;
        let window = tauri::WebviewWindowBuilder::new(
            app,
            LABEL,
            WebviewUrl::App("desktop-play.html".into()),
        )
        .on_navigation(|url| {
            url.path() == "/desktop-play.html"
                && matches!(
                    url.host_str(),
                    Some("127.0.0.1" | "localhost" | "tauri.localhost")
                )
        })
        .title("Sunday 桌面互动")
        .inner_size(320., 485.)
        .decorations(false)
        .resizable(false)
        .minimizable(false)
        .maximizable(false)
        .focused(false)
        .visible(false)
        .skip_taskbar(true)
        .transparent(true)
        .background_color(tauri::window::Color(0, 0, 0, 0))
        .shadow(false)
        .always_on_top(true)
        .build()
        .ok()?;
        if let Ok(size) = window.outer_size() {
            let pos = monitor.position();
            let x = pos
                .x
                .saturating_add((monitor.size().width as i32 - size.width as i32 - 24).max(0));
            let y = pos
                .y
                .saturating_add((monitor.size().height as i32 - size.height as i32 - 96).max(0));
            let _ = window.set_position(PhysicalPosition::new(x, y));
        }
        let dismissed = self.dismissed.clone();
        let current = self.current.clone();
        let surface = window.clone();
        window.on_window_event(move |event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                api.prevent_close();
                let id = current.lock().ok().and_then(|x| x.clone());
                if let Ok(mut slot) = dismissed.lock() {
                    *slot = id;
                }
                let _ = surface.hide();
            }
        });
        Some(window)
    }

    fn update(&self, app: &AppHandle, scene: Option<&serde_json::Value>) {
        let id = scene
            .and_then(|s| s["id"].as_str())
            .filter(|id| id.len() == 32);
        let dismissed = self.dismissed.lock().ok().and_then(|x| x.clone());
        let existing = app.get_webview_window(LABEL);
        match id.filter(|id| Some(*id) != dismissed.as_deref()) {
            Some(id) => {
                let Some(surface) = existing.or_else(|| self.create(app)) else {
                    return;
                };
                if let Ok(mut slot) = self.current.lock() {
                    *slot = Some(id.to_owned());
                }
                if !surface.is_visible().unwrap_or(false) {
                    if let Ok(hwnd) = surface.hwnd() {
                        // The small surface is visible but must not take focus until clicked.
                        use windows_sys::Win32::UI::WindowsAndMessaging::{
                            ShowWindow, SW_SHOWNOACTIVATE,
                        };
                        unsafe {
                            ShowWindow(hwnd.0 as _, SW_SHOWNOACTIVATE);
                        }
                    }
                }
                let _ = app.emit_to(LABEL, "desktop-play://scene", scene);
            }
            None => {
                if let Some(surface) = existing {
                    if surface.is_visible().unwrap_or(false) {
                        let _ = surface.hide();
                    }
                }
            }
        }
    }
}

pub fn start(app: AppHandle) {
    thread::spawn(move || {
        let play = PlaySurface::default();
        let http: ureq::Agent = ureq::Agent::config_builder()
            .proxy(None)
            .timeout_global(Some(Duration::from_millis(650)))
            .build()
            .into();
        loop {
            thread::sleep(Duration::from_millis(330));
            let state = app.state::<crate::BackendState>();
            if state.quitting.load(Ordering::SeqCst) {
                return;
            }
            let base = state.api_base.lock().ok().and_then(|s| s.clone());
            let data = base
                .filter(|url| url.starts_with("http://127.0.0.1:"))
                .and_then(|url| {
                    http.get(format!("{url}/api/core/overlay/interactive"))
                        .call()
                        .ok()
                })
                .and_then(|mut res| res.body_mut().read_json::<serde_json::Value>().ok());
            play.update(&app, data.as_ref().map(|row| &row["interactive"]));
        }
    });
}
