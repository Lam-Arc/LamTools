// user:“这个bug也修一下”+(开发版指定的 WebView2 目录只供界面使用，网页继续独立保存会话)。
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

const OVERRIDE: &str = "WEBVIEW2_USER_DATA_FOLDER";
static UI_DIR: OnceLock<PathBuf> = OnceLock::new();

/// Tauri 在 setup 之前已按启动器指定的目录创建主窗口。此后由各窗口显式指定目录：
/// 若保留进程级覆盖，WebView2 会忽略 Browser 的独立目录；其代理/节流参数又与 UI
/// 不同，创建 CompositionController 就会报 ERROR_INVALID_STATE (0x8007139F)。
/// 只在本进程启动阶段接管一次，不在并发开标签时来回改环境变量。
pub(crate) fn after_main_window() {
    if let Some(value) = std::env::var_os(OVERRIDE).filter(|v| !v.is_empty()) {
        let path = PathBuf::from(value);
        UI_DIR.get_or_init(|| std::path::absolute(&path).unwrap_or(path));
        // SAFETY: 此模块仅在 Windows 编译。Windows 的环境变量变更是线程安全的。
        unsafe { std::env::remove_var(OVERRIDE) };
    }
}

pub(crate) fn shell_directory() -> Option<&'static Path> {
    UI_DIR.get().map(PathBuf::as_path)
}

pub(crate) fn browser_root(app_data: &Path) -> &Path {
    // 显式指定的实例在其自身根下另建 webview2/browser，不能与常驻版串用登录态。
    shell_directory().unwrap_or(app_data)
}
