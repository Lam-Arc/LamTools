//! The Linux runtime: install it, start it under proot, wait until the core answers.
//!
//! 说明：(宿主只负责把一个能跑的
//! Linux 环境装到设备上并拉起其中真实的 Python Core，业务逻辑一概不在这里)。
//!
//! Three decisions worth stating, because each one is a failure mode this file exists
//! to rule out:
//!
//! 1. **The archive is verified before use.** A truncated download would otherwise
//!    surface much later as an import error from inside the guest, where nothing says
//!    "the install did not finish". The marker file records the archive hash, so a
//!    half-unpacked tree is never mistaken for a usable one.
//! 2. **The port and the token are chosen by the host, per launch.** The core binds
//!    loopback, but on Android every app can dial another app's loopback ports, so the
//!    core is started with `LAMTOOLS_CORE_ALLOW_LAN=1` and a bearer token that only
//!    this process knows. The UI never sees the port; it goes through IPC.
//! 3. **Readiness is a real request, not a sleep.** The core reports ready only after
//!    its database migrations finish; greeting the HTTP surface is the only honest
//!    signal that a turn can be started.

use std::io::{Read, Seek, Write};
use sha2::{Digest, Sha256};
use std::path::PathBuf;
use std::process::Stdio;
use std::sync::Mutex;

use serde::Deserialize;
use tauri::{AppHandle, Emitter, Manager};

#[path = "runtime_shim.rs"]
mod runtime_shim;

/// Where the app's own files live, from Tauri. Android resolves this to
/// `/data/user/0/<package>/files`, which is the only place a packaged runtime may run
/// from: the system mounts it executable and no other app can read it.
pub fn data_dir(app: &AppHandle) -> PathBuf {
    // Kotlin hands us `filesDir` before Tauri starts. It is the only path that is
    // certainly this app's own storage: Tauri's `app_data_dir()` resolves through the
    // same directory, but it can come back unresolved early in startup, and a relative
    // fallback would make the host look for its runtime in a directory nobody wrote to.
    if let Some(dir) = FILES_DIR.get() {
        return PathBuf::from(dir);
    }
    app.path()
        .app_data_dir()
        .unwrap_or_else(|_| PathBuf::from("."))
}

// All in-process install workers share the existing publication fence.
static INSTALL_LOCK: Mutex<()> = Mutex::new(());
static FILES_DIR: std::sync::OnceLock<String> = std::sync::OnceLock::new();

/// Called from Kotlin with `context.filesDir.absolutePath`.
pub fn set_files_dir(path: &str) {
    let _ = FILES_DIR.set(path.to_owned());
}

/// Where the guest sees this app's shared user data.
pub const GUEST_USERDATA: &str = "/root/.sunday";

/// The guest path for a file the host wrote into that shared directory.
///
/// 说明：(选择的文件必须落在核心能
/// 读到的目录：宿主只做路径换算，文件本身仍在应用自己的存储里，由核心按绝对路径登记)。
///
/// Anything outside `<filesDir>/runtime/userdata` answers `None`: the core could not read
/// it, and pretending otherwise would make the attachment fail at send time instead of at
/// pick time.
pub fn guest_path(host_path: &str) -> Option<String> {
    let files = FILES_DIR.get()?;
    let root = PathBuf::from(files).join("runtime").join("userdata");
    let prefix = format!("{}/", root.to_string_lossy().trim_end_matches('/'));
    let rest = host_path.strip_prefix(&prefix)?;
    Some(format!("{GUEST_USERDATA}/{rest}"))
}

/// The host path behind a guest path in shared user data.
///
/// The inverse of [`guest_path`]: the camera writes a photo into the shared directory and
/// the host has to read the same file back to decode the QR it contains.
pub fn host_path(guest_path: &str) -> Option<std::path::PathBuf> {
    let rest = guest_path.strip_prefix(GUEST_USERDATA)?;
    let files = FILES_DIR.get()?;
    Some(
        PathBuf::from(files)
            .join("runtime")
            .join("userdata")
            .join(rest.trim_start_matches('/')),
    )
}

/// The directory the packaged `.so` files were extracted to. Android gives proot no
/// other place to live: since Android 10 a binary in app data cannot be executed, but
/// the same bytes under `nativeLibraryDir` can.
pub fn native_lib_dir(app: &AppHandle) -> PathBuf {
    if let Some(dir) = NATIVE_LIB_DIR.get() {
        return PathBuf::from(dir);
    }
    // Tauri sets this for the generated Android project; the fallback keeps a desktop
    // `cargo test` run from panicking.
    std::env::var("SUNDAY_NATIVE_LIB_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|_| data_dir(app).join("lib"))
}

// MiniRTC must use only the native library root registered by MainActivity
// from the package manager, not the general runtime/test fallbacks.
#[cfg(all(target_os = "android", target_arch = "aarch64"))]
pub(crate) fn packaged_native_lib_dir() -> Option<&'static std::path::Path> {
    NATIVE_LIB_DIR.get().map(|dir| std::path::Path::new(dir.as_str()))
}

static NATIVE_LIB_DIR: std::sync::OnceLock<String> = std::sync::OnceLock::new();

/// Called from Kotlin: the only place that knows `applicationInfo.nativeLibraryDir`.
pub fn set_native_lib_dir(path: &str) {
    let _ = NATIVE_LIB_DIR.set(path.to_owned());
}

#[derive(Debug, Clone, Deserialize)]
pub struct Launch {
    pub argv: Vec<String>,
    pub env: std::collections::BTreeMap<String, String>,
    #[serde(default)]
    pub placeholders: std::collections::BTreeMap<String, String>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Manifest {
    #[serde(rename = "runtimeVersion")]
    pub runtime_version: String,
    pub abi: String,
    pub rootfs: String,
    #[serde(rename = "rootfsBytes", default)]
    pub rootfs_bytes: u64,
    #[serde(rename = "rootfsSha256", default)]
    pub rootfs_sha256: String,
    /// Sum of the archive's entry sizes: how many bytes the unpack writes to disk.
    ///
    /// The boot layer's percentage is `done / this`. A manifest built before this field
    /// existed answers 0, and the boot layer then shows an indeterminate bar instead of
    /// a number it would have had to invent.
    #[serde(rename = "rootfsUnpackedBytes", default)]
    pub rootfs_unpacked_bytes: u64,
    #[serde(rename = "pythonVersion", default)]
    pub python_version: String,
    #[serde(rename = "coreVersion", default)]
    pub core_version: String,
    pub launch: Launch,
}

pub fn read_manifest(app: &AppHandle) -> Result<Manifest, String> {
    let path = path_of(app).join("runtime-manifest.json");
    let text = std::fs::read_to_string(&path)
        .map_err(|error| format!("cannot read {}: {error}", path.display()))?;
    serde_json::from_str(&text).map_err(|error| format!("manifest is not valid JSON: {error}"))
}

/// `filesDir/runtime`, kept out of the data dir Tauri reports so a cleared cache never
/// takes the installed runtime with it.
pub fn path_of(app: &AppHandle) -> PathBuf {
    data_dir(app).join("runtime")
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct InstallMarker {
    runtime_version: String,
    #[serde(default)]
    format: u32,
    #[serde(default)]
    sha256: String,
    #[serde(default)]
    abi: String,
    #[serde(default)]
    rootfs_dir: String,
}

fn read_install_marker(app: &AppHandle) -> Option<InstallMarker> {
    let raw = std::fs::read(marker_path(app)).ok()?;
    serde_json::from_slice(&raw).ok()
}

fn rootfs_dir(app: &AppHandle) -> PathBuf {
    let Some(marker) = read_install_marker(app) else {
        return path_of(app).join("rootfs");
    };
    if marker.format == 2 && is_local_name(&marker.rootfs_dir) && marker.rootfs_dir.starts_with("rootfs-") {
        path_of(app).join(marker.rootfs_dir)
    } else {
        path_of(app).join(format!("rootfs-{}", sanitise(&marker.runtime_version)))
    }
}

fn is_local_name(value: &str) -> bool {
    !value.starts_with('.')
        && !value.is_empty()
        && value.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-'))
}

fn sanitise(value: &str) -> String {
    value
        .chars()
        .map(|ch| if ch.is_ascii_alphanumeric() { ch } else { '-' })
        .collect()
}

fn marker_path(app: &AppHandle) -> PathBuf {
    path_of(app).join("installed.json")
}

fn installed_version(app: &AppHandle) -> Option<String> {
    read_install_marker(app).map(|marker| marker.runtime_version)
}

/// How far along one cold start is, as the boot layer shows it.
///
/// `phase` is the boot layer's state machine and the whole vocabulary it accepts:
/// `staging` (the archive is still being copied out of the APK), `unpacking` (the tar is
/// being written to disk), `starting` (proot is being spawned), `waiting` (the guest is
/// importing Python), `ready`, `failed`.
///
/// `total == 0` means "there is no honest number": the boot layer then shows an
/// indeterminate bar rather than a percentage that would stall or jump around.
// 说明：(所以每一条进度都
// 带 done/total 两个真实字节数，分母来自 manifest 的 rootfsUnpackedBytes)。
#[derive(Debug, Clone, serde::Serialize)]
pub struct RuntimeProgress {
    pub phase: String,
    pub done: u64,
    pub total: u64,
    pub message: String,
}

fn emit_progress(app: &AppHandle, phase: &str, done: u64, total: u64, message: impl Into<String>) {
    let payload = RuntimeProgress {
        phase: phase.to_owned(),
        done,
        total,
        message: message.into(),
    };
    // stdout as well as the event: `adb logcat` is where a cold start is inspected when
    // the webview never comes up, and an event nobody can see is not evidence.
    println!(
        "[sunday] runtime-progress phase={} done={} total={} {}",
        payload.phase, payload.done, payload.total, payload.message
    );
    app.emit("runtime-progress", payload).ok();
}

/// Throttled unpack progress.
///
/// The tar loop visits tens of thousands of entries, so one event per entry would flood
/// both the IPC bridge and the webview's event queue. Events go out on whichever clock
/// fires first — every 500 ms or every 2% of the archive — which looks continuous on
/// screen and costs nothing measurable.
// 说明：(两个阈值取先到者)。
struct UnpackTicker<'a> {
    app: &'a AppHandle,
    total: u64,
    done: u64,
    entries: u64,
    last_at: std::time::Instant,
    last_mark: u64,
}

impl<'a> UnpackTicker<'a> {
    fn new(app: &'a AppHandle, total: u64) -> Self {
        Self {
            app,
            total,
            done: 0,
            entries: 0,
            last_at: std::time::Instant::now(),
            last_mark: 0,
        }
    }

    fn note(&mut self, bytes: u64) {
        self.done = self.done.saturating_add(bytes);
        self.entries += 1;
        self.flush(false);
    }

    fn flush(&mut self, force: bool) {
        let step = if self.total > 0 {
            (self.total as f64 * 0.02).max(1.0) as u64
        } else {
            u64::MAX
        };
        if !force
            && self.done.saturating_sub(self.last_mark) < step
            && self.last_at.elapsed() < std::time::Duration::from_millis(500)
        {
            return;
        }
        self.last_at = std::time::Instant::now();
        self.last_mark = self.done;
        let message = if self.total > 0 {
            format!(
                "已解压 {} / {}",
                megabytes(self.done),
                megabytes(self.total)
            )
        } else {
            format!("已解压 {}（{} 个文件）", megabytes(self.done), self.entries)
        };
        emit_progress(self.app, "unpacking", self.done, self.total, message);
    }
}

fn megabytes(bytes: u64) -> String {
    format!("{:.0} MB", bytes as f64 / (1024.0 * 1024.0))
}

/// Copies the packaged archive out of assets and unpacks it once per runtime version.
///
/// Unpacking dominates cold start (a few hundred megabytes), so it happens in this
/// blocking command and the UI shows its installing state. Nothing else may read the
/// rootfs while this runs, which is why it takes the same lock the starter does.
fn verify_runtime_tree(rootfs: &std::path::Path) -> Result<(), String> {
    for name in [
        "opt/sunday/start_core.py",
        "opt/sunday/python/bin/python3.14",
        "opt/sunday/app/src/lamtools_core/__init__.py",
        "opt/sunday/pylib/certifi/cacert.pem",
    ] {
        if !rootfs.join(name).is_file() {
            return Err(format!("运行时缺少必要文件：{name}"));
        }
    }
    Ok(())
}

fn verify_archive(file: &mut std::fs::File, manifest: &Manifest) -> Result<(), String> {
    let expected = manifest.rootfs_sha256.trim().to_ascii_lowercase();
    if expected.len() != 64 || !expected.bytes().all(|value| value.is_ascii_hexdigit()) {
        return Err("随包运行时缺少有效摘要".into());
    }
    let archived = file.metadata().map_err(|error| error.to_string())?.len();
    if manifest.rootfs_bytes > 0 && archived != manifest.rootfs_bytes {
        return Err(format!("随包运行时大小不符：{archived} 字节，应为 {}", manifest.rootfs_bytes));
    }
    let mut digest = Sha256::new();
    let mut buffer = vec![0u8; 256 * 1024];
    loop {
        let count = file.read(&mut buffer).map_err(|error| error.to_string())?;
        if count == 0 {
            break;
        }
        digest.update(&buffer[..count]);
    }
    if format!("{:x}", digest.finalize()) != expected {
        return Err("随包运行时校验失败，已保留旧运行时".into());
    }
    file.rewind().map_err(|error| error.to_string())
}

fn write_install_marker(app: &AppHandle, marker: &serde_json::Value) -> Result<(), String> {
    let temporary = path_of(app).join(format!(".installed-{}.tmp", &random_token()?[..12]));
    let result = (|| -> Result<(), String> {
        let bytes = serde_json::to_vec_pretty(marker).map_err(|error| error.to_string())?;
        let mut file = std::fs::OpenOptions::new().write(true).create_new(true).open(&temporary)
            .map_err(|error| error.to_string())?;
        file.write_all(&bytes).map_err(|error| error.to_string())?;
        file.sync_all().map_err(|error| error.to_string())?;
        drop(file);
        std::fs::rename(&temporary, marker_path(app)).map_err(|error| error.to_string())
    })();
    if result.is_err() {
        let _ = std::fs::remove_file(&temporary);
    } else if let Ok(directory) = std::fs::File::open(path_of(app)) {
        let _ = directory.sync_all();
    }
    result
}

fn install(app: &AppHandle, still_current: impl Fn() -> bool) -> Result<(Manifest, PathBuf), String> {
    emit_progress(app, "staging", 0, 0, "正在取回随包运行时…");
    let mut manifest = wait_for_stage(app, &still_current)?;
    manifest.rootfs_sha256 = manifest.rootfs_sha256.trim().to_ascii_lowercase();
    let _guard = INSTALL_LOCK.lock().expect("install lock");
    let previous_rootfs = rootfs_dir(app);
    if read_install_marker(app).is_some_and(|marker| {
        marker.format == 2 && is_local_name(&marker.rootfs_dir) && marker.rootfs_dir.starts_with("rootfs-")
            && marker.runtime_version == manifest.runtime_version
            && marker.abi == manifest.abi && marker.sha256 == manifest.rootfs_sha256
    }) && verify_runtime_tree(&previous_rootfs).is_ok()
    {
        emit_progress(app, "unpacking", 1, 1, "运行时已校验，直接启动");
        return Ok((manifest, previous_rootfs));
    }

    if !is_local_name(&manifest.rootfs) {
        return Err("随包运行时文件名无效".into());
    }
    let archive = path_of(app).join(&manifest.rootfs);
    let mut file = std::fs::File::open(&archive)
        .map_err(|error| format!("无法读取随包运行时 {}：{error}", archive.display()))?;
    verify_archive(&mut file, &manifest)?;
    if !still_current() {
        return Err("核心启动已取消".into());
    }
    let nonce = random_token()?;
    let root_name = format!(
        "rootfs-{}-{}-{}", sanitise(&manifest.runtime_version),
        &manifest.rootfs_sha256[..12], &nonce[..12],
    );
    let rootfs = path_of(app).join(&root_name);
    std::fs::create_dir(&rootfs).map_err(|error| format!("无法创建运行时的独立暂存目录：{error}"))?;
    let result = (|| -> Result<(), String> {
        let decoder = flate2::read::GzDecoder::new(std::io::BufReader::new(file));
        let mut tar = tar::Archive::new(decoder);
        tar.set_preserve_permissions(true);
        tar.set_preserve_mtime(true);
        tar.set_unpack_xattrs(false);
        let entries = tar.entries().map_err(|error| format!("运行时文件列表无法读取：{error}"))?;
        let mut ticker = UnpackTicker::new(app, manifest.rootfs_unpacked_bytes);
        ticker.flush(true);
        for next in entries {
            if !still_current() {
                return Err("核心启动已取消".into());
            }
            let mut entry = next.map_err(|error| format!("运行时文件读取失败：{error}"))?;
            let announced = entry.header().size().map_err(|error| error.to_string())?;
            if !entry.unpack_in(&rootfs).map_err(|error| format!("运行时解压失败：{error}"))? {
                return Err("运行时包含无法放入暂存目录的条目".into());
            }
            ticker.note(announced);
        }
        verify_runtime_tree(&rootfs)?;
        ticker.flush(true);
        if !still_current() {
            return Err("核心启动已取消".into());
        }

        let userdata = path_of(app).join("userdata");
        crate::runtime_userdata::migrate_legacy_userdata(&previous_rootfs.join("root/.sunday"), &userdata)
            .map_err(|error| format!("无法迁移 Android 用户数据，已保留旧运行时：{error}"))?;
        crate::runtime_database::migrate_legacy_database(&previous_rootfs.join("opt/sunday/data"), &userdata.join("data"))
            .map_err(|error| format!("无法迁移会话数据库，已保留旧运行时：{error}"))?;
        if !still_current() {
            return Err("核心启动已取消".into());
        }
        let marker = serde_json::json!({
            "format": 2,
            "runtimeVersion": manifest.runtime_version,
            "abi": manifest.abi,
            "sha256": manifest.rootfs_sha256,
            "rootfsDir": root_name,
            "previousRootfsDir": previous_rootfs.file_name().and_then(|value| value.to_str()),
        });
        write_install_marker(app, &marker)
    })();
    if let Err(error) = result {
        // This call exclusively created rootfs; never alter the previous image or user data.
        let _ = std::fs::remove_dir_all(&rootfs);
        return Err(error);
    }
    // Keep the archive and previous root for repair if a validated image does not start.
    Ok((manifest, rootfs))
}

/// Blocks until the packaged archive has been copied out of assets.
///
/// First launch copies a few hundred megabytes; after that the manifest already exists and
/// this returns immediately. The upper bound is generous because extraction on a slow
/// device is the difference between "slow" and "broken", and a false failure would send
/// the user to a retry loop that cannot succeed any faster.
fn requested_runtime_manifest(app: &AppHandle) -> Option<Manifest> {
    let bytes = std::fs::read(path_of(app).join("runtime-stage-request.json")).ok()?;
    serde_json::from_slice(&bytes).ok()
}

fn wait_for_stage(app: &AppHandle, still_current: impl Fn() -> bool) -> Result<Manifest, String> {
    let base = path_of(app);
    let requested = requested_runtime_manifest(app);
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(300);
    while std::time::Instant::now() < deadline {
        if !still_current() {
            return Err("核心启动已取消".into());
        }
        if let Ok(manifest) = read_manifest(app) {
            let matches = requested.as_ref().is_none_or(|expected| {
                manifest.runtime_version == expected.runtime_version && manifest.abi == expected.abi
                    && manifest.rootfs_sha256 == expected.rootfs_sha256
            });
            let has_archive = is_local_name(&manifest.rootfs) && base.join(&manifest.rootfs).is_file();
            let installed = read_install_marker(app).is_some_and(|marker| {
                marker.format == 2 && marker.sha256 == manifest.rootfs_sha256
                    && marker.runtime_version == manifest.runtime_version && marker.abi == manifest.abi
                    && verify_runtime_tree(&rootfs_dir(app)).is_ok()
            });
            if matches && (has_archive || installed) {
                return Ok(manifest);
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(300));
    }
    Err("等待随包运行时超时，请重新打开应用".into())
}

#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeStatus {
    /// `stopped` | `starting` | `ready` | `failed`
    pub phase: String,
    pub port: u16,
    pub runtime_version: String,
    pub core_version: String,
    pub python_version: String,
    pub generation: u64,
    pub staged_runtime_version: String,
    pub staged_core_version: String,
    pub expected_core_version: String,
    pub detail: String,
}

/// The single owner of the guest process.
///
/// One instance per app process: two cores writing one database is the failure the
/// Python side's own single-writer lock exists to prevent, and an app can be relaunched
/// while a previous guest is still shutting down.
pub struct Runtime {
    app: AppHandle,
    inner: Mutex<Inner>,
    startup: Mutex<()>,
}

#[derive(Clone)]
pub struct GuestTarget {
    pub port: u16,
    pub token: String,
    generation: u64,
}

struct Inner {
    child: Option<std::process::Child>,
    port: u16,
    token: String,
    generation: u64,
    starting: bool,
    ready: bool,
    failure: String,
    version: String,
    core_version: String,
    python_version: String,
    image_digest: String,
}

impl Inner {
    fn stop(&mut self) {
        self.generation = self.generation.wrapping_add(1);
        self.port = 0;
        self.token.clear();
        self.version.clear();
        self.core_version.clear();
        self.python_version.clear();
        self.image_digest.clear();
        self.starting = false;
        self.ready = false;
        self.failure.clear();
        if let Some(mut child) = self.child.take() {
            // The guest launcher supplies --kill-on-exit.
            let _ = child.kill();
            let _ = child.wait();
        }
    }

    fn target(&self) -> GuestTarget {
        GuestTarget {
            port: self.port,
            token: self.token.clone(),
            generation: self.generation,
        }
    }
}

impl Runtime {
    pub fn new(app: AppHandle) -> Self {
        Self {
            app,
            startup: Mutex::new(()),
            inner: Mutex::new(Inner {
                child: None,
                port: 0,
                token: String::new(),
                generation: 0,
                starting: false,
                ready: false,
                failure: String::new(),
                version: String::new(),
                core_version: String::new(),
                python_version: String::new(),
                image_digest: String::new(),
            }),
        }
    }

    pub fn with_ready_target<T>(&self, target: &GuestTarget, action: impl FnOnce() -> T) -> Result<T, String> {
        let mut inner = self.inner.lock().expect("runtime lock");
        let alive = inner.child.as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(None)));
        if !alive || inner.generation != target.generation || !inner.ready || inner.port != target.port {
            return Err("核心连接已切换，请重试".to_owned());
        }
        Ok(action())
    }

    pub fn status(&self) -> RuntimeStatus {
        // The APK's expected payload, file staging, and the live child are
        // not the same version during an update. Never label the child with
        // a newly copied manifest.
        let staged = read_manifest(&self.app).ok();
        let expected = requested_runtime_manifest(&self.app);
        let mut inner = self.inner.lock().expect("runtime lock");
        let alive = inner.child.as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(None)));
        let phase = if alive && inner.ready {
            "ready"
        } else if inner.starting {
            "starting"
        } else if !inner.failure.is_empty() || inner.ready {
            "failed"
        } else {
            "stopped"
        };
        RuntimeStatus {
            phase: phase.to_owned(),
            port: if alive { inner.port } else { 0 },
            runtime_version: if alive { inner.version.clone() } else { String::new() },
            core_version: if alive { inner.core_version.clone() } else { String::new() },
            python_version: if alive { inner.python_version.clone() } else { String::new() },
            generation: inner.generation,
            staged_runtime_version: staged.as_ref().map(|item| item.runtime_version.clone()).unwrap_or_default(),
            staged_core_version: staged.map(|item| item.core_version).unwrap_or_default(),
            expected_core_version: expected.map(|item| item.core_version).unwrap_or_default(),
            detail: if !alive && inner.ready && inner.failure.is_empty() {
                "核心已退出".into()
            } else {
                inner.failure.clone()
            },
        }
    }

    /// All callers join the same startup/readiness sequence and obtain one
    /// immutable port, token and generation. A stop fences even an install in flight.
    pub fn ensure_started(&self) -> Result<GuestTarget, String> {
        let (observed_generation, observed_starting) = {
            let inner = self.inner.lock().expect("runtime lock");
            (inner.generation, inner.starting)
        };
        let _single = self.startup.lock().expect("runtime startup lock");
        let requested = requested_runtime_manifest(&self.app).or_else(|| read_manifest(&self.app).ok());
        let generation = {
            let mut inner = self.inner.lock().expect("runtime lock");
            let alive = inner.child.as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(None)));
            let same_image = requested.as_ref().is_none_or(|expected| {
                inner.version == expected.runtime_version
                    && inner.image_digest == expected.rootfs_sha256.trim().to_ascii_lowercase()
            });
            if alive && inner.ready && same_image {
                return Ok(inner.target());
            }
            if !inner.failure.is_empty() && (observed_starting || inner.generation != observed_generation) {
                return Err(inner.failure.clone());
            }
            if observed_starting && inner.generation != observed_generation && inner.child.is_none() {
                return Err("核心启动已取消".to_owned());
            }
            inner.stop();
            inner.starting = true;
            inner.generation
        };
        let result = self.start_guest(generation);
        if let Err(error) = &result {
            let mut inner = self.inner.lock().expect("runtime lock");
            if inner.generation == generation {
                inner.stop();
                inner.failure = error.clone();
                emit_progress(&self.app, "failed", 0, 0, error.clone());
            }
        }
        result
    }

    fn start_guest(&self, generation: u64) -> Result<GuestTarget, String> {
        // Android's ARM native bridge can load the UI binary on x86, but PRoot's
        // guest syscall tracing is not supported through that translation layer.
        // Keep the mobile remote client usable and fail local startup explicitly.
        if let Some(expected) = requested_runtime_manifest(&self.app) {
            let primary_abi = std::process::Command::new("/system/bin/getprop")
                .arg("ro.product.cpu.abi").output().ok()
                .filter(|output| output.status.success())
                .and_then(|output| String::from_utf8(output.stdout).ok()).unwrap_or_default();
            if expected.abi == "aarch64" && matches!(primary_abi.trim(), "x86_64" | "x86") {
                return Err("本机核心需要 ARM64 实机；当前 x86 Android 兼容层不支持 PRoot 系统调用。仍可连接电脑使用 Sunday。".to_owned());
            }
        }
        let (manifest, rootfs) = install(&self.app, || {
            self.inner.lock().expect("runtime lock").generation == generation
        })?;
        {
            let inner = self.inner.lock().expect("runtime lock");
            if inner.generation != generation {
                return Err("核心启动已取消".to_owned());
            }
            emit_progress(&self.app, "starting", 0, 0, "正在启动 Linux 运行时…");
        }
        let port = pick_port()?;
        let token = random_token()?;
        let native = native_lib_dir(&self.app);
        let tmp = self.app.path().app_cache_dir().unwrap_or_else(|_| data_dir(&self.app)).join("proot-tmp");
        std::fs::create_dir_all(&tmp).map_err(|error| format!("cannot create {}: {error}", tmp.display()))?;
        // proot writes its fake-hardlink records here; a stale directory from a killed
        // run makes the next start resolve deleted inodes.
        let l2s = rootfs.join("root/.l2s");

        // proot's DT_NEEDED asks for `libtalloc.so.2`, and Gradle only packages
        // `*.so` into an APK. A copy under the name the binary asks for, in a
        // directory on LD_LIBRARY_PATH, is the loader's own mechanism for this and
        // avoids patching a maintained third-party binary.
        let shim = self
            .app
            .path()
            .app_cache_dir()
            .unwrap_or_else(|_| std::env::temp_dir())
            .join("proot-libs");
        if manifest.launch.env.values().any(|value| value.contains("{SHIM}")) {
            runtime_shim::prepare(&native, &shim, &random_token()?[..12])
                .map_err(|error| format!("无法准备 PRoot 运行库 libtalloc.so.2：{error}"))?;
        }
        std::fs::create_dir_all(&l2s).ok();

        // User data lives beside the runtime, never inside it: replacing the rootfs on
        // an upgrade must not take the database, config and workspace with it.
        let userdata = path_of(&self.app).join("userdata");
        std::fs::create_dir_all(&userdata).ok();
        let userdata = userdata.to_string_lossy().to_string();

        let mut argv: Vec<String> = manifest
            .launch
            .argv
            .iter()
            .map(|item| {
                item.replace("{USERDATA}", &userdata)
                    .replace("{NATIVE_LIB_DIR}", &native.to_string_lossy())
                    .replace("{ROOTFS}", &rootfs.to_string_lossy())
                    .replace("{TMP}", &tmp.to_string_lossy())
                    .replace("{PORT}", &port.to_string())
            })
            .filter(|item| !item.is_empty())
            .collect();

        // The guest environment gets the token here rather than in the manifest: the
        // manifest ships inside the APK and would otherwise carry a constant secret.
        if let Some(at) = argv.iter().position(|item| item == "{GUEST_ENV}") {
            argv.splice(
                at..=at,
                [
                    "LAMTOOLS_CORE_API_TOKEN=".to_owned() + &token,
                    "TZ=Asia/Shanghai".to_owned(),
                    // 说明：(Core 靠这个标记决定要不要把设备控制工具交给模型；
                    // 桌面与远程模式没有这个变量，就不会出现一个点了没反应的按钮)。
                    "SUNDAY_HOST_PLATFORM=android".to_owned(),
                ],
            );
        }

        let mut command = std::process::Command::new(&argv[0]);
        command.args(&argv[1..]);
        command.env_clear();
        for (key, value) in &manifest.launch.env {
            command.env(
                key,
                value
                    .replace("{NATIVE_LIB_DIR}", &native.to_string_lossy())
                    .replace("{ROOTFS}", &rootfs.to_string_lossy())
                    .replace("{TMP}", &tmp.to_string_lossy())
                    .replace("{SHIM}", &shim.to_string_lossy()),
            );
        }
        // proot's own stderr is the only place a guest-side import error appears in a
        // release build (stdout is the core's log), so it goes to a file the UI can show.
        let log_path = path_of(&self.app).join("guest.log");
        let log = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)
            .map_err(|error| format!("cannot open {}: {error}", log_path.display()))?;
        let log_err = log.try_clone().map_err(|error| error.to_string())?;

        println!("[sunday] starting guest on port {port} rootfs={}", rootfs.display());
        let child = command
            .stdin(Stdio::null())
            .stdout(Stdio::from(log))
            .stderr(Stdio::from(log_err))
            .spawn()
            .map_err(|error| format!("cannot start proot: {error}"))?;

        {
            let mut inner = self.inner.lock().expect("runtime lock");
            if inner.generation != generation {
                let mut child = child;
                let _ = child.kill();
                let _ = child.wait();
                return Err("核心启动已取消".to_owned());
            }
            inner.child = Some(child);
            inner.port = port;
            inner.token = token.clone();
            inner.version = manifest.runtime_version.clone();
            inner.core_version = manifest.core_version.clone();
            inner.python_version = manifest.python_version.clone();
            inner.image_digest = manifest.rootfs_sha256.clone();
            emit_progress(&self.app, "waiting", 0, 0, "等待核心应答…");
        }
        self.await_readiness(generation, port, &token)
    }

    fn await_readiness(&self, generation: u64, port: u16, token: &str) -> Result<GuestTarget, String> {
        let client = blocking_client();
        let started = std::time::Instant::now();
        let mut last_report = started;
        let mut last_error = String::new();
        let deadline = started + std::time::Duration::from_secs(180);
        while std::time::Instant::now() < deadline {
            {
                let mut inner = self.inner.lock().expect("runtime lock");
                if inner.generation != generation {
                    return Err("核心启动已取消".to_owned());
                }
                let alive = inner.child.as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(None)));
                if !alive {
                    return Err(format!("核心已退出 {}", read_log_tail(&self.app, 1)));
                }
                if last_report.elapsed() >= std::time::Duration::from_secs(3) {
                    last_report = std::time::Instant::now();
                    emit_progress(&self.app, "waiting", 0, 0, format!("等待核心应答… 已等待 {}s", started.elapsed().as_secs()));
                }
            }
            let remaining = deadline.saturating_duration_since(std::time::Instant::now());
            if remaining.is_zero() {
                break;
            }
            match client.get(format!("http://127.0.0.1:{port}/api/core/projects"))
                .bearer_auth(token)
                .timeout(remaining.min(std::time::Duration::from_secs(4)))
                .send()
            {
                Ok(response) if response.status().is_success() => {
                    let mut inner = self.inner.lock().expect("runtime lock");
                    if inner.generation != generation {
                        return Err("核心启动已取消".to_owned());
                    }
                    inner.ready = true;
                    inner.starting = false;
                    emit_progress(&self.app, "ready", 1, 1, "核心已就绪");
                    let _ = self.app.emit("runtime-status", serde_json::json!({ "ready": true, "port": port }));
                    return Ok(inner.target());
                }
                Ok(response) => last_error = format!("core answered {}", response.status()),
                Err(error) => last_error = error.to_string(),
            }
            std::thread::sleep(std::time::Duration::from_millis(300));
        }
        Err(format!("核心未就绪：{last_error}"))
    }

    pub fn stop(&self, clear_link: impl FnOnce()) {
        let mut inner = self.inner.lock().expect("runtime lock");
        inner.stop();
        clear_link();
    }
}

fn pick_port() -> Result<u16, String> {
    // Ask the OS for a free port, then hand the number to the guest. Binding and
    // closing leaves a small race, but the alternative — a fixed port — collides with
    // whatever else the device runs and cannot be retried.
    let listener = std::net::TcpListener::bind("127.0.0.1:0")
        .map_err(|error| format!("cannot reserve a loopback port: {error}"))?;
    let port = listener
        .local_addr()
        .map_err(|error| format!("cannot read the reserved port: {error}"))?
        .port();
    drop(listener);
    Ok(port)
}

fn random_token() -> Result<String, String> {
    let mut random = std::fs::File::open("/dev/urandom")
        .map_err(|error| format!("系统随机源不可用：{error}"))?;
    let mut bytes = [0u8; 32];
    random.read_exact(&mut bytes).map_err(|error| format!("系统随机源不可用：{error}"))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

pub fn read_log_tail(app: &AppHandle, lines: usize) -> String {
    let path = path_of(app).join("guest.log");
    let Ok(text) = std::fs::read_to_string(&path) else {
        return String::new();
    };
    let all: Vec<&str> = text.lines().collect();
    let start = all.len().saturating_sub(lines);
    all[start..].join("\n")
}

/// A blocking HTTP client with no TLS: the only peer is the guest on loopback.
fn blocking_client() -> reqwest::blocking::Client {
    reqwest::blocking::Client::builder()
        .timeout(std::time::Duration::from_secs(30))
        .build()
        .unwrap_or_else(|_| reqwest::blocking::Client::new())
}

/// Where a project's files live in the guest. The UI asks for guest paths, so this
/// stays a single constant rather than a per-call calculation.
pub const GUEST_WORK_ROOT: &str = "/root/.sunday/work";

pub fn is_installed(app: &AppHandle) -> bool {
    installed_version(app).is_some()
}
