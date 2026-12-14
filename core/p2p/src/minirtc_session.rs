//! Rust owner of the pinned HostOnly MiniRTC session ABI. Pairing, authorization,
//! and signaling transport belong to the caller; this module has no listener,
//! endpoint discovery, or loader.

use crate::{
    minirtc_managed::{ManagedIceStartup, ManagedMediaBinding},
    minirtc_render::{AndroidRenderQualification, CallbackPictureV1, OpaquePicture, PictureApi, SdkPicture},
};
use std::{
    ffi::{c_char, c_void, CStr, CString},
    net::IpAddr,
    ptr::NonNull,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc::{sync_channel, Receiver, SyncSender},
        Arc, Mutex,
    },
};

pub const ABI_VERSION: u32 = 1;
pub const SOURCE_COMMIT: &str = "eb20825de6b58335d9e5a14981efc252c6749dec";
pub const MAX_SIGNAL: usize = 256 * 1024; // Pinned shim's signaling limit.
const EVENTS: usize = 16;

#[repr(C)]
pub struct OpaqueSession {
    _private: [u8; 0],
}

#[repr(C)]
pub struct RawDirect {
    size: usize,
    local_id: *const c_char,
    remote_id: *const c_char,
    session_id: *const c_char,
    local_ip: *const c_char,
    remote_ip: *const c_char,
    offerer: u32,
    hardware: u32,
    native_video: u32,
    frame_rate: u32,
    quality: u32,
    degradation: u32,
    desktop_mode: u32,
    direct_start_bitrate_bps: i32,
    disable_receiver_padding_probing: u32,
}

// Exact optional SundayRtcManagedIceV1 C layout in the staged same engine.
#[repr(C)]
pub struct RawManaged {
    size: usize,
    version: u32,
    local_id: *const c_char,
    remote_id: *const c_char,
    session_id: *const c_char,
    ice_config_json: *const u8,
    ice_config_size: usize,
    offerer: u32,
    hardware: u32,
    native_video: u32,
    frame_rate: u32,
    quality: u32,
    degradation: u32,
    desktop_mode: u32,
    direct_start_bitrate_bps: i32,
    disable_receiver_padding_probing: u32,
    turn_mode: u32,
}

#[cfg(target_pointer_width = "64")]
const _: [(); 96] = [(); std::mem::size_of::<RawManaged>()];

#[derive(Clone, Copy)]
pub(crate) struct ManagedSymbols {
    pub abi: unsafe extern "C" fn() -> u32,
    pub create: unsafe extern "C" fn(*const RawManaged, *const RawCallbacks) -> *mut OpaqueSession,
    pub start: unsafe extern "C" fn(*mut OpaqueSession) -> i32,
    pub signal: unsafe extern "C" fn(*mut OpaqueSession, *const u8, usize) -> i32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u32)]
pub enum ManagedTurnMode {
    Disabled = 0,
    Auto = 1,
    UdpOnly = 2,
    TcpOnly = 3,
}

#[repr(C)]
pub struct RawCallbacks {
    size: usize,
    context: *mut c_void,
    signal: unsafe extern "C" fn(*const u8, usize, *mut c_void) -> i32,
    status: unsafe extern "C" fn(u32, *mut c_void),
    error: unsafe extern "C" fn(u32, *mut c_void),
    frame: unsafe extern "C" fn(*const CallbackPictureV1, *mut c_void),
    net: unsafe extern "C" fn(*const DirectNet, *mut c_void),
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct DirectNet {
    pub traversal: u32,
    pub srtp: u32,
    pub sent_bps: u32,
    pub received_bps: u32,
    pub sent_packets: u32,
    pub received_packets: u32,
    pub rtt_ms: f64,
    pub loss_fraction: f64,
}

#[derive(Clone, Copy)]
pub struct SessionSymbols {
    pub abi_version: unsafe extern "C" fn() -> u32,
    pub source_commit: unsafe extern "C" fn() -> *const c_char,
    pub create: unsafe extern "C" fn(*const RawDirect, *const RawCallbacks) -> *mut OpaqueSession,
    pub start: unsafe extern "C" fn(*mut OpaqueSession) -> i32,
    pub signal: unsafe extern "C" fn(*mut OpaqueSession, *const u8, usize) -> i32,
    pub clock_us: unsafe extern "C" fn(*mut OpaqueSession) -> i64,
    pub send_nv12: unsafe extern "C" fn(*mut OpaqueSession, *const u8, usize, u32, u32, u64) -> i32,
    pub sender_ready: unsafe extern "C" fn(*mut OpaqueSession) -> i32,
    pub borrow_peer: unsafe extern "C" fn(*mut OpaqueSession) -> *mut c_void,
    pub close: unsafe extern "C" fn(*mut OpaqueSession),
    pub retain_picture: unsafe extern "C" fn(*const CallbackPictureV1) -> *mut OpaquePicture,
    pub release_picture: unsafe extern "C" fn(*mut OpaquePicture),
    pub copy_nv12: unsafe extern "C" fn(*const OpaquePicture, *mut u8, usize) -> i32,
    pub render_android: unsafe extern "C" fn(*mut OpaquePicture, *mut c_void) -> i32,
}

pub struct SessionApi {
    symbols: SessionSymbols,
    managed: Option<ManagedSymbols>,
    pictures: Arc<PictureApi>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum DirectError {
    AbiMismatch,
    SourceMismatch,
    InvalidScope,
    AlreadyClaimed,
    InvalidOptions,
    InvalidState,
    NotAuthorized,
    InvalidSignal,
    InvalidFrame,
    CreateFailed,
    Native(i32),
}

impl SessionApi {
    /// # Safety
    /// The caller first resolves every function from the same trusted module
    /// (e.g. bundled build with verified provenance), not an external path.
    /// The Arc must keep that module loaded. Version checking is compatibility,
    /// not a substitute for trust. The ABI guarantees borrowed config and input
    /// are consumed in the call, and eventual native close joins all callbacks
    /// before returning (also on create failure).
    pub unsafe fn verify(
        symbols: SessionSymbols,
        module: Arc<dyn Send + Sync>,
    ) -> Result<Arc<Self>, DirectError> {
        unsafe { Self::verify_optional(symbols, module, None, None) }
    }

    /// # Safety
    /// Same contract as verify. Optional witnesses are from this module only
    /// and are not a replacement for an authorized paired session / grant.
    pub(crate) unsafe fn verify_optional(
        symbols: SessionSymbols, module: Arc<dyn Send + Sync>,
        qualification: Option<AndroidRenderQualification>,
        managed: Option<ManagedSymbols>,
    ) -> Result<Arc<Self>, DirectError> {
        if managed.is_some_and(|api| unsafe { (api.abi)() } != 1) {
            return Err(DirectError::AbiMismatch);
        }
        if unsafe { (symbols.abi_version)() } != ABI_VERSION {
            return Err(DirectError::AbiMismatch);
        }
        let commit = unsafe { (symbols.source_commit)() };
        if commit.is_null()
            || unsafe { CStr::from_ptr(commit) }.to_bytes() != SOURCE_COMMIT.as_bytes()
        {
            return Err(DirectError::SourceMismatch);
        }
        // A single shared keepalive: session owns the PictureApi and retained
        // pictures clone it, extending the same native module, not reloading it.
        let pictures = unsafe {
            PictureApi::new(
                symbols.retain_picture,
                symbols.release_picture,
                symbols.copy_nv12,
                symbols.render_android,
                module,
            ).with_android_qualification(qualification)
        };
        Ok(Arc::new(Self {
            symbols,
            managed,
            pictures: Arc::new(pictures),
        }))
    }

    pub fn managed_supported(&self) -> bool { self.managed.is_some() }
}

struct ApprovedPeer {
    local_id: CString,
    remote_id: CString,
    session_id: CString,
    local_ip: CString,
    remote_ip: CString,
    live: AtomicBool,
    claimed: AtomicBool,
}

/// Capability for one already-authorized paired session and one selected LAN
/// address pair. Revocation does not replace stopping the native transport.
#[derive(Clone)]
pub struct ApprovedLanScope(Arc<ApprovedPeer>);

impl ApprovedLanScope {
    /// # Safety
    /// Only the owner of the authenticated current peer/session grant may call
    /// this. Both addresses must come from the authorized live link negotiation
    /// and match the link's independently approved LAN candidates. Never use
    /// addresses or a grant flag supplied directly by untrusted UI or signaling.
    /// The owner must revoke and close the session on loss of that grant.
    pub unsafe fn new_authenticated_lan(
        local_id: &str,
        remote_id: &str,
        session_id: &str,
        local_ip: IpAddr,
        remote_ip: IpAddr,
    ) -> Result<Self, DirectError> {
        if local_id == remote_id || !lan_address(local_ip) || !lan_address(remote_ip) {
            return Err(DirectError::InvalidScope);
        }
        fn id(value: &str) -> Result<CString, DirectError> {
            if value.is_empty() || value.len() > 96 {
                return Err(DirectError::InvalidScope);
            }
            CString::new(value).map_err(|_| DirectError::InvalidScope)
        }
        Ok(Self(Arc::new(ApprovedPeer {
            local_id: id(local_id)?,
            remote_id: id(remote_id)?,
            session_id: id(session_id)?,
            local_ip: CString::new(local_ip.to_string()).map_err(|_| DirectError::InvalidScope)?,
            remote_ip: CString::new(remote_ip.to_string())
                .map_err(|_| DirectError::InvalidScope)?,
            live: AtomicBool::new(true),
            claimed: AtomicBool::new(false),
        })))
    }

    pub fn is_live(&self) -> bool {
        self.0.live.load(Ordering::Acquire)
    }

    pub fn revoke(&self) {
        self.0.live.store(false, Ordering::Release);
    }
}

fn lan_address(address: IpAddr) -> bool {
    match address {
        IpAddr::V4(ip) => ip.is_private() || ip.is_link_local(),
        // No link-local V6 without a scoped interface in the ABI string.
        IpAddr::V6(ip) => ip.is_unique_local(),
    }
}

#[derive(Debug, Clone, Copy)]
pub struct DirectOptions {
    pub offerer: bool,
    pub hardware: bool,
    pub native_video: bool,
    pub frame_rate: u32,
    pub quality: u32,
    pub degradation: u32,
    pub desktop_mode: u32,
    pub direct_start_bitrate_bps: i32,
    pub disable_receiver_padding_probing: bool,
}

// Intentionally no Debug: outbound signal bytes are for the approved peer
// only and contain opaque native signaling, not data for diagnostics or logs.
pub enum DirectEvent {
    Signal(Vec<u8>),
    Status(u32),
    Error(u32),
    Net(DirectNet),
}

#[derive(Clone)]
pub(crate) enum NativeGrant {
    Direct(ApprovedLanScope),
    Managed {
        binding: ManagedMediaBinding,
        connection: crate::iroh::endpoint::Connection,
        live: Arc<AtomicBool>,
    },
}

impl NativeGrant {
    pub(crate) fn is_live(&self) -> bool {
        match self {
            Self::Direct(scope) => scope.is_live(),
            Self::Managed { binding, connection, live } => {
                live.load(Ordering::Acquire) && binding.matches_connection(connection)
            }
        }
    }

    pub(crate) fn revoke(&self) {
        match self {
            Self::Direct(scope) => scope.revoke(),
            Self::Managed { live, .. } => live.store(false, Ordering::Release),
        }
    }
}

struct CallbackState {
    scope: NativeGrant,
    events: SyncSender<DirectEvent>,
    latest: Mutex<Option<SdkPicture>>,
    pictures: Arc<PictureApi>,
    signal_failed: AtomicBool,
    wake: Arc<tokio::sync::Notify>,
}

/// All arguments of these callbacks are borrowed from the pinned shim, which
/// guarantees that they are valid and initialized through callback return.
unsafe fn callback_state<'a>(context: *mut c_void) -> Option<&'a CallbackState> {
    let s = unsafe { context.cast::<CallbackState>().as_ref() }?;
    s.scope.is_live().then_some(s)
}

unsafe extern "C" fn on_signal(ptr: *const u8, len: usize, context: *mut c_void) -> i32 {
    let Some(s) = (unsafe { callback_state(context) }) else {
        return -1;
    };
    // All actual SDK events wake the single asynchronous owner; no polling
    // thread or I/O is started in the native callback.
    if ptr.is_null() || !(1..=MAX_SIGNAL).contains(&len) {
        s.signal_failed.store(true, Ordering::Release);
        s.wake.notify_one();
        return -1;
    }
    let mut bytes = Vec::new();
    if bytes.try_reserve_exact(len).is_err() {
        s.signal_failed.store(true, Ordering::Release);
        s.wake.notify_one();
        return -1;
    }
    bytes.extend_from_slice(unsafe { std::slice::from_raw_parts(ptr, len) });
    // Never wait for a stalled control link or write to the transport here.
    if s.scope.is_live() && s.events.try_send(DirectEvent::Signal(bytes)).is_ok() {
        s.wake.notify_one();
        0
    } else {
        s.signal_failed.store(true, Ordering::Release);
        s.wake.notify_one();
        -1
    }
}

unsafe extern "C" fn on_status(code: u32, context: *mut c_void) {
    if let Some(s) = unsafe { callback_state(context) } {
        let _ = s.events.try_send(DirectEvent::Status(code));
        s.wake.notify_one();
    }
}

unsafe extern "C" fn on_error(code: u32, context: *mut c_void) {
    if let Some(s) = unsafe { callback_state(context) } {
        if s.events.try_send(DirectEvent::Error(code)).is_err() {
            s.signal_failed.store(true, Ordering::Release);
        }
        s.wake.notify_one();
    }
}

unsafe extern "C" fn on_net(ptr: *const DirectNet, context: *mut c_void) {
    if let Some(s) = unsafe { callback_state(context) } {
        if let Some(net) = unsafe { ptr.as_ref() } {
            let _ = s.events.try_send(DirectEvent::Net(*net));
            s.wake.notify_one();
        }
    }
}

unsafe extern "C" fn on_frame(ptr: *const CallbackPictureV1, context: *mut c_void) {
    let Some(s) = (unsafe { callback_state(context) }) else {
        return;
    };
    let Some(frame) = (unsafe { ptr.as_ref() }) else {
        return;
    };
    let Ok(mut latest) = s.latest.try_lock() else {
        return;
    };
    if !s.scope.is_live() {
        return;
    }
    // SDK retain/CPU fallback is bounded to this original decoded callback.
    // Never call the UI/renderer here, and do not take its submission gate.
    if let Some(picture) = unsafe { s.pictures.retain_picture(frame) } {
        let old = latest.replace(picture);
        drop(latest);
        s.wake.notify_one();
        drop(old);
    }
}

pub struct DirectSession {
    handle: Option<NonNull<OpaqueSession>>,
    api: Arc<SessionApi>,
    state: Arc<CallbackState>,
    events: Receiver<DirectEvent>,
    managed: bool,
    started: bool,
}

// All handle mutations/calls are serialized through the owning Rust session.
// The ABI's worker callbacks only access the independently pinned thread-safe
// context; C++/SDK workers are joined before that context is dropped.
unsafe impl Send for DirectSession {}

impl DirectSession {
    pub fn create(
        api: Arc<SessionApi>,
        scope: ApprovedLanScope,
        options: DirectOptions,
    ) -> Result<Self, DirectError> {
        if !matches!(options.frame_rate, 15 | 30 | 60)
            || options.quality > 2
            || options.degradation > 2
            || options.desktop_mode > 1
            || options.direct_start_bitrate_bps < 0
        {
            return Err(DirectError::InvalidOptions);
        }
        if !scope.is_live() {
            return Err(DirectError::NotAuthorized);
        }
        if scope.0.claimed.swap(true, Ordering::AcqRel) {
            return Err(DirectError::AlreadyClaimed);
        }
        let grant = &scope.0;
        let config = RawDirect {
            size: std::mem::size_of::<RawDirect>(),
            local_id: grant.local_id.as_ptr(),
            remote_id: grant.remote_id.as_ptr(),
            session_id: grant.session_id.as_ptr(),
            local_ip: grant.local_ip.as_ptr(),
            remote_ip: grant.remote_ip.as_ptr(),
            offerer: options.offerer.into(),
            hardware: options.hardware.into(),
            native_video: options.native_video.into(),
            frame_rate: options.frame_rate,
            quality: options.quality,
            degradation: options.degradation,
            desktop_mode: options.desktop_mode,
            direct_start_bitrate_bps: options.direct_start_bitrate_bps,
            disable_receiver_padding_probing: options.disable_receiver_padding_probing.into(),
        };
        Self::create_scoped(api, NativeGrant::Direct(scope.clone()), false, |api, callbacks| {
            unsafe { (api.symbols.create)(&config, callbacks) }
        })
    }

    pub(crate) fn create_managed(
        api: Arc<SessionApi>, scope: NativeGrant, startup: ManagedIceStartup,
        options: DirectOptions, turn: ManagedTurnMode, now: i64,
    ) -> Result<Self, DirectError> {
        let NativeGrant::Managed { binding, .. } = &scope else {
            return Err(DirectError::InvalidScope);
        };
        if !scope.is_live() || !startup.authorizes(binding, now) {
            return Err(DirectError::NotAuthorized);
        }
        if !matches!(options.frame_rate, 15 | 30 | 60)
            || options.quality > 2 || options.degradation > 2 || options.desktop_mode > 1
            || options.direct_start_bitrate_bps < 0
        {
            return Err(DirectError::InvalidOptions);
        }
        let (local, peer, generation) = binding.identities();
        let cstr = |id: String| CString::new(id).map_err(|_| DirectError::InvalidScope);
        let (local, peer, generation) = (cstr(local)?, cstr(peer)?, cstr(generation)?);
        Self::create_scoped(api, scope, true, |api, callbacks| {
            let Some(managed) = api.managed else { return std::ptr::null_mut(); };
            // Only the SDK sees the provisioned bytes. It borrows synchronously;
            // the temporary snapshot is wiped and not put in the signal lane.
            startup.launch_with(|wire| {
                let config = RawManaged {
                    size: std::mem::size_of::<RawManaged>(), version: 1,
                    local_id: local.as_ptr(), remote_id: peer.as_ptr(), session_id: generation.as_ptr(),
                    ice_config_json: wire.as_ptr(), ice_config_size: wire.len(),
                    offerer: options.offerer.into(), hardware: options.hardware.into(),
                    native_video: options.native_video.into(), frame_rate: options.frame_rate,
                    quality: options.quality, degradation: options.degradation,
                    desktop_mode: options.desktop_mode,
                    direct_start_bitrate_bps: options.direct_start_bitrate_bps,
                    disable_receiver_padding_probing: options.disable_receiver_padding_probing.into(),
                    turn_mode: turn as u32,
                };
                unsafe { (managed.create)(&config, callbacks) }
            })
        })
    }

    fn create_scoped(
        api: Arc<SessionApi>, scope: NativeGrant, managed: bool,
        create: impl FnOnce(&SessionApi, &RawCallbacks) -> *mut OpaqueSession,
    ) -> Result<Self, DirectError> {
        let (tx, events) = sync_channel(EVENTS);
        let state = Arc::new(CallbackState {
            scope,
            events: tx,
            latest: Mutex::new(None),
            pictures: Arc::clone(&api.pictures),
            signal_failed: AtomicBool::new(false),
            wake: Arc::new(tokio::sync::Notify::new()),
        });
        let callbacks = RawCallbacks {
            size: std::mem::size_of::<RawCallbacks>(),
            context: Arc::as_ptr(&state).cast_mut().cast(),
            signal: on_signal,
            status: on_status,
            error: on_error,
            frame: on_frame,
            net: on_net,
        };
        let Some(handle) = NonNull::new(create(&api, &callbacks))
        else {
            state.scope.revoke();
            return Err(DirectError::CreateFailed);
        };
        let mut session = Self {
            handle: Some(handle),
            api,
            state,
            events,
            managed,
            started: false,
        };
        if !session.state.scope.is_live() {
            session.close();
            return Err(DirectError::NotAuthorized);
        }
        Ok(session)
    }

    fn live_handle(&self) -> Result<*mut OpaqueSession, DirectError> {
        if !self.state.scope.is_live() {
            return Err(DirectError::NotAuthorized);
        }
        self.handle
            .map(NonNull::as_ptr)
            .ok_or(DirectError::InvalidState)
    }

    fn started_handle(&self) -> Result<*mut OpaqueSession, DirectError> {
        let handle = self.live_handle()?;
        if !self.started {
            return Err(DirectError::InvalidState);
        }
        Ok(handle)
    }

    pub fn start(&mut self) -> Result<(), DirectError> {
        if self.started {
            return Err(DirectError::InvalidState);
        }
        let start = if self.managed {
            self.api.managed.ok_or(DirectError::InvalidState)?.start
        } else { self.api.symbols.start };
        let rc = unsafe { start(self.live_handle()?) };
        if rc != 0 {
            self.close();
            Err(DirectError::Native(rc))
        } else {
            self.started = true;
            Ok(())
        }
    }

    /// Invoke only for the authenticated envelope of this exact grant/peer.
    /// The SDK validates its own SDP and host candidates afterwards.
    pub fn signal(&mut self, bytes: &[u8]) -> Result<(), DirectError> {
        if !(1..=MAX_SIGNAL).contains(&bytes.len()) {
            return Err(DirectError::InvalidSignal);
        }
        let signal = if self.managed {
            self.api.managed.ok_or(DirectError::InvalidState)?.signal
        } else { self.api.symbols.signal };
        native_ok(unsafe { signal(self.started_handle()?, bytes.as_ptr(), bytes.len()) })
    }

    pub fn sender_ready(&mut self) -> bool {
        self.started_handle()
            .is_ok_and(|h| unsafe { (self.api.symbols.sender_ready)(h) == 1 })
    }

    pub fn clock_us(&mut self) -> Result<u64, DirectError> {
        let value = unsafe { (self.api.symbols.clock_us)(self.started_handle()?) };
        u64::try_from(value).map_err(|_| DirectError::Native(-1))
    }

    /// Accepted by the SDK locally; not a delivery or display acknowledgment.
    pub fn send_nv12(
        &mut self,
        bits: &[u8],
        width: u32,
        height: u32,
        captured_us: u64,
    ) -> Result<(), DirectError> {
        if !(2..=8192).contains(&width)
            || !(2..=8192).contains(&height)
            || (width | height) & 1 != 0
            || bits.len() != (width as usize) * (height as usize) * 3 / 2
        {
            return Err(DirectError::InvalidFrame);
        }
        native_ok(unsafe {
            (self.api.symbols.send_nv12)(
                self.started_handle()?,
                bits.as_ptr(),
                bits.len(),
                width,
                height,
                captured_us,
            )
        })
    }

    /// Calls the existing native capture adapter using the live sender peer.
    /// # Safety
    /// The caller holds the current authorization lease. The callback may not
    /// store/return the pointer or run concurrently with shutdown; it may only
    /// borrow the SDK pointer synchronously for the capture adapter call.
    pub unsafe fn with_sender_peer<R>(
        &mut self,
        use_peer: impl FnOnce(NonNull<c_void>) -> R,
    ) -> Result<R, DirectError> {
        let handle = self.started_handle()?;
        let peer = NonNull::new(unsafe { (self.api.symbols.borrow_peer)(handle) })
            .ok_or(DirectError::InvalidState)?;
        Ok(use_peer(peer))
    }

    /// On an overflow the upper layer retires this session instead of silently
    /// carrying on with missing signaling. Status/network events are advisory.
    pub fn event_wakeup(&self) -> Arc<tokio::sync::Notify> {
        Arc::clone(&self.state.wake)
    }

    pub fn signal_failed(&self) -> bool {
        self.state.signal_failed.load(Ordering::Acquire)
    }

    /// Recheck the current authenticated envelope/lease before sending Signal.
    pub fn try_event(&mut self) -> Option<DirectEvent> {
        self.live_handle().ok()?;
        let event = self.events.try_recv().ok()?;
        self.state.scope.is_live().then_some(event)
    }

    /// Renderer must additionally match the existing current presentation
    /// epoch and lease after taking a token. A token is not authorization.
    pub fn take_picture(&mut self) -> Option<SdkPicture> {
        self.started_handle().ok()?;
        let picture = self.state.latest.try_lock().ok()?.take()?;
        self.state.scope.is_live().then_some(picture)
    }

    pub fn close(&mut self) {
        self.state.scope.revoke(); // before C++ closes; callbacks report nothing from now on.
        if let Some(handle) = self.handle.take() {
            unsafe { (self.api.symbols.close)(handle.as_ptr()) };
            // The native join completed. The context and SDK are still alive.
            if let Ok(mut frame) = self.state.latest.lock() {
                let old = frame.take();
                drop(frame);
                drop(old);
            }
            while self.events.try_recv().is_ok() {}
        }
    }
}

impl Drop for DirectSession {
    fn drop(&mut self) {
        self.close();
    }
}

fn native_ok(rc: i32) -> Result<(), DirectError> {
    if rc == 0 {
        Ok(())
    } else {
        Err(DirectError::Native(rc))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Pure C ABI stub: no loader, SDK, endpoint or network I/O.
    struct Stub {
        callbacks: RawCallbacks,
    }

    unsafe extern "C" fn abi() -> u32 {
        ABI_VERSION
    }
    unsafe extern "C" fn wrong_abi() -> u32 {
        ABI_VERSION + 1
    }
    unsafe extern "C" fn commit() -> *const c_char {
        c"eb20825de6b58335d9e5a14981efc252c6749dec".as_ptr()
    }
    unsafe extern "C" fn wrong_commit() -> *const c_char {
        c"eb20825d".as_ptr()
    }
    unsafe extern "C" fn create(
        c: *const RawDirect,
        cb: *const RawCallbacks,
    ) -> *mut OpaqueSession {
        let c = unsafe { &*c };
        if c.size != std::mem::size_of::<RawDirect>()
            || unsafe { CStr::from_ptr(c.session_id) }.to_bytes() != b"approved-session"
            || c.frame_rate != 30
        {
            return std::ptr::null_mut();
        }
        let callbacks = unsafe { std::ptr::read(cb) };
        if callbacks.size != std::mem::size_of::<RawCallbacks>() {
            return std::ptr::null_mut();
        }
        Box::into_raw(Box::new(Stub { callbacks })).cast()
    }

    unsafe fn callback<'a>(s: *mut OpaqueSession) -> &'a RawCallbacks {
        // Tests call this only while the stub handle is still owned.
        unsafe { &(*s.cast::<Stub>()).callbacks }
    }

    #[repr(C)]
    struct StubPictureFrame {
        size: usize,
        nv12: *const u8,
        width: u32,
        height: u32,
        captured_us: u64,
        received_us: u64,
        decoded_us: u64,
        native_frame: *const c_void,
    }

    unsafe extern "C" fn start(s: *mut OpaqueSession) -> i32 {
        let cb = unsafe { callback(s) };
        unsafe { (cb.status)(5, cb.context) };
        for pts in [11, 22] {
            let frame = StubPictureFrame {
                size: 6,
                nv12: std::ptr::null(),
                width: 2,
                height: 2,
                captured_us: pts,
                received_us: pts + 1,
                decoded_us: pts + 2,
                native_frame: std::ptr::null(),
            };
            unsafe { (cb.frame)(std::ptr::from_ref(&frame).cast(), cb.context) };
        }
        0
    }

    unsafe extern "C" fn signal(s: *mut OpaqueSession, bytes: *const u8, n: usize) -> i32 {
        let cb = unsafe { callback(s) };
        unsafe { (cb.signal)(bytes, n, cb.context) }
    }
    unsafe extern "C" fn clock(_: *mut OpaqueSession) -> i64 {
        100
    }
    unsafe extern "C" fn send(
        _: *mut OpaqueSession,
        _: *const u8,
        n: usize,
        w: u32,
        h: u32,
        pts: u64,
    ) -> i32 {
        if (n, w, h, pts) == (6, 2, 2, 100) {
            0
        } else {
            -9
        }
    }
    unsafe extern "C" fn ready(_: *mut OpaqueSession) -> i32 {
        1
    }
    unsafe extern "C" fn peer(s: *mut OpaqueSession) -> *mut c_void {
        s.cast()
    }
    unsafe extern "C" fn close(s: *mut OpaqueSession) {
        let stub = unsafe { Box::from_raw(s.cast::<Stub>()) };
        let ctx = stub.callbacks.context as usize;
        let signal = stub.callbacks.signal;
        // Model a native worker which hits the shutdown boundary. The native
        // caller joins before returning, while the context is still pinned.
        let code =
            std::thread::spawn(move || unsafe { signal(b"x".as_ptr(), 1, ctx as *mut c_void) })
                .join();
        if !matches!(code, Ok(-1)) {
            std::process::abort(); // Cannot unwind an assertion across the C ABI.
        }
    }
    unsafe extern "C" fn retain(_: *const CallbackPictureV1) -> *mut OpaquePicture {
        Box::into_raw(Box::new([1u8, 2, 3, 4, 5, 6])).cast()
    }
    unsafe extern "C" fn release(p: *mut OpaquePicture) {
        drop(unsafe { Box::from_raw(p.cast::<[u8; 6]>()) });
    }
    unsafe extern "C" fn copy(p: *const OpaquePicture, dst: *mut u8, n: usize) -> i32 {
        if n != 6 || dst.is_null() {
            return -1;
        }
        unsafe { std::ptr::copy_nonoverlapping(p.cast::<u8>(), dst, n) };
        0
    }
    unsafe extern "C" fn render(_: *mut OpaquePicture, _: *mut c_void) -> i32 {
        -1
    }

    fn symbols() -> SessionSymbols {
        SessionSymbols {
            abi_version: abi,
            source_commit: commit,
            create,
            start,
            signal,
            clock_us: clock,
            send_nv12: send,
            sender_ready: ready,
            borrow_peer: peer,
            close,
            retain_picture: retain,
            release_picture: release,
            copy_nv12: copy,
            render_android: render,
        }
    }

    fn scope() -> ApprovedLanScope {
        unsafe {
            ApprovedLanScope::new_authenticated_lan(
                "paired-desktop",
                "paired-viewer",
                "approved-session",
                "192.168.255.41".parse().unwrap(),
                "192.168.255.42".parse().unwrap(),
            )
        }
        .unwrap()
    }

    fn options() -> DirectOptions {
        DirectOptions {
            offerer: true,
            hardware: true,
            native_video: true,
            frame_rate: 30,
            quality: 1,
            degradation: 1,
            desktop_mode: 1,
            direct_start_bitrate_bps: 1_000_000,
            disable_receiver_padding_probing: true,
        }
    }

    #[test]
    fn wrong_header_or_source_never_creates_a_session() {
        let mut syms = symbols();
        syms.abi_version = wrong_abi;
        assert!(matches!(
            unsafe { SessionApi::verify(syms, Arc::new(())) },
            Err(DirectError::AbiMismatch)
        ));
        syms.abi_version = abi;
        syms.source_commit = wrong_commit;
        assert!(matches!(
            unsafe { SessionApi::verify(syms, Arc::new(())) },
            Err(DirectError::SourceMismatch)
        ));
    }

    #[test]
    fn grant_requires_valid_lan_and_one_claim() {
        let invalid = unsafe {
            ApprovedLanScope::new_authenticated_lan(
                "paired-desktop",
                "paired-viewer",
                "approved-session",
                "192.168.255.41".parse().unwrap(),
                "203.0.113.12".parse().unwrap(),
            )
        };
        assert!(matches!(invalid, Err(DirectError::InvalidScope)));
        let api = unsafe { SessionApi::verify(symbols(), Arc::new(())) }.unwrap();
        let grant = scope();
        let _s = DirectSession::create(Arc::clone(&api), grant.clone(), options()).unwrap();
        assert!(matches!(
            DirectSession::create(Arc::clone(&api), grant.clone(), options()),
            Err(DirectError::AlreadyClaimed)
        ));
        grant.revoke();
        assert!(matches!(
            DirectSession::create(api, grant, options()),
            Err(DirectError::NotAuthorized)
        ));
    }

    #[test]
    fn latest_picture_keeps_module_and_shutdown_rejects_worker_callback() {
        let fake_module = Arc::new(());
        let weak = Arc::downgrade(&fake_module);
        let api = unsafe { SessionApi::verify(symbols(), fake_module) }.unwrap();
        let grant = scope();
        let mut s = DirectSession::create(api, grant.clone(), options()).unwrap();
        assert_eq!(s.signal(b"testing"), Err(DirectError::InvalidState));
        assert_eq!(s.start(), Ok(()));
        assert_eq!(s.start(), Err(DirectError::InvalidState));
        assert!(matches!(s.try_event(), Some(DirectEvent::Status(5))));
        let picture = s.take_picture().unwrap();
        assert_eq!(picture.captured_us, 22);
        assert!(s.take_picture().is_none());
        assert!(s.sender_ready());
        assert_eq!(s.clock_us(), Ok(100));
        assert_eq!(s.send_nv12(&[0; 6], 2, 2, 100), Ok(()));
        assert_eq!(
            s.send_nv12(&[0; 7], 2, 2, 100),
            Err(DirectError::InvalidFrame)
        );
        assert_eq!(
            s.send_nv12(&[0; 6], 3, 2, 100),
            Err(DirectError::InvalidFrame)
        );
        s.close();
        s.close();
        assert!(!grant.is_live() && !s.sender_ready() && s.try_event().is_none());
        drop(s);
        assert!(weak.upgrade().is_some());
        let mut bytes = [0; 6];
        assert!(picture.copy_nv12(&mut bytes));
        assert_eq!(bytes, [1, 2, 3, 4, 5, 6]);
        drop(picture);
        assert!(weak.upgrade().is_none());
    }

    #[test]
    fn authenticated_signal_is_bounded_and_overflow_is_observable() {
        let api = unsafe { SessionApi::verify(symbols(), Arc::new(())) }.unwrap();
        let grant = scope();
        let mut s = DirectSession::create(api, grant.clone(), options()).unwrap();
        assert_eq!(s.start(), Ok(()));
        while s.try_event().is_some() {}
        assert_eq!(s.signal(b""), Err(DirectError::InvalidSignal));
        assert_eq!(
            s.signal(&vec![0; MAX_SIGNAL + 1]),
            Err(DirectError::InvalidSignal)
        );
        for _ in 0..EVENTS {
            assert_eq!(s.signal(b"local stub"), Ok(()));
        }
        assert_eq!(s.signal(b"full"), Err(DirectError::Native(-1)));
        assert!(s.signal_failed());
        assert!(
            matches!(s.try_event(), Some(DirectEvent::Signal(bytes)) if bytes == b"local stub")
        );
        grant.revoke();
        assert!(s.try_event().is_none() && s.take_picture().is_none());
        assert_eq!(s.signal(b"testing"), Err(DirectError::NotAuthorized));
    }
}
