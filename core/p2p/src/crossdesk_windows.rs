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
type PasswordSetupRequest = unsafe extern "C" fn(*mut c_void) -> i32;
type PasswordSetupState = unsafe extern "C" fn(*mut c_void) -> i32;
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

struct HostInner {
    _module: Arc<ExactModule>,
    host: NonZeroUsize,
    replace: Replace,
    read: ReadIdentity,
    input_granted: Option<InputGranted>,
    local_password_setup: Option<LocalPasswordSetup>,
    local_password_view: Option<LocalPasswordView>,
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
            local_password_setup,
            local_password_view,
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
