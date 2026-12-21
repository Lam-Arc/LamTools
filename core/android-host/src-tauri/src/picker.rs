//! The system document picker, wired to the shared attachment contract.
//!
//! user:“恢复 Android 上桌面已有的附件能力。使用 Android SAF 桥接现有 Python Core
//! 附件接口，不另建附件业务系统。”+(所以这里只有一座桥：Android 的选择器把文件落到
//! 核心能读到的目录，宿主把宿主路径换成 guest 路径交回共享 UI，剩下的登记、存储、
//! 预览全部由现有 Python Core 完成)。
//!
//! The answer never crosses as bytes. `core_http` carries text bodies only, and pushing a
//! 50 MB attachment through base64 twice would be the wrong direction; a path the core can
//! `stat` is exactly what desktop hands over.
//!
//! One request at a time, like the picker itself: the shared UI has one attachment button
//! and the Kotlin side refuses a second launch while one is open.

use std::collections::HashMap;
use std::sync::mpsc::{channel, Sender};
use std::sync::{Mutex, OnceLock};

use serde_json::Value;

use crate::runtime;

/// Requests waiting for the Kotlin side to answer, keyed by request id.
static PENDING: OnceLock<Mutex<HashMap<String, Sender<String>>>> = OnceLock::new();

fn pending() -> &'static Mutex<HashMap<String, Sender<String>>> {
    PENDING.get_or_init(|| Mutex::new(HashMap::new()))
}

#[cfg(target_os = "android")]
static VM: OnceLock<jni::JavaVM> = OnceLock::new();

/// A global reference to the Kotlin bridge class.
///
/// Looked up once, from a thread that has the app's class loader. A Rust thread attached
/// later has no class loader of its own, and `FindClass` from there resolves against the
/// boot loader only — the first attempt died with `ClassNotFoundException` exactly because
/// of that.
#[cfg(target_os = "android")]
static BRIDGE: OnceLock<BridgeClass> = OnceLock::new();

/// A `GlobalRef` that may live in a `static`.
///
/// `jni`'s `GlobalRef` is not `Sync` because it holds a raw object pointer, but a global
/// reference is exactly the thing that is valid from any attached thread for the life of
/// the JVM, which is why it can be pinned here.
#[cfg(target_os = "android")]
struct BridgeClass(jni::objects::GlobalRef);

#[cfg(target_os = "android")]
unsafe impl Send for BridgeClass {}

#[cfg(target_os = "android")]
unsafe impl Sync for BridgeClass {}

/// The Activity class, cached for the same reason as the picker's.
#[cfg(target_os = "android")]
static ACTIVITY: OnceLock<BridgeClass> = OnceLock::new();

/// Calls a static method on the Activity.
///
/// The only thing the host asks it for is "put the task in the background"; the decision
/// stays in the interface, which is the only layer that knows what is open.
#[cfg(target_os = "android")]
pub fn call_main(method: &str, signature: &str) -> Result<(), String> {
    let vm = VM.get().ok_or_else(|| "the Android runtime is not ready".to_owned())?;
    let class = ACTIVITY
        .get()
        .ok_or_else(|| "the activity class is not ready".to_owned())?;
    let mut env = vm
        .attach_current_thread()
        .map_err(|error| error.to_string())?;
    env.call_static_method(&class.0, method, signature, &[])
        .map(|_| ())
        .map_err(|error| error.to_string())
}

#[cfg(not(target_os = "android"))]
pub fn call_main(_method: &str, _signature: &str) -> Result<(), String> {
    Err("the Android activity only exists on Android".to_owned())
}

/// Hands the JavaVM and the bridge class over so this module can call Kotlin back.
///
/// Called from every JNI entry point that already receives an `env`; whichever one runs
/// first wins. `MainActivity.onCreate` runs before Tauri's setup, so the picker is
/// callable by the time the UI can ask for it.
#[cfg(target_os = "android")]
pub fn remember(env: &mut jni::JNIEnv) {
    if VM.get().is_none() {
        if let Ok(vm) = env.get_java_vm() {
            let _ = VM.set(vm);
        }
    }
    if BRIDGE.get().is_none() {
        if let Ok(class) = env.find_class("com/lamtools/sunday/core/FilePickerBridge") {
            if let Ok(global) = env.new_global_ref(class) {
                let _ = BRIDGE.set(BridgeClass(global));
            }
        }
    }
    if ACTIVITY.get().is_none() {
        if let Ok(class) = env.find_class("com/lamtools/sunday/core/MainActivity") {
            if let Ok(global) = env.new_global_ref(class) {
                let _ = ACTIVITY.set(BridgeClass(global));
            }
        }
    }
}

/// The picker's answer, delivered by JNI. Unknown ids are ignored: a stale answer with
/// nobody waiting is not an error.
pub fn deliver(request_id: &str, payload: &str) -> bool {
    let sender = pending().lock().expect("picker lock").remove(request_id);
    sender.is_some_and(|sender| sender.send(payload.to_owned()).is_ok())
}

#[cfg(target_os = "android")]
pub fn is_pending(request_id: &str) -> bool {
    pending().lock().expect("picker lock").contains_key(request_id)
}

/// 一条空的请求通道：扫码这类“只等一个字符串”的一次性请求共用。
pub fn open_request() -> (String, std::sync::mpsc::Receiver<String>) {
    let request = next_request_id();
    let (sender, receiver) = channel::<String>();
    pending()
        .lock()
        .expect("picker lock")
        .insert(request.clone(), sender);
    (request, receiver)
}

/// 请求作废（启动失败或超时），避免迟到答案写进一个没人等的 id。
pub fn forget(request_id: &str) {
    pending().lock().expect("picker lock").remove(request_id);
}

/// 让 Kotlin 打开实时扫码界面；结果仍走 `deliver`。
pub fn start_qr(request_id: &str) -> Result<(), String> {
    #[cfg(target_os = "android")]
    {
        use jni::objects::JValue;
        let vm = VM.get().ok_or_else(|| "the Android runtime is not ready".to_owned())?;
        let class = BRIDGE
            .get()
            .ok_or_else(|| "the scanner bridge is not ready".to_owned())?;
        let mut env = vm
            .attach_current_thread()
            .map_err(|error| error.to_string())?;
        let argument = env
            .new_string(request_id)
            .map_err(|error| error.to_string())?;
        env.call_static_method(
            &class.0,
            "scanQr",
            "(Ljava/lang/String;)V",
            &[JValue::Object(&argument)],
        )
        .map(|_| ())
        .map_err(|error| error.to_string())
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = request_id;
        Err("实时扫码只在 Android 上可用".to_owned())
    }
}

/// Opens the picker and answers with paths the guest can read, or an empty list when the
/// user cancelled.
/// The document picker always allows several files. A caller that only wants one takes
/// the first; narrowing the intent here would mean a second picker for no gain.
#[derive(serde::Serialize)]
pub struct PickedAttachment {
    name: String,
    path: String,
}

#[derive(serde::Serialize)]
pub struct PickFailure {
    name: String,
    reason: String,
}

#[derive(serde::Serialize)]
pub struct AttachmentSelection {
    files: Vec<PickedAttachment>,
    failed: Vec<PickFailure>,
}

/// Keep older callers working. A new caller should retain both arrays instead.
pub async fn pick_paths(source: String, accept: String) -> Result<Vec<String>, String> {
    let selection = pick_attachment_selection(source, accept).await?;
    if selection.files.is_empty() && !selection.failed.is_empty() {
        let names = selection.failed.iter()
            .map(|failure| format!("{}：{}", failure.name, failure.reason))
            .collect::<Vec<_>>();
        return Err(names.join("；"));
    }
    Ok(selection.files.into_iter().map(|item| item.path).collect())
}

pub async fn pick_attachment_selection(source: String, accept: String) -> Result<AttachmentSelection, String> {
    struct RequestGuard(String);
    impl Drop for RequestGuard {
        fn drop(&mut self) { forget(&self.0); }
    }
    let (request, receiver) = open_request();
    let guard = RequestGuard(request);
    request_pick(&guard.0, &source, &accept)?;
    let answered = tauri::async_runtime::spawn_blocking(move || {
        receiver.recv_timeout(std::time::Duration::from_secs(900))
    }).await
        .map_err(|error| format!("the picker task was lost: {error}"))?
        .map_err(|_| "文件选择器没有回应".to_owned())?;

    let parsed: Value = serde_json::from_str(&answered)
        .map_err(|error| format!("文件选择器的回答无法解析: {error}"))?;
    if let Some(reason) = parsed.get("error").and_then(Value::as_str) {
        return Err(reason.to_owned());
    }
    let files = parsed.get("files").and_then(Value::as_array)
        .ok_or("附件选择结果没有文件清单")?;
    let errors = parsed.get("failed").and_then(Value::as_array)
        .ok_or("附件选择结果没有失败清单")?;
    if files.len() + errors.len() > 32 {
        return Err("附件选择结果超出单次上限".to_owned());
    }
    let mut result = AttachmentSelection { files: Vec::new(), failed: Vec::new() };
    for row in files {
        let name = row.get("name").and_then(Value::as_str).unwrap_or("附件").to_owned();
        match row.get("path").and_then(Value::as_str).and_then(runtime::guest_path) {
            Some(path) => result.files.push(PickedAttachment { name, path }),
            None => result.failed.push(PickFailure { name, reason: "文件未暂存到此应用".into() }),
        }
    }
    for row in errors {
        result.failed.push(PickFailure {
            name: row.get("name").and_then(Value::as_str).unwrap_or("附件").to_owned(),
            reason: row.get("reason").and_then(Value::as_str).unwrap_or("无法导入").to_owned(),
        });
    }
    Ok(result)
}

/// The Rust caller reserved this app-private directory. Kotlin returns only an
/// approved display name after a complete bounded copy and atomic rename.
pub async fn pick_staged_transfer(directory: &std::path::Path) -> Result<Option<String>, String> {
    let (id, receiver) = open_request();
    struct RequestGuard(String);
    impl Drop for RequestGuard {
        fn drop(&mut self) { forget(&self.0); }
    }
    let guard = RequestGuard(id);
    request_transfer_pick(&guard.0, directory)?;
    let payload = tauri::async_runtime::spawn_blocking(move || {
        receiver.recv_timeout(std::time::Duration::from_secs(900))
    }).await.map_err(|error| format!("文件选择器已经关闭: {error}"))?
      .map_err(|_| "文件选择器没有回应".to_owned())?;
    let parsed: Value = serde_json::from_str(&payload).map_err(|_| "文件选择器没有返回文件".to_owned())?;
    if let Some(message) = parsed.get("error").and_then(Value::as_str) {
        return Err(message.to_owned());
    }
    if parsed.get("cancelled").and_then(Value::as_bool) == Some(true) {
        return Ok(None);
    }
    parsed.get("name").and_then(Value::as_str).map(|s| Some(s.to_owned()))
        .ok_or_else(|| "文件选择器没有返回名称".to_owned())
}

#[cfg(target_os = "android")]
fn request_transfer_pick(id: &str, directory: &std::path::Path) -> Result<(), String> {
    use jni::objects::JValue;
    let vm = VM.get().ok_or_else(|| "文件选择器还没有准备好".to_owned())?;
    let bridge = BRIDGE.get().ok_or_else(|| "文件选择器还没有准备好".to_owned())?;
    let path = directory.to_str().ok_or_else(|| "文件暂存目录不可用".to_owned())?;
    let mut env = vm.attach_current_thread().map_err(|error| error.to_string())?;
    let id = env.new_string(id).map_err(|error| error.to_string())?;
    let path = env.new_string(path).map_err(|error| error.to_string())?;
    env.call_static_method(
        &bridge.0, "pickTransfer", "(Ljava/lang/String;Ljava/lang/String;J)V",
        &[JValue::Object(&id), JValue::Object(&path), JValue::Long(sunday_p2p::transfer::MAX_FILE_BYTES as i64)],
    ).map_err(|error| format!("不能打开系统文件选择器: {error}"))?;
    Ok(())
}

#[cfg(not(target_os = "android"))]
fn request_transfer_pick(_id: &str, _directory: &std::path::Path) -> Result<(), String> {
    Err("文件选择器仅在手机端可用".to_owned())
}

/// Opens the system Save As flow for an already completed, private local receipt.
pub async fn save_received_document(source: &std::path::Path, name: &str) -> Result<bool, String> {
    let (id, receiver) = open_request();
    struct RequestGuard(String);
    impl Drop for RequestGuard {
        fn drop(&mut self) { forget(&self.0); }
    }
    let query = RequestGuard(id);
    request_save_document(&query.0, source, name)?;
    let answer = tauri::async_runtime::spawn_blocking(move || {
        receiver.recv_timeout(std::time::Duration::from_secs(900))
    }).await.map_err(|e| format!("文件保存任务已停止: {e}"))?
      .map_err(|_| "系统保存没有回应，手机内原件仍保留".to_owned())?;
    let result: Value = serde_json::from_str(&answer).map_err(|_| "系统没有返回保存结果".to_owned())?;
    if let Some(error) = result.get("error").and_then(Value::as_str) { return Err(error.to_owned()); }
    Ok(result.get("saved").and_then(Value::as_bool) == Some(true))
}

#[cfg(target_os = "android")]
fn request_save_document(id: &str, source: &std::path::Path, name: &str) -> Result<(), String> {
    use jni::objects::JValue;
    let vm = VM.get().ok_or_else(|| "文件保存器还没有准备好".to_owned())?;
    let bridge = BRIDGE.get().ok_or_else(|| "文件保存器还没有准备好".to_owned())?;
    let source = source.to_str().ok_or_else(|| "手机接收的文件不可用".to_owned())?;
    let mut env = vm.attach_current_thread().map_err(|e| e.to_string())?;
    let id = env.new_string(id).map_err(|e| e.to_string())?;
    let path = env.new_string(source).map_err(|e| e.to_string())?;
    let name = env.new_string(name).map_err(|e| e.to_string())?;
    env.call_static_method(&bridge.0, "saveOrdinaryFile", "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V",
        &[JValue::Object(&id), JValue::Object(&path), JValue::Object(&name)])
        .map_err(|e| format!("不能打开系统保存: {e}"))?;
    Ok(())
}

#[cfg(not(target_os = "android"))]
fn request_save_document(_id: &str, _source: &std::path::Path, _name: &str) -> Result<(), String> {
    Err("系统文件保存仅在手机端可用".to_owned())
}

fn next_request_id() -> String {
    use std::sync::atomic::{AtomicU64, Ordering};
    static COUNTER: AtomicU64 = AtomicU64::new(1);
    let now = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|elapsed| elapsed.as_millis())
        .unwrap_or(0);
    format!("pick-{now}-{}", COUNTER.fetch_add(1, Ordering::SeqCst))
}

#[cfg(target_os = "android")]
fn request_pick(request: &str, source: &str, accept: &str) -> Result<(), String> {
    let vm = VM.get().ok_or_else(|| "文件选择器还没有准备好".to_owned())?;
    let bridge = BRIDGE.get().ok_or_else(|| "文件选择器还没有准备好".to_owned())?;
    let mut env = vm
        .attach_current_thread()
        .map_err(|error| format!("cannot attach to the Android runtime: {error}"))?;
    let request = env.new_string(request).map_err(|error| error.to_string())?;
    let source = env.new_string(source).map_err(|error| error.to_string())?;
    let accept = env.new_string(accept).map_err(|error| error.to_string())?;
    env.call_static_method(
        &bridge.0,
        "pick",
        "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V",
        &[
            jni::objects::JValue::Object(&request),
            jni::objects::JValue::Object(&source),
            jni::objects::JValue::Object(&accept),
        ],
    )
    .map_err(|error| format!("cannot open the Android file picker: {error}"))?;
    Ok(())
}

#[cfg(not(target_os = "android"))]
fn request_pick(_request: &str, _source: &str, _accept: &str) -> Result<(), String> {
    Err("the system file picker only exists on Android".to_owned())
}
