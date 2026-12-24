//! The Android host: everything the shared UI needs to reach a real Python core.
//!
//! 说明：
//! +(宿主只做平台事情：装运行时、起进程、转发 IPC、放行文件选择；业务一律在 Core)。
//!
//! What this host owns, and nothing else:
//!
//! * the runtime install (unpack once per version) and the guest process lifetime;
//! * the port and bearer token the guest listens with — neither crosses into the UI,
//!   because on Android every other app can dial this app's loopback ports;
//! * the two IPC commands the shared transport speaks (`core_rpc`, `core_http`) and
//!   the `core-event` channel it subscribes to;
//! * the model configuration files the guest reads at startup.
//!
//! There is no second implementation of turns, tools or approvals here. That is the
//! whole point of running the shipping Python core instead of porting it.

use std::sync::Arc;

use serde_json::{json, Value};
use tauri::{Manager, State};

mod android_file_send;
mod android_update;
mod android_incoming_files;
mod android_jni;
mod remote_trace_build;
mod android_send_candidate;
mod android_stage_candidate;
mod browser_host;
mod client;
mod device_control;
mod p2p_bridge;
#[cfg(target_os = "android")]
mod android_iroh_network_hint;
mod p2p_endpoint_boot;
mod p2p_pair_wait;
mod video_bridge;
#[cfg(target_os = "android")]
mod remote_video_surface;
#[cfg(target_os = "android")]
mod crossdesk_original_android;
#[cfg(target_os = "android")]
mod surface_session;
#[cfg(all(target_os = "android", target_arch = "aarch64"))]
mod rtc_surface_session;
#[cfg(all(target_os = "android", target_arch = "aarch64"))]
mod rtc_selected;
mod picker;
mod runtime;
mod runtime_database;
mod runtime_userdata;
mod file_library_stage;

use client::CoreLink;
use runtime::Runtime;

/// The one handle the JNI callbacks need, for events the webview must see.
static APP: std::sync::OnceLock<tauri::AppHandle> = std::sync::OnceLock::new();

/// Publishes the keyboard and status-bar heights to the shared interface.
///
/// Called from Kotlin through JNI. `--native-keyboard-inset` is what `useComposerLayout`
/// already layers over its own `visualViewport` measurement; `--native-safe-area-top`
/// is the room the status bar and any cutout take, which an edge-to-edge window never
/// reports on its own.
#[cfg(target_os = "android")]
fn publish_insets(keyboard: i64, top: i64, bottom: i64) {
    use tauri::Emitter;
    if let Ok(mut entry) = LAST_INSETS.lock() {
        *entry = (keyboard, top, bottom);
    }
    if let Some(app) = APP.get() {
        app.emit("insets", serde_json::json!({ "keyboard": keyboard, "top": top, "bottom": bottom }))
            .ok();
    }
}

/// The last insets the host published.
///
/// The host publishes them from `MainActivity.onCreate`, which runs before the webview
/// has a listener, so the first event is normally lost. The interface asks for this once
/// its listener is attached.
static LAST_INSETS: std::sync::Mutex<(i64, i64, i64)> = std::sync::Mutex::new((0, 0, 0));

#[tauri::command]
fn window_insets() -> Value {
    let (keyboard, top, bottom) = LAST_INSETS
        .lock()
        .map(|entry| *entry)
        .unwrap_or((0, 0, 0));
    json!({ "keyboard": keyboard, "top": top, "bottom": bottom })
}

/// Set icon contrast for the surface behind Android's transparent system bars.
#[tauri::command]
fn window_system_bars(light_surface: bool) -> Result<(), String> {
    #[cfg(target_os = "android")]
    {
        picker::call_main(
            if light_surface { "systemBarsOnLightSurface" } else { "systemBarsOnDarkSurface" },
            "()V",
        )
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = light_surface;
        Ok(())
    }
}

/// Sector actions from the floating ring, waiting for the interface to take them.
///
/// A cold start can hand an action over before the webview has a listener, and Tauri's
/// setup already runs inside `super.onCreate`, so "is APP set" is not a usable signal for
/// "is the interface listening". Actions are always queued; the event only tells the
/// interface that there is something to take.
static PENDING_OVERLAY_ACTIONS: std::sync::Mutex<Vec<Value>> = std::sync::Mutex::new(Vec::new());

/// Queues one sector action and nudges the interface to take it.
///
/// 说明：(界面拿到 action + text 后把文字填进输入框，不自动发送)。
fn publish_overlay_action(payload: String) {
    if payload.trim().is_empty() {
        return;
    }
    let parsed: Value = serde_json::from_str(&payload).unwrap_or_else(|_| json!({ "action": payload }));
    PENDING_OVERLAY_ACTIONS
        .lock()
        .expect("overlay pending")
        .push(parsed);
    if let Some(app) = APP.get() {
        use tauri::Emitter;
        // The payload is deliberately empty: the action is taken atomically below, so a
        // listener never sees a copy that another listener could also act on.
        app.emit("overlay-action", json!({})).ok();
    }
}

/// Reports the ring's state: permission, whether the service is alive, whether it is wanted.
///
/// 说明：
/// (所以两种事件都发：`overlay-permission` 只讲权限，`overlay-state` 讲服务活着没)。
fn publish_overlay_state(granted: bool, running: bool, wanted: bool) {
    use tauri::Emitter;
    if let Some(app) = APP.get() {
        app.emit("overlay-permission", json!({ "granted": granted })).ok();
        app.emit(
            "overlay-state",
            json!({ "granted": granted, "running": running, "wanted": wanted }),
        )
        .ok();
    }
}

/// The small window opened or closed; the interface narrows itself while it is open.
fn publish_pip_mode(active: bool) {
    use tauri::Emitter;
    if let Some(app) = APP.get() {
        app.emit("pip-mode", json!({ "active": active })).ok();
    }
}

/// Whether the app may draw over other apps.
#[tauri::command]
fn overlay_permission() -> bool {
    android_jni::overlay_call_bool("canDrawOverlays").unwrap_or(false)
}

/// Opens the system page that owns the "display over other apps" switch.
#[tauri::command]
fn overlay_open_settings() -> Result<(), String> {
    android_jni::overlay_call_unit("openPermissionSettings")
}

/// Starts the floating button and its foreground service.
#[tauri::command]
fn overlay_start() -> Result<(), String> {
    android_jni::overlay_call_unit("start")
}

/// Stops them. The service also records that the user no longer wants it.
#[tauri::command]
fn overlay_stop() -> Result<(), String> {
    android_jni::overlay_call_unit("stop")
}

/// The three facts the settings switch needs to render honestly.
#[tauri::command]
fn overlay_state() -> Value {
    let granted = android_jni::overlay_call_bool("canDrawOverlays").unwrap_or(false);
    let running = android_jni::overlay_call_bool("running").unwrap_or(false);
    let wanted = android_jni::overlay_call_bool("wanted").unwrap_or(false);
    json!({ "granted": granted, "running": running, "wanted": wanted })
}

/// Takes every queued action. One element is returned bare; several come back as an
/// array, so a burst (two taps before the webview reacted) is not silently collapsed.
#[tauri::command]
fn overlay_take_pending() -> Value {
    let actions = std::mem::take(&mut *PENDING_OVERLAY_ACTIONS.lock().expect("overlay pending"));
    match actions.len() {
        0 => Value::Null,
        1 => actions.into_iter().next().unwrap_or(Value::Null),
        _ => Value::Array(actions),
    }
}

/// Enters the system small window, answering false when the device refused and the host
/// brought the app back to the foreground instead.
#[tauri::command]
fn pip_enter() -> bool {
    android_jni::overlay_call_bool("enterPip").unwrap_or(false)
}

pub struct HostState {
    inner: Arc<Inner>,
}

struct Inner {
    app: tauri::AppHandle,
    link: Arc<CoreLink>,
    runtime: Runtime,
    data_dir: std::path::PathBuf,
}

/// Starts the guest if needed and points the RPC link at it.
///
/// Blocking on purpose: the first launch unpacks a few hundred megabytes, and reporting
/// progress from a background thread would be more machinery than the one screen that
/// waits for it needs. `spawn_blocking` keeps the async runtime free while it runs.
#[tauri::command]
async fn core_start(state: State<'_, HostState>) -> Result<Value, String> {
    let inner = Arc::clone(&state.inner);
    let started = tauri::async_runtime::spawn_blocking(move || {
        // 说明：(这条命令会被重复
        // 调用：界面重载、Activity 重建都会重新进来。已经在跑的 guest 直接复用，只有打包
        // 的镜像版本变了才在 ensure_started 里换一个新的，绝不因为一次重载杀掉正在执行的回合)。
        let target = inner.runtime.ensure_started()?;
        inner.runtime.with_ready_target(&target, || inner.link.retarget(target.port, &target.token))?;
        Ok::<_, String>(target.port)
    })
    .await
    .map_err(|error| format!("the start task was lost: {error}"))?;
    match started {
        Ok(port) => Ok(json!({ "phase": "ready", "port": port, "status": status_of(&state) })),
        Err(error) => Err(error),
    }
}

#[tauri::command]
fn core_status(state: State<'_, HostState>) -> Value {
    let status = state.inner.runtime.status();
    serde_json::to_value(status).unwrap_or_else(|_| json!({}))
}

#[tauri::command]
fn core_stop(state: State<'_, HostState>) {
    state.inner.runtime.stop(|| state.inner.link.retarget(0, ""));
}

#[tauri::command]
fn core_info(state: State<'_, HostState>) -> Value {
    let status = status_of(&state);
    json!({
        "transport": "ipc",
        "guest": "proot",
        "runtimeVersion": status["runtimeVersion"],
        "coreVersion": status["coreVersion"],
        "pythonVersion": status["pythonVersion"],
        "generation": status["generation"],
        "stagedRuntimeVersion": status["stagedRuntimeVersion"],
        "stagedCoreVersion": status["stagedCoreVersion"],
        "expectedCoreVersion": status["expectedCoreVersion"],
        "phase": status["phase"],
        "workRoot": runtime::GUEST_WORK_ROOT,
        "logTail": runtime::read_log_tail(&state.inner.app, 12),
    })
}

fn status_of(state: &State<'_, HostState>) -> Value {
    let status = state.inner.runtime.status();
    serde_json::to_value(status).unwrap_or_else(|_| json!({}))
}

/// Forwards one app-server RPC. The UI's transport calls this for every mutation.
#[tauri::command]
async fn core_rpc(
    state: State<'_, HostState>,
    method: String,
    params: Option<Value>,
) -> Result<Value, String> {
    let link = Arc::clone(&state.inner.link);
    let answer = link
        .call(&method, params.unwrap_or_else(|| json!({})), std::time::Duration::from_secs(120))
        .await?;
    if let Some(error) = answer.get("error") {
        // The transport parses "<code>: <message>" back into an RpcError, so the code
        // survives this boundary instead of degrading into a bare string.
        let code = error.get("code").and_then(Value::as_i64).unwrap_or(-32000);
        let message = error
            .get("message")
            .and_then(Value::as_str)
            .unwrap_or("core request failed");
        return Err(format!("{code}: {message}"));
    }
    Ok(answer.get("result").cloned().unwrap_or(Value::Null))
}

/// Forwards one HTTP request to the guest's REST surface.
///
/// The shared UI asks for projects, files and attachments over HTTP because desktop does;
/// answering the same paths here keeps one code path in the frontend.
#[tauri::command]
async fn core_http(
    state: State<'_, HostState>,
    method: String,
    path: String,
    body: Option<String>,
    body_base64: Option<String>,
    content_type: Option<String>,
) -> Result<Value, String> {
    let binary = if let Some(encoded) = body_base64 {
        use base64::{engine::general_purpose::STANDARD, Engine as _};
        const MAX: usize = 51 * 1024 * 1024;
        let uri = path.split('?').next().unwrap_or("");
        let uri = uri.strip_prefix("/api/core").unwrap_or(uri);
        let route: Vec<&str> = uri.split('/').collect();
        if method != "POST" || body.is_some() || !matches!(
            route.as_slice(), ["", "projects", id, "artifacts"] | ["", "sessions", id, "attachments"] if !id.is_empty()
        ) {
            return Err("这个入口只接收单一项目资料或会话附件".into());
        }
        let media_type = content_type.filter(|value| {
            value.starts_with("multipart/form-data; boundary=") && value.len() < 160
                && reqwest::header::HeaderValue::from_str(value).is_ok()
        }).ok_or("无效的文件上传格式")?;
        if encoded.len() > MAX.div_ceil(3) * 4 {
            return Err("文件上传超过 50 MiB 限制".into());
        }
        let bytes = STANDARD.decode(encoded).map_err(|_| "无效的文件上传内容")?;
        if bytes.len() > MAX { return Err("文件上传超过 50 MiB 限制".into()); }
        Some((media_type, bytes))
    } else { None };
    let inner = Arc::clone(&state.inner);
    let runtime_owner = Arc::clone(&inner);
    let target = tauri::async_runtime::spawn_blocking(move || runtime_owner.runtime.ensure_started())
        .await
        .map_err(|error| format!("the start task was lost: {error}"))??;
    let port = target.port;
    // The shared UI asks for `/projects`, `/files/...` and so on; on desktop the base URL
    // carries the `/api/core` prefix, which the direct transport prepends. IPC has no base
    // URL, so the prefix has to be applied here — without it every such call is a 404,
    // including creating a project.
    let path = if path.starts_with("/api/") {
        path
    } else {
        format!("/api/core{path}")
    };
    let url = format!("http://127.0.0.1:{port}{path}");
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(120))
        .build()
        .map_err(|error| error.to_string())?;
    let mut request = client.request(
        reqwest::Method::from_bytes(method.as_bytes()).map_err(|error| error.to_string())?,
        &url,
    );
    request = request.bearer_auth(&target.token);
    if let Some((media_type, bytes)) = binary {
        request = request.header("content-type", media_type).body(bytes);
    } else if let Some(body) = body {
        request = request
            .header("content-type", "application/json")
            .body(body);
    }
    let response = request
        .send()
        .await
        .map_err(|error| {
            println!("[sunday] core_http {method} {path} failed: {error}");
            error.to_string()
        })?;
    println!("[sunday] core_http {method} {path} -> {}", response.status());
    let status = response.status().as_u16();
    let content_type = response
        .headers()
        .get("content-type")
        .and_then(|value| value.to_str().ok())
        .unwrap_or("application/json")
        .to_owned();
    let bytes = response.bytes().await.map_err(|error| error.to_string())?;
    inner.runtime.with_ready_target(&target, || ())?;
    // Text stays text so the UI can parse JSON without a base64 round trip; only real
    // binaries (attachment downloads) take the base64 path.
    let is_text = content_type.starts_with("application/json")
        || content_type.starts_with("text/")
        || content_type.starts_with("application/javascript");
    if is_text {
        Ok(json!({
            "status": status,
            "content_type": content_type,
            "body": String::from_utf8_lossy(&bytes).to_string(),
            "body_base64": Value::Null,
        }))
    } else {
        Ok(json!({
            "status": status,
            "content_type": content_type,
            "body": Value::Null,
            "body_base64": base64(&bytes),
        }))
    }
}

/// Moves the task to the background after the interface reported nothing left to close.
///
/// The decision belongs to the interface: only it knows whether a full-area view is open.
#[tauri::command]
fn app_background() {
    #[cfg(target_os = "android")]
    if let Err(error) = picker::call_main("background", "()V") {
        println!("[sunday] cannot background the app: {error}");
    }
}

/// 后台保持连接：只开关前台服务，不建立第二条连接。
///
/// 说明：(用户关掉就停止，
/// 下一次启动也不会自己回来；通知是低优先级，不打扰)。
#[tauri::command]
fn connection_service_set(enabled: bool) -> Result<Value, String> {
    #[cfg(target_os = "android")]
    {
        android_jni::connection_call_unit(if enabled { "start" } else { "stop" })?;
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = enabled;
    }
    Ok(json!({ "enabled": enabled }))
}

/// The system document picker, answering in-guest paths.
///
/// 说明：(共享 UI 拿到路径后走它本来
/// 就用的 attachment reference 接口，宿主不解析附件、不保存附件记录)。
#[tauri::command]
async fn p2p_send_local_project_file(
    host: State<'_, HostState>,
    state: State<'_, Arc<p2p_bridge::P2pState>>,
    project_id: String,
    path: String,
    expected_peer: String,
    id: String,
) -> Result<Value, String> {
    if project_id.is_empty() || project_id.len() > 128
        || !project_id.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))
        || path.is_empty() || path.len() > 4096
    {
        return Err("项目文件引用无效".to_owned());
    }
    let response = core_http(
        host, "POST".into(), format!("/file-library/projects/{project_id}/phone-source"),
        Some(json!({ "path": path }).to_string()), None, None,
    ).await?;
    let body: Value = serde_json::from_str(response["body"].as_str().unwrap_or("{}"))
        .map_err(|_| "未收到手机项目原件".to_owned())?;
    if response["status"].as_u64() != Some(200) {
        return Err(body["detail"].as_str().unwrap_or("手机项目原件已不可用").to_owned());
    }
    let source = body["source"].as_str().ok_or_else(|| "未收到手机项目原件".to_owned())?;
    let name = body["name"].as_str().unwrap_or("file");
    p2p_bridge::send_guest_project_file(state.inner(), id, expected_peer, source, name).await
}

#[tauri::command]
async fn pick_paths(source: Option<String>, accept: Option<String>) -> Result<Vec<String>, String> {
    picker::pick_paths(source.unwrap_or_else(|| "file".to_owned()), accept.unwrap_or_default()).await
}

#[tauri::command]
async fn pick_attachment_selection(source: Option<String>, accept: Option<String>) -> Result<picker::AttachmentSelection, String> {
    picker::pick_attachment_selection(source.unwrap_or_else(|| "file".to_owned()), accept.unwrap_or_default()).await
}

/// Progress and diagnostics for the installing screen.
#[tauri::command]
fn runtime_log(state: State<'_, HostState>, lines: Option<usize>) -> String {
    runtime::read_log_tail(&state.inner.app, lines.unwrap_or(40))
}

fn base64(bytes: &[u8]) -> String {
    const ALPHABET: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((bytes.len() + 2) / 3 * 4);
    for chunk in bytes.chunks(3) {
        let first = chunk[0] as u32;
        let second = *chunk.get(1).unwrap_or(&0) as u32;
        let third = *chunk.get(2).unwrap_or(&0) as u32;
        let combined = (first << 16) | (second << 8) | third;
        out.push(ALPHABET[(combined >> 18) as usize & 63] as char);
        out.push(ALPHABET[(combined >> 12) as usize & 63] as char);
        out.push(if chunk.len() > 1 {
            ALPHABET[(combined >> 6) as usize & 63] as char
        } else {
            '='
        });
        out.push(if chunk.len() > 2 {
            ALPHABET[combined as usize & 63] as char
        } else {
            '='
        });
    }
    out
}

#[cfg(target_os = "android")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_LifecycleBridge_signal(
    mut env: jni::JNIEnv,
    _class: jni::objects::JClass,
    event: jni::objects::JString,
) {
    // The Kotlin side passes the OS callback verbatim; the guest re-reads its own state
    // when the UI reconnects, so this is only a timestamped note in logcat.
    if let Ok(text) = env.get_string(&event) {
        let value: String = text.into();
        println!("[sunday] lifecycle {value}");
    }
}

#[cfg(target_os = "android")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_KeystoreBridge_nativeRegister(
    mut env: jni::JNIEnv,
    _class: jni::objects::JClass,
) {
    // This is the earliest JNI call the app makes (`MainActivity.onCreate` touches this
    // object before Tauri starts), so the picker takes the JavaVM from here.
    picker::remember(&mut env);
    device_control::remember(&mut env);
    // The keystore is not used: the API key lives in the guest's own provider config,
    // the same place desktop keeps it. Keeping the symbol means the Kotlin initialiser
    // still links; when key sealing moves here, this is where it plugs in.
    println!("[sunday] keystore bridge registered (unused, keys live in the guest config)");
}

/// The system back button, offered to the interface first.
///
/// Returns false when no window is listening, which makes the Activity fall back to
/// backgrounding the task instead of ignoring the press.
#[cfg(target_os = "android")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_MainActivity_nativeBack(
    mut env: jni::JNIEnv,
    _class: jni::objects::JClass,
) -> jni::sys::jboolean {
    use tauri::Emitter;
    picker::remember(&mut env);
    device_control::remember(&mut env);
    match APP.get() {
        Some(app) if app.emit("back-request", true).is_ok() => 1,
        _ => 0,
    }
}

/// Called from the Activity before Tauri starts: `applicationInfo.nativeLibraryDir` is
/// the only directory Android still executes binaries from.
#[cfg(target_os = "android")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_MainActivity_nativeSetLibraryDir(
    mut env: jni::JNIEnv,
    _class: jni::objects::JClass,
    dir: jni::objects::JString,
) {
    if let Ok(text) = env.get_string(&dir) {
        let value: String = text.into();
        picker::remember(&mut env);
    device_control::remember(&mut env);
        runtime::set_native_lib_dir(&value);
        println!("[sunday] native library dir: {value}");
    }
}

/// Called from the Activity: the app's own files directory, before Tauri starts.
#[cfg(target_os = "android")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_MainActivity_nativeSetFilesDir(
    mut env: jni::JNIEnv,
    _class: jni::objects::JClass,
    dir: jni::objects::JString,
) {
    if let Ok(text) = env.get_string(&dir) {
        let value: String = text.into();
        picker::remember(&mut env);
    device_control::remember(&mut env);
        runtime::set_files_dir(&value);
        println!("[sunday] files dir: {value}");
    }
}

#[cfg(target_os = "android")]
mod startup_tls;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // This must run before Tauri setup or its background transport tasks build a client.
    #[cfg(target_os = "android")]
    startup_tls::install_ring_if_unset();

    tauri::Builder::default()
        .setup(|app| {
            let handle = app.handle().clone();
            let data_dir = runtime::data_dir(&handle);
            println!("[sunday] host data dir {}", data_dir.display());
            std::fs::create_dir_all(&data_dir).ok();
            // The runtime directory carries the manifest that ships in assets; copy it
            // out once so every later read is a plain file read.

            let _ = APP.set(handle.clone());
            // 说明：(宿主只保存身份与当前连接，
            // 协议本身在 core/p2p)。
            let private_receive = handle.path().app_cache_dir().unwrap_or_else(|_| data_dir.join("cache"))
                .join("sunday-ordinary-received");
            let p2p_state = Arc::new(p2p_bridge::P2pState::new(data_dir.join("p2p"), private_receive));
            app.manage(Arc::clone(&p2p_state));
            let link = CoreLink::new(handle.clone());
            let runtime = Runtime::new(handle.clone());
            // 说明：(工具在 guest 里，连不到 Tauri；
            // 宿主开一条本机回环通道，把端口与令牌写进 guest 的 userdata，让 Core 能找到它)。
            device_control::start(data_dir.join("runtime").join("userdata"));
            // Nothing is copied here: staging the packaged archive is Kotlin's job (it
            // streams assets without holding the archive in memory), and the runtime
            // install waits for the manifest that staging writes last.
            app.manage(HostState {
                inner: Arc::new(Inner {
                    app: handle.clone(),
                    link,
                    runtime,
                    data_dir,
                }),
            });
            handle.emit_core_info();
            // 说明：(连接状态由宿主主动推，界面不再
            // 等下一次操作才发现 Core 挂了)。
            p2p_bridge::start_emitter(handle.clone(), p2p_state);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            core_start,
            core_status,
            remote_trace_build::mobile_remote_trace_build,
            core_stop,
            core_info,
            core_rpc,
            core_http,
            browser_host::browser_open,
            browser_host::browser_bounds,
            browser_host::browser_nav,
            browser_host::browser_hide,
            browser_host::browser_release,
            browser_host::browser_activate,
            browser_host::browser_close,
            browser_host::browser_state,
            browser_host::browser_html,
            pick_paths,
            pick_attachment_selection,
            app_background,
            connection_service_set,
            android_update::android_update,
            p2p_bridge::p2p_ticket,
            p2p_bridge::p2p_connect,
            p2p_bridge::p2p_cancel_pair_wait,
            p2p_bridge::p2p_cancel_connect_attempt,
            p2p_bridge::p2p_probe,
            p2p_bridge::p2p_call,
            p2p_bridge::p2p_wallpaper_thumbnail,
            p2p_send_local_project_file,
            p2p_bridge::p2p_send_selected_file,
            p2p_bridge::p2p_cancel_transfer,
            p2p_bridge::p2p_save_received_file,
            p2p_bridge::p2p_stage_received_for_library,
            p2p_bridge::p2p_discard_file_library_stage,
            p2p_bridge::p2p_scan,
            p2p_bridge::p2p_qr,
            p2p_bridge::p2p_pairing_invite_preview,
            p2p_bridge::p2p_status,
            p2p_bridge::p2p_disconnect,
            p2p_bridge::p2p_video_candidate_enabled,
            p2p_bridge::p2p_video_open,
            p2p_bridge::p2p_video_next,
            p2p_bridge::p2p_video_trace_configure,
            p2p_bridge::p2p_video_trace_drain,
            p2p_bridge::p2p_video_surface_capable,
            p2p_bridge::p2p_video_surface_bind,
            p2p_bridge::p2p_video_drawn,
            p2p_bridge::p2p_video_close,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_enabled,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_open,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_link_state,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_viewport,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_command,
            // 说明：(为已授权远控会话提供受限纯文本收发)。
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_clipboard,
            #[cfg(target_os = "android")]
            p2p_bridge::p2p_crossdesk_close,
            p2p_bridge::p2p_devices,
            p2p_bridge::p2p_revoke,
            p2p_bridge::p2p_allow,
            runtime_log,
            overlay_permission,
            overlay_open_settings,
            overlay_start,
            overlay_stop,
            overlay_state,
            overlay_take_pending,
            window_insets,
            window_system_bars,
            pip_enter,
        ])
        .run(tauri::generate_context!())
        .expect("error while running the Android host");
}

trait EmitCoreInfo {
    fn emit_core_info(&self);
}

impl EmitCoreInfo for tauri::AppHandle {
    fn emit_core_info(&self) {
        use tauri::Emitter;
        self.emit("core-event", json!({ "method": "core/hostReady", "payload": {} }))
            .ok();
    }
}
