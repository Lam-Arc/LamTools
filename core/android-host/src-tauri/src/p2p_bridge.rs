//! Device-to-device connection, as the phone sees it.
//!
//! 说明：(重量都在 `sunday-p2p` 里，这里只做三件事：
//! 保存身份与可信设备、把 UI 的调用转成隧道上的帧、把对端 id 报回去)。
//!
//! Android 注意：iroh 的默认 DNS 解析器要读系统 DNS，需要 JNI 上下文；没有时会退回
//! 备用域名服务器（本机直接地址照样能用）。等桌面端接上之后再把 JNI 上下文补进来。

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

use anyhow::Result;
use serde_json::{json, Value};
use tauri::{Emitter, State};
use tokio::sync::Mutex;

use crate::p2p_endpoint_boot::{EndpointBootstrap, PreparationDeadline, STATE_WAIT_LIMIT, INTERACTIVE_PREP_LIMIT, INTERACTIVE_GATE_LIMIT, dial_deadline_after_preparation, safe_source_chain, safe_diagnostic_hint};
use crate::p2p_pair_wait::{PairWait, PairWaitBook, until_pair_cancelled};

use sunday_p2p::state::{CoreLayer, DeviceLayer, Layers, SessionLayer};
use sunday_p2p::mobile_diagnostics::MobileDiagnostics;
use sunday_p2p::{encode_ticket, Client, Identity, PathKind, TrustStore, View};

#[cfg(target_os = "android")]
#[path = "strict_stop_hint.rs"]
mod strict_stop_hint;

#[path = "p2p_link_liveness.rs"]
mod p2p_link_liveness;

pub struct P2pState {
    dir: PathBuf,
    trust_updates: std::sync::Mutex<()>,
    #[cfg(target_os = "android")]
    pub(crate) network_hint: std::sync::Mutex<crate::android_iroh_network_hint::HintGate>,
    inner: Mutex<Inner>,
    endpoint_boot: EndpointBootstrap<PreparedEndpoint>,
    endpoint_trace: Arc<std::sync::Mutex<String>>,
    pair_wait: PairWaitBook<Client>,
    /// 最近一次成功连接的对端 id。
    ///
    /// 说明：(p2p_call 以前整条调用期间持有 inner 锁，状态查询如果也去
    /// 抢同一把锁，界面每 3 秒一次的刷新就会排在一条长 RPC 后面，看起来像卡住了)
    peer: Mutex<Option<String>>,
    /// 是否正在拨号。
    ///
    /// 说明：(拨号期间 inner 锁被占着，状态查询只能靠
    /// 「锁拿不到」猜，以前猜成「已连接」；界面于是拿着一个还没建好的隧道去读项目、读模型，
    /// 读一次空一次，还显示成「暂无可用模型」。这里把拨号单独记下来，让状态说实话)。
    connecting: Arc<AtomicBool>,
    /// 隧道是否还活着。
    ///
    /// 说明：(网络静默断开时读帧会一直挂着，界面却还是「已连接」；
    /// 这里存的就是 Client 自己那只存活标志，宿主据此在真的断了时通知界面)。
    alive: Mutex<Arc<AtomicBool>>,
    /// 业务层握手是否完成：initialize + ping 都成功了。
    ///
    /// 说明：(隧道活着只说明
    /// QUIC 通了；PC 的 Core 没起来时，手机必须显示降级而不是「已连接」)。
    business: Arc<AtomicBool>,
    /// PC 的 Core bridge 是否应答过 initialize。
    core_ready: Arc<AtomicBool>,
    /// 这次连接是否真的探测过 Core（区分「没探过」和「探过但挂了」）。
    core_probed: Arc<AtomicBool>,
    /// 每次连接递增一个号：旧连接的后台监听据此退出，不会在新连接上来之后误报「断了」。
    generation: Arc<AtomicU64>,
    disconnect_serial: AtomicU64,
    /// 拨号串行，但不占用 `inner` 锁。
    ///
    /// 说明：(以前拨号的预算里包含了排队等一条长调用
    /// 释放 inner 锁的时间，45 秒被等锁吃光，用户被引向错误的方向)。
    dialing_gate: Mutex<()>,
    video: crate::video_bridge::VideoSlot,
    diagnostics: Arc<MobileDiagnostics>,
    outgoing_files: Arc<crate::android_file_send::SendBook>,
    incoming_files: Arc<crate::android_incoming_files::AndroidIncomingFiles>,
}

/// 拨号期间置位，离开作用域（成功、失败、超时、被取消）自动复位。
struct DialingGuard(Arc<AtomicBool>);

impl Drop for DialingGuard {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

/// Local diagnostic event: phase/result/duration only, never an invite, endpoint
/// address, identity or error string from Iroh. Worker and waiter phases differ
/// because a caller can leave without owning/cancelling the process endpoint.
fn prep_progress(app: &tauri::AppHandle, stage: &'static str, outcome: &'static str, start: std::time::Instant) {
    let _ = app.emit("p2p-preparation", json!({
        "stage": stage, "outcome": outcome, "elapsedMs": start.elapsed().as_millis() as u64,
    }));
}

fn report_boot<T>(
    app: &tauri::AppHandle,
    trace: &std::sync::Mutex<String>,
    stage: &'static str,
    f: impl FnOnce() -> Result<T, String>,
) -> Result<T, String> {
    let start = std::time::Instant::now();
    *trace.lock().unwrap_or_else(|e| e.into_inner()) = format!("{stage}:started");
    prep_progress(app, stage, "started", start);
    let result = f();
    let outcome = if result.is_ok() { "ready" } else { "failed" };
    *trace.lock().unwrap_or_else(|e| e.into_inner()) = format!("{stage}:{outcome}:{}ms", start.elapsed().as_millis());
    prep_progress(app, stage, outcome, start);
    result.map_err(|error| format!("{error} [P2P_DIAG stage={stage}; outcome={outcome}; elapsedMs={}]", start.elapsed().as_millis()))
}

async fn wait_for_preparation<F, T>(
    app: &tauri::AppHandle,
    wait: Option<&PairWait<'_, Client>>,
    stage: &'static str,
    deadline: tokio::time::Instant,
    timeout_error: &'static str,
    work: F,
) -> Result<T, String>
where
    F: std::future::Future<Output = Result<T, String>>,
{
    let start = std::time::Instant::now();
    prep_progress(app, stage, "started", start);
    let work = async {
        if tokio::time::Instant::now() >= deadline { return None; }
        tokio::time::timeout_at(deadline, work).await.ok()
    };
    let (outcome, value) = match until_pair_cancelled(wait, work).await {
        Err(error) => ("cancelled", Err(error)),
        Ok(None) => ("deadline", Err(timeout_error.to_owned())),
        Ok(Some(Err(error))) => ("failed", Err(error)),
        Ok(Some(Ok(value))) => ("ready", Ok(value)),
    };
    prep_progress(app, stage, outcome, start);
    value.map_err(|error| format!("{error} [P2P_DIAG stage={stage}; outcome={outcome}; elapsedMs={}]", start.elapsed().as_millis()))
}

fn relay_health(endpoint: &sunday_p2p::iroh::Endpoint) -> String {
    use sunday_p2p::iroh::Watcher;
    let status = endpoint.home_relay_status().get();
    let (mut ready, mut failed, mut waiting) = (0, 0, 0);
    for relay in status {
        if relay.is_connected() { ready += 1; }
        else if relay.last_error().is_some() { failed += 1; }
        else { waiting += 1; }
    }
    format!("relayConnected={ready}; relayError={failed}; relayConnecting={waiting}; localAddresses={}", endpoint.addr().addrs.len())
}

#[derive(Clone)]
struct PreparedEndpoint {
    endpoint: sunday_p2p::iroh::Endpoint,
    ticket: String,
}

#[derive(Default)]
struct Inner {
    endpoint: Option<sunday_p2p::iroh::Endpoint>,
    client: Option<Arc<Client>>,
    // Written or cleared with this actual selected Client under inner, never
    // inferred from the latest atomic generation or a cached status reply.
    client_epoch: Option<u64>,
    ticket: String,
}

impl P2pState {
    pub fn new(dir: PathBuf, incoming_cache: PathBuf) -> Self {
        std::fs::create_dir_all(&dir).ok();
        let trust = TrustStore::load(&dir).ok();
        Self {
            diagnostics: Arc::new(MobileDiagnostics::new(dir.join("mobile-connection-diagnostics"))),
            outgoing_files: Arc::new(crate::android_file_send::SendBook::default()),
            incoming_files: crate::android_incoming_files::AndroidIncomingFiles::new(incoming_cache, |peer| {
                trust.as_ref().is_some_and(|store| store.is_trusted(peer) && !store.is_revoked(peer))
            }),
            dir,
            trust_updates: std::sync::Mutex::new(()),
            #[cfg(target_os = "android")]
            network_hint: std::sync::Mutex::new(crate::android_iroh_network_hint::HintGate::default()),
            inner: Mutex::new(Inner::default()),
            endpoint_boot: EndpointBootstrap::default(),
            endpoint_trace: Arc::new(std::sync::Mutex::new("not_started".to_owned())),
            pair_wait: PairWaitBook::default(),
            peer: Mutex::new(None),
            connecting: Arc::new(AtomicBool::new(false)),
            alive: Mutex::new(Arc::new(AtomicBool::new(false))),
            business: Arc::new(AtomicBool::new(false)),
            core_ready: Arc::new(AtomicBool::new(false)),
            core_probed: Arc::new(AtomicBool::new(false)),
            generation: Arc::new(AtomicU64::new(0)),
            disconnect_serial: AtomicU64::new(0),
            dialing_gate: Mutex::new(()),
            video: crate::video_bridge::VideoSlot::default(),
        }
    }

    async fn prepare_endpoint(&self, app: &tauri::AppHandle) -> Result<PreparedEndpoint, String> {
        let path = self.dir.clone();
        let app = app.clone();
        let trace = self.endpoint_trace.clone();
        let runtime = tokio::runtime::Handle::try_current()
            .map_err(|_| "本机连接服务尚未就绪，请重试。".to_owned())?;
        self.endpoint_boot.get(move || {
            let identity = report_boot(&app, &trace, "identity", || {
                Identity::load_or_create(&path).map_err(|error| format!("本机连接身份暂时无法读取，请重试。来源：{}", safe_source_chain(&error)))
            })?;
            let endpoint = report_boot(&app, &trace, "bind", || {
                runtime.block_on(identity.endpoint())
                    .map_err(|error| format!("本机网络初始化失败，尚未向电脑发起连接。来源：{}", safe_source_chain(&error)))
            })?;
            let ticket = report_boot(&app, &trace, "self_ticket", || {
                encode_ticket(&endpoint.addr()).map_err(|error| format!("暂时无法准备本机连接地址，请重试。来源：{}", safe_source_chain(&error)))
            })?;
            Ok(PreparedEndpoint { endpoint, ticket })
        }).await
    }

    #[cfg(target_os = "android")]
    pub(crate) async fn existing_endpoint_for_network_hint(&self) -> Option<sunday_p2p::iroh::Endpoint> {
        self.inner.lock().await.endpoint.clone()
    }

    fn publish_endpoint(inner: &mut Inner, prepared: &PreparedEndpoint) {
        if inner.endpoint.is_none() {
            inner.endpoint = Some(prepared.endpoint.clone());
            inner.ticket = prepared.ticket.clone();
        }
    }

    fn trust(&self) -> Result<TrustStore> {
        TrustStore::load(&self.dir)
    }

    fn trust_guard(&self) -> std::sync::MutexGuard<'_, ()> {
        self.trust_updates.lock().unwrap_or_else(|error| error.into_inner())
    }

    /// 新连接 / 断线 / 主动断开时，业务层的结论必须一起归零。
    // Caller holds inner while changing the selected generation and cached state.
    async fn clear_selected_status(&self) {
        *self.peer.lock().await = None;
        *self.alive.lock().await = Arc::new(AtomicBool::new(false));
        self.reset_business();
    }

    fn reset_business(&self) {
        self.business.store(false, Ordering::SeqCst);
        self.core_ready.store(false, Ordering::SeqCst);
        self.core_probed.store(false, Ordering::SeqCst);
    }
}

// A reachable remote or an accepted but unpinned resume is not user consent.
fn explicit_pair_pins_pc(ticket: &str, pinned: Option<&str>, user_pairing_intent: bool) -> bool {
    user_pairing_intent
        && sunday_p2p::pair::decode_any(ticket, sunday_p2p::pair::now()).ok().is_some_and(|proof| {
            pinned == Some(proof.addr.id.to_string().as_str())
        })
}

fn may_receive_from_pair(store: &TrustStore, pinned: &str, explicit_valid_pair: bool) -> Result<bool, String> {
    if store.is_revoked(pinned) { return Err("这台电脑的配对已撤销".into()); }
    Ok(store.is_trusted(pinned) || explicit_valid_pair)
}

fn retain_approved_pair(
    store: &mut TrustStore, pinned: &str, tls_peer: &str, welcome_peer: &str,
    name: &str, explicit_valid_pair: bool,
) -> Result<bool, String> {
    if pinned != tls_peer || pinned != welcome_peer {
        return Err("电脑身份与本次配对不符".into());
    }
    if !may_receive_from_pair(store, pinned, explicit_valid_pair)? { return Ok(false); }
    if !store.is_trusted(pinned) {
        store.trust(pinned, name);
        store.save().map_err(|_| "无法保存本次配对，请检查手机存储".to_owned())?;
    }
    Ok(true)
}

// Additional calls are only available to a deliberately enabled candidate.
// The ordinary workbench connection and existing auth data remain untouched.
#[tauri::command]
pub fn p2p_video_candidate_enabled() -> bool {
    option_env!("SUNDAY_REMOTE_BACKEND") != Some("crossdesk-original")
        && option_env!("SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE") == Some("1")
}

#[tauri::command]
pub async fn p2p_video_open(
    app: tauri::AppHandle, state: State<'_, Arc<P2pState>>, expected_peer: String, session: String, trace_enabled: Option<bool>,
) -> Result<Value, String> {
    if option_env!("SUNDAY_REMOTE_BACKEND") == Some("crossdesk-original") {
        return Err("当前版本只使用原生远控播放器".into());
    }
    if !p2p_video_candidate_enabled() { return Err("当前版本未启用原生媒体".into()) }
    let session = sunday_p2p::native_media_wire::MediaId::parse(&session).map_err(|_| "无效远控会话")?;
    let (endpoint, target, epoch) = {
        let inner = state.inner.lock().await;
        let epoch = state.generation.load(Ordering::SeqCst);
        let client = inner.client.as_ref().filter(|client| client.is_alive()).ok_or("电脑未连接")?;
        if client.peer != expected_peer { return Err("设备已切换".into()) }
        let saved = client.resume_ticket().map_err(|_| "没有此设备的已配对地址")?;
        let target = sunday_p2p::decode_any_ticket(&saved).map_err(|_| "无法解析此设备的地址")?;
        if target.id.to_string() != expected_peer { return Err("设备已切换".into()) }
        let endpoint = inner.endpoint.as_ref().ok_or("电脑未连接")?.clone();
        (endpoint, target, epoch)
    };
    let peer = target.id;
    // One configured backend for this build, on the existing selected device.
    // A failed MiniRTC generation never opens or decodes an SCV2 fallback.
    if option_env!("SUNDAY_REMOTE_BACKEND") == Some("minirtc") {
        #[cfg(all(target_os = "android", target_arch = "aarch64"))]
        return state.video.open_rtc(&endpoint, target, peer, session, epoch,
            Arc::clone(&state.generation), app).await;
        #[cfg(not(all(target_os = "android", target_arch = "aarch64")))]
        return Err("当前设备没有此版本的原生视频组件".into());
    }
    let _ = app;
    state.video.open(&endpoint,target,peer,session,epoch,&state.generation,trace_enabled.unwrap_or(false)).await
}

#[tauri::command]
pub async fn p2p_video_next(state: State<'_, Arc<P2pState>>, handle: u64) -> Result<tauri::ipc::Response, String> {
    state.video.next(handle,&state.generation).await
}

// These diagnostic commands never open a connection or accept a generation or peer.
#[tauri::command]
pub async fn p2p_video_trace_configure(
    state: State<'_, Arc<P2pState>>,
    handle: u64,
    enabled: bool,
) -> Result<(), String> {
    {
        let _ = (state, handle, enabled);
        Err("receive_trace_unavailable".into())
    }
}

#[tauri::command]
pub async fn p2p_video_trace_drain(
    state: State<'_, Arc<P2pState>>,
    handle: u64,
) -> Result<Value, String> {
    {
        let _ = (state, handle);
        Err("receive_trace_unavailable".into())
    }
}

#[tauri::command]
pub fn p2p_video_surface_capable() -> bool {
    #[cfg(target_os = "android")]
    { p2p_video_candidate_enabled() && crate::remote_video_surface::supports_avc() }
    #[cfg(not(target_os = "android"))]
    { false }
}

#[tauri::command]
pub async fn p2p_video_surface_bind(
    state: State<'_, Arc<P2pState>>, app: tauri::AppHandle, handle: u64,
    left: i32, top: i32, width: i32, height: i32,
) -> Result<(), String> {
    #[cfg(target_os = "android")]
    {
        if !p2p_video_candidate_enabled() { return Err("Android video unavailable".into()); }
        state.video.bind_surface(handle, Arc::clone(&state.generation),
            crate::remote_video_surface::Rect { left, top, width, height }, app).await
    }
    #[cfg(not(target_os = "android"))]
    {
        let _ = (state,app,handle,left,top,width,height);
        Err("Android video Surface unavailable".into())
    }
}

#[tauri::command]
pub async fn p2p_video_drawn(state: State<'_, Arc<P2pState>>, handle: u64, receipt: String) -> Result<bool, String> {
    state.video.drawn(handle,&receipt,&state.generation).await
}

#[tauri::command]
pub async fn p2p_video_close(state: State<'_, Arc<P2pState>>, handle: u64) -> Result<(), String> {
    state.video.close(Some(handle)).await;
    Ok(())
}

// Availability is a build capability, not a remote session grant. Keep the
// legacy video candidate off when CrossDesk owns the viewer.
#[cfg(target_os = "android")]
#[tauri::command]
pub fn p2p_crossdesk_enabled() -> bool {
    crate::crossdesk_original_android::enabled()
}

// Existing paired workbench selection only. Peer and session locate a
// prepared native owner; neither can construct one or reach WSS identities.
#[cfg(target_os = "android")]
#[tauri::command]
pub async fn p2p_crossdesk_open(
    app: tauri::AppHandle, state: State<'_, Arc<P2pState>>,
    expected_peer: String, session: String, managed_registration_version: Option<u8>,
) -> Result<Value, String> {
    use crate::crossdesk_original_android as viewer;
    let managed = match managed_registration_version {
        None => false,
        Some(1) => true,
        _ => return Err("Unsupported CrossDesk registration version".into()),
    };
    let session = sunday_p2p::native_media_wire::MediaId::parse(&session)
        .map_err(|_| "无效远控会话")?;
    let (epoch, active, endpoint_for_wake) = {
        let selected = state.inner.lock().await;
        let epoch = selected.client_epoch.filter(|epoch|
            *epoch == state.generation.load(Ordering::Acquire)).ok_or("Paired link is no longer current")?;
        let active = selected.client.as_ref()
            .filter(|client| client.is_alive() && client.peer == expected_peer)
            .ok_or("设备未连接")?;
        (epoch, Arc::clone(active), selected.endpoint.clone())
    };
    // Clone the flag of this exact authenticated transport while it is
    // selected, not the global "latest" flag after a racing reconnect.
    let live = active.alive_flag();
    let handle = viewer::open(app, active, endpoint_for_wake, &expected_peer, session.as_str(), epoch,
        Arc::clone(&state.generation), live, managed).await.map_err(str::to_owned)?;
    Ok(json!({"handle": handle, "linkEpoch": epoch}))
}

#[cfg(target_os = "android")]
#[tauri::command]
pub fn p2p_crossdesk_viewport(handle: u64, rect: crate::crossdesk_original_android::Viewport)
    -> Result<bool, String> {
    crate::crossdesk_original_android::viewport(handle, rect).map_err(str::to_owned)
}

#[cfg(target_os = "android")]
#[tauri::command]
pub fn p2p_crossdesk_command(handle: u64, op: String, data: Value) -> Result<bool, String> {
    crate::crossdesk_original_android::command(handle, &op, data).map_err(str::to_owned)
}

// 说明：(原生剪贴板由已绑定的远控句柄发起)。
#[cfg(target_os = "android")]
#[tauri::command]
pub async fn p2p_crossdesk_clipboard(handle:u64, text:Option<String>) -> Result<Value,String> {
    crate::crossdesk_original_android::clipboard(handle,text).await.map_err(str::to_owned)
}

#[cfg(target_os = "android")]
#[tauri::command]
pub fn p2p_crossdesk_close(handle: u64) -> Value { crate::crossdesk_original_android::close_with_diagnostics(handle) }

#[cfg(target_os = "android")]
#[tauri::command]
pub fn p2p_crossdesk_link_state(handle: u64, link_epoch: u64) -> Value {
    crate::crossdesk_original_android::link_state(handle, link_epoch)
}

/// The ticket the other device scans, plus this device's id.
#[tauri::command]
pub async fn p2p_ticket(app: tauri::AppHandle, state: State<'_, Arc<P2pState>>) -> Result<Value, String> {
    // This quick local status read shares the process worker without owning it.
    let deadline = tokio::time::Instant::now() + STATE_WAIT_LIMIT;
    let prepared = wait_for_preparation(&app, None, "local_ticket", deadline,
        "本机网络正在初始化，请稍后查看连接地址。", state.prepare_endpoint(&app)).await?;
    let mut inner = state.inner.lock().await;
    P2pState::publish_endpoint(&mut inner, &prepared);
    Ok(json!({ "ticket": prepared.ticket, "id": prepared.endpoint.id().to_string() }))
}

// Use the same business handshake on dial and when a live tunnel's Core
// becomes available later. Both calls fit inside one probe budget.
async fn probe_workbench<F, Fut>(budget: Duration, call: F) -> (bool, bool)
where
    F: Fn(&'static str, Value, Duration) -> Fut,
    Fut: std::future::Future<Output = bool>,
{
    let deadline = tokio::time::Instant::now() + budget;
    let ready = call(
        "initialize",
        json!({
            "clientInfo": {
                "name": "sunday-p2p",
                "version": env!("CARGO_PKG_VERSION"),
            },
        }),
        budget,
    )
    .await;
    let remaining = deadline.saturating_duration_since(tokio::time::Instant::now());
    let resumed = ready && !remaining.is_zero() && call("ping", json!({}), remaining).await;
    (ready, resumed)
}

async fn client_workbench_probe(client: &Client, budget: Duration) -> (bool, bool) {
    probe_workbench(budget, |method, params, remaining| async move {
        client.call_with_timeout(method, params, remaining).await.is_ok()
    })
    .await
}

/// Dials a ticket. The ticket is consent, so the peer is remembered on its side.
// A fixed recovery must be a durable resume for exactly the requested device.
// Never accept a short invitation or explicit first-pairing on this path.
fn require_pinned_resume(
    expected_peer: Option<&str>,
    durable_resume: bool,
    decoded_peer: Option<&str>,
    pairing_requested: bool,
) -> Result<(), String> {
    let Some(expected) = expected_peer else { return Ok(()); };
    if expected.is_empty() || !durable_resume || decoded_peer != Some(expected) || pairing_requested {
        return Err("Pinned device recovery requires that device's saved resume ticket".into());
    }
    Ok(())
}

#[tauri::command]
pub async fn p2p_connect(
    app: tauri::AppHandle,
    state: State<'_, Arc<P2pState>>,
    ticket: String,
    name: String,
    timeout_ms: Option<u64>,
    pairing_intent: Option<bool>,
    pairing_attempt: Option<String>,
    connect_attempt: Option<String>,
    expected_peer: Option<String>,
    expected_previous_link_epoch: Option<u64>,
) -> Result<Value, String> {
    if expected_previous_link_epoch.is_some() && (expected_peer.is_none() || !cfg!(target_os = "android")) {
        return Err("Exact recovery requires the selected Android device and its expired remote view".into());
    }
    let generation_on_entry = state.generation.load(Ordering::Acquire);
    let disconnect_serial = state.disconnect_serial.load(Ordering::Acquire);
    // Validate the exact durable ticket before a saved-device request can
    // close or publish a connection. The unpinned first-pair flow is unchanged.
    let pinned_address = if expected_peer.is_some() {
        let durable_resume = ticket.trim().starts_with("sunday1:");
        let decoded = if durable_resume { sunday_p2p::decode_any_ticket(&ticket).ok() } else { None };
        let decoded_peer = decoded.as_ref().map(|addr| addr.id.to_string());
        require_pinned_resume(expected_peer.as_deref(), durable_resume, decoded_peer.as_deref(),
            pairing_intent == Some(true) || pairing_attempt.is_some())?;
        decoded
    } else {
        None
    };
    // An opaque local attempt owns cancellation only. It never grants pairing,
    // changes a pinned device, or weakens the existing recovery checks above.
    if pairing_attempt.is_some() && connect_attempt.is_some() {
        return Err("一次连接只能有一个取消编号。".into());
    }
    if pairing_attempt.is_some() && !sunday_p2p::pair::is_pairing_ticket(&ticket) {
        return Err("只有这一次新配对能等待批准。".into());
    }
    let wait = pairing_attempt.as_deref().or(connect_attempt.as_deref())
        .map(|id| state.pair_wait.begin(id)).transpose()?;
    // 说明：(启动时只用很短的时间试着连一次电脑，
    // 连不上立刻用本机，绝不把界面卡在一次等不到的重连上)。
    let budget = Duration::from_millis(timeout_ms.unwrap_or(45_000).clamp(400, 120_000));
    // 从这里开始到函数结束，对外都算「正在连接」，状态查询据此如实回答。
    let started = tokio::time::Instant::now();
    let interactive = pairing_intent == Some(true) || pairing_attempt.is_some();
    // Prepare before acquiring the serialized dial gate for an explicit first pair.
    // A background reconnect cannot spend the foreground caller's preparation budget.
    let manual_endpoint = if interactive {
        Some(wait_for_preparation(&app, wait.as_ref(), "endpoint_wait", started + INTERACTIVE_PREP_LIMIT,
            "手机网络初始化超过 60 秒，尚未连接电脑。请检查 VPN 或切换网络后重试。",
            state.prepare_endpoint(&app)).await.map_err(|error| format!("{error} worker={}",
                state.endpoint_trace.lock().unwrap_or_else(|e| e.into_inner())))?)
    } else { None };
    let gate_deadline = if interactive { tokio::time::Instant::now() + INTERACTIVE_GATE_LIMIT }
        else { PreparationDeadline::new(started + budget).state_wait() };
    let _gate = wait_for_preparation(&app, wait.as_ref(), "dial_gate", gate_deadline,
        "另一次设备连接正在进行，请稍后重试。", async { Ok(state.dialing_gate.lock().await) }).await?;
    let deadline = dial_deadline_after_preparation(started, budget, interactive);
    let preparation = PreparationDeadline::new(deadline);
    if disconnect_serial != state.disconnect_serial.load(Ordering::Acquire) {
        return Err("已断开这次连接".into());
    }
    if let Some(peer) = expected_peer.as_deref() {
        {
            let _trust = state.trust_guard();
            let store = state.trust().map_err(|_| "Unable to read the device trust state".to_owned())?;
            if store.is_revoked(peer) || (expected_previous_link_epoch.is_some() && !store.is_trusted(peer)) {
                return Err("The selected device is no longer trusted".into());
            }
        }
        // Check the actual selected owner before endpoint prep can start a
        // transport. Check again while taking the old owner below.
        let inner = wait_for_preparation(&app, wait.as_ref(), "selected_state", preparation.state_wait(),
            "正在读取当前设备连接，请稍后重试。", async { Ok(state.inner.lock().await) }).await?;
        if let Some(previous) = inner.client.as_ref() {
            require_workbench_peer(Some(peer), &previous.peer)?;
        }
    }
    #[cfg(target_os = "android")]
    let recovery = if let Some(old_epoch) = expected_previous_link_epoch {
        let peer = expected_peer.as_deref().ok_or("Missing recovery peer")?;
        Some(crate::crossdesk_original_android::RecoveryClaim::begin(peer, old_epoch, &state.generation)
            .ok_or("The exact interrupted remote view can no longer resume")?)
    } else {
        if crate::crossdesk_original_android::enabled() {
            if let Some(peer) = expected_peer.as_deref() {
                // An old queued generic reconnect must not replace the result
                // of the one exact viewer dial, or spend its pending scope.
                if generation_on_entry != state.generation.load(Ordering::Acquire)
                    || crate::crossdesk_original_android::owns_pending_recovery(peer, &state.generation)
                {
                    return Err("The selected remote view owns this recovery".into());
                }
            }
        }
        None
    };
    #[cfg(not(target_os = "android"))]
    let _ = generation_on_entry;
    // A queued AMBIENT resume can observe an old offline snapshot while a
    // previous call has already published the same authenticated connection.
    // Do not tear that live link down. Explicit pairing/switch/disconnect and
    // exact interrupted viewer recovery keep their existing separate paths.
    if !interactive && expected_previous_link_epoch.is_none() {
        if let Some(peer) = expected_peer.as_deref() {
            let inner = wait_for_preparation(&app, wait.as_ref(), "selected_state", preparation.state_wait(),
                "正在读取当前设备连接，请稍后重试。", async { Ok(state.inner.lock().await) }).await?;
            if let Some(op) = wait.as_ref() { op.active()?; }
            if disconnect_serial != state.disconnect_serial.load(Ordering::Acquire) {
                return Err("已断开本次连接".into());
            }
            if let Some(client) = inner.client.as_ref() {
                let _trust = state.trust_guard();
                let trusted = state.trust().is_ok_and(|store| store.is_trusted(peer) && !store.is_revoked(peer));
                if p2p_link_liveness::reusable_ambient_client(client, peer, inner.client_epoch,
                    state.generation.load(Ordering::Acquire), trusted) {
                    return Ok(json!({
                        "peer": peer,
                        "name": client.peer_name,
                        "resume": client.resume_ticket().ok(),
                    }));
                }
            }
        }
    }
    // Only the actual serialized dial owns the connecting flag. A waiting
    // attempt which times out must not clear the current attempt's flag.
    state.connecting.store(true, Ordering::SeqCst);
    let _dialing = DialingGuard(state.connecting.clone());

    let prepared = match manual_endpoint {
        Some(endpoint) => endpoint,
        None => wait_for_preparation(&app, wait.as_ref(), "endpoint_wait", preparation.endpoint_wait(),
            "本机网络初始化未完成，尚未向电脑发起连接。", state.prepare_endpoint(&app)).await
            .map_err(|error| format!("{error} worker={}", state.endpoint_trace.lock().unwrap_or_else(|e| e.into_inner())))?,
    };
    let (endpoint, generation) = {
        let mut inner = wait_for_preparation(&app, wait.as_ref(), "publish_state", preparation.state_wait(),
            "正在更新设备连接，尚未向电脑发起连接。", async { Ok(state.inner.lock().await) }).await?;
        if let Some(op) = wait.as_ref() { op.active()?; }
        if tokio::time::Instant::now() >= deadline {
            return Err("设备连接准备已结束，尚未向电脑发起连接。".into());
        }
        if disconnect_serial != state.disconnect_serial.load(Ordering::Acquire) {
            return Err("已断开这次连接".into());
        }
        if let Some(previous) = inner.client.as_ref() {
            require_workbench_peer(expected_peer.as_deref(), &previous.peer)?;
        }
        #[cfg(target_os = "android")]
        let generation = if let Some(claim) = recovery.as_ref() {
            claim.advance(inner.client.as_ref()).ok_or("The interrupted link is no longer current")?
        } else {
            state.generation.fetch_add(1, Ordering::SeqCst) + 1
        };
        #[cfg(not(target_os = "android"))]
        let generation = state.generation.fetch_add(1, Ordering::SeqCst) + 1;
        if let Some(previous) = inner.client.take() {
            if previous.is_alive() {
                let _ = state.diagnostics.record(&previous.peer, "disconnected", previous.path());
            }
            // The scoped old Client is already dead; closing it again would
            // replace its positive timeout with a manual-close terminal cause.
            if expected_previous_link_epoch.is_none() { previous.close(); }
        }
        inner.client_epoch = None;
        P2pState::publish_endpoint(&mut inner, &prepared);
        state.incoming_files.clear_link();
        state.clear_selected_status().await;
        state.video.close(None).await;
        (prepared.endpoint, generation)
    };

    #[cfg(target_os = "android")]
    if generation > 1 && recovery.is_none() {
        // Do not clear a decoder published by a different connection attempt.
        let _selected = until_pair_cancelled(wait.as_ref(), state.inner.lock()).await?;
        if let Some(op) = wait.as_ref() { op.active()?; }
        if state.generation.load(Ordering::Acquire) == generation {
            crate::crossdesk_original_android::clear();
        }
    }

    // 说明：(先告诉界面目标地址，
    // 再给整次尝试一个明确的上限，超时就报可执行的原因，而不是让 iroh 叠三层超时)。
    let address = pinned_address.or_else(|| sunday_p2p::decode_any_ticket(&ticket).ok());
    let diagnostic_peer = address.as_ref().map(|addr| addr.id.to_string());
    // Only the existing user-selected Pair flow sets intent. A resume-only
    // ticket cannot create ordinary-file trust, even through that same UI.
    let explicit_valid_pair = explicit_pair_pins_pc(&ticket, diagnostic_peer.as_deref(), pairing_intent == Some(true));
    let ordinary_file_offer = if let (true, Some(pinned)) = (cfg!(target_os = "android"), diagnostic_peer.as_deref()) {
        let _trust = state.trust_guard();
        let store = state.trust().map_err(|_| "暂时无法读取配对状态".to_owned())?;
        may_receive_from_pair(&store, pinned, explicit_valid_pair)?
    } else { false };
    let target = address.as_ref()
        .and_then(|addr| {
            addr.addrs.iter().find_map(|item| match item {
                sunday_p2p::iroh::TransportAddr::Ip(ip) => Some(ip.to_string()),
                _ => None,
            })
        })
        .unwrap_or_default();
    if tokio::time::Instant::now() >= deadline {
        return Err("设备连接准备已结束，尚未向电脑发起连接。".into());
    }
    app.emit(
        "p2p-progress",
        json!({ "phase": "dialing", "target": target }),
    )
    .ok();
    if let Some(peer) = &diagnostic_peer {
        let _ = state.diagnostics.record(peer, "connecting", PathKind::Unknown);
    }
    let call = async {
        if let Some(id) = pairing_attempt.as_ref() {
            let app = app.clone();
            let id = id.to_owned();
            let owner_epoch = Arc::clone(&state.generation);
            Client::dial_waiting_for_approval(&endpoint, &ticket, &name, ordinary_file_offer, move || {
                if owner_epoch.load(Ordering::Acquire) == generation {
                    let _ = app.emit("p2p-progress", json!({"phase":"pairing_pending","pairingAttempt":id}));
                }
            }).await
        } else if ordinary_file_offer {
            Client::dial_for_file_receiver(&endpoint, &ticket, &name).await
        } else {
            Client::dial(&endpoint, &ticket, &name).await
        }
    };
    #[cfg(target_os = "android")]
    if recovery.as_ref().is_some_and(|claim| !claim.still_owns_attempt(generation)) {
        return Err("The recovery stopped before dialing the device".into());
    }
    let dial_started = std::time::Instant::now();
    let native_dial_result = until_pair_cancelled(wait.as_ref(),
        tokio::time::timeout_at(deadline, call)).await?;
    if state.generation.load(Ordering::Acquire) != generation {
        if let Ok(Ok(client)) = native_dial_result { client.close(); }
        return Err("已断开这次连接".into());
    }
    let client = match native_dial_result {
        Ok(Ok(client)) => client,
        Ok(Err(error)) => {
            if let Some(peer) = &diagnostic_peer {
                let _ = state.diagnostics.record(peer, "failed", PathKind::Unknown);
            }
            app.emit("p2p-progress", json!({ "phase": "failed", "target": target }))
                .ok();
            let chain = safe_source_chain(&error);
            return Err(format!("{} [P2P_DIAG stage=dial; elapsedMs={}; sourceChain={}; {}]",
                safe_diagnostic_hint(&chain), dial_started.elapsed().as_millis(), chain, relay_health(&endpoint)));
        }
        Err(_) => {
            if let Some(peer) = &diagnostic_peer {
                let _ = state.diagnostics.record(peer, "failed", PathKind::Unknown);
            }
            app.emit("p2p-progress", json!({ "phase": "timeout", "target": target }))
                .ok();
            return Err(format!("连接超时。请确认电脑上的 Sunday 正在运行，使用新连接码，并检查手机网络/VPN。 [P2P_DIAG stage=dial; elapsedMs={}; budgetMs={}; sourceChain=deadline; {}]",
                dial_started.elapsed().as_millis(), budget.as_millis(), relay_health(&endpoint)));
        }
    };
    let client = Arc::new(client);
    if let Some(op) = wait.as_ref() {
        if let Err(error) = op.attach(&client) { client.close(); return Err(error); }
    }
    let peer = client.peer.clone();
    let peer_name = client.peer_name.clone();
    if ordinary_file_offer {
        // The dial succeeds only after the original host sends an accepted
        // Welcome. Confirm the exact QUIC identity before durable local state.
        let local_pair = (|| -> Result<bool, String> {
            let pinned = diagnostic_peer.as_deref().ok_or("缺少目标电脑身份")?;
            let _trust = state.trust_guard();
            let mut store = state.trust().map_err(|_| "暂时无法读取配对状态".to_owned())?;
            retain_approved_pair(&mut store, pinned, &client.authenticated_peer(), &peer, &peer_name, explicit_valid_pair)
        })();
        match local_pair {
            Ok(true) => {}
            Ok(false) => { client.close(); return Err("电脑未完成本地配对".into()); }
            Err(error) => { client.close(); return Err(error); }
        }
    }
    let _ = state.diagnostics.record(&peer, "connected", client.path());
    // 说明：(隧道建立只说明
    // QUIC 通了；先向电脑要一次 initialize、再 ping 一次，Core 没起来就是 degraded)。
    let probe_budget = deadline
        .saturating_duration_since(tokio::time::Instant::now())
        .min(Duration::from_secs(8));
    let (core_ready, session_ready) = if probe_budget.is_zero() {
        (false, false)
    } else {
        match until_pair_cancelled(wait.as_ref(), client_workbench_probe(&client, probe_budget)).await {
            Ok(probe) => probe,
            Err(error) => { client.close(); return Err(error); }
        }
    };
    if let Some(op) = wait.as_ref() {
        if let Err(error) = op.active() { client.close(); return Err(error); }
    }
    let alive = client.alive_flag();
    {
        let mut inner = match until_pair_cancelled(wait.as_ref(), state.inner.lock()).await {
            Ok(inner) => inner,
            Err(error) => { client.close(); return Err(error); }
        };
        if let Some(op) = wait.as_ref() {
            if let Err(error) = op.active() { client.close(); return Err(error); }
        }
        if generation != state.generation.load(Ordering::Acquire) || !client.is_alive() {
            client.close();
            return Err("The selected device changed during the connection".into());
        }
        #[cfg(target_os = "android")]
        if let Some(claim) = recovery.as_ref() {
            let _trust = state.trust_guard();
            let trusted = state.trust().is_ok_and(|store| store.is_trusted(&peer) && !store.is_revoked(&peer));
            if !trusted || !client.is_alive() || client.authenticated_peer() != peer
                || expected_peer.as_deref() != Some(peer.as_str()) || !claim.publish(generation, || {
                    inner.client = Some(Arc::clone(&client));
                    inner.client_epoch = Some(generation);
                })
            {
                client.close();
                return Err("The recovery no longer owns the authenticated device".into());
            }
        } else {
            inner.client = Some(Arc::clone(&client));
            inner.client_epoch = Some(generation);
        }
        #[cfg(not(target_os = "android"))]
        {
            inner.client = Some(Arc::clone(&client));
            inner.client_epoch = Some(generation);
        }
        *state.peer.lock().await = Some(peer.clone());
        *state.alive.lock().await = Arc::clone(&alive);
        state.core_probed.store(true, Ordering::SeqCst);
        state.core_ready.store(core_ready, Ordering::SeqCst);
        state.business.store(session_ready, Ordering::SeqCst);
    }
    let resume = client.resume_ticket().ok();

    // 说明：(Core 的通知由 PC 侧泵进隧道，这里换成 Tauri 事件交给界面；
    // 界面拿到的是同一条通知，不需要知道它是从哪条网络路径来的)。
    let mut events = client.subscribe();
    let event_peer = peer.clone();
    let current_generation = Arc::clone(&state.generation);
    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        use tauri::Emitter;
        loop {
            let delivery = events.recv().await;
            if current_generation.load(Ordering::SeqCst) != generation {
                return;
            }
            match delivery {
                Ok(event) => {
                    handle
                        .emit(
                            "p2p-event",
                            json!({ "peer": event_peer, "method": event.method, "params": event.params }),
                        )
                        .ok();
                }
                // 说明：(以前 Lagged 会让这个转发任务直接
                // 退出，手机从此只发得出、收不到，连断线都不算；现在告诉界面重新 resume)。
                Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => {
                    handle
                        .emit(
                            "p2p-event",
                            json!({ "peer": event_peer, "method": "thread/gap", "params": { "reason": "p2p_lagged" } }),
                        )
                        .ok();
                }
                Err(_) => break,
            }
        }
    });

    // 说明：(断线必须主动告诉界面，而不是等下一次操作超时；
    // 界面收到 lost 才会显示「断开了」并开始重连)。
    {
        let owned = Arc::clone(state.inner());
        let watch = Arc::clone(&alive);
        let handle = app.clone();
        let closed_peer = peer.clone();
        let watched_client = Arc::clone(&client);
        tauri::async_runtime::spawn(async move {
            use tauri::Emitter;
            let mut route = watched_client.path();
            loop {
                tokio::time::sleep(Duration::from_secs(1)).await;
                if owned.generation.load(Ordering::SeqCst) != generation {
                    return;
                }
                if watch.load(Ordering::SeqCst) {
                    let current = watched_client.path();
                    if current != route && current != PathKind::Unknown {
                        route = current;
                        let _ = owned.diagnostics.record(&closed_peer, "connected", route);
                    }
                    continue;
                }
                // Do not report another selected Client or a replacement epoch.
                if watched_client.authenticated_peer() != closed_peer
                    || !Arc::ptr_eq(&*owned.alive.lock().await, &watch)
                    || owned.generation.load(Ordering::SeqCst) != generation
                {
                    return;
                }
                #[cfg(target_os = "android")]
                if watched_client.terminal_cause()
                    == Some(sunday_p2p::link::ClientTerminalCause::TransportTimedOut)
                {
                    let transport = Arc::clone(&watched_client);
                    let epoch_source = Arc::clone(&owned.generation);
                    let live = Arc::clone(&watch);
                    let peer = closed_peer.clone();
                    let _ = tauri::async_runtime::spawn_blocking(move || {
                        crate::crossdesk_original_android::transport_ended(
                            &transport, &peer, generation, &epoch_source, &live,
                        );
                    }).await;
                }
                let mut selected = owned.inner.lock().await;
                if owned.generation.load(Ordering::Acquire) != generation
                    || !selected.client.as_ref().is_some_and(|client| Arc::ptr_eq(client, &watched_client)) {
                    return;
                }
                let _ = owned.diagnostics.record(&closed_peer, "disconnected", route);
                // Preserve the transport's typed end cause, not a second explicit close.
                drop(selected.client.take());
                selected.client_epoch = None;
                owned.clear_selected_status().await;
                // Existing progress signal only: no authority, viewer handle,
                // permission or redial action is granted by this metadata.
                handle.emit("p2p-progress", json!({
                    "phase": "lost",
                    "linkEpoch": generation,
                    "terminalCause": terminal_cause_code(watched_client.terminal_cause()),
                })).ok();
                return;
            }
        });
    }

    let selected = match until_pair_cancelled(wait.as_ref(), state.inner.lock()).await {
        Ok(inner) => inner,
        Err(error) => { client.close(); return Err(error); }
    };
    if let Some(op) = wait.as_ref() {
        if let Err(error) = op.active() { client.close(); return Err(error); }
    }
    if state.generation.load(Ordering::Acquire) != generation
        || !selected.client.as_ref().is_some_and(|bound| Arc::ptr_eq(bound, &client)) {
        return Err("工作设备已经切换".into());
    }
    if ordinary_file_offer && client.authenticated_peer() == peer
    {
        let _trust = state.trust_guard();
        let still_trusted = state.trust().is_ok_and(|store| store.is_trusted(&peer) && !store.is_revoked(&peer));
        if !still_trusted {
            client.close();
            return Err("这台电脑已不在配对列表中".into());
        }
        let (allow, receive) = state.incoming_files.grant(peer.clone(), generation);
        let epoch = Arc::clone(&state.generation);
        let allowed = Arc::new(move || epoch.load(Ordering::SeqCst) == generation && allow());
        if let Err(error) = client.attach_file_receiver(&peer, allowed, receive) {
            eprintln!("[sunday] ordinary file receive is not ready: {error}");
        }
    }
    if session_ready {
        app.emit("p2p-progress", json!({ "phase": "connected", "target": target, "ownedDesktopDial": wait.is_some() })).ok();
        // 说明：(连上真正的 Android 原生 P2P 后后台补传，旧版电脑不影响连接)。
        let diagnostics = Arc::clone(&state.diagnostics);
        let upload_client = Arc::clone(&client);
        tauri::async_runtime::spawn(async move { let _ = diagnostics.upload(&upload_client).await; });
    } else {
        let reason = if core_ready { "session_not_resumed" } else { "core_unavailable" };
        app.emit("p2p-progress", json!({ "phase": "degraded", "reason": reason, "target": target })).ok();
    }
    if let Some(op) = wait.as_ref() {
        if let Err(error) = op.active() { client.close(); return Err(error); }
    }
    let mut result = json!({ "peer": peer, "name": peer_name, "resume": resume });
    if expected_previous_link_epoch.is_some() {
        if !selected_link_matches(Some(generation), selected.client_epoch,
            state.generation.load(Ordering::Acquire), expected_peer.as_deref(),
            &client.peer, &client.authenticated_peer(), client.is_alive())
            || !selected.client.as_ref().is_some_and(|bound| Arc::ptr_eq(bound, &client))
        {
            return Err("The recovered link is no longer selected".into());
        }
        result["linkEpoch"] = json!(generation);
    }
    Ok(result)
}

#[tauri::command]
pub fn p2p_cancel_pair_wait(state: State<'_, Arc<P2pState>>, pairing_attempt: String) -> Result<(), String> {
    cancel_connect_attempt(state.inner(), &pairing_attempt)
}

#[tauri::command]
pub fn p2p_cancel_connect_attempt(state: State<'_, Arc<P2pState>>, connect_attempt: String) -> Result<(), String> {
    cancel_connect_attempt(state.inner(), &connect_attempt)
}

fn cancel_connect_attempt(state: &P2pState, attempt: &str) -> Result<(), String> {
    // Pre-Welcome cancellation wakes its exact future; late cancellation may
    // close only the Client attached by that call, never a newer selected link.
    if let Some(link) = state.pair_wait.cancel(attempt)? {
        link.close();
    }
    Ok(())
}

/// Probe Core readiness on the currently selected connection, not Iroh liveness.
#[tauri::command]
pub async fn p2p_probe(state: State<'_, Arc<P2pState>>) -> Result<bool, String> {
    let (client, epoch) = {
        let inner = state.inner.lock().await;
        (inner.client.clone(), inner.client_epoch)
    };
    let Some(client) = client else { return Ok(false) };
    let ready = p2p_link_liveness::probe_core(&client, p2p_link_liveness::core_probe_budget(client.rtt_ms())).await;
    {
        let inner = state.inner.lock().await;
        if inner.client_epoch != epoch || epoch != Some(state.generation.load(Ordering::Acquire))
            || !inner.client.as_ref().is_some_and(|selected| Arc::ptr_eq(selected, &client))
            || !client.is_alive() {
            // A stale foreground probe cannot mark a replacement or close it.
            return Ok(false);
        }
        state.core_probed.store(true, Ordering::SeqCst);
        state.core_ready.store(ready, Ordering::SeqCst);
    }
    if ready {
        let diagnostics = Arc::clone(&state.diagnostics);
        tauri::async_runtime::spawn(async move { let _ = diagnostics.upload(&client).await; });
    }
    Ok(ready)
}

fn terminal_cause_code(cause: Option<sunday_p2p::link::ClientTerminalCause>) -> &'static str {
    use sunday_p2p::link::ClientTerminalCause;
    match cause {
        Some(ClientTerminalCause::TransportTimedOut) => "transport_timed_out",
        Some(ClientTerminalCause::AuthorizationDenied) => "authorization_denied",
        Some(ClientTerminalCause::LocalClose) => "local_close",
        _ => "unknown",
    }
}

fn require_workbench_peer(expected_peer: Option<&str>, connected_peer: &str) -> Result<(), String> {
    if expected_peer.is_some_and(|peer| peer != connected_peer) {
        return Err("工作设备已经切换，请在当前设备重新打开会话".to_owned());
    }
    Ok(())
}

/// Starts the existing chunked ordinary-file sender after the user picks one
/// document. No source path, ticket, or attachment route is supplied by JS.
#[tauri::command]
pub async fn p2p_send_selected_file(
    app: tauri::AppHandle,
    state: State<'_, Arc<P2pState>>,
    id: String,
    expected_peer: String,
) -> Result<Value, String> {
    use crate::android_send_candidate::{send_selected_to_peer, ActivePeer, FileCallError};
    use crate::android_stage_candidate::{staging_id, PickerStage};
    use tauri::Manager as _;

    if !staging_id(&id) || expected_peer.is_empty() {
        return Err("文件发送参数无效".to_owned());
    }
    let current = || async {
        state.inner.lock().await.client.as_ref().filter(|c| c.is_alive())
            .map(|client| ActivePeer { peer: client.peer.clone(), client: Arc::clone(client) })
    };
    let before = current().await.ok_or_else(|| "请先连接要接收文件的电脑".to_owned())?;
    require_workbench_peer(Some(&expected_peer), &before.peer)?;
    let mut lease = state.outgoing_files.begin(&id, &expected_peer)?;

    let outcome: Result<bool, String> = async {
        let cache = app.path().app_cache_dir().map_err(|e| e.to_string())?;
        std::fs::create_dir_all(&cache).map_err(|e| e.to_string())?;
        let stage = PickerStage::reserve(&cache, &id).map_err(|e| e.to_string())?;
        let name = tokio::select! {
            biased;
            _ = lease.stop.wait() => return Ok(false),
            result = crate::picker::pick_staged_transfer(stage.native_directory()) => result?,
        };
        let Some(name) = name else { return Ok(false) };
        let target = current().await.ok_or_else(|| "电脑已断开，请重新选择文件".to_owned())?;
        // This choice belongs to the visible peer before the system picker opened.
        // Even a switch away and back to the same PC invalidates its picker session.
        crate::android_send_candidate::require_original_picker_client(&before.client, &target.client)?;
        let (path, name) = stage.selected(&name).map_err(|e| e.to_string())?;
        let reply = send_selected_to_peer(
            &path, Some(&name), &id, &expected_peer, &lease.stop.stopped, &lease.sink(), current,
            |client, method: String, params| async move {
                match tokio::time::timeout(Duration::from_secs(25), client.call(&method, params)).await {
                    Ok(Ok(result)) => Ok(result),
                    Ok(Err(error)) if client.is_alive() => Err(FileCallError::Refused(error)),
                    Ok(Err(error)) => Err(FileCallError::LinkInterrupted(error)),
                    Err(error) => Err(FileCallError::LinkInterrupted(error.into())),
                }
            },
        ).await;
        match reply {
            Ok(_) => Ok(true),
            Err(error) if error.to_string().starts_with("[file_cancelled]") => Ok(false),
            Err(error) => Err(error.to_string()),
        }
    }.await;
    match outcome {
        Ok(true) => { lease.finish("completed", ""); Ok(json!({ "transferId": id, "completed": true })) }
        Ok(false) => { lease.finish("cancelled", "文件发送已取消"); Ok(json!({ "transferId": id, "cancelled": true })) }
        Err(error) => { lease.finish("failed", &error); Err(error) }
    }
}

#[tauri::command]
pub fn p2p_cancel_transfer(
    state: State<'_, Arc<P2pState>>, id: String, expected_peer: String, direction: Option<String>,
) -> Value {
    let requested = if direction.as_deref() == Some("receive") {
        state.incoming_files.requested_cancel(&expected_peer, &id)
    } else {
        state.outgoing_files.request_cancel(&id, &expected_peer)
    };
    json!({ "id": id, "requested": requested })
}

#[tauri::command]
pub async fn p2p_save_received_file(
    state: State<'_, Arc<P2pState>>, id: String, expected_peer: String,
) -> Result<Value, String> {
    let mut save = {
        let _trust = state.trust_guard();
        let trust = state.trust().map_err(|_| "暂时无法读取配对状态".to_owned())?;
        if !trust.is_trusted(&expected_peer) || trust.is_revoked(&expected_peer) {
            return Err("这台电脑已不在配对列表中".into());
        }
        state.incoming_files.begin_save(&expected_peer, &id)?
    };
    let saved = crate::picker::save_received_document(save.source(), save.display()).await?;
    save.finish(saved);
    Ok(json!({ "id": id, "saved": saved }))
}

#[tauri::command]
pub async fn p2p_stage_received_for_library(
    state: State<'_, Arc<P2pState>>,
    id: String,
    expected_peer: String,
) -> Result<Value, String> {
    let lease = {
        let _trust = state.trust_guard();
        let trust = state.trust().map_err(|_| "暂时无法读取配对状态".to_owned())?;
        if !trust.is_trusted(&expected_peer) || trust.is_revoked(&expected_peer) {
            return Err("这台电脑已不在配对列表中".into());
        }
        state.incoming_files.begin_save(&expected_peer, &id)?
    };
    tauri::async_runtime::spawn_blocking(move || {
        let (key, size) = crate::file_library_stage::stage(lease.source(), &expected_peer, &id)?;
        Ok(json!({
            "receipt_id": id, "from_peer": expected_peer, "name": lease.display(),
            "size": size, "staging_key": key,
        }))
    }).await.map_err(|error| error.to_string())?
}

#[tauri::command]
pub fn p2p_discard_file_library_stage(staging_key: String) -> Result<(), String> {
    crate::file_library_stage::discard(&staging_key)
}

pub(crate) async fn send_guest_project_file(
    state: &Arc<P2pState>,
    id: String,
    expected_peer: String,
    guest_path: &str,
    name: &str,
) -> Result<Value, String> {
    use crate::android_send_candidate::{send_selected_to_peer, ActivePeer, FileCallError};
    use crate::android_stage_candidate::staging_id;
    if !staging_id(&id) || expected_peer.is_empty() {
        return Err("发送编号或目标设备无效".to_owned());
    }
    let visible_root = crate::runtime::host_path(crate::runtime::GUEST_USERDATA)
        .ok_or_else(|| "手机项目尚未准备好".to_owned())?;
    let translated = crate::runtime::host_path(guest_path)
        .ok_or_else(|| "只能发送此手机自己的项目文件".to_owned())?;
    let path = translated.canonicalize().map_err(|_| "手机项目文件已不可用".to_owned())?;
    let root = visible_root.canonicalize().map_err(|_| "手机项目尚未准备好".to_owned())?;
    if !path.starts_with(root) || !path.is_file() {
        return Err("只能发送此手机自己的项目文件".to_owned());
    }
    let current = || async {
        state.inner.lock().await.client.as_ref().filter(|client| client.is_alive())
            .map(|client| ActivePeer { peer: client.peer.clone(), client: Arc::clone(client) })
    };
    let client = current().await.ok_or_else(|| "请先连接要接收文件的电脑".to_owned())?;
    require_workbench_peer(Some(&expected_peer), &client.peer)?;
    let mut lease = state.outgoing_files.begin(&id, &expected_peer)?;
    let result = send_selected_to_peer(
        &path, Some(name), &id, &expected_peer, &lease.stop.stopped, &lease.sink(), current,
        |client, method: String, params| async move {
            match tokio::time::timeout(Duration::from_secs(25), client.call(&method, params)).await {
                Ok(Ok(result)) => Ok(result),
                Ok(Err(error)) if client.is_alive() => Err(FileCallError::Refused(error)),
                Ok(Err(error)) => Err(FileCallError::LinkInterrupted(error)),
                Err(error) => Err(FileCallError::LinkInterrupted(error.into())),
            }
        },
    ).await;
    match result {
        Ok(_) => { lease.finish("completed", ""); Ok(json!({"id":id, "completed":true})) }
        Err(error) if error.to_string().starts_with("[file_cancelled]") => {
            lease.finish("cancelled", "文件发送已取消");
            Ok(json!({"id":id, "cancelled":true}))
        }
        Err(error) => {
            let message = error.to_string();
            lease.finish("failed", &message);
            Err(message)
        }
    }
}

fn selected_link_matches(wanted_epoch: Option<u64>, stamped_epoch: Option<u64>, current_epoch: u64,
    wanted_peer: Option<&str>, peer: &str, authenticated_peer: &str, live: bool) -> bool {
    match wanted_epoch {
        None => true,
        Some(epoch) => epoch != 0 && epoch <= 9_007_199_254_740_991
            && Some(epoch) == stamped_epoch && epoch == current_epoch && live
            && wanted_peer.is_some_and(|wanted| !wanted.is_empty() && wanted == peer && wanted == authenticated_peer),
    }
}

const WALLPAPER_THUMBNAIL_METHOD: &str = "remote-desktop/wallpaper-thumbnail";
const INVITE_SHARE_METHOD: &str = "pairing/invite-preview-v1";
const WALLPAPER_THUMBNAIL_MAX: usize = 32 * 1024;

fn valid_wallpaper_thumbnail(result: &Value) -> bool {
    let Some(fields) = result.as_object() else { return false; };
    if fields.len() != 2 || fields.get("contentType").and_then(Value::as_str) != Some("image/jpeg") {
        return false;
    }
    let Some(encoded) = fields.get("dataBase64").and_then(Value::as_str) else { return false; };
    let bare = encoded.trim_end_matches('=');
    let pad = encoded.len() - bare.len();
    encoded.len() % 4 == 0 && pad <= 2
        && encoded.len() / 4 * 3 <= WALLPAPER_THUMBNAIL_MAX + pad
        && bare.starts_with("/9j/")
        && bare.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'+' || b == b'/')
}

fn trusted_selected_peer(state: &P2pState, expected_peer: &str) -> bool {
    let Ok(_trust) = state.trust_updates.try_lock() else { return false; };
    state.trust().is_ok_and(|store| store.is_trusted(expected_peer) && !store.is_revoked(expected_peer))
}

/// Optional decoration. Only borrow the exact presently authenticated selected
/// PC connection; never dial a peer, change workbench state, or serialize behind
/// an unrelated user action. The Windows peer also checks its remote-control grant.
#[tauri::command]
pub async fn p2p_wallpaper_thumbnail(state: State<'_, Arc<P2pState>>, expected_peer: String) -> Result<Option<Value>, String> {
    Ok(wallpaper_for_selected_pc(state.inner(), &expected_peer).await)
}

async fn wallpaper_for_selected_pc(state: &P2pState, expected_peer: &str) -> Option<Value> {
    if expected_peer.is_empty() || expected_peer.len() > 96
        || state.connecting.load(Ordering::Acquire) || !trusted_selected_peer(state, expected_peer)
    {
        return None;
    }
    let (client, epoch) = {
        let selected = state.inner.try_lock().ok()?;
        let client = selected.client.as_ref()?;
        let epoch = selected.client_epoch?;
        if !selected_link_matches(Some(epoch), selected.client_epoch, state.generation.load(Ordering::Acquire),
            Some(expected_peer), &client.peer, &client.authenticated_peer(), client.is_alive()) {
            return None;
        }
        (Arc::clone(client), epoch)
    };
    let result = client.call_with_timeout(WALLPAPER_THUMBNAIL_METHOD, json!({}), Duration::from_secs(2)).await.ok()?;
    if state.connecting.load(Ordering::Acquire) || !valid_wallpaper_thumbnail(&result)
        || !trusted_selected_peer(state, expected_peer)
    {
        return None;
    }
    let selected = state.inner.try_lock().ok()?;
    let current = selected.client.as_ref()?;
    if !Arc::ptr_eq(current, &client) || !selected_link_matches(Some(epoch), selected.client_epoch,
        state.generation.load(Ordering::Acquire), Some(expected_peer), &current.peer,
        &current.authenticated_peer(), current.is_alive()) {
        return None;
    }
    Some(result)
}

/// Read the active, unused invitation over the exact authenticated selected
/// PC link. Does not change selection, dial, pair, or write either store.
#[tauri::command]
pub async fn p2p_pairing_invite_preview(
    state: State<'_, Arc<P2pState>>, expected_peer: String,
) -> Result<Value, String> {
    let state = state.inner();
    let state_reply = |value: &str| json!({ "state": value });
    if expected_peer.len() != 64 || !expected_peer.bytes().all(|ch| ch.is_ascii_digit() || (b'a'..=b'f').contains(&ch))
        || state.connecting.load(Ordering::Acquire) || !trusted_selected_peer(state, &expected_peer)
    {
        return Ok(state_reply("not_connected"));
    }
    let (client, epoch) = {
        let Ok(selected) = state.inner.try_lock() else { return Ok(state_reply("not_connected")); };
        let Some(client) = selected.client.as_ref() else { return Ok(state_reply("not_connected")); };
        let Some(epoch) = selected.client_epoch else { return Ok(state_reply("not_connected")); };
        if !selected_link_matches(Some(epoch), selected.client_epoch, state.generation.load(Ordering::Acquire),
            Some(&expected_peer), &client.peer, &client.authenticated_peer(), client.is_alive()) {
            return Ok(state_reply("not_connected"));
        }
        (Arc::clone(client), epoch)
    };
    let response = client.call_with_timeout(INVITE_SHARE_METHOD, json!({}), Duration::from_secs(3)).await;
    if state.connecting.load(Ordering::Acquire) || !trusted_selected_peer(state, &expected_peer) {
        return Ok(state_reply("not_connected"));
    }
    let Ok(selected) = state.inner.try_lock() else { return Ok(state_reply("not_connected")); };
    let Some(current) = selected.client.as_ref() else { return Ok(state_reply("not_connected")); };
    if !Arc::ptr_eq(current, &client) || !selected_link_matches(Some(epoch), selected.client_epoch,
        state.generation.load(Ordering::Acquire), Some(&expected_peer), &current.peer,
        &current.authenticated_peer(), current.is_alive()) {
        return Ok(state_reply("not_connected"));
    }
    drop(selected);
    let Ok(response) = response else { return Ok(state_reply("unavailable")); };
    match response.get("state").and_then(Value::as_str) {
        Some("permission_required") => Ok(state_reply("permission_required")),
        Some("not_ready") => Ok(state_reply("not_ready")),
        Some("ready") => {
            let Some(text) = response.get("ticket").and_then(Value::as_str).filter(|s| s.len() <= 1800)
            else { return Ok(state_reply("unavailable")); };
            let Ok(ticket) = sunday_p2p::pair::decode(text) else { return Ok(state_reply("unavailable")); };
            if response.get("issuer").and_then(Value::as_str) != Some(expected_peer.as_str())
                || ticket.addr.id.to_string() != expected_peer
                || ticket.expires_at <= sunday_p2p::pair::now()
                || response.get("expiresAt").and_then(Value::as_u64) != Some(ticket.expires_at)
            {
                return Ok(state_reply("unavailable"));
            }
            let svg = sunday_p2p::ticket_qr_svg(text).map_err(|_| "无法显示这台设备的二维码".to_owned())?;
            if state.generation.load(Ordering::Acquire) != epoch || state.connecting.load(Ordering::Acquire)
                || !trusted_selected_peer(state, &expected_peer)
            {
                return Ok(state_reply("not_connected"));
            }
            Ok(json!({ "state": "ready", "issuer": expected_peer, "ticket": text, "expiresAt": ticket.expires_at, "svg": svg }))
        }
        _ => Ok(state_reply("unavailable")),
    }
}

/// Forwards one call over the tunnel. `core_http` is what the shared UI uses for the
/// Core's REST surface; everything else is whatever the Core speaks.
#[tauri::command]
pub async fn p2p_call(
    state: State<'_, Arc<P2pState>>,
    method: String,
    params: Option<Value>,
    timeout_ms: Option<u64>,
    expected_peer: Option<String>,
    expected_link_epoch: Option<u64>,
) -> Result<Value, String> {
    // This RPC spends a private WSS intent. Only the scoped native owner,
    // never a generic WebView caller, is allowed to submit it.
    if method.starts_with("crossdesk/") {
        return Err("Paired native Join is not a WebView RPC".into());
    }
    if method == WALLPAPER_THUMBNAIL_METHOD {
        return Err("Use the selected peer thumbnail command".into());
    }
    if method == INVITE_SHARE_METHOD {
        return Err("Use the selected peer invitation command".into());
    }

    // 只在取连接时持锁：界面的项目、模型、会话是并发加载的，不该互相排队。
    let (client, selected_generation) = {
        let inner = state.inner.lock().await;
        if expected_link_epoch.is_some() && !inner.client.as_ref().is_some_and(|client|
            selected_link_matches(expected_link_epoch, inner.client_epoch, state.generation.load(Ordering::Acquire),
                expected_peer.as_deref(), &client.peer, &client.authenticated_peer(), client.is_alive()))
        {
            return Err("The exact authenticated link is no longer selected".into());
        }
        // A dead selection is not callable, but its owner still has to record
        // the exact timeout witness before removing it for native recovery.
        (
            inner.client.as_ref().filter(|client| client.is_alive()).cloned(),
            state.generation.load(Ordering::Acquire),
        )
    };
    let Some(client) = client else {
        if expected_link_epoch.is_some() { return Err("The exact authenticated link is no longer selected".into()); }
        return Err("和电脑的连接已经断开，打开「设备连接」重连或切回本机".to_owned());
    };
    // Check the actual selected Client once; a second status IPC would race device switching.
    require_workbench_peer(expected_peer.as_deref(), &client.peer)?;
    // 说明：(界面给的预算只决定这一次等待多久；超时后
    // 连接与对端状态不变，重试仍复用同一个幂等键)。
    let timeout = Duration::from_millis(timeout_ms.unwrap_or(120_000).clamp(1_000, 300_000));
    let params=params.unwrap_or_else(|| json!({}));
    #[cfg(target_os = "android")]
    let reply={
        use crate::crossdesk_original_android as original;
        let old=expected_peer.as_deref().zip(expected_link_epoch)
            .and_then(|(peer,epoch)| {
                let session=strict_stop_hint::previous_session(&method,&params,Some(peer),Some(epoch))?;
                let permit=original::observe_stop_wake(&client,&state.generation,epoch,peer,session)?;
                // A concurrent call never waits on this optional witness.
                let observer=permit.borrow_unique()?;
                Some((peer,epoch,permit,observer))
            });
        if let Some((peer,epoch,permit,mut observer))=old {
            client.call_with_verified_restore_hint(&method,params,timeout,&mut observer,epoch,|enqueue| {
                let _trust=state.trust_guard();
                if !state.trust().is_ok_and(|t|t.is_trusted(peer)&&!t.is_revoked(peer)) { return false; }
                original::with_current_stop_wake(&permit,&client,&state.generation,peer,enqueue)
            }).await
        } else {
            client.call_with_timeout(&method,params,timeout).await
        }
    };
    #[cfg(not(target_os = "android"))]
    let reply=client.call_with_timeout(&method,params,timeout).await;
    let selected = state.inner.lock().await;
    if state.generation.load(Ordering::Acquire) != selected_generation
        || selected.client_epoch != Some(selected_generation)
        || !selected.client.as_ref().is_some_and(|active| Arc::ptr_eq(active, &client)) {
        return Err("工作设备已经切换，已忽略上一台设备的回复".into());
    }
    match reply {
        Ok(result) => {
            // 任何真正的 Core 调用成功，都说明 Core 这一层是通的；ping/whoami/echo/file/*
            // 由传输层自己处理，不能拿来证明 Core 可用。
            if !matches!(method.as_str(), "ping" | "whoami" | "echo") && !method.starts_with("file/") {
                state.core_ready.store(true, Ordering::SeqCst);
                state.core_probed.store(true, Ordering::SeqCst);
            }
            if method == "thread/resume" {
                state.business.store(true, Ordering::SeqCst);
            }
            Ok(result)
        }
        Err(error) => {
            let message = format!("{error:#}");
            if method != "ping"
                && (message.contains("RPC") || message.contains("Core") || message.contains("Core 端口"))
            {
                state.core_probed.store(true, Ordering::SeqCst);
                state.core_ready.store(false, Ordering::SeqCst);
            }
            Err(message)
        }
    }
}

/// 实时扫码：相机预览里识别到二维码就回填票据。
///
/// 说明：(相机常开，每几帧解一次，
/// 识别到立即返回，不再经过系统相机拍照与落盘)。
#[tauri::command]
pub async fn p2p_scan() -> Result<Value, String> {
    let (request, receiver) = crate::picker::open_request();
    if let Err(error) = crate::picker::start_qr(&request) {
        crate::picker::forget(&request);
        return Err(error);
    }
    let answer = tauri::async_runtime::spawn_blocking(move || {
        receiver.recv_timeout(std::time::Duration::from_secs(120))
    })
    .await
    .map_err(|error| error.to_string())?;
    match answer {
        Ok(text) if !text.is_empty() => Ok(json!({ "ticket": text })),
        _ => Ok(json!({ "ticket": serde_json::Value::Null })),
    }
}

/// The ticket as an SVG QR code, so the other device can just scan it.
#[tauri::command]
pub async fn p2p_qr(ticket: String) -> Result<Value, String> {
    let svg = sunday_p2p::ticket_qr_svg(&ticket).map_err(|error| error.to_string())?;
    Ok(json!({ "svg": svg }))
}

#[tauri::command]
pub async fn p2p_status(state: State<'_, Arc<P2pState>>) -> Result<Value, String> {
    Ok(status_value(state.inner()).await)
}

/// 现在这一刻给界面看的快照（命令与 2 秒事件推送共用同一份）。
async fn status_value(state: &P2pState) -> Value {
    // 有一条调用正在进行时锁是拿不到的，那说明隧道正常在用；状态查询不能排在它后面。
    let snapshot = state.inner.try_lock().ok().map(|inner| {
        (
            inner
                .client
                .as_ref()
                .map(|client| client.is_alive())
                .unwrap_or(false),
            inner.client.as_ref().map(|client| client.peer.clone()),
            inner.ticket.clone(),
            inner.client.as_ref()
                .filter(|client| client.is_alive())
                .map(|client| client.path_snapshot())
                .unwrap_or((PathKind::Unknown, 0)),
        )
    });
    let cached = state.peer.lock().await.clone();
    let alive_now = state.alive.lock().await.load(Ordering::SeqCst);
    let dialing = state.connecting.load(Ordering::SeqCst);
    let (connected, peer, ticket, route) = match snapshot {
        Some((connected, peer, ticket, route)) => (connected, peer.or(cached), ticket, route),
        // 锁被一条调用占着：连通性只看存活标志，不能拿「锁拿不到」当「已连接」。
        None => (alive_now && !dialing, cached, String::new(), (PathKind::Unknown, 0)),
    };
    let transport = connected && alive_now;
    let (path, rtt_ms) = if transport { route } else { (PathKind::Unknown, 0) };
    let authenticated = transport;
    let core = if !transport {
        CoreLayer::Unknown
    } else if state.core_probed.load(Ordering::SeqCst) {
        if state.core_ready.load(Ordering::SeqCst) {
            CoreLayer::Ready
        } else {
            CoreLayer::Down
        }
    } else {
        CoreLayer::Unknown
    };
    let session = if state.business.load(Ordering::SeqCst) {
        SessionLayer::Resumed
    } else {
        SessionLayer::NotResumed
    };
    let layers = Layers {
        transport,
        device: if authenticated {
            DeviceLayer::Authenticated
        } else {
            DeviceLayer::Unpaired
        },
        core,
        session,
    };
    let view = layers.view();
    let reason = match &view {
        View::Degraded { reason } => reason.code(),
        _ => "-",
    };
    json!({
        // connected 保留给老界面（= 隧道活着）；新界面只看 view / layers。
        "connected": transport,
        "connecting": dialing,
        "peer": peer,
        "ticket": ticket,
        // 说明：(四层齐了才是 connected；Core 没起来是 degraded)。
        "view": view.phase(),
        "reason": reason,
        "layers": layers_json(&layers),
        "path": path.as_str(),
        "rttMs": rtt_ms,
        "canSendSelectedFile": cfg!(target_os = "android"),
        "canReceiveOrdinaryFile": cfg!(target_os = "android"),
        "transfers": state.outgoing_files.snapshot().into_iter().chain(state.incoming_files.snapshot()).collect::<Vec<_>>(),
    })
}

/// 事件驱动状态：2 秒算一次，只有真的变了才推 `p2p-state`。
///
/// 说明：(手机设备页以前只靠拨号/断开事件；Core
/// 中途挂掉或恢复没有推送。这里让宿主自己推状态，界面不用猜，也不用定时轮询)。
pub fn start_emitter(app: tauri::AppHandle, state: Arc<P2pState>) {
    tauri::async_runtime::spawn(async move {
        use tauri::Emitter as _;
        let mut last = String::new();
        let mut last_probe = std::time::Instant::now();
        let mut last_file_sweep = std::time::Instant::now();
        loop {
            tokio::time::sleep(Duration::from_secs(2)).await;
            // 说明：(隧道仍在线时也定期验证电脑 Core，停答即降级，恢复就更新)。
            let transport = state.alive.lock().await.load(Ordering::SeqCst);
            if transport && last_probe.elapsed() >= Duration::from_secs(10) {
                last_probe = std::time::Instant::now();
                let generation = state.generation.load(Ordering::SeqCst);
                let client = state.inner.lock().await.client.clone();
                if let Some(client) = client {
                    let budget = p2p_link_liveness::core_probe_budget(client.rtt_ms());
                    let (ready, resumed) = if state.business.load(Ordering::SeqCst) {
                        // Do not reinitialize a proved session or alter its cursor.
                        let ready = client
                            .call_with_timeout(
                                "settings.get",
                                json!({ "namespace": "core.onboarding" }),
                                budget,
                            )
                            .await
                            .is_ok();
                        (ready, true)
                    } else {
                        client_workbench_probe(&client, budget).await
                    };
                    let inner = state.inner.lock().await;
                    let same_client = inner
                        .client
                        .as_ref()
                        .is_some_and(|current| Arc::ptr_eq(current, &client));
                    if same_client
                        && state.generation.load(Ordering::SeqCst) == generation
                        && client.is_alive()
                    {
                        state.core_ready.store(ready, Ordering::SeqCst);
                        state.core_probed.store(true, Ordering::SeqCst);
                        // The initial dial may have happened before Core started.
                        // A healthy existing tunnel can complete that first handshake
                        // here, without redialing or asking for another pairing.
                        if ready && resumed && !state.business.swap(true, Ordering::SeqCst) {
                            let _ = app.emit("p2p-progress", json!({ "phase": "connected" }));
                        }
                    }
                }
            }
            if last_file_sweep.elapsed() >= Duration::from_secs(30) {
                last_file_sweep = std::time::Instant::now();
                let inbox = Arc::clone(&state.incoming_files);
                tokio::task::spawn_blocking(move || inbox.sweep());
            }
            let snapshot = status_value(&state).await;
            let text = snapshot.to_string();
            if text == last {
                continue;
            }
            last = text;
            let _ = app.emit("p2p-state", snapshot);
        }
    });
}

/// 四层状态给界面看的稳定字符串（与桌面 `p2p_status.layers` 同形）。
fn layers_json(layers: &Layers) -> Value {
    let device = match layers.device {
        DeviceLayer::Authenticated => "authenticated",
        DeviceLayer::Paired => "paired",
        DeviceLayer::Unpaired => "unpaired",
    };
    let core = match layers.core {
        CoreLayer::Ready => "ready",
        CoreLayer::Down => "down",
        CoreLayer::Unknown => "unknown",
    };
    let session = match layers.session {
        SessionLayer::Resumed => "resumed",
        SessionLayer::NotResumed => "not_resumed",
    };
    json!({
        "transport": layers.transport,
        "device": device,
        "core": core,
        "session": session,
    })
}

#[tauri::command]
pub async fn p2p_disconnect(state: State<'_, Arc<P2pState>>) -> Result<(), String> {
    // 先推进一代，旧连接的后台监听就不会在断开之后误报「断了」。
    let next_epoch = {
        let mut inner = state.inner.lock().await;
        state.disconnect_serial.fetch_add(1, Ordering::SeqCst);
        state.connecting.store(false, Ordering::SeqCst);
        let next_epoch = state.generation.fetch_add(1, Ordering::SeqCst) + 1;
        state.incoming_files.clear_link();
        inner.client_epoch = None;
        if let Some(client) = inner.client.take() {
            let _ = state.diagnostics.record(&client.peer, "disconnected", client.path());
            client.close();
        }
        state.clear_selected_status().await;
        state.video.close(None).await;
        next_epoch
    };
    #[cfg(target_os = "android")]
    crate::crossdesk_original_android::disconnect_before(&state.generation, next_epoch);
    #[cfg(not(target_os = "android"))]
    let _ = next_epoch;
    Ok(())
}

/// 说明：(删掉那条，下一次握手就被拒绝)。
#[tauri::command]
pub async fn p2p_devices(state: State<'_, Arc<P2pState>>) -> Result<Value, String> {
    let store = state.trust().map_err(|error| error.to_string())?;
    Ok(json!({ "devices": store.devices, "revoked": store.revoked }))
}

#[tauri::command]
pub async fn p2p_revoke(state: State<'_, Arc<P2pState>>, id: String) -> Result<Value, String> {
    let removed = {
        let _trust = state.trust_guard();
        let mut store = state.trust().map_err(|error| error.to_string())?;
        let removed = store.revoke(&id);
        store.save().map_err(|_| "无法保存设备撤销状态".to_owned())?;
        if removed { state.incoming_files.forget_peer(&id); }
        removed
    };
    if removed {
        #[cfg(target_os = "android")]
        crate::crossdesk_original_android::revoke_transport_owner(&id);
        if let Some(client) = state.inner.lock().await.client.as_ref().filter(|client| client.peer == id) {
            client.close();
        }
    }
    Ok(json!({ "removed": removed }))
}

#[tauri::command]
pub fn p2p_allow(state: State<'_, Arc<P2pState>>, id: String) -> Result<Value, String> {
    let _trust = state.trust_guard();
    let mut store = state.trust().map_err(|error| error.to_string())?;
    let removed = store.allow(&id);
    if removed { store.save().map_err(|_| "无法保存设备允许状态".to_owned())?; }
    // Only clears the refusal. Does not reauthorize an old resume.
    Ok(json!({ "allowed": removed }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn an_offline_phone_publishes_an_unknown_path_without_stale_latency() {
        let directory = tempfile::tempdir().unwrap();
        let state = P2pState::new(directory.path().into(), directory.path().join("ordinary-receive"));
        let report = status_value(&state).await;
        assert_eq!(report["path"], "unknown");
        assert_eq!(report["rttMs"], 0);
        assert_eq!(report["connected"], false);
    }

    #[test]
    fn exact_call_requires_real_current_stamp_and_both_peer_identities() {
        let bound = |epoch, wanted, peer, tls, alive| selected_link_matches(
            Some(8), epoch, 8, wanted, peer, tls, alive);
        assert!(bound(Some(8), Some("pc"), "pc", "pc", true));
        assert!(!bound(Some(7), Some("pc"), "pc", "pc", true));
        assert!(!bound(Some(8), Some("pc"), "other", "pc", true));
        assert!(!bound(Some(8), Some("pc"), "pc", "other", true));
        assert!(!bound(Some(8), None, "pc", "pc", true));
        assert!(!bound(Some(8), Some("pc"), "pc", "pc", false));
        assert!(!selected_link_matches(Some(8), Some(8), 9, Some("pc"), "pc", "pc", true));
        assert!(selected_link_matches(None, None, 0, None, "", "", false));
    }

    #[test]
    fn pinned_recovery_rejects_bad_or_unrelated_tickets_before_taking_the_owner() {
        use sunday_p2p::iroh::{EndpointAddr, SecretKey};

        let a = EndpointAddr::new(SecretKey::generate().public());
        let b = EndpointAddr::new(SecretKey::generate().public());
        let peer = a.id.to_string();
        let valid = sunday_p2p::encode_ticket(&a).unwrap();
        let wrong = sunday_p2p::encode_ticket(&b).unwrap();
        for (ticket, expected, pairing_requested, allowed) in [
            (valid.as_str(), Some(peer.as_str()), false, true),
            (wrong.as_str(), Some(peer.as_str()), false, false),
            ("sunday1:malformed", Some(peer.as_str()), false, false),
            ("sunday2:short-invite", Some(peer.as_str()), false, false),
            (valid.as_str(), Some(peer.as_str()), true, false),
            (valid.as_str(), Some(""), false, false),
            ("sunday2:first-pair-bypasses-resume-only-policy", None, true, true),
        ] {
            let durable = ticket.starts_with("sunday1:");
            let decoded = durable.then(|| sunday_p2p::decode_any_ticket(ticket).ok()).flatten();
            let destination = decoded.map(|addr| addr.id.to_string());
            assert_eq!(
                require_pinned_resume(expected, durable, destination.as_deref(), pairing_requested).is_ok(),
                allowed,
            );
        }
    }

    #[test]
    fn a_stale_workbench_request_does_not_match_the_new_device() {
        assert!(require_workbench_peer(Some("desk-a"), "desk-b").is_err());
        assert!(require_workbench_peer(Some("desk-b"), "desk-b").is_ok());
        assert!(require_workbench_peer(None, "desk-b").is_ok());
    }

    #[tokio::test]
    async fn a_live_tunnel_retries_unfinished_core_handshake_without_redial() {
        use std::cell::{Cell, RefCell};
        use std::future::ready;

        let methods = RefCell::new(Vec::new());
        let core_up = Cell::new(false);
        let ping_up = Cell::new(false);
        let fake_call = |method, _, timeout| {
            assert!(timeout > Duration::ZERO && timeout <= Duration::from_secs(5));
            methods.borrow_mut().push(method);
            ready(match method {
                "initialize" => core_up.get(),
                "ping" => ping_up.get(),
                _ => panic!("unexpected handshake method: {method}"),
            })
        };

        assert_eq!(
            probe_workbench(Duration::from_secs(5), fake_call).await,
            (false, false)
        );
        core_up.set(true);
        assert_eq!(
            probe_workbench(Duration::from_secs(5), fake_call).await,
            (true, false)
        );
        ping_up.set(true);
        assert_eq!(
            probe_workbench(Duration::from_secs(5), fake_call).await,
            (true, true)
        );
        assert_eq!(methods.into_inner(), ["initialize", "initialize", "ping", "initialize", "ping"]);
    }

    #[tokio::test]
    async fn a_failed_handshake_does_not_make_a_separate_ping_rpc() {
        use std::future::ready;

        let result = probe_workbench(Duration::from_secs(5), |method, _, _| {
            assert_eq!(method, "initialize");
            ready(false)
        })
        .await;
        assert_eq!(result, (false, false));
    }

    /// 说明：(隧道通、Core 挂了也不能算已连接)。
    #[test]
    fn a_live_tunnel_with_a_dead_core_is_degraded() {
        let layers = Layers {
            transport: true,
            device: DeviceLayer::Authenticated,
            core: CoreLayer::Down,
            session: SessionLayer::NotResumed,
        };
        assert_eq!(layers.view().phase(), "degraded");
        assert_eq!(layers_json(&layers)["core"], "down");
    }

    #[test]
    fn only_all_four_layers_count_as_connected() {
        let layers = Layers {
            transport: true,
            device: DeviceLayer::Authenticated,
            core: CoreLayer::Ready,
            session: SessionLayer::Resumed,
        };
        assert_eq!(layers.view().phase(), "connected");
        assert_eq!(layers_json(&layers), json!({
            "transport": true,
            "device": "authenticated",
            "core": "ready",
            "session": "resumed",
        }));
    }
}
