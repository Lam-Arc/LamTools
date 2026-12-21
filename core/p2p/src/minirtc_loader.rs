//! Exact, packaged MiniRTC module for the single remote desktop backend.
//!
//! user:“先全部复刻对齐，不要再靠猜了”+(只接受已核验的同一 MiniRTC 构建，不从 PATH、
//! 环境变量、网页或对端信令查找 SDK)。库就绪不代表媒体授权或画面已显示。

use crate::minirtc_session::{DirectError, ManagedSymbols, SessionApi, SessionSymbols};
use sha2::{Digest, Sha256};
use std::{
    ffi::{c_void, CStr},
    fs::{File, OpenOptions},
    io::{self, Read},
    num::NonZeroUsize,
    path::{Path, PathBuf},
    sync::Arc,
};

#[cfg(target_os = "windows")]
const NAME: &str = "sunday_minirtc_bridge.dll";
#[cfg(target_os = "windows")]
const LENGTH: u64 = 30_043_136;
#[cfg(target_os = "windows")]
const SHA256: &str = "0fbc992783ef9e74f5f49fd0c45e794f8e2e9c6c763a45a7e110e3b6aac1cdee";

#[cfg(target_os = "android")]
const NAME: &str = "libsunday_minirtc_bridge.so";
#[cfg(target_os = "android")]
const LENGTH: u64 = 38_369_080;
#[cfg(target_os = "android")]
const SHA256: &str = "e76c4d45251d5e54a72853bfb5a3821aa276e68f4e235e57bd94286694d67f27";

#[derive(Debug)]
pub enum LoadError {
    NotPackaged,
    InvalidLocation,
    UnexpectedImage,
    Read(io::ErrorKind),
    LoadFailed,
    AndroidInitializationFailed,
    MissingExport(&'static str),
    Incompatible(DirectError),
}

impl std::fmt::Display for LoadError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let description = match self {
            Self::NotPackaged => "native media SDK not packaged",
            Self::InvalidLocation => "native media SDK is outside the application library root",
            Self::UnexpectedImage => "native media SDK does not match the expected bytes",
            Self::Read(_) => "cannot read the native media SDK",
            Self::LoadFailed => "cannot load the native media SDK",
            Self::AndroidInitializationFailed => "cannot initialize native media in this Android process",
            Self::MissingExport(_) => "native media SDK export is missing",
            Self::Incompatible(_) => "native media SDK ABI or source differs",
        };
        f.write_str(description)
    }
}

impl std::error::Error for LoadError {}

fn read_error(error: io::Error) -> LoadError {
    if error.kind() == io::ErrorKind::NotFound {
        LoadError::NotPackaged
    } else {
        LoadError::Read(error.kind())
    }
}

#[cfg(target_os = "windows")]
#[derive(Clone, Copy)]
pub enum WindowsMediaImage { Sdk, SurfaceProvider, TextureConverter }

struct ImagePin { name: &'static str, len: u64, sha256: &'static str }

// Same library location and renderer. Select the qualified external-ICE
// image only when building a deliberately staged developer candidate.
const MANAGED_BUILD: bool = match option_env!("SUNDAY_BUILD_MANAGED_RTC_SDK") {
    Some(value) => matches!(value.as_bytes(), [b'1']),
    None => false,
};

const SDK_IMAGE: ImagePin = if MANAGED_BUILD {
    ImagePin { name: NAME, len: MANAGED_LENGTH, sha256: MANAGED_SHA256 }
} else { ImagePin { name: NAME, len: LENGTH, sha256: SHA256 } };

#[cfg(target_os = "windows")]
const MANAGED_LENGTH: u64 = 30_054_400;
#[cfg(target_os = "windows")]
const MANAGED_SHA256: &str = "ef201a180e78800d4fd20f275787e805e3e900e0f8f36682376714cbcb5ef8d1";

#[cfg(target_os = "android")]
const MANAGED_LENGTH: u64 = 38_396_784;
#[cfg(target_os = "android")]
const MANAGED_SHA256: &str = "4c3bcca2fe971de77aae14b2ddcd80be8f9f752c080dcb0a1d953fe995e653b7";

#[cfg(target_os = "windows")]
impl WindowsMediaImage {
    fn pin(self) -> ImagePin {
        match self {
            Self::Sdk => SDK_IMAGE,
            Self::SurfaceProvider => ImagePin {
                name: "sunday_dxgi_surface_dev.dll", len: 155_136,
                sha256: "afe012794f1dcaffd2b7a45c5ad04d9555b53bc1287ecc687ee5017657885e98",
            },
            Self::TextureConverter => ImagePin {
                name: "sunday_minirtc_texture_dev.dll", len: 139_264,
                sha256: "078767fef2201fe41fa7d4863b00b26ec7334d7d751fb5616349d48b3f946e17",
            },
        }
    }
}

pub struct ExactModule {
    handle: NonZeroUsize,
    // Windows opens with read-only sharing; pin these bytes against replacement
    // for the entire lifetime of functions resolved from this image. Android's
    // root is owned by PackageManager, outside the app's writable directories.
    _verified_image: File,
    _verified_dependencies: Vec<File>,
}

impl ExactModule {
    /// Loads only the verified SDK installed next to the currently running
    /// Sunday broker, not in CWD or any directory supplied by the peer.
    #[cfg(target_os = "windows")]
    pub fn beside_broker() -> Result<Arc<Self>, LoadError> {
        Self::packaged_windows(WindowsMediaImage::Sdk)
    }

    // Names and fingerprints are closed over this enum, never CLI/external.
    #[cfg(target_os = "windows")]
    pub fn packaged_windows(image: WindowsMediaImage) -> Result<Arc<Self>, LoadError> {
        let broker = std::env::current_exe().map_err(read_error)?;
        let canonical = broker.canonicalize().map_err(read_error)?;
        let root = canonical.parent().ok_or(LoadError::InvalidLocation)?;
        Self::from_root(root, image.pin())
    }

    /// Fixed release receipt only; the peer cannot choose a DLL or manifest.
    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    pub fn packaged_crossdesk_host() -> Result<Arc<Self>, LoadError> {
        // DLL:length:sha;@wgc_plugin.dll:length:sha. @ is only for original WGC
        // next to the EXE. The remaining dependencies live in a closed bundle.
        const MANIFEST: Option<&str> = option_env!("SUNDAY_CROSSDESK_RUNTIME_MANIFEST");
        const MAIN: &str = "sunday_crossdesk_host.dll";
        const WGC: &str = "@wgc_plugin.dll";
        let manifest = MANIFEST.ok_or(LoadError::NotPackaged)?;
        let current = std::env::current_exe().map_err(read_error)?.canonicalize().map_err(read_error)?;
        let root = current.parent().ok_or(LoadError::InvalidLocation)?;
        let folder = root.join("crossdesk-runtime");
        if folder.symlink_metadata().map_err(read_error)?.file_type().is_symlink()
            || folder.canonicalize().map_err(read_error)? != folder {
            return Err(LoadError::InvalidLocation);
        }
        let mut observed = std::collections::BTreeSet::new();
        let mut main = None;
        let mut verified = Vec::new();
        for entry in manifest.split(';').filter(|s| !s.is_empty()) {
            let mut parts = entry.split(':');
            let name = parts.next().ok_or(LoadError::UnexpectedImage)?;
            let len: u64 = parts.next().and_then(|x| x.parse().ok())
                .filter(|len: &u64| *len > 0).ok_or(LoadError::UnexpectedImage)?;
            let sha256 = parts.next().ok_or(LoadError::UnexpectedImage)?;
            let basename = name.strip_prefix('@').unwrap_or(name);
            if parts.next().is_some() || observed.len() >= 48 ||
               !observed.insert(name) || name.len() > 128 ||
               (name.starts_with('@') && name != WGC) ||
               basename.starts_with('.') || !basename.ends_with(".dll") ||
               !basename.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-.".contains(&b)) ||
               sha256.len() != 64 || !sha256.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            {
                return Err(LoadError::UnexpectedImage);
            }
            let base = if name == WGC { root } else { folder.as_path() };
            let path = checked_image(base, basename)?;
            let file = open_exact(&path, ImagePin { name: basename, len, sha256 })?;
            if name == MAIN { main = Some((path, file)); } else { verified.push(file); }
        }
        if !observed.contains(WGC) { return Err(LoadError::UnexpectedImage); }
        for entry in std::fs::read_dir(&folder).map_err(read_error)? {
            let name = entry.map_err(read_error)?.file_name();
            let name = name.to_str().ok_or(LoadError::InvalidLocation)?.to_ascii_lowercase();
            if name.ends_with(".dll") && !observed.contains(name.as_str()) {
                return Err(LoadError::UnexpectedImage);
            }
        }
        let (path, file) = main.ok_or(LoadError::NotPackaged)?;
        let handle = platform::open_packaged_with_locked_dependencies(&path)?;
        let module = Self { handle, _verified_image: file, _verified_dependencies: verified };
        if !platform::is_exact_loaded_image(module.handle, &path) {
            return Err(LoadError::LoadFailed);
        }
        Ok(Arc::new(module))
    }

    /// # Safety
    /// The root must come directly from this process's
    /// Android ApplicationInfo.nativeLibraryDir; no caller/IPC/env path
    /// or app-writable directory is allowed.
    #[cfg(target_os = "android")]
    pub unsafe fn from_package_manager_root(root: &Path) -> Result<Arc<Self>, LoadError> {
        Self::from_root(root, SDK_IMAGE)
    }

    fn from_root(root: &Path, image: ImagePin) -> Result<Arc<Self>, LoadError> {
        let path = checked_image(root, image.name)?;
        let verified_image = open_exact(&path, image)?;
        let handle = platform::open(&path)?;

        let module = Self { handle, _verified_image: verified_image, _verified_dependencies: Vec::new() };
        if !platform::is_exact_loaded_image(module.handle, &path) {
            return Err(LoadError::LoadFailed);
        }
        Ok(Arc::new(module))
    }

    // user:“做，把新包交付给我”+(对齐 Android 宿主编译使用的 Surface ABI，保留原版 APK 后端选择)
    #[cfg(target_os = "android")]
    pub fn bind_session(self: &Arc<Self>) -> Result<Arc<SessionApi>, LoadError> {
        self.bind_session_impl(false)
    }

    #[cfg(target_os = "windows")]
    pub fn bind_session(self: &Arc<Self>) -> Result<Arc<SessionApi>, LoadError> {
        self.bind_session_impl()
    }

    /// # Safety
    /// This must be the same live process JVM from the Activity's real JNIEnv,
    /// never a value from the webview, a peer or a request parameter.
    #[cfg(target_os = "android")]
    pub unsafe fn bind_android_session(
        self: &Arc<Self>, vm: std::ptr::NonNull<c_void>,
    ) -> Result<Arc<SessionApi>, LoadError> {
        let api = self.bind_session_impl(true)?;
        let setup: unsafe extern "C" fn(*mut c_void) -> i32 =
            unsafe { self.symbol(c"sunday_rtc_set_android_java_vm_v1") }
                .ok_or(LoadError::MissingExport("Android SDK VM bootstrap"))?;
        if unsafe { setup(vm.as_ptr()) } != 0 {
            return Err(LoadError::AndroidInitializationFailed);
        }
        Ok(api)
    }

    fn bind_session_impl(
        self: &Arc<Self>, #[cfg(target_os = "android")] require_android_surface: bool,
    ) -> Result<Arc<SessionApi>, LoadError> {
        macro_rules! symbol {
            ($name:literal) => {{
                let name = CStr::from_bytes_with_nul(concat!($name, "\0").as_bytes())
                    .expect("static native symbol");
                // Each pointer's type is inferred from the one C v1 header.
                unsafe { self.symbol(name) }.ok_or(LoadError::MissingExport($name))?
            }};
        }
        let symbols = SessionSymbols {
            abi_version: symbol!("sunday_rtc_abi_version"),
            source_commit: symbol!("sunday_rtc_source_commit"),
            create: symbol!("sunday_rtc_direct_create"),
            start: symbol!("sunday_rtc_direct_start"),
            signal: symbol!("sunday_rtc_direct_signal"),
            clock_us: symbol!("sunday_rtc_clock_us"),
            send_nv12: symbol!("sunday_rtc_send_nv12"),
            sender_ready: symbol!("sunday_rtc_sender_ready"),
            borrow_peer: symbol!("sunday_rtc_borrow_peer"),
            close: symbol!("sunday_rtc_close"),
            retain_picture: symbol!("sunday_rtc_picture_retain"),
            release_picture: symbol!("sunday_rtc_picture_release"),
            copy_nv12: symbol!("sunday_rtc_picture_copy_nv12"),
            render_android: symbol!("sunday_rtc_picture_render_android"),
        };
        // Both the session and any retained decoder picture keep this EXACT
        // selected module alive, and never perform their own library search.
        #[cfg(target_os = "android")]
        let qualification = {
            use crate::minirtc_render::{AndroidRenderQualification, AndroidSoftwareSurface};
            let software = match unsafe { (
                self.symbol(c"sunday_rtc_picture_android_output_kind_v1"),
                self.symbol(c"sunday_rtc_picture_post_android_nv12_v1"),
            ) } {
                (Some(kind), Some(post_nv12)) => Some(AndroidSoftwareSurface { kind, post_nv12 }),
                (None, None) if !require_android_surface => None,
                _ => return Err(LoadError::MissingExport("complete Android software Surface ABI")),
            };
            match unsafe { (
                self.symbol(c"sunday_rtc_picture_render_android_qualified"),
                self.symbol(c"sunday_rtc_picture_take_android_rendered"),
            ) } {
                (Some(submit), Some(take)) => Some(AndroidRenderQualification { submit, take, software }),
                (None, None) if !require_android_surface && software.is_none() => None,
                _ => return Err(LoadError::MissingExport("complete Android presentation ABI")),
            }
        };
        #[cfg(target_os = "windows")]
        let qualification = None;
        let managed = match unsafe { (
            self.symbol(c"sunday_rtc_managed_ice_abi_v1"),
            self.symbol(c"sunday_rtc_managed_ice_create_v1"),
            self.symbol(c"sunday_rtc_managed_ice_start_v1"),
            self.symbol(c"sunday_rtc_managed_ice_signal_v1"),
        ) } {
            (Some(abi), Some(create), Some(start), Some(signal)) =>
                Some(ManagedSymbols { abi, create, start, signal }),
            (None, None, None, None)
                if !MANAGED_BUILD => None,
            _ => return Err(LoadError::MissingExport("complete managed RTC ICE ABI")),
        };
        unsafe { SessionApi::verify_optional(symbols, self.clone(), qualification, managed) }
            .map_err(LoadError::Incompatible)
    }

    /// # Safety
    /// A caller must use the exact foreign signature and retain this module
    /// for the lifetime of the pointer, including every in-flight callback.
    pub unsafe fn symbol<T: Copy>(&self, name: &CStr) -> Option<T> {
        if std::mem::size_of::<T>() != std::mem::size_of::<*mut c_void>() {
            return None;
        }
        let pointer = platform::symbol(self.handle, name);
        if pointer.is_null() {
            return None;
        }
        Some(unsafe { std::mem::transmute_copy(&pointer) })
    }
}

impl Drop for ExactModule {
    fn drop(&mut self) {
        platform::close(self.handle);
    }
}

fn checked_image(root: &Path, name: &str) -> Result<PathBuf, LoadError> {
    if !root.is_absolute() {
        return Err(LoadError::InvalidLocation);
    }
    let root = root.canonicalize().map_err(read_error)?;
    let image = root.join(name);
    // Don't follow a symlink out of the packaged library directory or load a
    // directory/FIFO/etc. The protected caller supplies the real library root.
    let metadata = image.symlink_metadata().map_err(read_error)?;
    if !metadata.is_file() || image.canonicalize().map_err(read_error)? != image {
        return Err(LoadError::InvalidLocation);
    }
    Ok(image)
}

fn open_exact(path: &Path, image: ImagePin) -> Result<File, LoadError> {
    let mut options = OpenOptions::new();
    options.read(true);
    #[cfg(target_os = "windows")]
    std::os::windows::fs::OpenOptionsExt::share_mode(&mut options, 1); // FILE_SHARE_READ only
    let mut file = options.open(path).map_err(read_error)?;
    let metadata = file.metadata().map_err(read_error)?;
    if !metadata.is_file() || metadata.len() != image.len {
        return Err(LoadError::UnexpectedImage);
    }
    let mut digest = Sha256::new();
    let mut buffer = [0u8; 64 * 1024];
    let mut read = 0;
    loop {
        let count = file.read(&mut buffer).map_err(read_error)?;
        if count == 0 {
            break;
        }
        read += count as u64;
        if read > image.len {
            return Err(LoadError::UnexpectedImage);
        }
        digest.update(&buffer[..count]);
    }
    let output = digest.finalize();
    let mut hex = [0u8; 64];
    const HEX_CHARS: &[u8; 16] = b"0123456789abcdef";
    for (i, byte) in output.iter().copied().enumerate() {
        hex[i * 2] = HEX_CHARS[(byte >> 4) as usize];
        hex[i * 2 + 1] = HEX_CHARS[(byte & 15) as usize];
    }
    if read != image.len || hex.as_slice() != image.sha256.as_bytes() {
        return Err(LoadError::UnexpectedImage);
    }
    Ok(file)
}

#[cfg(target_os = "windows")]
mod platform {
    use super::*;
    use std::os::windows::ffi::{OsStrExt, OsStringExt};

    const LOAD_LIBRARY_SEARCH_SYSTEM32: u32 = 0x800;
    #[link(name = "kernel32")]
    extern "system" {
        fn LoadLibraryExW(filename: *const u16, reserved: *mut c_void, flags: u32) -> *mut c_void;
        fn GetModuleFileNameW(module: *mut c_void, filename: *mut u16, len: u32) -> u32;
        fn GetProcAddress(module: *mut c_void, name: *const std::ffi::c_char) -> *mut c_void;
        fn FreeLibrary(module: *mut c_void) -> i32;
    }

    pub(super) fn open(path: &Path) -> Result<NonZeroUsize, LoadError> {
        let name: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
        let module = unsafe {
            LoadLibraryExW(
                name.as_ptr(),
                std::ptr::null_mut(),
                LOAD_LIBRARY_SEARCH_SYSTEM32,
            )
        };
        NonZeroUsize::new(module as usize).ok_or(LoadError::LoadFailed)
    }

    #[cfg(target_arch = "x86_64")]
    pub(super) fn open_packaged_with_locked_dependencies(path: &Path) -> Result<NonZeroUsize, LoadError> {
        const LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR: u32 = 0x100;
        let name: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
        let module = unsafe {
            LoadLibraryExW(name.as_ptr(), std::ptr::null_mut(),
                           LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR)
        };
        NonZeroUsize::new(module as usize).ok_or(LoadError::LoadFailed)
    }

    pub(super) fn is_exact_loaded_image(module: NonZeroUsize, expected: &Path) -> bool {
        let mut buffer = vec![0u16; 32_768];
        let length = unsafe {
            GetModuleFileNameW(module.get() as *mut c_void, buffer.as_mut_ptr(), buffer.len() as u32)
        } as usize;
        if length == 0 || length >= buffer.len() {
            return false;
        }
        let reported = PathBuf::from(std::ffi::OsString::from_wide(&buffer[..length]));
        reported.canonicalize().is_ok_and(|path| path == expected)
    }

    pub(super) fn symbol(module: NonZeroUsize, name: &CStr) -> *mut c_void {
        unsafe { GetProcAddress(module.get() as *mut c_void, name.as_ptr()) }
    }

    pub(super) fn close(module: NonZeroUsize) {
        unsafe { FreeLibrary(module.get() as *mut c_void) };
    }
}

#[cfg(target_os = "android")]
mod platform {
    use super::*;
    use std::ffi::{c_char, CString};
    use std::os::unix::ffi::OsStrExt;

    #[repr(C)]
    struct DlInfo {
        filename: *const c_char,
        base: *mut c_void,
        sname: *const c_char,
        saddr: *mut c_void,
    }

    #[link(name = "dl")]
    extern "C" {
        fn dlopen(path: *const c_char, flags: i32) -> *mut c_void;
        fn dlsym(handle: *mut c_void, name: *const c_char) -> *mut c_void;
        fn dladdr(pointer: *const c_void, info: *mut DlInfo) -> i32;
        fn dlclose(handle: *mut c_void) -> i32;
    }

    pub(super) fn open(path: &Path) -> Result<NonZeroUsize, LoadError> {
        let name = CString::new(path.as_os_str().as_bytes()).map_err(|_| LoadError::InvalidLocation)?;
        // RTLD_NOW | RTLD_LOCAL: resolve now inside the caller's app namespace,
        // don't export a shadow SDK globally or search any additional path.
        let module = unsafe { dlopen(name.as_ptr(), 2) };
        NonZeroUsize::new(module as usize).ok_or(LoadError::LoadFailed)
    }

    pub(super) fn is_exact_loaded_image(module: NonZeroUsize, expected: &Path) -> bool {
        let pointer = symbol(module, c"sunday_rtc_abi_version");
        if pointer.is_null() { return false; }
        let mut info = DlInfo {
            filename: std::ptr::null(),
            base: std::ptr::null_mut(),
            sname: std::ptr::null(),
            saddr: std::ptr::null_mut(),
        };
        if unsafe { dladdr(pointer, &mut info) } == 0 || info.filename.is_null() {
            return false;
        }
        let filename = unsafe { CStr::from_ptr(info.filename) }.to_bytes();
        let path = Path::new(std::ffi::OsStr::from_bytes(filename));
        path.canonicalize().is_ok_and(|path| path == expected)
    }

    pub(super) fn symbol(module: NonZeroUsize, name: &CStr) -> *mut c_void {
        unsafe { dlsym(module.get() as *mut c_void, name.as_ptr()) }
    }

    pub(super) fn close(module: NonZeroUsize) {
        unsafe { dlclose(module.get() as *mut c_void) };
    }
}

#[cfg(all(test, target_os = "windows"))]
mod tests {
    use super::*;

    #[test]
    fn relative_library_root_cannot_be_selected() {
        assert!(matches!(checked_image(Path::new("."), NAME), Err(LoadError::InvalidLocation)));
    }

    #[test]
    fn checked_loader_accepts_the_exact_packaged_module_only() {
        // The harness copies itself next to the exact candidate or altered
        // fixture and never starts Sunday, capture, or a network endpoint.
        let Some(expected) = std::env::var_os("SUNDAY_RTC_LOADER_TEST_OUTCOME") else { return };
        match (expected.to_str(), ExactModule::beside_broker()) {
            (Some("exact"), Ok(module)) => {
                let session = module.bind_session().expect("verified SDK session ABI");
                let version: unsafe extern "C" fn() -> u32 =
                    unsafe { module.symbol(c"sunday_minirtc_capture_abi") }
                        .expect("verified SDK capture ABI");
                assert_eq!(unsafe { version() }, 1);
                drop(session);
            }
            (Some("absent"), Err(LoadError::NotPackaged))
            | (Some("mutated"), Err(LoadError::UnexpectedImage)) => (),
            (Some(value), Err(err)) => panic!("loader outcome {value}: {err:?}"),
            _ => panic!("unexpected native SDK load outcome"),
        }
    }
}
