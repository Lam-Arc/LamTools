//! The pinned Windows CrossDesk host runs inside the existing Sunday broker.
//! External requests cannot choose a DLL, set its login credentials, or start it.
use crate::minirtc_loader::{ExactModule, LoadError};
use anyhow::{ensure, Context, Result};
use std::{
    ffi::c_void,
    mem::size_of,
    num::NonZeroUsize,
    os::windows::ffi::OsStrExt,
    path::Path,
    sync::Arc,
    thread::{self, JoinHandle},
};

#[repr(C)]
struct Configuration {
    size: u32,
    signal_port: u32,
    profile_path: *const u16,
    profile_path_len: usize,
    signal_authority: *const u8,
    signal_authority_len: usize,
}

#[repr(C)]
struct Pair {
    wire: *const u8,
    wire_len: usize,
    native_trust_key: *const u8,
    native_trust_key_len: usize,
}

#[repr(C)]
struct Identity {
    size: u32,
    state: u32,
    generation: u64,
    signal_device_id: [u8; 33],
    signal_login_key: [u8; 65],
    native_trust_key: [u8; 65],
}

const _: () = {
    assert!(size_of::<Configuration>() == 40);
    assert!(size_of::<Pair>() == 32);
    assert!(size_of::<Identity>() == 184);
};

pub const OFFICIAL_SIGNAL_HOST: &str = "api.crossdesk.cn";
pub const OFFICIAL_SIGNAL_PORT: u16 = 9099;

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub enum SignalDeployment {
    #[default]
    Private,
    OfficialApproved,
}

type Create = unsafe extern "C" fn(*const Configuration) -> *mut c_void;
type Replace = unsafe extern "C" fn(*mut c_void, *const Pair, usize) -> i32;
type Run = unsafe extern "C" fn(*mut c_void) -> i32;
type ReadIdentity = unsafe extern "C" fn(*mut c_void, *mut Identity) -> i32;
type InputGranted = unsafe extern "C" fn(*mut c_void, u64, *const u8, usize, *const u8, usize) -> i32;
// (可信扫码身份免重复手输，不放开主机、跨链路或原生输入校验)。
type SealPairedJoin = unsafe extern "C" fn(*mut c_void, u64, *const Pair, *const u8, usize, *const u8, usize, *mut u8, usize) -> i32;
type PasswordSetupRequest = unsafe extern "C" fn(*mut c_void) -> i32;
type PasswordSetupState = unsafe extern "C" fn(*mut c_void) -> i32;
// Optional ABI 57-60: no member is or can return a password.
#[repr(C)]
#[derive(Clone, Copy)]
pub struct PasswordCardAnchor {
    pub size: u32,
    pub reserved: u32,
    pub owner_hwnd: u64,
    pub request_id: u64,
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
}
const _: () = assert!(size_of::<PasswordCardAnchor>() == 40);
type CardGeometryCall = unsafe extern "C" fn(*mut c_void, *const PasswordCardAnchor) -> i32;
type CardIdCall = unsafe extern "C" fn(*mut c_void, u64) -> i32;
type PasswordPresenceCall = unsafe extern "C" fn(*mut c_void) -> i32;
struct LocalPasswordEditor {
    open: CardGeometryCall,
    refresh: CardGeometryCall,
    cancel: CardIdCall,
}
fn editor_status(result: i32) -> &'static str {
    match result {
        1 => "pending", 2 => "visible", 3 => "saving", 4 => "saved",
        5 => "cancelled", 6 => "not-visible", 7 => "busy", 8 => "rejected",
        9 => "unknown", 10 => "unsupported", _ => "unavailable",
    }
}
struct LocalPasswordCard {
    show: CardGeometryCall,
    refresh: CardGeometryCall,
    hide: CardIdCall,
}
fn card_status(result: i32) -> &'static str {
    match result { 0 => "queued", -1 => "invalid", -2 => "busy", _ => "unavailable" }
}
type RequestStop = unsafe extern "C" fn(*mut c_void);
type Destroy = unsafe extern "C" fn(*mut c_void) -> i32;

/// Receipt for the last setup on this specific live host handle.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum LocalPasswordSetupState {
    Unavailable,
    Idle,
    Waiting,
    Confirmed,
    Rejected,
    Unknown,
    NotSubmitted,
}

impl LocalPasswordSetupState {
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Unavailable => "unavailable",
            Self::Idle => "idle",
            Self::Waiting => "waiting",
            Self::Confirmed => "confirmed",
            Self::Rejected => "rejected",
            Self::Unknown => "unknown",
            Self::NotSubmitted => "not_submitted",
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum LocalPasswordViewRequest { Queued, Busy, Unavailable }

struct LocalPasswordView {
    request: unsafe extern "C" fn(*mut c_void) -> i32,
    available: unsafe extern "C" fn(*mut c_void) -> i32,
}

struct LocalPasswordSetup {
    request: PasswordSetupRequest,
    state: PasswordSetupState,
}

/// Values are public into the trusted paired-owner channel only, never into UI.
pub struct VerifiedHost {
    pub state: u32,
    pub wss_generation: u64,
    pub signal_device_id: String,
    pub signal_login_public_key: String,
    pub native_trust_public_key: String,
}

#[repr(C)]
struct LocalCardPortV1 {
    size: u32,
    reserved: u32,
    endpoint: u64,
    owner_hwnd: u64,
    owner_pid: u32,
    broker_pid: u32,
}
const _: () = assert!(size_of::<LocalCardPortV1>() == 32);
type BindLocalCardPort = unsafe extern "C" fn(*mut c_void, *const LocalCardPortV1) -> i32;

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum PasswordCardLaunch { NotRequested, Unavailable, Ready }

struct HostInner {
    _module: Arc<ExactModule>,
    host: NonZeroUsize,
    replace: Replace,
    read: ReadIdentity,
    input_granted: Option<InputGranted>,
    paired_join: Option<SealPairedJoin>,
    local_password_setup: Option<LocalPasswordSetup>,
    local_password_view: Option<LocalPasswordView>,
    local_password_card: Option<LocalPasswordCard>,
    local_password_editor: Option<LocalPasswordEditor>,
    password_presentation: Option<CardIdCall>,
    password_presence: Option<PasswordPresenceCall>,
    password_input_policy: Option<CardIdCall>,
    bind_local_card_port: Option<BindLocalCardPort>,
    card_port_attempted: std::sync::atomic::AtomicBool,
    stop: RequestStop,
    destroy: Destroy,
}
impl HostInner {
    fn raw(&self) -> *mut c_void {
        self.host.get() as *mut c_void
    }
}
impl Drop for HostInner {
    fn drop(&mut self) {
        // The worker also owns this Arc; no DLL or handle is freed while the
        // native run remains on its owning thread.
        let result = unsafe { (self.destroy)(self.raw()) };
        if result != 0 {
            // The native functions cannot be unloaded with a surviving host.
            std::mem::forget(Arc::clone(&self._module));
        }
    }
}

pub struct CrossDeskWindowsHost {
    inner: Arc<HostInner>,
    worker: Option<JoinHandle<i32>>,
}

impl CrossDeskWindowsHost {
    /// Only called by a trusted native launcher after choosing the specific
    /// signed/pinned installation, isolated profile and WSS realm.
    pub fn start(project_profile: &Path, signal_authority: &str, signal_port: u16) -> Result<Self> {
        Self::start_in_deployment(project_profile, signal_authority, signal_port, SignalDeployment::Private)
    }
    pub fn start_in_deployment(
        project_profile: &Path,
        signal_authority: &str,
        signal_port: u16,
        deployment: SignalDeployment,
    ) -> Result<Self> {
        Self::start_native(project_profile, signal_authority, signal_port, deployment, false)
    }

    /// Used only by an explicitly requested Windows-local command. The
    /// original native host owns the dialog, no password enters Rust or CLI.
    pub fn configure_official_connection_password(project_profile: &Path) -> Result<i32> {
        let mut setup = Self::start_native(project_profile, OFFICIAL_SIGNAL_HOST,
            OFFICIAL_SIGNAL_PORT, SignalDeployment::OfficialApproved, true)?;
        let worker = setup.worker.take().context("Original password setup never started")?;
        worker.join().map_err(|_| anyhow::anyhow!("Original password setup thread failed"))
    }

    fn start_native(
        project_profile: &Path,
        signal_authority: &str,
        signal_port: u16,
        deployment: SignalDeployment,
        local_setup: bool,
    ) -> Result<Self> {
        ensure!(
            !local_setup || deployment == SignalDeployment::OfficialApproved,
            "Local password setup requires approved official CrossDesk"
        );
        ensure!(
            deployment != SignalDeployment::OfficialApproved
                || (signal_authority == OFFICIAL_SIGNAL_HOST && signal_port == OFFICIAL_SIGNAL_PORT),
            "invalid official CrossDesk authority"
        );
        ensure!(
            project_profile.is_absolute()
                && signal_port != 0
                && !signal_authority.is_empty()
                && signal_authority.len() <= 253,
            "invalid native host configuration"
        );
        let module = ExactModule::packaged_crossdesk_host()?;
        macro_rules! load {
            ($export:ident, $name:literal) => {
                let $export = unsafe { module.symbol($name) }.ok_or_else(|| {
                    LoadError::MissingExport($name.to_str().unwrap_or("crossdesk v1"))
                })?;
            };
        }
        let create: Create = match deployment {
            SignalDeployment::Private => {
                load!(create_private, c"sunday_crossdesk_host_v1_create");
                create_private
            }
            SignalDeployment::OfficialApproved if local_setup => {
                load!(create_for_local_setup, c"sunday_crossdesk_host_v1_create_official_setup");
                create_for_local_setup
            }
            SignalDeployment::OfficialApproved => {
                load!(create_official, c"sunday_crossdesk_host_v1_create_official");
                create_official
            }
        };
        load!(replace, c"sunday_crossdesk_host_v1_replace_pairs");
        load!(run, c"sunday_crossdesk_host_v1_run");
        load!(read, c"sunday_crossdesk_host_v1_read_identity");
        // Older qualified dev closures have no input proof. They may
        // still authenticate/signaling, but never assert input allowed.
        let input_granted = unsafe { module.symbol(c"sunday_crossdesk_host_v1_input_granted") };
        let paired_join = if deployment == SignalDeployment::OfficialApproved && !local_setup {
            unsafe { module.symbol(c"sunday_crossdesk_host_v1_seal_paired_join") }
        } else {
            None
        };
        // The normal official host alone can accept an interactive setup request.
        // Both exports are required; older builds still run their normal host.
        let local_password_setup = if deployment == SignalDeployment::OfficialApproved
            && !local_setup
        {
            let request = unsafe {
                module.symbol::<PasswordSetupRequest>(c"sunday_crossdesk_host_v1_request_local_password_setup")
            };
            let state = unsafe {
                module.symbol::<PasswordSetupState>(c"sunday_crossdesk_host_v1_local_password_setup_state")
            };
            request.zip(state).map(|(request, state)| LocalPasswordSetup { request, state })
        } else {
            None
        };
        // Optional @55/@56: do not change the old setter ABI/receipt or create a second host.
        let local_password_view = if deployment == SignalDeployment::OfficialApproved && !local_setup {
            let request = unsafe { module.symbol(c"sunday_crossdesk_host_v1_request_local_password_view") };
            let available = unsafe { module.symbol(c"sunday_crossdesk_host_v1_local_password_view_available") };
            request.zip(available).map(|(request, available)| LocalPasswordView { request, available })
        } else { None };
        let (local_password_card, password_input_policy) =
            if deployment == SignalDeployment::OfficialApproved && !local_setup {
                let show = unsafe { module.symbol(c"sunday_crossdesk_host_v1_show_local_password_card") };
                let refresh = unsafe { module.symbol(c"sunday_crossdesk_host_v1_refresh_local_password_card") };
                let hide = unsafe { module.symbol(c"sunday_crossdesk_host_v1_hide_local_password_card") };
                let card = show.zip(refresh).zip(hide)
                    .map(|((show,refresh),hide)| LocalPasswordCard { show,refresh,hide });
                (card, unsafe { module.symbol(c"sunday_crossdesk_host_v1_local_password_input_policy") })
            } else { (None,None) };
        let (local_password_editor, password_presentation, password_presence) =
            if deployment == SignalDeployment::OfficialApproved && !local_setup {
                let open = unsafe { module.symbol(c"sunday_crossdesk_host_v1_open_local_password_editor") };
                let refresh = unsafe { module.symbol(c"sunday_crossdesk_host_v1_refresh_local_password_editor") };
                let cancel = unsafe { module.symbol(c"sunday_crossdesk_host_v1_cancel_local_password_editor") };
                (open.zip(refresh).zip(cancel).map(|((open,refresh),cancel)| LocalPasswordEditor{open,refresh,cancel}),
                 unsafe {module.symbol(c"sunday_crossdesk_host_v1_local_password_card_presentation")},
                 unsafe {module.symbol(c"sunday_crossdesk_host_v1_local_password_presence")})
            } else { (None,None,None) };
        let bind_local_card_port = if deployment == SignalDeployment::OfficialApproved && !local_setup {
            unsafe { module.symbol(c"sunday_crossdesk_host_v1_bind_local_password_card_port") }
        } else { None };
        load!(stop, c"sunday_crossdesk_host_v1_request_stop");
        load!(destroy, c"sunday_crossdesk_host_v1_destroy");
        let run: Run = run;
        let profile = project_profile
            .as_os_str()
            .encode_wide()
            .collect::<Vec<_>>();
        let cfg = Configuration {
            size: size_of::<Configuration>() as u32,
            signal_port: signal_port.into(),
            profile_path: profile.as_ptr(),
            profile_path_len: profile.len(),
            signal_authority: signal_authority.as_ptr(),
            signal_authority_len: signal_authority.len(),
        };
        let host = NonZeroUsize::new(unsafe { create(&cfg) } as usize)
            .context("original CrossDesk rejected embedded startup")?;
        let inner = Arc::new(HostInner {
            _module: module,
            host,
            replace,
            read,
            input_granted,
            paired_join,
            local_password_setup,
            local_password_view,
            local_password_card,
            local_password_editor,
            password_presentation,
            password_presence,
            password_input_policy,
            bind_local_card_port,
            card_port_attempted: std::sync::atomic::AtomicBool::new(false),
            stop,
            destroy,
        });
        let live = Arc::clone(&inner);
        let worker = thread::Builder::new()
            .name("crossdesk-native-host".into())
            .spawn(move || unsafe { run(live.raw()) })?;
        Ok(Self {
            inner,
            worker: Some(worker),
        })
    }

    /// Only legal equivalent of registering this process's confined local native card in
    /// its existing Tauri parent. Does not read a password or start media.
    pub fn bind_private_card_from_launch(&self) -> PasswordCardLaunch {
        use crate::local_port_win::{Process,owner_connect_to_parent,parent_pid,pid};
        use std::os::windows::io::AsRawHandle;
        use std::sync::atomic::Ordering;
        let name=std::env::var_os("SUNDAY_CARD_PORT_NAME");
        let hwnd=std::env::var_os("SUNDAY_CARD_OWNER_HWND");
        if name.is_none() && hwnd.is_none(){return PasswordCardLaunch::NotRequested;}
        if self.inner.card_port_attempted.swap(true,Ordering::AcqRel){return PasswordCardLaunch::Unavailable;}
        let bound=(||{
            let name=name?.into_string().ok()?;
            let h=hwnd?.into_string().ok()?;
            if h.is_empty() || h.len()>20 || !h.bytes().all(|b|b.is_ascii_digit()){return None;}
            let owner_hwnd=h.parse::<u64>().ok().filter(|x|*x!=0)?;
            let bind=self.inner.bind_local_card_port?;
            let owner=Process::open(parent_pid().ok()?).ok()?;
            let endpoint=owner_connect_to_parent(&name,&owner).ok()?;
            let packet=LocalCardPortV1 {
                size:size_of::<LocalCardPortV1>() as u32,reserved:0,
                endpoint:endpoint.as_raw_handle() as usize as u64,
                owner_hwnd, owner_pid:owner.id(), broker_pid:pid(),
            };
            // This function owns only the endpoint argument during the call.
            // Native repeats peer checks and copies its confined handle before
            // reporting 0. Rust closes the short broker-side argument normally.
            (unsafe {bind(self.inner.raw(),&packet)} == 0).then_some(())
        })();
        if bound.is_some(){PasswordCardLaunch::Ready}else{PasswordCardLaunch::Unavailable}
    }

    /// Only from the trusted active pairing owner. Native admissions and
    /// in-flight remote inputs still require the original signed live handler.
    pub fn replace_current_native_pairs(&self, snapshot: &[(&str, &str)]) -> Result<()> {
        ensure!(snapshot.len() <= 64, "too many active native grants");
        let pairs = snapshot
            .iter()
            .map(|(wire, key)| Pair {
                wire: wire.as_ptr(),
                wire_len: wire.len(),
                native_trust_key: key.as_ptr(),
                native_trust_key_len: key.len(),
            })
            .collect::<Vec<_>>();
        ensure!(
            unsafe { (self.inner.replace)(self.inner.raw(), pairs.as_ptr(), pairs.len()) } == 0,
            "native pairing update denied"
        );
        Ok(())
    }

    pub fn supports_paired_join(&self) -> bool {
        self.inner.paired_join.is_some()
    }

    /// Only the authenticated native pairing broker after the two-party commit.
    /// The ABI has no plaintext output, configuration path or WebView command.
    pub fn seal_paired_join(&self, generation: u64, wire: &str, native_key: &str, session: &str,
                            modulus: &[u8; 256]) -> Result<[u8; 256]> {
        let seal = self.inner.paired_join.context("Native paired admission unavailable")?;
        let pair = Pair {
            wire: wire.as_ptr(), wire_len: wire.len(),
            native_trust_key: native_key.as_ptr(), native_trust_key_len: native_key.len(),
        };
        let mut out = [0u8; 256];
        let status = unsafe {
            seal(self.inner.raw(), generation, &pair, session.as_ptr(), session.len(),
                 modulus.as_ptr(), modulus.len(), out.as_mut_ptr(), out.len())
        };
        ensure!(status == 0 && out.iter().any(|b| *b != 0), "Native paired admission denied");
        Ok(out)
    }

    pub fn current_input_granted(&self, generation: u64, wire: &str, key: &str) -> bool {
        if generation == 0 || wire.len() > 64 || key.len() != 64 {
            return false;
        }
        self.inner.input_granted.is_some_and(|verify| unsafe {
            verify(self.inner.raw(), generation, wire.as_ptr(), wire.len(), key.as_ptr(), key.len()) == 1
        })
    }

    /// Structural support, not readiness or a successful password change.
    pub fn supports_local_password_setup(&self) -> bool {
        self.inner.local_password_setup.is_some()
    }

    /// Trusted local UI intent only. A successful return means queued, not confirmed.
    /// The native owner supplies the dialog and retains the password and server receipt.
    pub fn request_local_password_setup(&self) -> Result<()> {
        let setup = self.inner.local_password_setup.as_ref()
            .context("original host does not support live local password setup")?;
        ensure!(
            unsafe { (setup.request)(self.inner.raw()) } == 0,
            "original host did not accept local password setup"
        );
        Ok(())
    }

    /// This reports availability, not the password; -1 / unexpected values are unknown.
    pub fn supports_local_password_view(&self) -> bool { self.inner.local_password_view.is_some() }
    pub fn local_password_available(&self) -> Option<bool> {
        let view = self.inner.local_password_view.as_ref()?;
        match unsafe { (view.available)(self.inner.raw()) } {
            0 => Some(false), 1 => Some(true), _ => None
        }
    }
    pub fn request_local_password_view(&self) -> LocalPasswordViewRequest {
        let Some(view) = self.inner.local_password_view.as_ref() else { return LocalPasswordViewRequest::Unavailable };
        match unsafe { (view.request)(self.inner.raw()) } {
            0 => LocalPasswordViewRequest::Queued,
            -2 => LocalPasswordViewRequest::Busy,
            _ => LocalPasswordViewRequest::Unavailable,
        }
    }

    /// Local broker parent-pipe commands only; the DLL rechecks instant native
    /// owner HWND and geometry, foreground, login, and remote interaction gates.
    pub fn supports_local_password_card(&self) -> bool {
        self.inner.local_password_card.is_some() && self.inner.password_presentation.is_some()
    }
    pub fn supports_local_password_editor(&self) -> bool { self.inner.local_password_editor.is_some() }

    /// Legacy unknown (None) or a newer native passive presence fact.
    pub fn local_password_presence(&self) -> Option<Option<bool>> {
        let get = self.inner.password_presence?;
        Some(match unsafe {get(self.inner.raw())} { 1 => Some(false), 2 => Some(true), _ => None })
    }
    pub fn local_password_card_presentation(&self, id:u64) -> Option<&'static str> {
        let check=self.inner.password_presentation?;
        Some(match unsafe {check(self.inner.raw(), id)} { 1=>"pending", 2=>"visible", _=>"not-visible" })
    }
    pub fn local_password_editor_command(&self, verb:&str, a:&PasswordCardAnchor) -> &'static str {
        let Some(editor)=self.inner.local_password_editor.as_ref() else {return "unsupported";};
        let host=self.inner.raw();
        editor_status(match verb {
            "edit" => unsafe {(editor.open)(host,a)},
            "refresh" => unsafe {(editor.refresh)(host,a)},
            "cancel" => unsafe {(editor.cancel)(host,a.request_id)},
            _ => return "unavailable",
        })
    }

    pub fn local_password_card_command(&self, verb: &str, a: &PasswordCardAnchor) -> &'static str {
        let Some(card) = self.inner.local_password_card.as_ref() else { return "unsupported"; };
        let host = self.inner.raw();
        match verb {
            "show" => card_status(unsafe { (card.show)(host, a) }),
            "refresh" => card_status(unsafe { (card.refresh)(host, a) }),
            "hide" => card_status(unsafe { (card.hide)(host, a.request_id) }),
            _ => "invalid",
        }
    }
    /// Only confirmed, still-current non-secret uppercase mode can be used.
    pub fn uppercase_password_input_confirmed(&self, generation: u64) -> bool {
        generation != 0 && self.inner.password_input_policy.is_some_and(|read| unsafe {
            read(self.inner.raw(),generation) == 1
        })
    }

    /// Read the original outcome from the same live host, without touching credentials.
    pub fn local_password_setup_state(&self) -> Result<LocalPasswordSetupState> {
        let Some(setup) = self.inner.local_password_setup.as_ref() else {
            return Ok(LocalPasswordSetupState::Unavailable);
        };
        match unsafe { (setup.state)(self.inner.raw()) } {
            0 => Ok(LocalPasswordSetupState::Idle),
            1 => Ok(LocalPasswordSetupState::Waiting),
            2 => Ok(LocalPasswordSetupState::Confirmed),
            3 => Ok(LocalPasswordSetupState::Rejected),
            4 => Ok(LocalPasswordSetupState::Unknown),
            5 => Ok(LocalPasswordSetupState::NotSubmitted),
            _ => Err(anyhow::anyhow!("original local password setup state unavailable")),
        }
    }

    fn read_identity(&self) -> Result<Identity> {
        let mut identity = Identity {
            size: size_of::<Identity>() as u32,
            state: 0,
            generation: 0,
            signal_device_id: [0; 33],
            signal_login_key: [0; 65],
            native_trust_key: [0; 65],
        };
        ensure!(
            unsafe { (self.inner.read)(self.inner.raw(), &mut identity) } == 0,
            "native identity unavailable"
        );
        Ok(identity)
    }

    pub fn native_lifecycle_state(&self) -> Result<u32> {
        Ok(self.read_identity()?.state)
    }

    pub fn verified_original_identity(&self) -> Result<Option<VerifiedHost>> {
        let identity = self.read_identity()?;
        if identity.state != 3 || identity.generation == 0 {
            return Ok(None);
        }
        fn field(value: &[u8], length: usize, key: bool) -> Result<String> {
            let end = value
                .iter()
                .position(|x| *x == 0)
                .context("invalid native identity")?;
            let ascii = &value[..end];
            ensure!(
                !ascii.is_empty()
                    && end <= length
                    && (!key || end == length)
                    && ascii.iter().all(|b| if key {
                        b.is_ascii_digit() || (b'a'..=b'f').contains(b)
                    } else {
                        b.is_ascii_alphanumeric() || b"-_".contains(b)
                    }),
                "invalid native identity"
            );
            Ok(std::str::from_utf8(ascii)?.to_owned())
        }
        Ok(Some(VerifiedHost {
            state: identity.state,
            wss_generation: identity.generation,
            signal_device_id: field(&identity.signal_device_id, 32, false)?,
            signal_login_public_key: field(&identity.signal_login_key, 64, true)?,
            native_trust_public_key: field(&identity.native_trust_key, 64, true)?,
        }))
    }

    pub fn stop_and_join(mut self) -> Result<()> {
        unsafe {
            (self.inner.stop)(self.inner.raw());
        }
        if let Some(worker) = self.worker.take() {
            let status = worker
                .join()
                .map_err(|_| anyhow::anyhow!("native worker failed"))?;
            ensure!(status == 0, "owned original native worker result={status}");
        }
        Ok(())
    }
}

impl Drop for CrossDeskWindowsHost {
    fn drop(&mut self) {
        if self.worker.is_some() {
            unsafe {
                (self.inner.stop)(self.inner.raw());
            }
        }
    }
}
