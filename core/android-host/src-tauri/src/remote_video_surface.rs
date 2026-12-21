#![cfg(target_os = "android")]
//! Bridge to the Activity's single remote video Surface. No IPC command may
//! construct this sink directly; VideoSlot binds it to an authorized lease.
use jni::objects::{GlobalRef, JClass, JObject, JValue};
use jni::sys::{jint, jlong};
use jni::{JNIEnv, JavaVM};
use std::collections::VecDeque;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc, Mutex, MutexGuard, OnceLock, Weak,
};
use std::time::Instant;
use sunday_p2p::native_media_wire::PaintReceipt;
use tokio::sync::Notify;

const MAX_PENDING: usize = 24;
const MAX_PROOFS: usize = 4;
const BRIDGE: &str = "Android video Surface bridge unavailable";
static JAVA: OnceLock<(JavaVM, GlobalRef)> = OnceLock::new();
static CURRENT: Mutex<Option<Weak<SurfaceSink>>> = Mutex::new(None);

fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

#[derive(Clone, Copy)]
pub(crate) struct Rect {
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
}

#[derive(Clone)]
pub(crate) struct PaintProof {
    pub pts_us: u64,
    pub receipt: PaintReceipt,
    pub received_at: Instant,
    pub android_api_nanos: i64,
}

enum Owner {
    JavaDecoder,
    #[cfg(target_arch = "aarch64")]
    MiniRtc(crate::rtc_surface_session::SdkOutput),
}
impl Owner {
    fn java(&self) -> bool {
        matches!(self, Self::JavaDecoder)
    }
    fn detach(&mut self) {
        #[cfg(target_arch = "aarch64")]
        if let Self::MiniRtc(sdk) = self {
            sdk.detach();
        }
    }
}
struct State {
    owner: Owner,
    epoch: u64,
    active: bool,
    terminal: bool,
    pending: VecDeque<(u64, Option<PaintReceipt>)>,
    proofs: VecDeque<PaintProof>,
    latest: Option<u64>,
    painted: u64,
}

pub(crate) struct SurfaceSink {
    pub lease: u64,
    state: Mutex<State>,
    pub changed: Notify,
    ending: AtomicBool,
}

impl SurfaceSink {
    fn with_owner(lease: u64, owner: Owner) -> Arc<Self> {
        Arc::new(Self {
            lease,
            state: Mutex::new(State {
                owner,
                epoch: 0,
                active: false,
                terminal: false,
                pending: VecDeque::with_capacity(MAX_PENDING),
                proofs: VecDeque::with_capacity(MAX_PROOFS),
                latest: None,
                painted: 0,
            }),
            changed: Notify::new(),
            ending: AtomicBool::new(false),
        })
    }
    pub(crate) fn create(lease: u64) -> Arc<Self> {
        let new = Self::with_owner(lease, Owner::JavaDecoder);
        let mut current = lock(&CURRENT);
        let mut unbind_old = None;
        if let Some(previous) = current.as_ref().and_then(Weak::upgrade) {
            // Never let a stale Java call replace a newer native owner. Its
            // returned dead sink has no authority even if a delayed UI bind runs.
            let previous_sdk = !lock(&previous.state).owner.java();
            if previous_sdk {
                if previous.lease >= lease {
                    new.finish();
                    return new;
                }
                previous.finish();
                unbind_old = Some(previous.lease);
            }
        }
        *current = Some(Arc::downgrade(&new));
        drop(current);
        if let Some(old) = unbind_old {
            unbind(old);
        }
        new
    }

    #[cfg(target_arch = "aarch64")]
    pub(super) fn create_sdk(
        lease: u64,
        sdk: crate::rtc_surface_session::SdkOutput,
    ) -> Result<Arc<Self>, &'static str> {
        let new = Self::with_owner(lease, Owner::MiniRtc(sdk));
        let mut current = lock(&CURRENT);
        let mut unbind_old = None;
        if let Some(previous) = current.as_ref().and_then(Weak::upgrade) {
            if previous.lease >= lease {
                return Err("RTC surface lease superseded");
            }
            previous.finish();
            unbind_old = Some(previous.lease);
        }
        *current = Some(Arc::downgrade(&new));
        drop(current);
        if let Some(old) = unbind_old {
            unbind(old);
        }
        Ok(new)
    }

    #[cfg(target_arch = "aarch64")]
    fn current_sdk_state(&self) -> Result<MutexGuard<'_, State>, &'static str> {
        // Lock order is CURRENT -> state on every path. Holding the state
        // lock through native submission serializes replacement and teardown.
        let current = lock(&CURRENT);
        if !current
            .as_ref()
            .and_then(Weak::upgrade)
            .is_some_and(|current| std::ptr::eq(self, Arc::as_ptr(&current)))
        {
            return Err("RTC surface no longer selected");
        }
        let state = self
            .state
            .lock()
            .map_err(|_| "RTC surface guard unavailable")?;
        let Owner::MiniRtc(sdk) = &state.owner else {
            return Err("Wrong surface decoder");
        };
        if state.terminal || !sdk.live() {
            return Err("RTC surface grant ended");
        }
        Ok(state)
    }
    #[cfg(target_arch = "aarch64")]
    pub(super) fn sdk_epoch(&self) -> Result<Option<u64>, &'static str> {
        let state = self.current_sdk_state()?;
        Ok(state.active.then_some(state.epoch))
    }
    #[cfg(target_arch = "aarch64")]
    fn sdk_created(&self, epoch: u64, window: crate::rtc_surface_session::OwnedWindow) -> bool {
        let Ok(mut s) = self.current_sdk_state() else {
            return false;
        };
        if epoch == 0 || s.epoch != 0 {
            return false;
        }
        let Owner::MiniRtc(sdk) = &mut s.owner else {
            return false;
        };
        if !sdk.attach(window) {
            return false;
        }
        s.epoch = epoch;
        s.active = true;
        self.changed.notify_waiters();
        true
    }
    #[cfg(target_arch = "aarch64")]
    pub(super) fn submit_sdk(
        &self,
        epoch: u64,
        token: sunday_p2p::minirtc_render::SdkPicture,
    ) -> Result<sunday_p2p::minirtc_render::AndroidPictureOutput, &'static str> {
        let mut s = self.current_sdk_state()?;
        if epoch == 0 || !s.active || s.epoch != epoch {
            return Err("RTC surface epoch changed");
        }
        let Owner::MiniRtc(sdk) = &mut s.owner else {
            return Err("Wrong surface decoder");
        };
        match sdk.submit(epoch, token) {
            Ok(mode) => Ok(mode), // Buffer submitted only; never an SCV2 receipt.
            Err(reason) => {
                s.terminal = true;
                s.active = false;
                s.owner.detach();
                self.changed.notify_waiters();
                Err(reason)
            }
        }
    }

    #[cfg(target_arch = "aarch64")]
    pub(super) fn take_sdk_rendered(
        &self, epoch: u64,
    ) -> Option<sunday_p2p::minirtc_render::AndroidRenderedWitness> {
        let mut state = self.current_sdk_state().ok()?;
        if epoch == 0 || !state.active || state.epoch != epoch { return None; }
        match &mut state.owner {
            Owner::MiniRtc(output) => output.take_rendered(epoch),
            _ => None,
        }
    }

    fn callback_state(&self, epoch: u64, status: i32) {
        let mut s = lock(&self.state);
        if s.terminal || epoch == 0 {
            return;
        }
        if status == 1 && s.epoch == 0 && s.owner.java() {
            s.epoch = epoch;
            s.active = true;
        } else if (status != 1 && s.epoch == epoch)
            || (status == -2 && s.epoch == 0 && !s.owner.java())
        {
            s.owner.detach();
            s.active = false;
            s.terminal = true;
            s.pending.clear();
            s.proofs.clear();
        } else {
            return;
        }
        self.changed.notify_waiters();
    }

    pub(crate) fn epoch(&self) -> Result<Option<u64>, &'static str> {
        let s = lock(&self.state);
        if s.terminal {
            return Err("Android video Surface ended");
        }
        Ok(s.active.then_some(s.epoch))
    }

    fn callback_rendered(&self, epoch: u64, pts: u64, android_api_nanos: i64) {
        let received_at = Instant::now();
        let mut s = lock(&self.state);
        if !s.owner.java()
            || s.terminal
            || !s.active
            || s.epoch != epoch
            || s.latest.is_some_and(|last| pts <= last)
        {
            return;
        }
        let Some(index) = s.pending.iter().position(|x| x.0 == pts) else {
            return; // A dequeue, unmatched, or delayed previous-epoch callback is not proof.
        };
        let receipt = s.pending.remove(index).and_then(|x| x.1);
        s.pending.retain(|x| x.0 > pts);
        s.latest = Some(pts);
        s.painted = s.painted.saturating_add(1);
        if let Some(receipt) = receipt {
            if s.proofs.len() == MAX_PROOFS {
                // Do not silently substitute a different first/recovery proof.
                s.terminal = true;
                s.active = false;
                s.proofs.clear();
            } else {
                s.proofs.push_back(PaintProof {
                    pts_us: pts,
                    receipt,
                    received_at,
                    android_api_nanos,
                });
            }
        }
        self.changed.notify_waiters();
    }

    pub(crate) fn before_offer(&self, epoch: u64, pts: u64, receipt: Option<PaintReceipt>) -> bool {
        let mut s = lock(&self.state);
        if !s.owner.java()
            || s.terminal
            || !s.active
            || s.epoch != epoch
            || s.pending.len() >= MAX_PENDING
            || s.latest.is_some_and(|last| pts <= last)
            || s.pending.back().is_some_and(|x| x.0 >= pts)
        {
            return false;
        }
        s.pending.push_back((pts, receipt));
        true
    }

    pub(crate) fn cancel_offer(&self, pts: u64) {
        lock(&self.state).pending.retain(|x| x.0 != pts);
    }

    pub(crate) fn take_paint_proof(&self) -> Option<PaintProof> {
        let mut s = lock(&self.state);
        if s.active && !s.terminal {
            s.proofs.pop_front()
        } else {
            None
        }
    }

    pub(crate) fn latest_frame(&self) -> Option<(u64, u64)> {
        let s = lock(&self.state);
        if s.active && !s.terminal {
            s.latest.map(|p| (p, s.painted))
        } else {
            None
        }
    }

    pub(crate) fn finish(&self) -> bool {
        let mut s = lock(&self.state);
        s.owner.detach();
        s.active = false;
        s.terminal = true;
        s.pending.clear();
        s.proofs.clear();
        self.changed.notify_waiters();
        !self.ending.swap(true, Ordering::AcqRel)
    }
}

fn current(lease: jlong) -> Option<Arc<SurfaceSink>> {
    let lease = u64::try_from(lease).ok()?;
    lock(&CURRENT)
        .as_ref()
        .and_then(Weak::upgrade)
        .filter(|sink| sink.lease == lease)
}

pub(super) fn java_call<R>(
    f: impl FnOnce(&mut JNIEnv<'_>, &JClass<'_>) -> jni::errors::Result<R>,
) -> Result<R, &'static str> {
    let (vm, class) = JAVA.get().ok_or(BRIDGE)?;
    let mut env = vm.attach_current_thread().map_err(|_| BRIDGE)?;
    let class: &JClass<'_> = class.as_obj().into();
    let out = f(&mut env, class);
    if env.exception_check().unwrap_or(false) {
        let _ = env.exception_clear();
    }
    out.map_err(|_| BRIDGE)
}

#[cfg(all(target_os = "android", target_arch = "aarch64"))]
pub(super) fn java_vm() -> Option<std::ptr::NonNull<std::ffi::c_void>> {
    let (vm, _) = JAVA.get()?;
    std::ptr::NonNull::new(vm.get_java_vm_pointer().cast())
}

pub(crate) fn supports_avc() -> bool {
    java_call(|env, c| env.call_static_method(c, "supportsAvc", "()Z", &[])?.z()).unwrap_or(false)
}

pub(crate) fn bind(lease: u64, rect: Rect) -> Result<bool, &'static str> {
    bind_backend("bind", lease, rect)
}
#[cfg(target_arch = "aarch64")]
pub(super) fn bind_sdk(lease: u64, rect: Rect) -> Result<bool, &'static str> {
    bind_backend("bindSdk", lease, rect)
}
fn bind_backend(method: &'static str, lease: u64, rect: Rect) -> Result<bool, &'static str> {
    let lease = i64::try_from(lease).map_err(|_| BRIDGE)?;
    java_call(|env, c| {
        env.call_static_method(
            c,
            method,
            "(JIIII)Z",
            &[
                JValue::Long(lease),
                JValue::Int(rect.left),
                JValue::Int(rect.top),
                JValue::Int(rect.width),
                JValue::Int(rect.height),
            ],
        )?
        .z()
    })
}

pub(crate) fn unbind(lease: u64) {
    if let Ok(lease) = i64::try_from(lease) {
        let _ = java_call(|env, c| {
            env.call_static_method(c, "unbind", "(J)V", &[JValue::Long(lease)])?;
            Ok(())
        });
    }
}

pub(crate) fn configure(
    sink: &SurfaceSink,
    epoch: u64,
    width: u16,
    height: u16,
    sps_nal: &[u8],
    pps_nal: &[u8],
) -> Result<bool, &'static str> {
    let lease = i64::try_from(sink.lease).map_err(|_| BRIDGE)?;
    let epoch = i64::try_from(epoch).map_err(|_| BRIDGE)?;
    if !(1..=4092).contains(&sps_nal.len()) || !(1..=4092).contains(&pps_nal.len()) {
        return Err("Invalid AVC configuration");
    }
    let annex_b = |p: &[u8]| [[0, 0, 0, 1].as_slice(), p].concat();
    let sps = annex_b(sps_nal);
    let pps = annex_b(pps_nal);
    java_call(|env, c| {
        let a = JObject::from(env.byte_array_from_slice(&sps)?);
        let b = JObject::from(env.byte_array_from_slice(&pps)?);
        env.call_static_method(
            c,
            "configure",
            "(JJII[B[B)Z",
            &[
                JValue::Long(lease),
                JValue::Long(epoch),
                JValue::Int(width.into()),
                JValue::Int(height.into()),
                JValue::Object(&a),
                JValue::Object(&b),
            ],
        )?
        .z()
    })
}

pub(crate) fn offer(
    sink: &SurfaceSink,
    epoch: u64,
    pts: u64,
    key: bool,
    bytes: &[u8],
) -> Result<i32, &'static str> {
    let lease = i64::try_from(sink.lease).map_err(|_| BRIDGE)?;
    let epoch = i64::try_from(epoch).map_err(|_| BRIDGE)?;
    let pts = i64::try_from(pts).map_err(|_| BRIDGE)?;
    java_call(|env, c| {
        let data = JObject::from(env.byte_array_from_slice(bytes)?);
        env.call_static_method(
            c,
            "offer",
            "(JJ[BJZ)I",
            &[
                JValue::Long(lease),
                JValue::Long(epoch),
                JValue::Object(&data),
                JValue::Long(pts),
                JValue::Bool(key.into()),
            ],
        )?
        .i()
    })
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeRegister(
    mut env: JNIEnv,
    bridge: JObject,
) {
    if let Ok(class) = env.get_object_class(&bridge) {
        if let (Ok(vm), Ok(global)) = (env.get_java_vm(), env.new_global_ref(class)) {
            let _ = JAVA.set((vm, global));
        }
    }
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeSurfaceState(
    _env: JNIEnv,
    _bridge: JObject,
    lease: jlong,
    epoch: jlong,
    status: jint,
) {
    if let (Some(sink), Ok(epoch)) = (current(lease), u64::try_from(epoch)) {
        sink.callback_state(epoch, status);
    }
}

// The requested lease may have changed while the UI task was queued. Check
// the actual backend before changing the existing view or backing color.
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeAllowsOutput(
    _env: JNIEnv,
    _bridge: JObject,
    lease: jlong,
    sdk: jni::sys::jboolean,
) -> jni::sys::jboolean {
    let Some(sink) = current(lease) else {
        return jni::sys::JNI_FALSE;
    };
    let Ok(state) = sink.state.lock() else {
        return jni::sys::JNI_FALSE;
    };
    let appropriate = match &state.owner {
        Owner::JavaDecoder => sdk == jni::sys::JNI_FALSE,
        #[cfg(target_arch = "aarch64")]
        Owner::MiniRtc(output) => sdk == jni::sys::JNI_TRUE && output.live(),
    };
    if !state.terminal && appropriate {
        jni::sys::JNI_TRUE
    } else {
        jni::sys::JNI_FALSE
    }
}

#[cfg(target_arch = "aarch64")]
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeSdkSurfaceCreated(
    env: JNIEnv,
    _bridge: JObject,
    lease: jlong,
    epoch: jlong,
    surface: JObject,
) -> jni::sys::jboolean {
    let Some(sink) = current(lease) else {
        return jni::sys::JNI_FALSE;
    };
    let Ok(epoch) = u64::try_from(epoch) else {
        return jni::sys::JNI_FALSE;
    };
    let Some(owned) = crate::rtc_surface_session::OwnedWindow::from_surface(&env, &surface) else {
        return jni::sys::JNI_FALSE;
    };
    if sink.sdk_created(epoch, owned) {
        jni::sys::JNI_TRUE
    } else {
        jni::sys::JNI_FALSE
    }
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeFrameRendered(
    _env: JNIEnv,
    _bridge: JObject,
    lease: jlong,
    epoch: jlong,
    pts: jlong,
    api_nanos: jlong,
) {
    if let (Some(sink), Ok(epoch), Ok(pts)) =
        (current(lease), u64::try_from(epoch), u64::try_from(pts))
    {
        sink.callback_rendered(epoch, pts, api_nanos);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn proof(bytes: u8) -> PaintReceipt {
        let value = format!("{bytes:02x}").repeat(16);
        PaintReceipt::from_hex(&value).unwrap()
    }

    #[cfg(target_arch = "aarch64")]
    #[test]
    fn sdk_lane_can_never_accept_a_java_surface_or_paint_receipt() {
        let surface = SurfaceSink::with_owner(
            9010,
            Owner::MiniRtc(crate::rtc_surface_session::SdkOutput::new(Arc::new(|| {
                true
            }))),
        );
        // The previous decoder's surface-ready is not an ANativeWindow bind.
        surface.callback_state(33, 1);
        assert_eq!(surface.epoch(), Ok(None));
        // Test a logically attached SDK epoch without starting any Android
        // codec or creating a native window: neither Java offer nor paint is valid.
        {
            let mut s = lock(&surface.state);
            s.epoch = 33;
            s.active = true;
        }
        assert!(!surface.before_offer(33, 71, Some(proof(7))));
        surface.callback_rendered(33, 71, 100);
        assert!(surface.latest_frame().is_none());
        assert!(surface.take_paint_proof().is_none());
        surface.callback_state(32, 0);
        assert_eq!(surface.epoch(), Ok(Some(33)));
        surface.callback_state(33, 0);
        assert!(surface.epoch().is_err());
        surface.callback_state(34, 1);
        assert!(surface.epoch().is_err());
    }
    #[cfg(target_arch = "aarch64")]
    #[test]
    fn unusable_sdk_surface_without_first_attach_ends_the_pending_lease() {
        let surface = SurfaceSink::with_owner(
            9011,
            Owner::MiniRtc(crate::rtc_surface_session::SdkOutput::new(Arc::new(|| {
                true
            }))),
        );
        surface.callback_state(20, -2);
        assert!(surface.epoch().is_err());
        assert!(surface.take_paint_proof().is_none());
    }

    #[test]
    fn native_output_needs_actual_callback_with_current_epoch_and_offered_pts() {
        let surface = SurfaceSink::create(9001);
        surface.callback_state(7, 1);
        assert!(surface.before_offer(7, 61, Some(proof(3))));
        assert!(
            surface.take_paint_proof().is_none(),
            "queueing is not proof"
        );
        surface.callback_rendered(6, 61, i64::MIN);
        surface.callback_rendered(7, 62, i64::MIN);
        assert!(
            surface.take_paint_proof().is_none(),
            "stale or unrelated callbacks"
        );
        surface.callback_rendered(7, 61, -116);
        let notice = surface.take_paint_proof().unwrap();
        assert_eq!(notice.pts_us, 61);
        assert_eq!(notice.receipt.hex(), proof(3).hex());
        assert_eq!(notice.android_api_nanos, -116);
        surface.callback_rendered(7, 61, 1);
        assert!(
            surface.take_paint_proof().is_none(),
            "duplicate presentation"
        );
    }

    #[test]
    fn detaching_surface_retires_old_generation_and_new_lease_starts_blank() {
        let surface = SurfaceSink::create(9002);
        surface.callback_state(8, 1);
        assert!(surface.before_offer(8, 72, Some(proof(4))));
        surface.callback_state(8, 0);
        surface.callback_rendered(8, 72, 2);
        surface.callback_state(9, 1);
        assert!(surface.epoch().is_err());
        assert!(surface.take_paint_proof().is_none());
        assert!(surface.finish());
        assert!(!surface.finish());
        let next = SurfaceSink::create(9003);
        assert_eq!(next.epoch().unwrap(), None);
        next.callback_state(10, 1);
        assert!(next.before_offer(10, 73, Some(proof(5))));
        next.callback_rendered(9, 73, 3);
        assert!(next.take_paint_proof().is_none());
        next.callback_rendered(10, 73, 4);
        assert_eq!(next.take_paint_proof().unwrap().pts_us, 73);
    }
}
