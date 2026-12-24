use jni::objects::{GlobalRef, JByteArray, JObject, JString, JValue};
use jni::sys::{jboolean, jbyteArray, jint, jlong, JNI_FALSE, JNI_TRUE};
use jni::{JNIEnv, JavaVM};
use std::sync::{
    atomic::{AtomicBool, AtomicU64, Ordering},
    Arc, Mutex,
};
use std::time::Instant;
use sunday_p2p::{Client, iroh::Endpoint, restore_wake::RelayWakeSession};

#[path = "old_owner_gate.rs"]
mod old_owner_gate;
type WakeSession = Arc<tokio::sync::Mutex<RelayWakeSession>>;
use tauri::{AppHandle, Emitter};

use crate::remote_video_surface::java_call;

const UNAVAILABLE: &str = "当前配对没有已验证的原生远控授权";
const EVENT: &str = "sunday-crossdesk-remote";
static NEXT: AtomicU64 = AtomicU64::new(0);
static ACTIVE: Mutex<Option<Session>> = Mutex::new(None);
#[path = "crossdesk_field_diagnostics.rs"] mod field_diagnostics;
static FIELD:Mutex<field_diagnostics::Book> = Mutex::new(field_diagnostics::Book::new());
pub(crate) fn close_with_diagnostics(handle:u64)->serde_json::Value {
    close(handle);
    FIELD.lock().map(|mut f|f.finish(handle)).unwrap_or(serde_json::Value::Null)
}

#[path = "crossdesk_link_recovery.rs"]
mod link_recovery;
use link_recovery::{Phase as RecoveryPhase, Scope as RecoveryScope};

struct TerminalOwner {
    app: AppHandle,
    parent_session: String,
    passive_wake: Option<WakeSession>,
    old_renderer_closed: bool,
    scope: RecoveryScope,
    transport: Arc<Client>,
    epoch_source: Arc<AtomicU64>,
    live: Arc<AtomicBool>,
}

impl TerminalOwner {
    fn timed_out(&self) -> bool {
        positive_timeout(&self.transport, &self.live)
    }

    fn at_epoch(&self, expected: u64) -> bool {
        self.epoch_source.load(Ordering::Acquire) == expected
    }

    fn matches(&self, handle: u64, epoch: u64) -> bool {
        self.scope.handle == handle && self.scope.epoch == epoch
    }
}

// Lock order where both are needed: ACTIVE then TERMINAL. No JNI, await, or
// transport I/O under either. One exact old native owner, not a history.
static TERMINAL: Mutex<Option<TerminalOwner>> = Mutex::new(None);

pub(crate) struct StopWake {
    handle: u64,
    epoch: u64,
    session: String,
    witness: WakeSession,
}
impl StopWake {
    pub(crate) fn borrow_unique(&self) -> Option<tokio::sync::OwnedMutexGuard<RelayWakeSession>> {
        Arc::clone(&self.witness).try_lock_owned().ok()
    }
}
fn exact_stop_witness(record: &TerminalOwner, client: &Arc<Client>, source: &Arc<AtomicU64>,
    epoch: u64, peer: &str, session: &str) -> bool {
    old_owner_gate::matches(&record.transport, client, &record.epoch_source, source,
        record.scope.epoch, source.load(Ordering::Acquire), epoch,
        &record.parent_session, session, &record.transport.peer, peer, &client.authenticated_peer(),
        record.scope.phase(Instant::now()) == Some(RecoveryPhase::Observing),
        record.live.load(Ordering::Acquire) && client.is_alive() && client.terminal_cause().is_none(),
        enabled() && record.passive_wake.is_some())
}
pub(crate) fn observe_stop_wake(client: &Arc<Client>, source: &Arc<AtomicU64>,
    epoch: u64, peer: &str, session: &str) -> Option<StopWake> {
    let slot=TERMINAL.lock().ok()?;
    let record=slot.as_ref().filter(|record| exact_stop_witness(record,client,source,epoch,peer,session))?;
    Some(StopWake { handle:record.scope.handle,epoch,session:session.to_owned(),
        witness:Arc::clone(record.passive_wake.as_ref()?) })
}
// Native owner and caller trust are held across this one synchronous hint.
// The original request and its retire receipt do not depend on the result.
pub(crate) fn with_current_stop_wake(permit: &StopWake, client: &Arc<Client>, source: &Arc<AtomicU64>,
    peer: &str, enqueue: &mut dyn FnMut() -> bool) -> bool {
    let Ok(slot)=TERMINAL.lock() else { return false; };
    if !slot.as_ref().is_some_and(|record| {
        record.scope.handle == permit.handle && exact_stop_witness(record,client,source,permit.epoch,peer,&permit.session)
            && record.passive_wake.as_ref().is_some_and(|live|Arc::ptr_eq(live,&permit.witness))
    }) {return false;}
    enqueue()
}


fn positive_timeout(transport: &Client, live: &AtomicBool) -> bool {
    !live.load(Ordering::Acquire)
        && transport.terminal_cause() == Some(sunday_p2p::link::ClientTerminalCause::TransportTimedOut)
}

fn native_timeout(owner: &Session) -> bool {
    owner.can_recover_link()
        && owner.epoch == owner.current_epoch.load(Ordering::Acquire)
        && positive_timeout(&owner.transport, &owner.live)
}

pub(crate) fn link_state(handle: u64, epoch: u64) -> serde_json::Value {
    use serde_json::json;
    let unknown = || json!({"state": "unknown"});
    if handle == 0 || epoch == 0 || !enabled() { return unknown(); }
    let Ok(active) = ACTIVE.lock() else { return unknown(); };
    if let Some(owner) = active.as_ref().filter(|s| s.handle == handle && s.epoch == epoch) {
        return if owner.current() { json!({"state": "live"}) }
        else if native_timeout(owner) { json!({"state": "timed-out", "resumeReady": false}) }
        else { json!({"state": "ended"}) };
    }
    let Ok(mut slot) = TERMINAL.lock() else { return unknown(); };
    let Some(record) = slot.as_ref().filter(|r| r.matches(handle, epoch)) else { return unknown(); };
    let phase = record.scope.phase(Instant::now());
    if phase.is_none() {
        slot.take();
        return json!({"state": "ended"});
    }
    if !record.at_epoch(epoch) { return json!({"state": "ended"}); }
    if phase == Some(RecoveryPhase::Observing) && record.live.load(Ordering::Acquire) {
        return json!({"state": "observing"});
    }
    if !record.timed_out() { return json!({"state": "ended"}); }
    match phase {
        Some(RecoveryPhase::Observing | RecoveryPhase::Closing) => json!({"state": "timed-out", "resumeReady": false}),
        Some(RecoveryPhase::Ready) => json!({"state": "timed-out", "resumeReady": true}),
        _ => json!({"state": "ended"}),
    }
}

pub(crate) fn owns_pending_recovery(peer: &str, source: &Arc<AtomicU64>) -> bool {
    let Ok(active) = ACTIVE.lock() else { return true; };
    if active.as_ref().is_some_and(|s| Arc::ptr_eq(&s.current_epoch, source)
        && s.transport.peer == peer && native_timeout(s))
    {
        return true;
    }
    let Ok(slot) = TERMINAL.lock() else { return true; };
    slot.as_ref().is_some_and(|r| Arc::ptr_eq(&r.epoch_source, source) && r.transport.peer == peer
        && r.at_epoch(r.scope.epoch) && match r.scope.phase(Instant::now()) {
            Some(RecoveryPhase::Observing) => r.live.load(Ordering::Acquire) || r.timed_out(),
            Some(_) => r.timed_out(),
            None => false,
        })
}

// No WebView-generated handle or peer can create a record. This non-clonable
// one-shot object exists only for one invocation of the actual dial command.
pub(crate) struct RecoveryClaim {
    handle: u64,
    epoch: u64,
    source: Arc<AtomicU64>,
}

impl RecoveryClaim {
    pub(crate) fn begin(peer: &str, epoch: u64, source: &Arc<AtomicU64>) -> Option<Self> {
        let mut slot = TERMINAL.lock().ok()?;
        let record = slot.as_mut()?;
        if !Arc::ptr_eq(&record.epoch_source, source) || !record.at_epoch(epoch)
            || record.scope.epoch != epoch || !record.timed_out() || record.transport.peer != peer
            || record.transport.authenticated_peer() != peer || !record.scope.claim(Instant::now())
        {
            return None;
        }
        Some(Self { handle: record.scope.handle, epoch, source: Arc::clone(source) })
    }

    fn matches_record(&self, record: &TerminalOwner) -> bool {
        record.matches(self.handle, self.epoch) && Arc::ptr_eq(&record.epoch_source, &self.source)
    }

    pub(crate) fn advance(&self, previous: Option<&Arc<Client>>) -> Option<u64> {
        let mut slot = TERMINAL.lock().ok()?;
        let record = slot.as_mut()?;
        if !self.matches_record(record) || !record.at_epoch(self.epoch) || !record.timed_out()
            || previous.is_some_and(|c| !Arc::ptr_eq(&record.transport, c))
        {
            return None;
        }
        let next = self.epoch.checked_add(1)?;
        if !record.scope.advance(next, Instant::now()) { return None; }
        self.source.compare_exchange(self.epoch, next, Ordering::AcqRel, Ordering::Acquire).ok()?;
        Some(next)
    }

    pub(crate) fn still_owns_attempt(&self, epoch: u64) -> bool {
        TERMINAL.lock().ok().is_some_and(|slot| slot.as_ref().is_some_and(|r|
            self.matches_record(r) && r.at_epoch(epoch) && r.timed_out()
            && r.scope.phase(Instant::now()) == Some(RecoveryPhase::Claimed(Some(epoch)))))
    }

    pub(crate) fn publish(&self, epoch: u64, publish_selected: impl FnOnce()) -> bool {
        let Ok(mut slot) = TERMINAL.lock() else { return false; };
        if !slot.as_ref().is_some_and(|r| self.matches_record(r) && r.at_epoch(epoch)
            && r.timed_out() && r.scope.phase(Instant::now()) == Some(RecoveryPhase::Claimed(Some(epoch))))
        {
            return false;
        }
        publish_selected();
        slot.take();
        true
    }
}

impl Drop for RecoveryClaim {
    fn drop(&mut self) {
        if let Ok(mut slot) = TERMINAL.lock() {
            if slot.as_ref().is_some_and(|r| self.matches_record(r)) { slot.take(); }
        }
    }
}

fn cancel_terminal(handle: Option<u64>) {
    if let Ok(mut slot) = TERMINAL.lock() {
        if slot.as_ref().is_some_and(|r| handle.is_none_or(|n| r.scope.handle == n)) { slot.take(); }
    }
}

pub(crate) fn revoke_transport_owner(peer: &str) {
    let handle = ACTIVE.lock().ok().and_then(|mut slot| {
        if let Ok(mut terminal) = TERMINAL.lock() {
            if terminal.as_ref().is_some_and(|r| r.transport.peer == peer) { terminal.take(); }
        }
        let owner = slot.as_mut().filter(|s| s.transport.peer == peer)?;
        owner.input.stop();
        let old = slot.take()?;
        Some(old.handle)
    });
    if let Some(handle) = handle { let _ = close_java_handle(handle); }
}


pub(crate) fn disconnect_before(source: &Arc<AtomicU64>, next_epoch: u64) {
    let handle = ACTIVE.lock().ok().and_then(|mut slot| {
        if let Ok(mut terminal) = TERMINAL.lock() {
            if terminal.as_ref().is_some_and(|r| Arc::ptr_eq(&r.epoch_source, source)
                && r.scope.epoch < next_epoch) { terminal.take(); }
        }
        let owner = slot.as_mut().filter(|s| Arc::ptr_eq(&s.current_epoch, source) && s.epoch < next_epoch)?;
        owner.input.stop();
        Some(slot.take()?.handle)
    });
    if let Some(handle) = handle { let _ = close_java_handle(handle); }
}

#[path = "crossdesk_input_lease.rs"]
mod input_lease;
use input_lease::{InputLease, INPUT_POLL, INPUT_TIMEOUT, INPUT_MAX_PENDING, input_poll_delay};
use futures_util::{stream::FuturesUnordered, StreamExt};

#[path = "crossdesk_link_scope.rs"]
mod link_scope;

#[derive(Clone)]
struct Session {
    app: AppHandle,
    transport: Arc<Client>,
    endpoint_for_wake: Option<Endpoint>,
    passive_wake: Option<WakeSession>,
    parent_session: String,
    handle: u64,
    epoch: u64,
    current_epoch: Arc<AtomicU64>,
    live: Arc<AtomicBool>,
    registration: Option<Arc<SigningScope>>,
    managed: bool,
    // 说明：(只收当前受信连接上的单次密文，原生 SDK 校验输入，网页、日志和磁盘不接触凭据)。
    managed_ticket: Option<String>,
    managed_refresh: Option<(String, String, String)> ,
    managed_binding_started: bool,
    managed_bound: bool,
    managed_input_seen: bool,
    local_signal: Option<Arc<sunday_p2p::crossdesk_signal::LocalSignal>>,
    signed_login: bool,
    intent_requested: bool,
    pending_intent: Option<String>,
    approval_spent: bool,
    join_accepted: bool,
    input: InputLease,
}

impl Session {
    // 说明：(换网只允许已收到有效输入许可的托管连接参与原有超时恢复流程)。
    fn can_recover_link(&self) -> bool {
        (self.registration.is_some() && self.join_accepted) ||
            (self.managed && self.managed_bound && self.managed_input_seen)
    }
    fn input_route_ready(&self) -> bool {
        self.join_accepted || (self.managed && self.managed_bound)
    }

    fn current(&self) -> bool {
        link_scope::current(
            self.epoch,
            self.current_epoch.load(Ordering::Acquire),
            self.live.load(Ordering::Acquire),
        )
    }
}

#[derive(Clone, Copy, serde::Deserialize)]
pub(crate) struct CssBox {
    left: f64,
    top: f64,
    width: f64,
    height: f64,
}

#[derive(serde::Deserialize)]
pub(crate) struct Viewport {
    #[serde(flatten)]
    bounds: CssBox,
    clip: Option<CssBox>,
    // 说明：(仅显式缩放携带归一化裁切，不放宽窗口边界)。
    crop: Option<CssBox>,
}

fn valid_box(rect: CssBox) -> bool {
    [rect.left, rect.top, rect.width, rect.height]
        .into_iter()
        .all(|n| n.is_finite() && (0.0..=16_384.0).contains(&n))
        && rect.width > 0.0
        && rect.height > 0.0
        && rect.left + rect.width <= 16_384.0
        && rect.top + rect.height <= 16_384.0
}

impl Viewport {
    fn validate(&self) -> Option<CssBox> {
        let r = self.bounds;
        if !valid_box(r) {
            return None;
        }
        if let Some(c) = self.clip {
            if !valid_box(c)
                || r.left < c.left
                || r.top < c.top
                || r.left + r.width > c.left + c.width
                || r.top + r.height > c.top + c.height
            {
                return None; // Do not lie about cropping the original native Surface.
            }
        }
        Some(r)
    }
}

pub(crate) fn enabled() -> bool {
    option_env!("SUNDAY_REMOTE_BACKEND") == Some("crossdesk-original")
}

pub(crate) async fn open(
    app: AppHandle,
    transport: Arc<Client>,
    endpoint_for_wake: Option<Endpoint>,
    peer: &str,
    session: &str,
    epoch: u64,
    current_epoch: Arc<AtomicU64>,
    live: Arc<AtomicBool>,
    managed: bool,
) -> Result<u64, &'static str> {
    // The remote desktop is authorized by this pinned link and by its own
    // Core enrollment/lease, not by availability of chat or the Agent.
    if epoch > 9_007_199_254_740_991 || !enabled() || !link_scope::admits(
        peer, &transport.peer, &transport.authenticated_peer(), epoch,
        live.load(Ordering::Acquire), transport.resume_ticket().is_ok(),
    ) {
        return Err(UNAVAILABLE);
    }
    let handle = NEXT
        .fetch_update(Ordering::AcqRel, Ordering::Acquire, |n| {
            n.checked_add(1).filter(|v| *v <= 9_007_199_254_740_991)
        })
        .map_err(|_| UNAVAILABLE)?
        + 1;
    {
        let mut slot = ACTIVE.lock().map_err(|_| UNAVAILABLE)?;
        let next = Session {
            app,
            transport,
            endpoint_for_wake,
            passive_wake: None,
            parent_session: session.to_owned(),
            handle,
            epoch,
            current_epoch,
            live,
            registration: None,
            managed,
            managed_ticket: None,
            managed_refresh: None,
            managed_binding_started: false,
            managed_bound: false,
            managed_input_seen: false,
            local_signal: None,
            signed_login: false,
            intent_requested: false,
            pending_intent: None,
            approval_spent: false,
            join_accepted: false,
            input: InputLease::default(),
        };
        if slot.is_some() || !next.current() {
            return Err(UNAVAILABLE);
        }
        // A validated new native owner on this selected link supersedes its
        // prior passive observation; old completion cannot affect it.
        let mut terminal = TERMINAL.lock().map_err(|_| UNAVAILABLE)?;
        if terminal.as_ref().is_some_and(|r| Arc::ptr_eq(&r.epoch_source, &next.current_epoch)
            && r.scope.epoch <= next.epoch
            && r.scope.phase(Instant::now()) == Some(RecoveryPhase::Observing))
        {
            terminal.take();
        }
        if let Ok(mut f)=FIELD.lock(){f.begin(handle,epoch);}
        *slot = Some(next);
    }
    // Drop on cancellation as well as on either direction of an epoch change.
    struct Pending(u64);
    impl Drop for Pending {
        fn drop(&mut self) {
            if self.0 != 0 {
                close(self.0)
            }
        }
    }
    let mut pending = Pending(handle);
    // 说明：(跨 JNI/信令启动失败用固定阶段，不把原始错误交给界面)。
    let qualified = if managed {
        qualify_managed_open(handle, peer, session, epoch).await
    } else {
        qualify_open(handle, peer, session, epoch).await
    };
    if let Err(stage) = qualified {
        let _ = java_call(|env, cls| {
            let stage = JObject::from(env.new_string(stage)?);
            env.call_static_method(cls, "logCrossDeskStage", "(Ljava/lang/String;)V", &[JValue::Object(&stage)])?;
            Ok(())
        });
        return Err(stage);
    }
    pending.0 = 0;
    Ok(handle)
}

use std::path::Path;
use std::time::Duration;
use sunday_p2p::iroh::SecretKey;

#[path = "crossdesk_login.rs"]
mod login;
use login::{encoded_public, is_hex, load_signer, proper_login, valid_id, SigningScope};

fn string_ref(env: &mut JNIEnv<'_>, obj: JObject<'_>) -> jni::errors::Result<Option<String>> {
    if obj.is_null() {
        return Ok(None);
    }
    let s = JString::from(obj);
    let val: String = env.get_string(&s)?.into();
    Ok(Some(val))
}
// The view's version is only a routing hint. The owner which can
// start an original public session is the current authenticated paired
// broker, after its original remote host really logged in to that service.
async fn qualify_managed_open(
    handle: u64,
    peer: &str,
    parent: &str,
    epoch: u64,
) -> Result<(), &'static str> {
    let active = ACTIVE.lock().ok().and_then(|state| {
        state.as_ref().filter(|s| s.handle == handle && s.epoch == epoch && s.current() && s.managed).cloned()
    }).ok_or("android-link")?;
    let value = active.transport.call_with_timeout("crossdesk/managed-target",
        serde_json::json!({"sessionId":parent,"pairedJoin":1}), Duration::from_secs(5))
        .await.map_err(|_| "android-enroll")?;
    let target = value.get("transmissionId").and_then(|x| x.as_str())
        .filter(|id| id.len()==9 && id.bytes().all(|b| b.is_ascii_digit())).ok_or("android-enroll")?;
    let ticket = value.get("joinTicket").and_then(|x| x.as_str())
        .filter(|t| is_hex(t, 64)).ok_or("android-enroll")?;
    if !value.as_object().is_some_and(|o| o.len() == 4)
        || value.get("realm").and_then(|x| x.as_str()) != Some("api.crossdesk.cn")
        || value.get("port").and_then(|x| x.as_u64()) != Some(9099)
        || !current(handle) {
        return Err("android-enroll");
    }
    {
        let mut slot = ACTIVE.lock().map_err(|_| "android-link")?;
        let owner = slot.as_mut().filter(|s| s.current() && s.managed && s.handle == handle
            && s.epoch == epoch && s.parent_session == parent && !s.managed_binding_started
            && s.managed_ticket.is_none() && Arc::ptr_eq(&s.transport, &active.transport))
            .ok_or("android-link")?;
        owner.managed_ticket = Some(ticket.to_owned());
    }
    let ready = java_call(|env, cls| {
        let p = JObject::from(env.new_string(peer)?);
        let s = JObject::from(env.new_string(parent)?);
        let target = JObject::from(env.new_string(target)?);
        env.call_static_method(
            cls, "openManagedCrossDesk",
            "(JJLjava/lang/String;Ljava/lang/String;Ljava/lang/String;)Z",
            &[JValue::Long(handle as jlong), JValue::Long(epoch as jlong),
              JValue::Object(&p), JValue::Object(&s), JValue::Object(&target)],
        )?.z()
    }).map_err(|_| "android-view-owner")?;
    if !ready || !current(handle) { return Err("android-view-owner"); }
    Ok(())
}

// Java supplies the official client's own original registration result
// and its associated DeviceTrust public key, not the WebView. Bind grants
// no input. The Windows original host must verify the challenge for the
// same session and native generation before input-state returns true.
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeBindPairedCrossDesk(
    mut env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    epoch: jlong,
    controller: JString,
    trust: JString,
    join_key: JString,
    retry: jboolean,
    completion: JObject,
) -> jboolean {
    if handle <= 0 || epoch <= 0 || completion.is_null() || controller.is_null() || trust.is_null() || join_key.is_null() {
        return JNI_FALSE;
    }
    let Ok(controller) = env.get_string(&controller) else { return JNI_FALSE; };
    let controller: String = controller.into();
    let Ok(trust) = env.get_string(&trust) else { return JNI_FALSE; };
    let trust: String = trust.into();
    let Ok(join_key) = env.get_string(&join_key) else { return JNI_FALSE; };
    let join_key: String = join_key.into();
    if !(3..=20).contains(&controller.len()) || !controller.bytes().all(|b| b.is_ascii_digit())
        || !is_hex(&join_key, 512) || !is_hex(&trust, 64) || trust.bytes().all(|x| x == b'0') {
        return JNI_FALSE;
    }
    let (Ok(vm), Ok(completion)) = (env.get_java_vm(), env.new_global_ref(completion)) else {
        return JNI_FALSE;
    };
    let refresh=retry==JNI_TRUE;
    let Some((transport, parent, ticket)) = ACTIVE.lock().ok().and_then(|mut slot| {
        let owner = slot.as_mut().filter(|s| s.current() && s.handle == handle as u64
            && s.epoch == epoch as u64 && s.managed && !s.managed_input_seen)?;
        let ticket = if refresh {
            if !owner.managed_binding_started || !owner.managed_bound { return None; }
            let (ticket, id, key)=owner.managed_refresh.take()?;
            if controller!=id || trust!=key {return None;}
            owner.managed_bound=false;
            ticket
        } else {
            if owner.managed_binding_started || owner.managed_bound {return None;}
            owner.managed_binding_started=true;
            owner.managed_ticket.take()?
        };
        Some((Arc::clone(&owner.transport), owner.parent_session.clone(), ticket))
    }) else { return JNI_FALSE; };
    tauri::async_runtime::spawn(async move {
        let sealed = transport.call_with_timeout("crossdesk/managed-bind", serde_json::json!({
            "sessionId":parent, "controllerId":controller, "nativeTrustPublicKey":trust,
            "joinKey":join_key, "joinTicket":ticket,
        }), Duration::from_secs(5)).await.ok().and_then(|v| {
            let o = v.as_object()?;
            if o.len()!=(if refresh {2} else {3}) || o.get("accepted")?.as_bool()!=Some(true) { return None; }
            let envelope = o.get("sealedJoin")?.as_str()?;
            if !is_hex(envelope,512) {return None;}
            let next=if refresh {None} else {
                let next=o.get("refreshTicket")?.as_str()?;
                if !is_hex(next,64) || next==ticket {return None;}
                Some((next.to_owned(),controller,trust))
            };
            Some((envelope.to_owned(),next))
        });
        let still_owned = sealed.is_some() && ACTIVE.lock().ok().is_some_and(|mut slot| {
            let Some(owner) = slot.as_mut().filter(|s| s.current() && s.handle == handle as u64
                && s.epoch == epoch as u64 && s.managed && s.parent_session == parent
                && s.managed_binding_started && !s.managed_bound && Arc::ptr_eq(&s.transport, &transport))
                else { return false; };
            owner.managed_refresh=sealed.as_ref().and_then(|(_,next)|next.clone());
            owner.managed_bound = true;
            true
        });
        if let Ok(mut env) = vm.attach_current_thread() {
            let issued = sealed.filter(|_| still_owned && current(handle as u64))
                .and_then(|(s,_)| env.new_string(s).ok()).map(JObject::from);
            let no = JObject::null();
            let _ = env.call_method(completion.as_obj(), "accept", "(Ljava/lang/Object;)V",
                &[JValue::Object(issued.as_ref().unwrap_or(&no))]);
            if env.exception_check().unwrap_or(false) { let _ = env.exception_clear(); }
        }
    });
    JNI_TRUE
}

async fn qualify_open(
    handle: u64,
    peer: &str,
    parent: &str,
    epoch: u64,
) -> Result<(), &'static str> {
    let active = ACTIVE
        .lock()
        .ok()
        .and_then(|s| {
            s.as_ref()
                .filter(|a| a.handle == handle && a.current())
                .cloned()
        })
        .ok_or("android-link")?;
    let actor = tauri::async_runtime::spawn_blocking(move || {
        let base = java_call(|env, cls| {
            let out = env
                .call_static_method(
                    cls,
                    "crossDeskSigningDirectory",
                    "()Ljava/lang/String;",
                    &[],
                )?
                .l()?;
            string_ref(env, out)
        }).map_err(|_| "android-signer")?
        .ok_or("android-signer")?;
        load_signer(Path::new(&base)).map_err(|_| "android-signer")
    })
    .await
    .map_err(|_| "android-signer")??;
    if !current(handle) {
        return Err("android-signer");
    }
    let public = encoded_public(&actor);
    let meta = active
        .transport
        .call_with_timeout(
            "crossdesk/native-enroll",
            serde_json::json!({"sessionId":parent, "loginPublicKey":public}),
            Duration::from_secs(5),
        )
        .await
        .map_err(|_| "android-enroll")?;
    let realm = meta
        .get("realm")
        .and_then(|v| v.as_str())
        .ok_or("android-enroll")?;
    let port = meta
        .get("port")
        .and_then(|v| v.as_u64())
        .filter(|v| (1..=65535).contains(v))
        .ok_or("android-enroll")?;
    let id = meta
        .get("registeredControllerId")
        .and_then(|v| v.as_str())
        .filter(|v| valid_id(v))
        .ok_or("android-enroll")?;
    let dest = meta
        .get("transmissionId")
        .and_then(|v| v.as_str())
        .filter(|v| valid_id(v))
        .ok_or("android-enroll")?;
    if !current(handle)
        || !(1..=253).contains(&realm.len())
        || !realm
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-'))
        || meta.get("registeredWssPublicKey").and_then(|v| v.as_str()) != Some(public.as_str())
    {
        return Err("android-enroll");
    }
    let controller = id.to_owned();
    let trust = tauri::async_runtime::spawn_blocking(move || {
        java_call(|env, cls| {
            let name = JObject::from(env.new_string(controller)?);
            let out = env
                .call_static_method(
                    cls,
                    "crossDeskOriginalTrust",
                    "(JJLjava/lang/String;)Ljava/lang/String;",
                    &[
                        JValue::Long(handle as jlong),
                        JValue::Long(epoch as jlong),
                        JValue::Object(&name),
                    ],
                )?
                .l()?;
            string_ref(env, out)
        }).map_err(|_| "android-trust")
    })
    .await
    .map_err(|_| "android-trust")??
    .ok_or("android-trust")?;
    if !current(handle)
        || !is_hex(&trust, 64)
        || trust == public
        || trust.bytes().all(|x| x == b'0')
    {
        return Err("android-trust");
    }
    let bound = active
        .transport
        .call_with_timeout(
            "crossdesk/native-bind",
            serde_json::json!({"sessionId":parent,"nativeTrustPublicKey":trust}),
            Duration::from_secs(5),
        )
        .await
        .map_err(|_| "android-bind")?;
    if bound.get("accepted").and_then(|v| v.as_bool()) != Some(true) {
        return Err("android-bind");
    }
    // 说明：(本次原生会话复用同一个已配对的 Iroh Client)。
    let certificate = meta.get("localSignalCertificate").and_then(|v| v.as_str());
    let local_signal = if let Some(pem) = certificate {
        if realm != "127.0.0.1" || pem.len() > 4096 {
            return Err("android-signal-tunnel");
        }
        Some(Arc::new(
            active
                .transport
                .crossdesk_signal(parent)
                .await
                .map_err(|_| "android-signal-tunnel")?,
        ))
    } else {
        None
    };
    let local_port = local_signal
        .as_ref()
        .map_or(port, |signal| u64::from(signal.port()));
    let args = serde_json::json!({"realm":realm,"port":local_port,"registeredControllerId":id,
        "registeredWssPublicKey":public,"transmissionId":dest,"localSignalCertificate":certificate})
    .to_string();
    {
        let mut slot = ACTIVE.lock().map_err(|_| "android-view-owner")?;
        let s = slot
            .as_mut()
            .filter(|s| s.handle == handle && s.current())
            .ok_or("android-view-owner")?;
        s.registration = Some(Arc::new(SigningScope {
            actor,
            controller: id.to_owned(),
            public,
        }));
        s.local_signal = local_signal;
    }
    let ready = java_call(|env, cls| {
        let p = JObject::from(env.new_string(peer)?);
        let s = JObject::from(env.new_string(parent)?);
        let m = JObject::from(env.new_string(args)?);
        env.call_static_method(
            cls,
            "openEnrolledCrossDesk",
            "(JJLjava/lang/String;Ljava/lang/String;Ljava/lang/String;)Z",
            &[
                JValue::Long(handle as jlong),
                JValue::Long(epoch as jlong),
                JValue::Object(&p),
                JValue::Object(&s),
                JValue::Object(&m),
            ],
        )?
        .z()
    }).map_err(|_| "android-view-owner")?;
    if !ready || !current(handle) {
        return Err("android-view-owner");
    }
    Ok(())
}
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskSign(
    env: JNIEnv,
    _class: JObject,
    id: jlong,
    epoch: jlong,
    payload: JByteArray,
) -> jbyteArray {
    let null = std::ptr::null_mut();
    if id <= 0
        || epoch <= 0
        || !enabled()
        || payload.is_null()
        || !matches!(env.get_array_length(&payload), Ok(1..=1024))
    {
        return null;
    }
    let Ok(bytes) = env.convert_byte_array(payload) else {
        return null;
    };
    let Ok(mut slot) = ACTIVE.lock() else {
        return null;
    };
    let Some(s) = slot.as_mut().filter(|s| {
        s.current() && s.handle == id as u64 && s.epoch == epoch as u64 && !s.intent_requested
    }) else {
        return null;
    };
    let Some(scope) = s
        .registration
        .as_ref()
        .filter(|scope| proper_login(&bytes, scope))
    else {
        return null;
    };
    let Ok(result) = env.byte_array_from_slice(&scope.actor.sign(&bytes).to_bytes()) else {
        return null;
    };
    if !s.current() {
        return null;
    }
    s.signed_login = true;
    result.into_raw()
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskTakeIntent(
    env: JNIEnv,
    _origin: JObject,
    id: jlong,
    epoch: jlong,
    callback: JObject,
) -> jboolean {
    if !enabled() || id <= 0 || epoch <= 0 || callback.is_null() {
        return JNI_FALSE;
    }
    let (Ok(vm), Ok(cb)) = (env.get_java_vm(), env.new_global_ref(callback)) else {
        return JNI_FALSE;
    };
    let Some(s) = ACTIVE.lock().ok().and_then(|mut slot| {
        let a = slot.as_mut().filter(|s| {
            s.current()
                && s.handle == id as u64
                && s.epoch == epoch as u64
                && s.signed_login
                && !s.intent_requested
        })?;
        a.intent_requested = true;
        Some(a.clone())
    }) else {
        return JNI_FALSE;
    };
    tauri::async_runtime::spawn(async move {
        let mut token = None;
        if current(s.handle) {
            token = s
                .transport
                .call_with_timeout(
                    "crossdesk/verified-intent",
                    serde_json::json!({"sessionId":s.parent_session}),
                    Duration::from_secs(5),
                )
                .await
                .ok()
                .and_then(|v| {
                    v.get("intentHandle")
                        .and_then(|v| v.as_str())
                        .filter(|v| valid_wss_intent(v))
                        .map(str::to_owned)
                });
        }
        let issued = ACTIVE.lock().ok().and_then(|mut slot| {
            let a = slot
                .as_mut()
                .filter(|a| a.handle == s.handle && a.current() && a.intent_requested)?;
            let t = token?;
            a.pending_intent = Some(t.clone());
            Some(t)
        });
        if let Ok(mut e) = vm.attach_current_thread() {
            let got = issued
                .filter(|_| current(s.handle))
                .and_then(|t| e.new_string(t).ok())
                .map(JObject::from);
            let no = JObject::null();
            let val = got.as_ref().unwrap_or(&no);
            let _ = e.call_method(
                cb.as_obj(),
                "accept",
                "(Ljava/lang/Object;)V",
                &[JValue::Object(val)],
            );
            if e.exception_check().unwrap_or(false) {
                let _ = e.exception_clear();
            }
        }
    });
    JNI_TRUE
}

fn current(handle: u64) -> bool {
    ACTIVE
        .lock()
        .ok()
        .and_then(|s| {
            s.as_ref()
                .map(|current| current.handle == handle && current.current())
        })
        .unwrap_or(false)
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskScopeCurrent(
    _env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    epoch: jlong,
) -> jboolean {
    if handle <= 0 || epoch <= 0 || !enabled() {
        return JNI_FALSE;
    }
    let matched = ACTIVE.lock().ok().is_some_and(|slot| {
        slot.as_ref().is_some_and(|selected| {
            selected.handle == handle as u64 && selected.epoch == epoch as u64 && selected.current()
        })
    });
    if matched {
        JNI_TRUE
    } else {
        JNI_FALSE
    }
}

// Android already closed the view owner. Do not enter Java from its pause callback.
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskSuspend(
    _env: JNIEnv,
    _origin: JObject,
) {
    if enabled() {
        if let Ok(mut active) = ACTIVE.lock() {
            active.take();
            cancel_terminal(None);
        }
    }
}

fn valid_wss_intent(input: &str) -> bool {
    input.len() == 32
        && input
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

// This JNI method is reachable only from the app-owned Android bridge. The
// verified original WSS callback supplies its opaque intent, never the UI.
// Re-use the exact current Iroh client, not a freshly resolved handset peer.
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeApproveCrossDeskIntent(
    mut env: JNIEnv,
    _origin: JObject,
    id: jlong,
    intent: JString,
    completion: JObject,
) -> jboolean {
    if !enabled() || id <= 0 || completion.is_null() || intent.is_null() {
        return JNI_FALSE;
    }
    let Ok(text) = env.get_string(&intent) else {
        return JNI_FALSE;
    };
    let Ok(token) = text.to_str().map(str::to_owned) else {
        return JNI_FALSE;
    };
    drop(text);
    if !valid_wss_intent(&token) {
        return JNI_FALSE;
    }
    let (Ok(vm), Ok(completion)) = (env.get_java_vm(), env.new_global_ref(completion)) else {
        return JNI_FALSE;
    };
    let Some(selected) = ACTIVE.lock().ok().and_then(|mut slot| {
        let live = slot.as_mut().filter(|s| {
            s.handle == id as u64 && s.current() && s.intent_requested && !s.approval_spent
        })?;
        if live.pending_intent.as_deref() != Some(token.as_str()) {
            return None;
        }
        live.pending_intent.take();
        live.approval_spent = true;
        Some(live.clone())
    }) else {
        return JNI_FALSE;
    };
    tauri::async_runtime::spawn(async move {
        let mut accepted = false;
        if current(selected.handle) {
            let request =
                serde_json::json!({"sessionId":selected.parent_session,"intentHandle":token});
            accepted = selected
                .transport
                .call_with_timeout(
                    "crossdesk/paired-join",
                    request,
                    std::time::Duration::from_secs(5),
                )
                .await
                .ok()
                .and_then(|reply| reply.get("accepted").and_then(|v| v.as_bool()))
                == Some(true)
                && current(selected.handle);
        }
        if accepted {
            accepted = ACTIVE.lock().ok().is_some_and(|mut slot| {
                let Some(a) = slot.as_mut().filter(|a| {
                    a.handle == selected.handle && a.epoch == selected.epoch && a.current()
                }) else {
                    return false;
                };
                a.join_accepted = true;
                if let Some(endpoint)=a.endpoint_for_wake.take() {
                    // Already admitted by our real native Join. No query/dial.
                    a.passive_wake=a.transport.arm_approved_restore_observer(&endpoint,a.epoch)
                        .map(|observer|Arc::new(tokio::sync::Mutex::new(observer)));
                }
                true
            });
        }
        if let Ok(mut env) = vm.attach_current_thread() {
            let ok = if accepted && current(selected.handle) {
                JNI_TRUE
            } else {
                JNI_FALSE
            };
            let callback = env
                .call_static_method(
                    "java/lang/Boolean",
                    "valueOf",
                    "(Z)Ljava/lang/Boolean;",
                    &[JValue::Bool(ok)],
                )
                .and_then(|v| v.l())
                .and_then(|value| {
                    env.call_method(
                        completion.as_obj(),
                        "accept",
                        "(Ljava/lang/Object;)V",
                        &[JValue::Object(&value)],
                    )
                    .map(|_| ())
                });
            if callback.is_err() && env.exception_check().unwrap_or(false) {
                let _ = env.exception_clear();
            }
        }
    });
    JNI_TRUE
}

pub(crate) fn viewport(handle: u64, requested: Viewport) -> Result<bool, &'static str> {
    if !current(handle) {
        return Err(UNAVAILABLE);
    }
    let Some(r) = requested.validate() else {
        return Ok(false);
    };
    let crop = requested.crop.unwrap_or(CssBox { left:0., top:0., width:1., height:1. });
    if !valid_box(crop) || crop.width < 0.249 || crop.height < 0.249 ||
        crop.left + crop.width > 1.000001 || crop.top + crop.height > 1.000001 {
        return Ok(false);
    }
    java_call(|env, cls| {
        env.call_static_method(
            cls,
            "bindCrossDesk",
            "(JDDDDDDDD)Z",
            &[
                JValue::Long(handle as jlong),
                JValue::Double(r.left),
                JValue::Double(r.top),
                JValue::Double(r.width),
                JValue::Double(r.height),
                JValue::Double(crop.left),
                JValue::Double(crop.top),
                JValue::Double(crop.width),
                JValue::Double(crop.height),
            ],
        )?
        .z()
    })
}

fn input_scope(handle: u64, epoch: Option<u64>) -> bool {
    ACTIVE.lock().ok().is_some_and(|slot| {
        slot.as_ref().is_some_and(|a| {
            a.handle == handle
                && epoch.is_none_or(|epoch| a.epoch == epoch)
                && a.current()
                && a.input_route_ready()
                && a.input.allows(Instant::now())
        })
    })
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskInputAllowed(
    _env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    epoch: jlong,
) -> jboolean {
    if enabled() && handle > 0 && epoch > 0 && input_scope(handle as u64, Some(epoch as u64)) {
        JNI_TRUE
    } else {
        JNI_FALSE
    }
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeStopCrossDeskInput(
    _env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    epoch: jlong,
) {
    if !enabled() || handle <= 0 || epoch <= 0 {
        return;
    }
    if let Ok(mut slot) = ACTIVE.lock() {
        if let Some(a) = slot
            .as_mut()
            .filter(|a| a.handle == handle as u64 && a.epoch == epoch as u64)
        {
            a.input.stop();
        }
    }
}

#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeObserveCrossDeskInput(
    env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    epoch: jlong,
    observer: JObject,
) -> jboolean {
    if !enabled() || handle <= 0 || epoch <= 0 || observer.is_null() {
        return JNI_FALSE;
    }
    let (Ok(vm), Ok(observer)) = (env.get_java_vm(), env.new_global_ref(observer)) else {
        return JNI_FALSE;
    };
    let Some((transport, session)) = ACTIVE.lock().ok().and_then(|mut slot| {
        let a = slot.as_mut().filter(|a| {
            a.handle == handle as u64
                && a.epoch == epoch as u64
                && a.current()
                && (a.registration.is_some() || (a.managed && a.managed_bound))
        })?;
        a.input
            .start()
            .then(|| (Arc::clone(&a.transport), a.parent_session.clone()))
    }) else {
        return JNI_FALSE;
    };
    tauri::async_runtime::spawn(watch_input(
        handle as u64,
        epoch as u64,
        transport,
        session,
        vm,
        observer,
    ));
    JNI_TRUE
}

fn update_java_input(vm: &JavaVM, observer: &GlobalRef, granted: bool) -> bool {
    let Ok(mut env) = vm.attach_current_thread() else {
        return false;
    };
    let value = if granted { JNI_TRUE } else { JNI_FALSE };
    let result = env
        .call_static_method(
            "java/lang/Boolean",
            "valueOf",
            "(Z)Ljava/lang/Boolean;",
            &[JValue::Bool(value)],
        )
        .and_then(|b| b.l())
        .and_then(|b| {
            env.call_method(
                observer.as_obj(),
                "accept",
                "(Ljava/lang/Object;)V",
                &[JValue::Object(&b)],
            )
        });
    if env.exception_check().unwrap_or(false) {
        let _ = env.exception_clear();
    }
    result.is_ok()
}

async fn watch_input(
    handle: u64,
    epoch: u64,
    transport: Arc<Client>,
    parent_session: String,
    vm: JavaVM,
    observer: GlobalRef,
) {
    let mut pending = FuturesUnordered::new();
    let mut ticker = tokio::time::interval(INPUT_POLL);
    ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut next_probe = Instant::now();
    let mut misses = 0u32;
    loop {
        let witness = tokio::select! {
            _ = ticker.tick() => {
                let now = Instant::now();
                let active = ACTIVE.lock().ok().and_then(|mut slot| {
                    let a = slot.as_mut().filter(|a| a.handle == handle && a.epoch == epoch
                        && a.current() && a.input.watching() && Arc::ptr_eq(&a.transport, &transport))?;
                    Some((a.input_route_ready(), a.input.expire(now)))
                });
                let Some((route_ready, expired)) = active else { break };
                if route_ready && now >= next_probe && pending.len() < INPUT_MAX_PENDING {
                    let client = Arc::clone(&transport);
                    let session = parent_session.clone();
                    let sent = Instant::now();
                    next_probe = sent + input_poll_delay(misses);
                    pending.push(async move {
                        // A just-enqueued future may not have been polled before
                        // its owner retired. Never spend a new RPC while draining.
                        let still_current = ACTIVE.lock().ok().is_some_and(|slot| slot.as_ref().is_some_and(|a|
                            a.handle == handle && a.epoch == epoch && a.current() && a.input.watching()
                            && a.input_route_ready() && Arc::ptr_eq(&a.transport, &client)));
                        if !still_current { return (sent, false); }
                        let grant = client.call_with_timeout("crossdesk/input-state",
                            serde_json::json!({"sessionId":session}), INPUT_TIMEOUT).await.ok()
                            .and_then(|value| value.get("granted").and_then(|x| x.as_bool())) == Some(true);
                        (sent, grant)
                    });
                }
                expired
            },
            Some((sent, grant)) = pending.next(), if !pending.is_empty() => {
                let now = Instant::now();
                if grant { misses=0; next_probe=next_probe.min(now + INPUT_POLL); }
                else {
                    misses=misses.saturating_add(1);
                    if misses >= 3 { next_probe=next_probe.max(now + input_poll_delay(misses)); }
                }
                let applied = ACTIVE.lock().ok().and_then(|mut slot| {
                    let a = slot.as_mut().filter(|a| a.handle == handle && a.epoch == epoch
                        && a.current() && a.input.watching() && a.input_route_ready()
                        && Arc::ptr_eq(&a.transport, &transport))?;
                    let change=a.input.apply(sent, now, grant);
                    // Until the managed JNI observer has actually published its
                    // first exact witness, re-notify it on a valid fresh grant.
                    // No witness is inferred from video, elapsed time or SDK state.
                    Some(change.or_else(|| (grant && a.managed && !a.managed_input_seen && a.input.allows(now)).then_some(true)))
                });
                let Some(change) = applied else { break };
                change
            }
        };
        if let Some(value) = witness {
            if current(handle) && !update_java_input(&vm, &observer, value && input_scope(handle, Some(epoch))) { break; }
        }
    }
    // Revoke immediately on loss of the exact owner. Let the handful of
    // already issued read-only requests finish/expire so Client pending IDs
    // are retired normally; never apply these results to any owner.
    if let Ok(mut slot) = ACTIVE.lock() {
        if let Some(a) = slot.as_mut().filter(|a| a.handle == handle && a.epoch == epoch) { a.input.stop(); }
    }
    while pending.next().await.is_some() {}
}

// 说明：(剪贴板限制在当前原生查看器，往返都检查授权，禁止由网页指定设备和会话)。
pub(crate) async fn clipboard(handle:u64, text:Option<String>) -> Result<serde_json::Value, &'static str> {
    let valid = |s:&str| s.len() <= 1536 && !s.chars().any(|c| c < ' ' && !matches!(c,'\n'|'\r'|'\t'));
    if !input_scope(handle,None) || text.as_ref().is_some_and(|s| s.is_empty() || !valid(s)) {
        return Err(UNAVAILABLE);
    }
    let (client, session, epoch) = ACTIVE.lock().ok().and_then(|slot| {
        slot.as_ref().filter(|a| a.handle == handle && a.current() && a.input.allows(Instant::now()))
            .map(|a| (Arc::clone(&a.transport),a.parent_session.clone(),a.epoch))
    }).ok_or(UNAVAILABLE)?;
    let mut payload = serde_json::json!({"sessionId":session});
    let write=text.is_some();
    if let Some(value)=text {payload["text"]=serde_json::Value::String(value);}
    let result = client.call_with_timeout("crossdesk/clipboard",payload,std::time::Duration::from_secs(3))
        .await.map_err(|_|UNAVAILABLE)?;
    if !input_scope(handle,Some(epoch)) {return Err(UNAVAILABLE);}
    if write && result.get("ok").and_then(|v|v.as_bool())==Some(true) {return Ok(serde_json::json!({"ok":true}));}
    if !write {
        if let Some(value)=result.get("text").filter(|v|v.is_null() || v.as_str().is_some_and(valid)) {
            return Ok(serde_json::json!({"text":value}));
        }
    }
    Err(UNAVAILABLE)
}

pub(crate) fn command(
    handle: u64,
    op: &str,
    data: serde_json::Value,
) -> Result<bool, &'static str> {
    if !input_scope(handle, None)
        || !matches!(op, "move" | "scroll" | "mouse" | "drag" | "keys" | "text" | "frame-rate" | "haptic")
        || (op == "frame-rate" && !(data.as_object().is_some_and(|v| v.len() == 2)
            && matches!(data.get("fps").and_then(|x| x.as_u64()), Some(30 | 60))
            && data.get("ticket").and_then(|x| x.as_u64()).is_some_and(|n| (1..=i32::MAX as u64).contains(&n))))
        || !data.is_object()
    {
        return Err(UNAVAILABLE);
    }
    let body = serde_json::to_string(&data).map_err(|_| UNAVAILABLE)?;
    if body.len() > 32_768 {
        return Err(UNAVAILABLE);
    }
    java_call(|env, cls| {
        let op = JObject::from(env.new_string(op)?);
        let body = JObject::from(env.new_string(&body)?);
        env.call_static_method(
            cls,
            "commandCrossDesk",
            "(JLjava/lang/String;Ljava/lang/String;)Z",
            &[
                JValue::Long(handle as jlong),
                JValue::Object(&op),
                JValue::Object(&body),
            ],
        )?
        .z()
    })
}

fn close_java_handle(handle: u64) -> Result<(), &'static str> {
    // All native retire paths (including transport loss) call this same exact-handle close.
    if let Ok(mut f)=FIELD.lock(){f.closing(handle);}
    java_call(|env, cls| {
        env.call_static_method(
            cls,
            "closeCrossDesk",
            "(J)V",
            &[JValue::Long(handle as jlong)],
        )?;
        Ok(())
    })
}

const ORIGINAL_ENDING: jint = 7; // Private CrossDeskUiOwner JNI opcodes.
const ORIGINAL_CLOSED: jint = 8;

fn reap_terminal(handle: u64, epoch: u64) {
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(Duration::from_secs(30)).await;
        if let Ok(mut slot) = TERMINAL.lock() {
            if slot.as_ref().is_some_and(|r| r.matches(handle, epoch) && r.scope.phase(Instant::now()).is_none()) {
                slot.take();
            }
        }
    });
}

fn emit_transport_ended(app: &AppHandle, handle: u64, epoch: u64) {
    let _ = app.emit_to("main", EVENT, serde_json::json!({
        "kind": "transport-ended",
        "handle": handle,
        "linkEpoch": epoch,
        "cause": "transport_timed_out",
    }));
}

fn original_owner_ending(handle: u64) {
    use serde_json::json;
    let closed = ACTIVE.lock().ok().and_then(|mut slot| {
        let owner = slot.as_mut().filter(|s| s.handle == handle && s.current())?;
        let app = owner.app.clone();
        let mut terminal = TERMINAL.lock().ok()?;
        let was_admitted = owner.registration.is_some() && owner.join_accepted
            && Arc::ptr_eq(&owner.transport.alive_flag(), &owner.live)
            && owner.transport.authenticated_peer() == owner.transport.peer;
        let now = Instant::now();
        let available = terminal.as_ref().is_none_or(|r| r.scope.phase(now).is_none());
        let observed = if was_admitted && available {
            RecoveryScope::observe(handle, owner.epoch, now)
        } else { None };
        owner.input.stop();
        let epoch = observed.map(|scope| {
            *terminal = Some(TerminalOwner {
                app: app.clone(), parent_session:owner.parent_session.clone(),
                passive_wake:owner.passive_wake.take(),
                old_renderer_closed: false, scope, transport: Arc::clone(&owner.transport),
                epoch_source: Arc::clone(&owner.current_epoch), live: Arc::clone(&owner.live),
            });
            owner.epoch
        });
        slot.take();
        Some((app, epoch))
    });
    let Some((app, epoch)) = closed else { return; };
    if let Some(epoch) = epoch {
        reap_terminal(handle, epoch);
        let _ = app.emit_to("main", EVENT, json!({"kind": "original-ending", "handle": handle, "linkEpoch": epoch}));
    } else {
        let _ = app.emit_to("main", EVENT, json!({"kind": "ended", "handle": handle}));
    }
}

fn observe_original_owner_closed(handle: u64) {
    use serde_json::json;
    let completed = ACTIVE.lock().ok().and_then(|active| {
        if active.is_some() { return None; }
        let mut terminal = TERMINAL.lock().ok()?;
        let record = terminal.as_mut()?;
        let epoch = record.scope.epoch;
        if record.scope.handle != handle || !record.at_epoch(epoch) || record.old_renderer_closed
            || record.scope.phase(Instant::now()) != Some(RecoveryPhase::Observing)
        {
            return None;
        }
        let live = record.live.load(Ordering::Acquire);
        let timed = record.timed_out();
        if !live && !timed {
            let app = record.app.clone();
            terminal.take();
            return Some((app, epoch, false, false));
        }
        record.old_renderer_closed = true;
        let ready = timed && record.scope.ready_after_observed_close(Instant::now());
        Some((record.app.clone(), epoch, true, ready))
    });
    if let Some((app, epoch, closed, ready)) = completed {
        if closed {
            let _ = app.emit_to("main", EVENT, json!({"kind": "original-ended", "handle": handle, "linkEpoch": epoch}));
            if ready { emit_transport_ended(&app, handle, epoch); }
        } else {
            let _ = app.emit_to("main", EVENT, json!({"kind": "ended", "handle": handle}));
        }
    }
}

fn cancel_unconfirmed_original_close(handle: u64) -> bool {
    use serde_json::json;
    let old = ACTIVE.lock().ok().and_then(|active| {
        if active.is_some() { return None; }
        let mut terminal = TERMINAL.lock().ok()?;
        let record = terminal.as_ref()?;
        (record.scope.handle == handle && !record.old_renderer_closed
            && record.scope.phase(Instant::now()) == Some(RecoveryPhase::Observing))
            .then(|| terminal.take()).flatten()
    });
    if let Some(old) = old {
        let _ = old.app.emit_to("main", EVENT, json!({"kind": "ended", "handle": handle}));
        true
    } else { false }
}

/// Consume only the previously admitted native owner of the dead Client.
/// This is a terminal observation, never authorization or a request to dial.
pub(crate) fn transport_ended(
    transport: &Arc<Client>,
    peer: &str,
    epoch: u64,
    selection_epoch: &Arc<AtomicU64>,
    live: &Arc<AtomicBool>,
) {
    use sunday_p2p::link::ClientTerminalCause;
    let observed_epoch = || selection_epoch.load(Ordering::Acquire);
    let real_timeout = || transport.terminal_cause() == Some(ClientTerminalCause::TransportTimedOut);
    if !real_timeout() || live.load(Ordering::Acquire)
        || !Arc::ptr_eq(&transport.alive_flag(), live)
        || transport.peer != peer || transport.authenticated_peer() != peer
    {
        return;
    }
    enum Action {
        Close(Session),
        AlreadyClosed(AppHandle, u64),
    }
    let action = ACTIVE.lock().ok().and_then(|mut slot| {
        let mut terminal = TERMINAL.lock().ok()?;
        let Some(owner) = slot.as_mut() else {
            let observed = terminal.as_mut()?;
            if observed.scope.epoch != epoch || !observed.at_epoch(epoch)
                || !Arc::ptr_eq(&observed.transport, transport)
                || !Arc::ptr_eq(&observed.epoch_source, selection_epoch)
                || !Arc::ptr_eq(&observed.live, live)
                || !real_timeout() || !observed.old_renderer_closed
                || !observed.scope.ready_after_observed_close(Instant::now())
            {
                return None;
            }
            return Some(Action::AlreadyClosed(observed.app.clone(), observed.scope.handle));
        };
        if !matches_dead_owner(
            owner.epoch, epoch, observed_epoch(),
            owner.can_recover_link(),
            Arc::ptr_eq(&owner.transport, transport),
            Arc::ptr_eq(&owner.current_epoch, selection_epoch),
            Arc::ptr_eq(&owner.live, live),
            !owner.live.load(Ordering::Acquire) && real_timeout(),
        ) {
            return None;
        }
        if terminal.as_ref().is_some_and(|r| r.scope.phase(Instant::now()).is_some()) {
            return None;
        }
        let scope = RecoveryScope::new(owner.handle, epoch, Instant::now())?;
        owner.input.stop();
        *terminal = Some(TerminalOwner { app: owner.app.clone(),
            parent_session:owner.parent_session.clone(), passive_wake:None,
            old_renderer_closed: false, scope,
            transport: Arc::clone(transport), epoch_source: Arc::clone(selection_epoch), live: Arc::clone(live) });
        slot.take().map(Action::Close)
    });
    let old = match action {
        Some(Action::Close(old)) => old,
        Some(Action::AlreadyClosed(app, handle)) => {
            // Previous Kotlin owner has already removed this exact Surface.
            // This read-only notification does not mint proof after cancel:
            // native begin rechecks the exact marker and sticky Client cause.
            if observed_epoch() == epoch && real_timeout() {
                emit_transport_ended(&app, handle, epoch);
            }
            return;
        }
        None => return,
    };
    let handle = old.handle;
    let app = old.app.clone();
    drop(old);
    // JNI can re-enter the owner. Hold no ACTIVE lock and close only the
    // taken handle; Kotlin checks that exact lease before changing its slot.
    let java_closed = close_java_handle(handle).is_ok();
    let ready = TERMINAL.lock().ok().is_some_and(|mut slot| {
        let Some(record) = slot.as_mut().filter(|r| r.matches(handle, epoch)) else { return false; };
        if java_closed && observed_epoch() == epoch && real_timeout() && record.scope.ready(Instant::now()) {
            true
        } else {
            slot.take();
            false
        }
    });
    if !ready { return; }
    reap_terminal(handle, epoch);
    emit_transport_ended(&app, handle, epoch);
}

#[allow(clippy::too_many_arguments)]
fn matches_dead_owner(
    owner_epoch: u64,
    captured_epoch: u64,
    selected_epoch: u64,
    previously_admitted: bool,
    exact_transport_arc: bool,
    exact_epoch_source: bool,
    exact_live_arc: bool,
    positive_dead_timeout: bool,
) -> bool {
    owner_epoch != 0 && owner_epoch <= 9_007_199_254_740_991 && owner_epoch == captured_epoch
        && owner_epoch == selected_epoch && previously_admitted && exact_transport_arc
        && exact_epoch_source && exact_live_arc && positive_dead_timeout
}

pub(crate) fn close(handle: u64) {
    let taken = ACTIVE.lock().ok().and_then(|mut slot| {
        cancel_terminal(Some(handle));
        if slot.as_ref().is_some_and(|s| s.handle == handle) {
            slot.take()
        } else {
            None
        }
    });
    if taken.is_some() {
        let _ = close_java_handle(handle);
    }
}

pub(crate) fn clear() {
    if !enabled() {
        return;
    }
    if let Ok(mut active) = ACTIVE.lock() {
        if let Some(owner)=active.as_ref() { if let Ok(mut f)=FIELD.lock(){f.closing(owner.handle);} }
        active.take();
        cancel_terminal(None);
    }
    let _ = java_call(|env, cls| {
        env.call_static_method(cls, "clearCrossDesk", "()V", &[])?;
        Ok(())
    });
}

// Native owner generated values only; never accepts a JS event, SDP or arbitrary text.
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskDiagnostic(
    env:JNIEnv,_origin:JObject, id:jlong, epoch:jlong, stage:jint, ms:jlong, numbers:jni::objects::JDoubleArray,
){
    if id<=0 || epoch<=0 {return}
    let Ok(n)=env.get_array_length(&numbers) else {return};
    let mut raw=[0.;field_diagnostics::WIDTH];
    let values=&mut raw[..match n {0=>0,n if n==field_diagnostics::WIDTH as i32=>field_diagnostics::WIDTH,_=>return}];
    if !values.is_empty() && env.get_double_array_region(&numbers,0,values).is_err(){return}
    let Some(row)=field_diagnostics::row(stage,ms,values) else{return};
    let h=id as u64;let e=epoch as u64;
    // Keep lock order ACTIVE -> FIELD. Do not emit/perform IPC with either held.
    let Some((app,event))=ACTIVE.lock().ok().and_then(|a|{
        // A terminal callback may be the first observable symptom of lost liveness.
        // It remains attributable to the same registered owner, never a different generation.
        let app=a.as_ref().filter(|s|s.handle==h && s.epoch==e && (s.current() || field_diagnostics::terminal(stage))).map(|s|s.app.clone());
        let event=FIELD.lock().ok()?.append(h,e,app.is_some(),stage,row)?;
        Some((app,event))
    }) else{return};
    if let Some(app)=app {let _=app.emit_to("main",EVENT,event);}
}
#[no_mangle]
pub extern "system" fn Java_com_lamtools_sunday_core_RemoteVideoSurfaceBridge_nativeCrossDeskEvent(
    _env: JNIEnv,
    _origin: JObject,
    handle: jlong,
    kind: jint,
    width: jint,
    height: jint,
) {
    let Ok(handle) = u64::try_from(handle) else {
        return;
    };
    if kind == ORIGINAL_ENDING || kind == ORIGINAL_CLOSED {
        if width == 0 && height == 0 {
            if kind == ORIGINAL_ENDING { original_owner_ending(handle); }
            else { observe_original_owner_closed(handle); }
        }
        return;
    }
    if kind == 3 && cancel_unconfirmed_original_close(handle) { return; }
    let Some(app) = ACTIVE.lock().ok().and_then(|mut slot| {
        let selected = slot
            .as_ref()
            .filter(|s| s.handle == handle && s.current())?;
        // 说明：(只有本次托管连接能报告密码阶段，不接收附加数据)。
        if matches!(kind, 9..=12) && (!selected.managed || width != 0 || height != 0) {
            return None;
        }
        if matches!(kind, 2 | 6) && (!selected.input_route_ready() || !selected.input.allows(Instant::now())) {
            return None;
        }
        let app = selected.app.clone();
        if kind == 2 && selected.managed && selected.managed_bound {
            if let Some(active) = slot.as_mut() {
                active.managed_input_seen = true;
                active.managed_refresh = None;
            }
        }
        if kind == 3 {
            slot.take();
        }
        Some(app)
    }) else {
        return;
    };
    let message = match kind {
        0 => serde_json::json!({"handle": handle, "kind": "connecting"}),
        1 if (1..=16_384).contains(&width) && (1..=16_384).contains(&height) => {
            serde_json::json!({"handle": handle, "kind": "frame-submitted", "width": width, "height": height})
        }
        2 => serde_json::json!({"handle": handle, "kind": "ready-for-native-input"}),
        3 => serde_json::json!({"handle": handle, "kind": "ended"}),
        5 if matches!(width, 0 | 30 | 60 | 120 | 144) && height == 0 =>
            serde_json::json!({"handle": handle, "kind": "original-rate", "rate": width}),
        6 if width > 0 && matches!(height, 0 | 30 | 60) =>
            serde_json::json!({"handle": handle, "kind": "original-rate-result", "ticket": width, "rate": height}),
        4 => serde_json::json!({"handle": handle, "kind": "input-revoked"}),
        9 => serde_json::json!({"handle": handle, "kind": "password-prompt"}),
        10 => serde_json::json!({"handle": handle, "kind": "password-submitted"}),
        11 => serde_json::json!({"handle": handle, "kind": "password-rejected"}),
        12 => serde_json::json!({"handle": handle, "kind": "password-cancelled"}),
        _ => return,
    };
    let _ = app.emit_to("main", EVENT, message);
}
