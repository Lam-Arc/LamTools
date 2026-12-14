//! One thread-bound Windows surface source for an already paired MiniRTC sender.
use std::{
    cell::{Cell, RefCell},
    ffi::{c_char, c_void, CStr, CString},
    mem::size_of,
    panic::{catch_unwind, AssertUnwindSafe},
    ptr::{self, NonNull},
    rc::Rc,
    sync::Arc,
};
use sunday_p2p::{
    minirtc_loader::{ExactModule, WindowsMediaImage},
    minirtc_session::{DirectError, DirectEvent, DirectSession},
};

#[repr(C)]
struct NativeCapture {
    _private: [u8; 0],
}

#[repr(C)]
struct RawMonitor {
    name: *const u16,
    left: i32,
    top: i32,
    width: u32,
    height: u32,
}

#[repr(C)]
#[derive(Clone, Copy)]
pub(super) struct SurfaceSymbols {
    pub(super) abi: Option<unsafe extern "C" fn() -> i32>,
    pub(super) open:
        Option<unsafe extern "C" fn(*const u16, i32, i32, u32, u32, *mut i32) -> *mut c_void>,
    pub(super) read: Option<unsafe extern "C" fn(*mut c_void, u32, *mut *mut c_void) -> i32>,
    pub(super) close: Option<unsafe extern "C" fn(*mut c_void)>,
}
impl SurfaceSymbols {
    const NONE: Self = Self {
        abi: None,
        open: None,
        read: None,
        close: None,
    };
    fn complete(self) -> bool {
        self.abi.is_some() && self.open.is_some() && self.read.is_some() && self.close.is_some()
    }
}

#[repr(C)]
struct RawConfig {
    size: usize,
    monitor: RawMonitor,
    dxgi: SurfaceSymbols,
    wgc: SurfaceSymbols,
    owner: *mut c_void,
    authorized: unsafe extern "C" fn(*mut c_void, *const RawMonitor) -> i32,
    submit: unsafe extern "C" fn(*mut c_void, *mut c_void) -> i32,
    retire: unsafe extern "C" fn(*mut c_void) -> i32,
}

#[derive(Clone, Copy)]
struct CaptureSymbols {
    abi: unsafe extern "C" fn() -> u32,
    open: unsafe extern "C" fn(*const RawConfig, *mut i32) -> *mut NativeCapture,
    step: unsafe extern "C" fn(*mut NativeCapture, u32) -> i32,
    stop: unsafe extern "C" fn(*mut NativeCapture) -> i32,
    close: unsafe extern "C" fn(*mut NativeCapture) -> i32,
}

type KeepAlive = Arc<dyn Send + Sync>;
pub(super) struct CaptureApi {
    capture: CaptureSymbols,
    dxgi: SurfaceSymbols,
    wgc: SurfaceSymbols,
    _capture_module: KeepAlive,
    _surface_module: KeepAlive,
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub(super) enum CaptureError {
    MissingSymbol(&'static str),
    ModuleUnavailable(&'static str),
    AbiMismatch,
    InvalidMonitor,
    InvalidRemote,
    Authorization,
    Direct(DirectError),
    Native(i32),
    InvalidWait,
    Closed,
}

fn lookup<T: Copy>(
    module: &ExactModule,
    name: &'static CStr,
    label: &'static str,
) -> Result<T, CaptureError> {
    // Each caller pairs a checked image's exact export with its C declaration.
    unsafe { module.symbol(name) }.ok_or(CaptureError::MissingSymbol(label))
}

impl CaptureApi {
    /// Bind the already verified bridge. This does not load any DLL. The
    /// exact bridge contains the capture orchestrator, not the provider
    /// symbols or the separate native texture converter.
    /// # Safety
    /// Provider functions must come from the supplied vetted, pinned owner
    /// module (or an isolated fixture that owns every output). Keep WGC
    /// disabled if the live grant cannot independently detect secure/closed
    /// display state: WGC surface ABI v1 has no such event channel.
    pub(super) unsafe fn bind(
        module: &Arc<ExactModule>,
        surface_module: KeepAlive,
        dxgi: SurfaceSymbols,
        wgc: Option<SurfaceSymbols>,
    ) -> Result<Arc<Self>, CaptureError> {
        let capture = CaptureSymbols {
            abi: lookup(module, c"sunday_minirtc_capture_abi", "capture_abi")?,
            open: lookup(module, c"sunday_minirtc_capture_open", "capture_open")?,
            step: lookup(module, c"sunday_minirtc_capture_step", "capture_step")?,
            stop: lookup(module, c"sunday_minirtc_capture_stop", "capture_stop")?,
            close: lookup(module, c"sunday_minirtc_capture_close", "capture_close")?,
        };
        unsafe {
            Self::verify(
                capture,
                Arc::clone(module) as KeepAlive,
                surface_module,
                dxgi,
                wgc,
            )
        }
    }

    unsafe fn verify(
        capture: CaptureSymbols,
        capture_module: KeepAlive,
        surface_module: KeepAlive,
        dxgi: SurfaceSymbols,
        wgc: Option<SurfaceSymbols>,
    ) -> Result<Arc<Self>, CaptureError> {
        let primary_abi = dxgi
            .abi
            .filter(|_| dxgi.complete())
            .ok_or(CaptureError::AbiMismatch)?;
        let wgc = match wgc {
            Some(api) if api.complete() => api,
            Some(_) => return Err(CaptureError::AbiMismatch),
            None => SurfaceSymbols::NONE,
        };
        if unsafe { (capture.abi)() } != 1
            || unsafe { primary_abi() } != 2
            || wgc.abi.is_some_and(|abi| unsafe { abi() != 1 })
        {
            return Err(CaptureError::AbiMismatch);
        }
        Ok(Arc::new(Self {
            capture,
            dxgi,
            wgc,
            _capture_module: capture_module,
            _surface_module: surface_module,
        }))
    }
}

/// Resolves both verified companion images, retaining the original SDK Arc
/// supplied by the current DirectSession owner. No module is chosen by UI,
/// remote input, PATH, current directory, or a provider's fallback decision.
/// # Safety
/// SDK is the exact Arc used to bind the active DirectSession. WGC may only be
/// enabled when the separately proven live gate can deny protected/closed
/// desktop state, which the current WGC surface ABI cannot itself report.
pub(super) unsafe fn bind_packaged(
    sdk: Arc<ExactModule>,
    allow_wgc: bool,
    width: u32,
    height: u32,
    fps: u32,
) -> Result<(Arc<CaptureApi>, NativeConverter), CaptureError> {
    let provider = ExactModule::packaged_windows(WindowsMediaImage::SurfaceProvider)
        .map_err(|_| CaptureError::ModuleUnavailable("SurfaceProvider"))?;
    let texture = ExactModule::packaged_windows(WindowsMediaImage::TextureConverter)
        .map_err(|_| CaptureError::ModuleUnavailable("TextureConverter"))?;
    let dxgi = SurfaceSymbols {
        abi: Some(lookup(
            &provider,
            c"sunday_dxgi_surface_abi",
            "dxgi_surface_abi",
        )?),
        open: Some(lookup(
            &provider,
            c"sunday_dxgi_open_surface",
            "dxgi_open_surface",
        )?),
        read: Some(lookup(
            &provider,
            c"sunday_dxgi_read_surface",
            "dxgi_read_surface",
        )?),
        close: Some(lookup(&provider, c"sunday_dxgi_close", "dxgi_close")?),
    };
    let wgc = if allow_wgc {
        Some(SurfaceSymbols {
            abi: Some(lookup(
                &provider,
                c"sunday_wgc_surface_abi",
                "wgc_surface_abi",
            )?),
            open: Some(lookup(
                &provider,
                c"sunday_wgc_open_surface",
                "wgc_open_surface",
            )?),
            read: Some(lookup(
                &provider,
                c"sunday_wgc_read_surface",
                "wgc_read_surface",
            )?),
            close: Some(lookup(
                &provider,
                c"sunday_wgc_close_surface",
                "wgc_close_surface",
            )?),
        })
    } else {
        None
    };
    let functions = TextureSymbols {
        abi: lookup(&texture, c"sunday_minirtc_texture_abi", "texture_abi")?,
        new: lookup(&texture, c"sunday_minirtc_texture_new", "texture_new")?,
        close: lookup(&texture, c"sunday_minirtc_texture_close", "texture_close")?,
        submit_bgra: lookup(
            &texture,
            c"sunday_minirtc_submit_bgra",
            "texture_submit_bgra",
        )?,
    };
    let api = unsafe { CaptureApi::bind(&sdk, provider, dxgi, wgc) }?;
    let converter = unsafe { NativeConverter::bind(sdk, texture, functions, width, height, fps) }?;
    Ok((api, converter))
}

pub(super) struct SelectedMonitor {
    device: Vec<u16>,
    left: i32,
    top: i32,
    width: u32,
    height: u32,
}
impl SelectedMonitor {
    pub(super) fn new(
        name: &str,
        left: i32,
        top: i32,
        width: u32,
        height: u32,
    ) -> Result<Self, CaptureError> {
        let mut device: Vec<_> = name.encode_utf16().take(128).collect();
        if device.is_empty()
            || device.len() == 128
            || device.contains(&0)
            || !(1..=3840).contains(&width)
            || !(1..=3840).contains(&height)
            || u64::from(width) * u64::from(height) > (3840 * 2160)
            || left.checked_add_unsigned(width).is_none()
            || top.checked_add_unsigned(height).is_none()
        {
            return Err(CaptureError::InvalidMonitor);
        }
        device.push(0);
        Ok(Self {
            device,
            left,
            top,
            width,
            height,
        })
    }
    fn raw(&self) -> RawMonitor {
        RawMonitor {
            name: self.device.as_ptr(),
            left: self.left,
            top: self.top,
            width: self.width,
            height: self.height,
        }
    }
}

pub(super) struct ApprovedCapture {
    monitor: SelectedMonitor,
    remote: CString,
    is_live: Arc<dyn Fn() -> bool + Send + Sync>,
}

impl ApprovedCapture {
    /// # Safety
    /// Exactly match this monitor, registered video stream, paired peer and
    /// generation to the DirectSession being passed to WindowsCapture. The
    /// callback must nonblockingly recheck the approved, ordinary active
    /// desktop and live grant and return false when unknown/declined.
    pub(super) unsafe fn from_live_grant(
        monitor: SelectedMonitor,
        remote: &str,
        is_live: Arc<dyn Fn() -> bool + Send + Sync>,
    ) -> Result<Self, CaptureError> {
        if remote.is_empty() || remote.len() > 96 {
            return Err(CaptureError::InvalidRemote);
        }
        let remote = CString::new(remote).map_err(|_| CaptureError::InvalidRemote)?;
        Ok(Self {
            monitor,
            remote,
            is_live,
        })
    }
}

/// Owned converter adapter, not a new capture, codec or delivery route.
/// # Safety
/// Delegate to the verified existing native BGRA converter (or a test-only
/// local witness). It borrows the same peer and D3D texture until return;
/// never retain those borrowed pointers or signal/connect from this callback.
/// Keep converter code loaded through DirectSession shutdown; retire just its
/// device/converter state, not the media session or retained output textures.
pub(super) unsafe trait BgraSubmitter {
    unsafe fn submit_bgra(
        &mut self,
        peer: NonNull<c_void>,
        texture: NonNull<c_void>,
        registered_stream: &CStr,
        connected_remote: &CStr,
    ) -> i32;
    fn retire_converter(&mut self) -> i32;
}

#[repr(C)]
pub(super) struct RtcFrame {
    _private: [u8; 0],
}
#[repr(C)]
pub(super) struct NativeConverterHandle {
    _private: [u8; 0],
}
type RtcSendOne =
    unsafe extern "C" fn(*mut c_void, *const RtcFrame, *const c_char, *const c_char, usize) -> i32;
type RtcClock = unsafe extern "C" fn(*mut c_void) -> i64;

/// Resolved only from the verified, separately built texture converter image.
#[derive(Clone, Copy)]
pub(super) struct TextureSymbols {
    pub(super) abi: unsafe extern "C" fn() -> u32,
    pub(super) new:
        unsafe extern "C" fn(u32, u32, u32, RtcSendOne, RtcClock) -> *mut NativeConverterHandle,
    pub(super) close: unsafe extern "C" fn(*mut NativeConverterHandle),
    pub(super) submit_bgra: unsafe extern "C" fn(
        *mut NativeConverterHandle,
        *mut c_void,
        u64,
        *mut c_void,
        *const c_char,
        *const c_char,
        usize,
    ) -> i32,
}

/// The raw converter neither loads MiniRTC nor opens any display. It calls the
/// exact existing SDK send+clock functions on the scoped peer for this step.
pub(super) struct NativeConverter {
    symbols: TextureSymbols,
    send: RtcSendOne,
    clock: RtcClock,
    active: Option<NonNull<NativeConverterHandle>>,
    width: u32,
    height: u32,
    fps: u32,
    _sdk: KeepAlive,
    _texture_module: KeepAlive,
}

impl NativeConverter {
    /// # Safety
    /// Both the supplied SDK Arc and the CaptureApi/DirectSession must refer
    /// to the same exact SDK. The texture keepalive must own the pinned
    /// image exporting these symbols until all derived frames are released.
    /// The caller must give this object only to the WindowsCapture which owns
    /// the same live authorized DirectSession (and drops it after RTC closes).
    pub(super) unsafe fn bind(
        sdk: Arc<ExactModule>,
        texture_module: KeepAlive,
        symbols: TextureSymbols,
        width: u32,
        height: u32,
        fps: u32,
    ) -> Result<Self, CaptureError> {
        if !(16..=3840).contains(&width)
            || !(16..=3840).contains(&height)
            || (width | height) & 1 != 0
            || u64::from(width) * u64::from(height) > 3840 * 2160
            || !matches!(fps, 15 | 30 | 60)
        {
            return Err(CaptureError::InvalidMonitor);
        }
        if unsafe { (symbols.abi)() } != 1 {
            return Err(CaptureError::AbiMismatch);
        }
        let send = unsafe { sdk.symbol(c"MiniRtcSendVideoFrameToPeer") }
            .ok_or(CaptureError::MissingSymbol("MiniRtcSendVideoFrameToPeer"))?;
        let clock = unsafe { sdk.symbol(c"MiniRtcGetSystemTimeMicros") }
            .ok_or(CaptureError::MissingSymbol("MiniRtcGetSystemTimeMicros"))?;
        Ok(Self {
            symbols,
            send,
            clock,
            active: None,
            width,
            height,
            fps,
            _sdk: sdk,
            _texture_module: texture_module,
        })
    }
}

unsafe impl BgraSubmitter for NativeConverter {
    unsafe fn submit_bgra(
        &mut self,
        peer: NonNull<c_void>,
        texture: NonNull<c_void>,
        registered_stream: &CStr,
        connected_remote: &CStr,
    ) -> i32 {
        let converter = match self.active {
            Some(converter) => converter,
            None => {
                let Some(converter) = NonNull::new(unsafe {
                    (self.symbols.new)(self.width, self.height, self.fps, self.send, self.clock)
                }) else {
                    return -1;
                };
                self.active = Some(converter);
                converter
            }
        };
        // 0 asks the same SDK clock to sample at entry, not wall-clock time.
        // There is no raw CPU buffer, copied peer pointer, or encoded fallback.
        unsafe {
            (self.symbols.submit_bgra)(
                converter.as_ptr(),
                texture.as_ptr(),
                0,
                peer.as_ptr(),
                registered_stream.as_ptr(),
                connected_remote.as_ptr(),
                connected_remote.to_bytes().len(),
            )
        }
    }

    fn retire_converter(&mut self) -> i32 {
        if let Some(active) = self.active.take() {
            unsafe { (self.symbols.close)(active.as_ptr()) };
        }
        0
    }
}

impl Drop for NativeConverter {
    fn drop(&mut self) {
        self.retire_converter();
    }
}

struct Callbacks {
    grant: ApprovedCapture,
    peer: Cell<*mut c_void>,
    submitter: RefCell<Option<Box<dyn BgraSubmitter>>>,
}
impl Callbacks {
    fn grant_live(&self) -> bool {
        catch_unwind(AssertUnwindSafe(|| (self.grant.is_live)())).unwrap_or(false)
    }

    fn allowed(&self) -> bool {
        !self.peer.get().is_null() && self.grant_live()
    }
    fn with_peer<R>(&self, peer: NonNull<c_void>, f: impl FnOnce() -> R) -> R {
        struct Clear<'a>(&'a Cell<*mut c_void>);
        impl Drop for Clear<'_> {
            fn drop(&mut self) {
                self.0.set(ptr::null_mut());
            }
        }
        self.peer.set(peer.as_ptr());
        let _clear = Clear(&self.peer);
        f()
    }
}

unsafe fn callback(p: *mut c_void, denial: i32, f: impl FnOnce(&Callbacks) -> i32) -> i32 {
    let Some(state) = (unsafe { p.cast::<Callbacks>().as_ref() }) else {
        return denial;
    };
    catch_unwind(AssertUnwindSafe(|| f(state))).unwrap_or(denial)
}
unsafe extern "C" fn authorized(p: *mut c_void, monitor: *const RawMonitor) -> i32 {
    unsafe {
        callback(p, 0, |state| {
            let Some(candidate) = monitor.as_ref() else {
                return 0;
            };
            let selected = &state.grant.monitor;
            if !state.allowed()
                || candidate.name.is_null()
                || candidate.left != selected.left
                || candidate.top != selected.top
                || candidate.width != selected.width
                || candidate.height != selected.height
            {
                return 0;
            }
            // C++ owns a NUL-terminated copy; stop at the first mismatch or earlier NUL.
            for (i, &word) in selected.device.iter().enumerate() {
                if candidate.name.add(i).read() != word {
                    return 0;
                }
            }
            1
        })
    }
}
unsafe extern "C" fn submit(p: *mut c_void, texture: *mut c_void) -> i32 {
    unsafe {
        callback(p, -1, |state| {
            if !state.allowed() {
                return -1;
            }
            let (Some(peer), Some(texture), Ok(mut sink)) = (
                NonNull::new(state.peer.get()),
                NonNull::new(texture),
                state.submitter.try_borrow_mut(),
            ) else {
                return -1;
            };
            sink.as_mut().map_or(-1, |sink| {
                sink.submit_bgra(peer, texture, c"video", &state.grant.remote)
            })
        })
    }
}
unsafe extern "C" fn retire(p: *mut c_void) -> i32 {
    unsafe {
        callback(p, -1, |state| {
            if !state.allowed() {
                return -1;
            }
            state.submitter.try_borrow_mut().map_or(-1, |mut sink| {
                sink.as_mut().map_or(-1, |sink| sink.retire_converter())
            })
        })
    }
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub(super) enum CaptureStep {
    AcceptedLocally,
    NoFreshFrameOrBackpressure,
}

/// Owns the original session and scoped capture on this thread. The Rc keeps
/// the C context stable and makes the owner non-Send/non-Sync.
pub(super) struct WindowsCapture {
    handle: Option<NonNull<NativeCapture>>,
    session: DirectSession,
    state: Rc<Callbacks>,
    api: Arc<CaptureApi>,
}
impl WindowsCapture {
    pub(super) fn open(
        api: Arc<CaptureApi>,
        session: DirectSession,
        approved: ApprovedCapture,
        submitter: Box<dyn BgraSubmitter>,
    ) -> Result<Self, CaptureError> {
        let state = Rc::new(Callbacks {
            grant: approved,
            peer: Cell::new(ptr::null_mut()),
            submitter: RefCell::new(Some(submitter)),
        });
        let raw = RawConfig {
            size: size_of::<RawConfig>(),
            monitor: state.grant.monitor.raw(),
            dxgi: api.dxgi,
            wgc: api.wgc,
            owner: Rc::as_ptr(&state).cast_mut().cast(),
            authorized,
            submit,
            retire,
        };
        let mut this = Self {
            handle: None,
            session,
            state,
            api,
        };
        let (state, cap) = (&this.state, this.api.capture);
        let mut code = -1;
        let handle = unsafe {
            this.session.with_sender_peer(|peer| {
                state.with_peer(peer, || {
                    if !state.allowed() {
                        return Err(CaptureError::Authorization);
                    }
                    let handle = (cap.open)(&raw, &mut code);
                    if code == 0 {
                        NonNull::new(handle).ok_or(CaptureError::Native(-1))
                    } else {
                        if !handle.is_null() {
                            (cap.close)(handle);
                        }
                        Err(CaptureError::Native(code))
                    }
                })
            })
        }
        .map_err(CaptureError::Direct)??;
        this.handle = Some(handle);
        Ok(this)
    }

    pub(super) fn step(&mut self, wait_ms: u32) -> Result<CaptureStep, CaptureError> {
        if wait_ms > 50 {
            return Err(CaptureError::InvalidWait);
        }
        let handle = self.handle.ok_or(CaptureError::Closed)?;
        let (state, step) = (&self.state, self.api.capture.step);
        let result = unsafe {
            self.session.with_sender_peer(|peer| {
                state.with_peer(peer, || {
                    if !state.allowed() {
                        return Err(CaptureError::Authorization);
                    }
                    let code = step(handle.as_ptr(), wait_ms);
                    if !state.allowed() {
                        return Err(CaptureError::Authorization);
                    }
                    match code {
                        0 => Ok(CaptureStep::AcceptedLocally),
                        1 => Ok(CaptureStep::NoFreshFrameOrBackpressure),
                        reason => Err(CaptureError::Native(reason)),
                    }
                })
            })
        }
        .map_err(CaptureError::Direct)
        .and_then(|result| result);
        if result.is_err() {
            self.close();
        }
        result
    }

    pub(super) fn try_event(&mut self) -> Option<DirectEvent> {
        if !self.state.grant_live() {
            self.close();
            return None;
        }
        self.session.try_event()
    }
    pub(super) fn signal(&mut self, payload: &[u8]) -> Result<(), CaptureError> {
        if !self.state.grant_live() {
            self.close();
            return Err(CaptureError::Authorization);
        }
        self.session.signal(payload).map_err(CaptureError::Direct)
    }
    pub(super) fn signal_failed(&self) -> bool {
        self.session.signal_failed()
    }
    pub(super) fn event_wakeup(&self) -> Arc<tokio::sync::Notify> {
        self.session.event_wakeup()
    }

    pub(super) fn close(&mut self) {
        if let Some(handle) = self.handle.take() {
            unsafe {
                (self.api.capture.stop)(handle.as_ptr());
                (self.api.capture.close)(handle.as_ptr());
            }
        }
        self.session.close(); // before dropping the converter module/state
        if let Ok(mut submitter) = self.state.submitter.try_borrow_mut() {
            drop(submitter.take());
        }
    }
}
impl Drop for WindowsCapture {
    fn drop(&mut self) {
        self.close();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use sunday_p2p::{
        minirtc_render::{CallbackPictureV1, OpaquePicture},
        minirtc_session::{
            ApprovedLanScope, DirectOptions, OpaqueSession, RawCallbacks, RawDirect, SessionApi,
            SessionSymbols,
        },
    };

    #[derive(Default)]
    struct Witness {
        submits: Cell<usize>,
        retires: Cell<usize>,
        converter_dropped: Cell<bool>,
    }
    struct SyntheticCompositor(Rc<Witness>);
    unsafe impl BgraSubmitter for SyntheticCompositor {
        unsafe fn submit_bgra(
            &mut self,
            peer: NonNull<c_void>,
            texture: NonNull<c_void>,
            stream: &CStr,
            remote: &CStr,
        ) -> i32 {
            if unsafe { *peer.cast::<u8>().as_ptr() } != 49
                || unsafe { *texture.cast::<u8>().as_ptr() } != 73
                || stream != c"video"
                || remote != c"viewer"
            {
                return -1;
            }
            self.0.submits.set(self.0.submits.get() + 1);
            0
        }
        fn retire_converter(&mut self) -> i32 {
            self.0.retires.set(self.0.retires.get() + 1);
            0
        }
    }
    impl Drop for SyntheticCompositor {
        fn drop(&mut self) {
            self.0.converter_dropped.set(true);
        }
    }

    unsafe extern "C" fn r_abi() -> u32 {
        1
    }
    unsafe extern "C" fn source() -> *const std::ffi::c_char {
        c"eb20825de6b58335d9e5a14981efc252c6749dec".as_ptr()
    }
    unsafe extern "C" fn r_create(
        _: *const RawDirect,
        _: *const RawCallbacks,
    ) -> *mut OpaqueSession {
        Box::into_raw(Box::new(49u8)).cast()
    }
    unsafe extern "C" fn r_start(_: *mut OpaqueSession) -> i32 {
        0
    }
    unsafe extern "C" fn r_signal(_: *mut OpaqueSession, _: *const u8, _: usize) -> i32 {
        0
    }
    unsafe extern "C" fn r_clock(_: *mut OpaqueSession) -> i64 {
        100
    }
    unsafe extern "C" fn r_send(
        _: *mut OpaqueSession,
        _: *const u8,
        _: usize,
        _: u32,
        _: u32,
        _: u64,
    ) -> i32 {
        -1
    }
    unsafe extern "C" fn r_ready(_: *mut OpaqueSession) -> i32 {
        1
    }
    unsafe extern "C" fn r_peer(s: *mut OpaqueSession) -> *mut c_void {
        s.cast()
    }
    unsafe extern "C" fn r_close(s: *mut OpaqueSession) {
        drop(unsafe { Box::from_raw(s.cast::<u8>()) });
    }
    unsafe extern "C" fn r_retain(_: *const CallbackPictureV1) -> *mut OpaquePicture {
        ptr::null_mut()
    }
    unsafe extern "C" fn r_release(_: *mut OpaquePicture) {}
    unsafe extern "C" fn r_copy(_: *const OpaquePicture, _: *mut u8, _: usize) -> i32 {
        -1
    }
    unsafe extern "C" fn r_render(_: *mut OpaquePicture, _: *mut c_void) -> i32 {
        -1
    }

    fn direct() -> (DirectSession, ApprovedLanScope) {
        let api = unsafe {
            SessionApi::verify(
                SessionSymbols {
                    abi_version: r_abi,
                    source_commit: source,
                    create: r_create,
                    start: r_start,
                    signal: r_signal,
                    clock_us: r_clock,
                    send_nv12: r_send,
                    sender_ready: r_ready,
                    borrow_peer: r_peer,
                    close: r_close,
                    retain_picture: r_retain,
                    release_picture: r_release,
                    copy_nv12: r_copy,
                    render_android: r_render,
                },
                Arc::new(()),
            )
        }
        .unwrap();
        let grant = unsafe {
            ApprovedLanScope::new_authenticated_lan(
                "host",
                "viewer",
                "fixture",
                "192.168.254.5".parse().unwrap(),
                "192.168.254.6".parse().unwrap(),
            )
        }
        .unwrap();
        let mut session = DirectSession::create(
            api,
            grant.clone(),
            DirectOptions {
                offerer: true,
                hardware: true,
                native_video: true,
                frame_rate: 30,
                quality: 1,
                degradation: 1,
                desktop_mode: 1,
                direct_start_bitrate_bps: 0,
                disable_receiver_padding_probing: true,
            },
        )
        .unwrap();
        session.start().unwrap();
        (session, grant)
    }

    struct StubCapture {
        owner: *mut c_void,
        submit: unsafe extern "C" fn(*mut c_void, *mut c_void) -> i32,
        retire: unsafe extern "C" fn(*mut c_void) -> i32,
        stopped: bool,
    }
    static OPENS: AtomicUsize = AtomicUsize::new(0);
    static CLOSED: AtomicUsize = AtomicUsize::new(0);
    unsafe extern "C" fn c_open(config: *const RawConfig, code: *mut i32) -> *mut NativeCapture {
        let config = unsafe { &*config };
        let mut wrong = RawMonitor {
            name: config.monitor.name,
            left: config.monitor.left,
            top: config.monitor.top,
            width: config.monitor.width + 1,
            height: config.monitor.height,
        };
        if unsafe { (config.authorized)(config.owner, &wrong) } != 0 {
            unsafe {
                *code = -1;
            }
            return ptr::null_mut();
        }
        let short = [0u16];
        wrong.width = config.monitor.width;
        wrong.name = short.as_ptr();
        if unsafe { (config.authorized)(config.owner, &wrong) } != 0
            || unsafe { (config.authorized)(config.owner, &config.monitor) } != 1
        {
            unsafe {
                *code = -2;
            }
            return ptr::null_mut();
        }
        OPENS.fetch_add(1, Ordering::Relaxed);
        unsafe {
            *code = 0;
        }
        Box::into_raw(Box::new(StubCapture {
            owner: config.owner,
            submit: config.submit,
            retire: config.retire,
            stopped: false,
        }))
        .cast()
    }
    unsafe extern "C" fn c_step(c: *mut NativeCapture, n: u32) -> i32 {
        let c = unsafe { &*c.cast::<StubCapture>() };
        if c.stopped {
            return -1;
        }
        if n == 0 {
            return 1;
        }
        if n == 2 && unsafe { (c.retire)(c.owner) } != 0 {
            return -2;
        }
        let mut sample = 73u8;
        unsafe { (c.submit)(c.owner, ptr::from_mut(&mut sample).cast()) }
    }
    unsafe extern "C" fn c_stop(c: *mut NativeCapture) -> i32 {
        unsafe {
            (*c.cast::<StubCapture>()).stopped = true;
        }
        0
    }
    unsafe extern "C" fn c_close(c: *mut NativeCapture) -> i32 {
        let c = unsafe { Box::from_raw(c.cast::<StubCapture>()) };
        let mut sample = 73u8;
        // Even a misbehaving callback during teardown finds no live peer.
        if c.stopped && unsafe { (c.submit)(c.owner, ptr::from_mut(&mut sample).cast()) } < 0 {
            CLOSED.fetch_add(1, Ordering::Relaxed);
            0
        } else {
            -1
        }
    }
    unsafe extern "C" fn dxgi_abi() -> i32 {
        2
    }
    unsafe extern "C" fn surface_open(
        _: *const u16,
        _: i32,
        _: i32,
        _: u32,
        _: u32,
        _: *mut i32,
    ) -> *mut c_void {
        ptr::null_mut()
    }
    unsafe extern "C" fn surface_read(_: *mut c_void, _: u32, _: *mut *mut c_void) -> i32 {
        -1
    }
    unsafe extern "C" fn surface_close(_: *mut c_void) {}

    #[test]
    fn headless_same_peer_composition_and_close_fail_closed() {
        let api = unsafe {
            CaptureApi::verify(
                CaptureSymbols {
                    abi: r_abi,
                    open: c_open,
                    step: c_step,
                    stop: c_stop,
                    close: c_close,
                },
                Arc::new(()),
                Arc::new(()),
                SurfaceSymbols {
                    abi: Some(dxgi_abi),
                    open: Some(surface_open),
                    read: Some(surface_read),
                    close: Some(surface_close),
                },
                None,
            )
        }
        .unwrap();
        let (session, grant) = direct();
        let decision = Arc::new(AtomicBool::new(true));
        let gate = Arc::clone(&decision);
        let approved = unsafe {
            ApprovedCapture::from_live_grant(
                SelectedMonitor::new("fixture monitor 2", -1920, 50, 1920, 1080).unwrap(),
                "viewer",
                Arc::new(move || gate.load(Ordering::Acquire)),
            )
        }
        .unwrap();
        let witness = Rc::new(Witness::default());
        let mut capture = WindowsCapture::open(
            api,
            session,
            approved,
            Box::new(SyntheticCompositor(Rc::clone(&witness))),
        )
        .unwrap();
        assert_eq!(OPENS.load(Ordering::Relaxed), 1);
        assert_eq!(capture.step(51), Err(CaptureError::InvalidWait));
        assert_eq!(capture.step(0), Ok(CaptureStep::NoFreshFrameOrBackpressure));
        assert_eq!(capture.step(1), Ok(CaptureStep::AcceptedLocally));
        assert_eq!(capture.step(2), Ok(CaptureStep::AcceptedLocally));
        assert_eq!((witness.submits.get(), witness.retires.get()), (2, 1));
        decision.store(false, Ordering::Release);
        assert_eq!(capture.step(1), Err(CaptureError::Authorization));
        assert_eq!(capture.step(1), Err(CaptureError::Closed));
        assert_eq!(witness.submits.get(), 2);
        assert!(!grant.is_live() && witness.converter_dropped.get());
        assert_eq!(CLOSED.load(Ordering::Relaxed), 1);
    }

    #[test]
    fn bounds_and_nuls_do_not_form_a_monitor_selector() {
        for name in ["", "bad\0name"] {
            assert!(SelectedMonitor::new(name, 0, 0, 200, 100).is_err());
        }
        assert!(SelectedMonitor::new("x", i32::MAX, 0, 200, 100).is_err());
        assert!(SelectedMonitor::new("x", 0, 0, 3840, 3840).is_err());
    }

    static CONVERTER_CREATES: AtomicUsize = AtomicUsize::new(0);
    static CONVERTER_CLOSES: AtomicUsize = AtomicUsize::new(0);
    unsafe extern "C" fn fake_rtc_send(
        _: *mut c_void,
        _: *const RtcFrame,
        _: *const c_char,
        _: *const c_char,
        _: usize,
    ) -> i32 {
        7
    }
    unsafe extern "C" fn fake_rtc_clock(_: *mut c_void) -> i64 {
        117
    }
    unsafe extern "C" fn fake_converter_new(
        w: u32,
        h: u32,
        fps: u32,
        send: RtcSendOne,
        clock: RtcClock,
    ) -> *mut NativeConverterHandle {
        if (w, h, fps) != (1920, 1080, 30)
            || unsafe { send(ptr::null_mut(), ptr::null(), ptr::null(), ptr::null(), 0) } != 7
            || unsafe { clock(ptr::null_mut()) } != 117
        {
            return ptr::null_mut();
        }
        CONVERTER_CREATES.fetch_add(1, Ordering::Relaxed);
        Box::into_raw(Box::new(11u8)).cast()
    }
    unsafe extern "C" fn fake_converter_close(converter: *mut NativeConverterHandle) {
        drop(unsafe { Box::from_raw(converter.cast::<u8>()) });
        CONVERTER_CLOSES.fetch_add(1, Ordering::Relaxed);
    }
    unsafe extern "C" fn fake_converter_submit(
        owner: *mut NativeConverterHandle,
        texture: *mut c_void,
        capture_us: u64,
        peer: *mut c_void,
        stream: *const c_char,
        remote: *const c_char,
        remote_len: usize,
    ) -> i32 {
        if unsafe { *owner.cast::<u8>() } == 11
            && unsafe { *texture.cast::<u8>() } == 73
            && unsafe { *peer.cast::<u8>() } == 49
            && unsafe { CStr::from_ptr(stream) } == c"video"
            && unsafe { CStr::from_ptr(remote) } == c"viewer"
            && (capture_us, remote_len) == (0, 6)
        {
            0
        } else {
            -1
        }
    }
    #[test]
    fn converter_uses_only_supplied_sdk_and_retires_one_generation() {
        let mut sink = NativeConverter {
            symbols: TextureSymbols {
                abi: r_abi,
                new: fake_converter_new,
                close: fake_converter_close,
                submit_bgra: fake_converter_submit,
            },
            send: fake_rtc_send,
            clock: fake_rtc_clock,
            active: None,
            width: 1920,
            height: 1080,
            fps: 30,
            _sdk: Arc::new(()),
            _texture_module: Arc::new(()),
        };
        let mut peer = 49u8;
        let mut texture = 73u8;
        let peer = NonNull::from(&mut peer).cast();
        let texture = NonNull::from(&mut texture).cast();
        assert_eq!(CONVERTER_CREATES.load(Ordering::Relaxed), 0);
        for _ in 0..2 {
            assert_eq!(
                unsafe { sink.submit_bgra(peer, texture, c"video", c"viewer") },
                0
            );
        }
        assert_eq!(CONVERTER_CREATES.load(Ordering::Relaxed), 1);
        assert_eq!(sink.retire_converter(), 0);
        assert_eq!(CONVERTER_CLOSES.load(Ordering::Relaxed), 1);
        assert_eq!(
            unsafe { sink.submit_bgra(peer, texture, c"video", c"viewer") },
            0
        );
        assert_eq!(CONVERTER_CREATES.load(Ordering::Relaxed), 2);
        drop(sink);
        assert_eq!(CONVERTER_CLOSES.load(Ordering::Relaxed), 2);
    }
}
