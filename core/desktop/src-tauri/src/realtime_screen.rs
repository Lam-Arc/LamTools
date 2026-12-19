use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::{State, Webview};

const LEASE_TIMEOUT: Duration = Duration::from_secs(12);
const MAX_LONG_SIDE: i32 = 896;

#[derive(Default)]
pub struct RealtimeScreen(Mutex<Option<Lease>>);

struct Lease {
    id: String,
    monitor: String,
    activity: Instant,
}

fn require_main(view: &Webview) -> Result<(), String> {
    crate::browser::url_policy::require_main(view).map_err(|error| error.message)
}

fn valid_id(id: &str) -> bool {
    id.len() == 32
        && id
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

fn frame_size(width: i32, height: i32, small: bool) -> (i32, i32) {
    if small {
        return (48, 27);
    }
    let width = width.max(1);
    let height = height.max(1);
    let longest = i64::from(width.max(height));
    let limit = i64::from(MAX_LONG_SIDE);
    let scaled = |side: i32| {
        if longest <= limit {
            side
        } else {
            ((i64::from(side) * limit + longest / 2) / longest).max(1) as i32
        }
    };
    (scaled(width), scaled(height))
}

impl RealtimeScreen {
    fn open(&self, id: String, monitor: String) -> Result<(), String> {
        let mut lock = self.0.lock().map_err(|_| "实时屏幕共享暂不可用。")?;
        if lock
            .as_ref()
            .is_some_and(|lease| lease.activity.elapsed() < LEASE_TIMEOUT)
        {
            return Err("已有实时屏幕共享，请先退出。".into());
        }
        *lock = Some(Lease {
            id,
            monitor,
            activity: Instant::now(),
        });
        Ok(())
    }

    fn use_lease(&self, id: &str) -> Result<String, String> {
        let mut lock = self.0.lock().map_err(|_| "实时屏幕共享暂不可用。")?;
        let lease = lock
            .as_mut()
            .filter(|lease| lease.id == id && lease.activity.elapsed() < LEASE_TIMEOUT)
            .ok_or("实时屏幕共享已停止。")?;
        lease.activity = Instant::now();
        Ok(lease.monitor.clone())
    }

    fn close(&self, id: &str) {
        if let Ok(mut lock) = self.0.lock() {
            if lock.as_ref().is_some_and(|lease| lease.id == id) {
                *lock = None;
            }
        }
    }
}

// user:不需要这些，进入实时模式直接共享屏幕，不是共享窗口
// Only the trusted Sunday main UI enters this route. Keep the entire monitor
// containing Sunday at entry; don't follow focus to a different display.
#[tauri::command]
pub async fn realtime_screen_begin(
    view: Webview,
    state: State<'_, RealtimeScreen>,
    id: String,
) -> Result<[i32; 4], String> {
    require_main(&view)?;
    if !valid_id(&id) {
        return Err("实时屏幕会话无效。".into());
    }
    #[cfg(windows)]
    {
        let monitor = view
            .window()
            .current_monitor()
            .map_err(|_| "无法定位当前显示器。")?
            .ok_or("无法定位当前显示器。")?;
        let point = monitor.position();
        let source = crate::pet::platform::monitor_at(point.x, point.y)
            .map_err(|_| "无法读取当前显示器。")?;
        let bounds = [source.x, source.y, source.width, source.height];
        state.open(id, source.id)?;
        Ok(bounds)
    }
    #[cfg(not(windows))]
    {
        let _ = (view, state, id);
        Err("此平台不支持 Windows 原生屏幕共享。".into())
    }
}

#[tauri::command]
pub async fn realtime_screen_capture(
    view: Webview,
    state: State<'_, RealtimeScreen>,
    id: String,
    small: bool,
) -> Result<tauri::ipc::Response, String> {
    require_main(&view)?;
    #[cfg(windows)]
    {
        let monitor_id = state.use_lease(&id)?;
        let bytes = tauri::async_runtime::spawn_blocking(move || -> Result<Vec<u8>, String> {
            use crate::pet::platform;
            let monitor = platform::monitors()?
                .into_iter()
                .find(|m| m.id == monitor_id)
                .ok_or("原共享显示器已断开。")?;
            let (width, height) = frame_size(monitor.width, monitor.height, small);
            let rgba = platform::capture_scaled(&monitor, width, height)?;
            let mut bytes = Vec::with_capacity(8 + rgba.len());
            bytes.extend_from_slice(&width.to_le_bytes());
            bytes.extend_from_slice(&height.to_le_bytes());
            bytes.extend_from_slice(&rgba);
            Ok(bytes)
        })
        .await
        .map_err(|_| "无法读取共享屏幕。")??;
        // A capture already in progress is discarded if the user exited.
        state.use_lease(&id)?;
        Ok(tauri::ipc::Response::new(bytes))
    }
    #[cfg(not(windows))]
    {
        let _ = (view, state, id, small);
        Err("此平台不支持 Windows 原生屏幕共享。".into())
    }
}

#[tauri::command]
pub fn realtime_screen_stop(
    view: Webview,
    state: State<'_, RealtimeScreen>,
    id: String,
) -> Result<(), String> {
    require_main(&view)?;
    state.close(&id);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn complete_display_is_aspect_scaled_not_cropped() {
        assert_eq!(frame_size(2560, 1440, false), (896, 504));
        assert_eq!(frame_size(1200, 1920, false), (560, 896));
        assert_eq!(frame_size(800, 600, false), (800, 600));
        assert_eq!(frame_size(2560, 1440, true), (48, 27));
    }

    #[test]
    fn stop_does_not_leave_or_steal_a_capture_lease() {
        let state = RealtimeScreen::default();
        assert!(state.use_lease("a").is_err());
        state.open("a".into(), "display-1".into()).unwrap();
        assert!(state.open("b".into(), "display-2".into()).is_err());
        state.close("b");
        assert_eq!(state.use_lease("a").unwrap(), "display-1");
        state.close("a");
        assert!(state.use_lease("a").is_err());
        state.open("b".into(), "display-2".into()).unwrap();
        state.close("a");
        assert_eq!(state.use_lease("b").unwrap(), "display-2");
    }
}
