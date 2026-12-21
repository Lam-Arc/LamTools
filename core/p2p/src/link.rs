//! The tunnel: frames over one encrypted QUIC stream pair.
//!
//! user:“远程能力：手机可以连接电脑上的 Sunday，访问会话、发送消息……优先复用现有
//! Core API，不重新实现业务逻辑”+(这一层搬的就是 Core 本来就在说的 JSON-RPC 帧：
//! 同一个 method、同一份 params，到了对面直接交给同一个 Python Core)。
//!
//! user:“网络切换后尽可能恢复连接及会话状态”+(读帧必须一直在跑：应答按 id 回给调用方，
//! 事件直接交给订阅者。否则界面发得出消息却看不到回复)。
//!
//! Framing is a 4-byte big-endian length followed by UTF-8 JSON: trivial to read from any
//! side, and impossible to desync because the length is authoritative.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

use anyhow::{bail, Context, Result};
use futures_util::stream::{FuturesUnordered, StreamExt as _};
use iroh::{Endpoint, EndpointAddr};
use serde::{Deserialize, Serialize};
use tokio::sync::{broadcast, oneshot, watch, Mutex};

use crate::trust::TrustStore;

/// One framed message on the wire.
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Frame {
    /// First frame from the dialer.
    ///
    /// user:“扫码即可完成配对”+(手机扫到的那张一次性配对票原样带上来；已配对设备
    /// 重连时不带它，服务端按可信名单放行)。
    Hello {
        name: String,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        pair: Option<String>,
        #[serde(default, skip_serializing_if = "false_flag")]
        receive_ordinary_files: bool,
        /// Opt into exactly one pre-approval event and a final Welcome on this stream.
        #[serde(default, skip_serializing_if = "false_flag")]
        wait_pairing_approval: bool,
    },
    /// Answer to a hello.
    ///
    /// `name` is what the peer calls itself, so the device list shows "我的电脑" instead of
    /// a truncated node id. `#[serde(default)]` keeps a new dialer talking to an older
    /// server whose welcome had no name.
    Welcome {
        id: String,
        #[serde(default)]
        name: String,
        trusted: bool,
        /// 拒绝时给用户看的原因（“二维码用过了”之类），放行时为空。
        #[serde(default)]
        reason: String,
    },
    /// A Core-style call.
    Call { id: u64, method: String, params: serde_json::Value },
    /// Its answer.
    Reply { id: u64, result: serde_json::Value },
    /// A failed call.
    ///
    /// user:“撤权后 RPC 一律拒绝，返回明确错误码”+(`code` 是给界面与脚本判断用的
    /// 稳定标识（例如 `device_revoked`），`message` 是给人看的中文原因)。
    Error {
        id: u64,
        #[serde(default)]
        code: String,
        message: String,
    },
    /// An event the remote side should see as it happens.
    Event { method: String, params: serde_json::Value },
    Ping,
    Pong,
}

fn false_flag(flag: &bool) -> bool { !*flag }

const PENDING_APPROVAL_EVENT: &str = "pairing/pending";
const APPROVAL_WAIT: Duration = Duration::from_secs(120);
const APPROVAL_HANDSHAKE_FRAME_BYTES: usize = 4096;
const APPROVAL_STORE_RECHECK: Duration = Duration::from_millis(250);
// Only validated, host-issued pending requests may occupy these slots.
// Initial TLS/Hello admission keeps its independent, unchanged limit.
static APPROVAL_SLOTS: tokio::sync::Semaphore = tokio::sync::Semaphore::const_new(4);

/// An event pushed by the far side.
#[derive(Debug, Clone)]
pub struct Event {
    pub method: String,
    pub params: serde_json::Value,
}

/// 这条连接实际走的是哪条路：直连，还是退回中继。
///
/// user:“真实路径显示：区分直连/中继，默认放在连接详情里，不占据主界面”+(以前界面只能
/// 说「连上了」：打洞成功和整条流量都在云端中继上，速度与隐私差别很大，用户没法判断此刻
/// 是哪种。iroh 知道每条连接开了哪些路径、当前选中的那条是不是中继，这里只把它翻成一个
/// 稳定的词)。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PathKind {
    /// 局域网或公网打洞成功：流量两端直连。
    Direct,
    /// 只能走中继：流量经过 relay 转发（仍是端到端加密的）。
    Relay,
    /// 还没判定出来（刚握手、路径还在协商）。
    Unknown,
}

impl PathKind {
    /// 给界面与日志用的稳定标识（不用匹配中文）。
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Direct => "direct",
            Self::Relay => "relay",
            Self::Unknown => "unknown",
        }
    }

    /// 从标识还原（状态通道传的是字符串）。
    pub fn from_str(value: &str) -> Self {
        match value {
            "direct" => Self::Direct,
            "relay" => Self::Relay,
            _ => Self::Unknown,
        }
    }

    /// 给人看的一句话。
    pub fn explain(self) -> &'static str {
        match self {
            Self::Direct => "直连",
            Self::Relay => "经中继",
            Self::Unknown => "正在判定",
        }
    }
}

/// Select the active Iroh route and its RTT together. Candidate paths are
/// not evidence of a route: migration may leave neither selected briefly.
fn selected_path(paths: impl IntoIterator<Item = (bool, PathKind, u64)>) -> (PathKind, u64) {
    paths
        .into_iter()
        .find(|(selected, _, _)| *selected)
        .map(|(_, kind, rtt_ms)| match kind {
            PathKind::Unknown => (PathKind::Unknown, 0),
            _ => (kind, rtt_ms),
        })
        .unwrap_or((PathKind::Unknown, 0))
}

fn path_snapshot(conn: &iroh::endpoint::Connection) -> (PathKind, u64) {
    let paths = conn.paths();
    selected_path(paths.iter().map(|path| {
        let kind = if path.is_ip() {
            PathKind::Direct
        } else if path.is_relay() {
            PathKind::Relay
        } else {
            PathKind::Unknown
        };
        (path.is_selected(), kind, path.rtt().as_millis() as u64)
    }))
}

/// A single frame has to carry a whole Core reply, and a thread snapshot on a long
/// conversation is tens of megabytes (the UI avoids asking for one, but `thread/resume`
/// and approval snapshots still can). 16 MB used to turn those into a closed tunnel;
/// this bound still refuses a hostile length while leaving room for a real reply.
const MAX_FRAME_BYTES: usize = 64 * 1024 * 1024;
const EVENT_BUFFER: usize = 256;

/// 客户端多久发一次心跳。
const PING_EVERY: Duration = Duration::from_secs(5);
// user:“查修”+(收到任何有效帧都表明对端仍在响应；只有已发出的探测才开始计时)。
const PING_RESPONSE_TIMEOUT: Duration = Duration::from_secs(25);
const IDLE_TIMEOUT: Duration = Duration::from_secs(120);

struct HeartbeatProbe {
    sent_at: std::time::Instant,
    received_before_send: u64,
}

impl HeartbeatProbe {
    fn expired(&self, now: std::time::Instant, received: u64) -> bool {
        received == self.received_before_send
            && now.saturating_duration_since(self.sent_at) >= PING_RESPONSE_TIMEOUT
    }
}

async fn write_frame(send: &mut iroh::endpoint::SendStream, frame: &Frame) -> Result<()> {
    write_frame_limited(send, frame, MAX_FRAME_BYTES).await
}

pub(crate) async fn write_frame_limited(send: &mut iroh::endpoint::SendStream, frame: &Frame, limit: usize) -> Result<()> {
    let bytes = serde_json::to_vec(frame).context("cannot encode a frame")?;
    if bytes.len() > limit {
        bail!("一帧超过 {} 字节", limit);
    }
    send.write_all(&(bytes.len() as u32).to_be_bytes())
        .await
        .context("cannot write a frame header")?;
    send.write_all(&bytes).await.context("cannot write a frame")?;
    Ok(())
}

async fn read_frame(recv: &mut iroh::endpoint::RecvStream) -> Result<Frame> {
    read_frame_limited(recv, MAX_FRAME_BYTES).await
}

pub(crate) async fn read_frame_limited(recv: &mut iroh::endpoint::RecvStream, limit: usize) -> Result<Frame> {
    let mut header = [0u8; 4];
    recv.read_exact(&mut header)
        .await
        .context("peer closed the stream")?;
    let length = u32::from_be_bytes(header) as usize;
    if length == 0 || length > limit {
        bail!("对端给了一个不合法的帧长度 {length}");
    }
    let mut buffer = vec![0u8; length];
    recv.read_exact(&mut buffer)
        .await
        .context("cannot read a frame")?;
    serde_json::from_slice(&buffer).context("cannot parse a frame")
}

#[path = "scoped_old_reply.rs"]
mod scoped_old_reply;

type UnarmedRestore = fn(u64) -> std::future::Ready<()>;

/// The dialing side.
pub struct Client {
    conn: iroh::endpoint::Connection,
    send: Arc<Mutex<iroh::endpoint::SendStream>>,
    pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Result<serde_json::Value, String>>>>>,
    events: broadcast::Sender<Event>,
    /// 请求 id 用原子计数，`call` 就能拿 `&self`：多条请求可以同时在路上，不必互相排队。
    next_id: AtomicU64,
    /// 读帧的任务还在跑就说明隧道还活着。断了之后界面必须知道，否则会一直显示
    /// 「已连接」，而每一次操作都拿到一个看不懂的英文错误。
    alive: Arc<AtomicBool>,
    /// 最近一次收到 Pong 的时间，心跳任务据此判死。
    /// 存活状态的变化通知：`true` 是活着，`false` 是断了。
    ///
    /// user:“手机端远控电脑连接不稳定，频繁断连”+(断线要当场让正在等回复的调用失败，
    /// 而不是各自等满 180 秒；界面也能靠它立刻开始重连)。
    lost: Arc<watch::Sender<bool>>,
    terminal: Arc<ClientTerminalLatch>,
    /// 对端的显示名，来自握手；老服务端没有这个名字时是空串。
    pub peer_name: String,
    pub peer: String,
    /// 对端地址：配对成功之后重连用它，不需要再扫一次码。
    addr: EndpointAddr,
    /// 服务端在连接层面给出的拒绝原因（例如撤销授权）。
    ///
    /// user:“撤权后 RPC 一律拒绝，返回明确错误码，不静默通过”+(连接被撤权收掉之后，
    /// 下一次调用必须报出这个原因，而不是让用户看到一句「连接断开了」)。
    refusal: Arc<Mutex<Option<String>>>,
    receive_ordinary_files: bool,
    file_receiver_installed: AtomicBool,
}

/// Typed terminal reason for the original authenticated Client. The value
/// conveys no pairing or media permission to its consumers.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum ClientTerminalCause {
    Unknown = 1,
    TransportTimedOut = 2,
    LocalClose = 3,
    AuthorizationDenied = 4,
}

#[derive(Default)]
struct ClientTerminalLatch(std::sync::atomic::AtomicU8);

impl ClientTerminalLatch {
    fn record(&self, cause: ClientTerminalCause) {
        use ClientTerminalCause::{AuthorizationDenied, LocalClose};
        let _ = self.0.fetch_update(Ordering::AcqRel, Ordering::Acquire, |previous| {
            // The first loss wins unless a real local exit or denial is known.
            // Never turn an already unknown loss into a retryable one.
            if previous == 0
                || (cause == AuthorizationDenied && previous != AuthorizationDenied as u8)
                || (cause == LocalClose && previous < LocalClose as u8)
            {
                Some(cause as u8)
            } else {
                None
            }
        });
    }

    fn get(&self) -> ClientTerminalCause {
        match self.0.load(Ordering::Acquire) {
            2 => ClientTerminalCause::TransportTimedOut,
            3 => ClientTerminalCause::LocalClose,
            4 => ClientTerminalCause::AuthorizationDenied,
            _ => ClientTerminalCause::Unknown,
        }
    }

    fn publish_loss(&self, alive: &AtomicBool, cause: ClientTerminalCause) {
        self.record(cause);
        alive.store(false, Ordering::Release);
    }
}

fn ordered_read_cause(
    error: &anyhow::Error,
    reason: Option<iroh::endpoint::ConnectionError>,
) -> ClientTerminalCause {
    use iroh::endpoint::{ConnectionError, ReadError, ReadExactError};
    // A malformed/early-ended frame can coincide with a transport change:
    // only the read's own typed failure may be attributed to the timeout.
    if matches!(reason, Some(ConnectionError::TimedOut))
        && matches!(error.downcast_ref::<ReadExactError>(),
            Some(ReadExactError::ReadError(ReadError::ConnectionLost(ConnectionError::TimedOut))))
    {
        ClientTerminalCause::TransportTimedOut
    } else {
        ClientTerminalCause::Unknown
    }
}

#[cfg(test)]
mod terminal_cause_tests {
    use super::*;

    #[test]
    fn authenticated_denial_is_visible_before_terminal_timeout_is_published() {
        let latch = ClientTerminalLatch::default();
        let alive = AtomicBool::new(true);
        let denied = std::sync::Barrier::new(2);
        std::thread::scope(|scope| {
            scope.spawn(|| {
                latch.record(ClientTerminalCause::AuthorizationDenied);
                denied.wait();
                latch.publish_loss(&alive, ClientTerminalCause::TransportTimedOut);
            });
            denied.wait();
            while alive.load(Ordering::Acquire) { std::thread::yield_now(); }
            assert_eq!(latch.get(), ClientTerminalCause::AuthorizationDenied);
        });
    }

    #[test]
    fn unknown_and_local_close_never_get_promoted_to_timeout() {
        for cause in [ClientTerminalCause::Unknown, ClientTerminalCause::LocalClose] {
            let latch = ClientTerminalLatch::default();
            let alive = AtomicBool::new(true);
            latch.publish_loss(&alive, cause);
            latch.publish_loss(&alive, ClientTerminalCause::TransportTimedOut);
            assert_eq!(latch.get(), cause);
        }
    }

    #[test]
    fn only_actual_iroh_timeout_can_be_a_recoverable_reader_reason() {
        use iroh::endpoint::{ConnectionError, ReadError, ReadExactError};
        let read_timeout = anyhow::Error::new(ReadExactError::ReadError(
            ReadError::ConnectionLost(ConnectionError::TimedOut))).context("cannot read a frame");
        assert_eq!(ordered_read_cause(&read_timeout, Some(ConnectionError::TimedOut)),
            ClientTerminalCause::TransportTimedOut);
        for reason in [None, Some(ConnectionError::Reset), Some(ConnectionError::LocallyClosed),
            Some(ConnectionError::VersionMismatch)] {
            assert_eq!(ordered_read_cause(&read_timeout, reason), ClientTerminalCause::Unknown);
        }
        let invalid_frame = anyhow::anyhow!("invalid frame").context("cannot read a frame");
        assert_eq!(ordered_read_cause(&invalid_frame, Some(ConnectionError::TimedOut)),
            ClientTerminalCause::Unknown);
        let early_end = anyhow::Error::new(ReadExactError::FinishedEarly(1));
        assert_eq!(ordered_read_cause(&early_end, Some(ConnectionError::TimedOut)),
            ClientTerminalCause::Unknown);
    }
}

impl Client {
    /// Dials a ticket and completes the hello/welcome exchange.
    ///
    /// `name` is what the peer shows the user; it is not an identity, the key is.
    pub async fn dial(endpoint: &Endpoint, ticket: &str, name: &str) -> Result<Self> {
        Self::dial_with_file_capability(endpoint, ticket, name, false).await
    }

    /// Advertises compatibility only. An active authenticated receiver must
    /// still be installed by the Android host after this dial becomes current.
    pub async fn dial_for_file_receiver(endpoint: &Endpoint, ticket: &str, name: &str) -> Result<Self> {
        Self::dial_with_file_capability(endpoint, ticket, name, true).await
    }

    async fn dial_with_file_capability(endpoint: &Endpoint, ticket: &str, name: &str, receive_ordinary_files: bool) -> Result<Self> {
        tokio::time::timeout(Duration::from_secs(45), Self::dial_once(endpoint, ticket, name, receive_ordinary_files, None))
            .await.context("连接对端超时，请检查设备是否在线及中继是否可达")?
    }

    /// Android first-pair UI only. Old hosts ignore the optional Hello field and
    /// return their existing pending Welcome; the caller may use its old retry.
    pub async fn dial_waiting_for_approval(
        endpoint: &Endpoint, ticket: &str, name: &str, receive_ordinary_files: bool,
        pending: impl FnOnce() + Send + 'static,
    ) -> Result<Self> {
        Self::dial_once(endpoint, ticket, name, receive_ordinary_files, Some(Box::new(pending))).await
    }

    async fn dial_once(
        endpoint: &Endpoint, ticket: &str, name: &str, receive_ordinary_files: bool,
        mut on_pending: Option<Box<dyn FnOnce() + Send>>,
    ) -> Result<Self> {
        let addr: EndpointAddr = crate::ticket::decode_any_ticket(ticket)?;
        let pair = crate::pair::is_pairing_ticket(ticket).then(|| ticket.trim().to_owned());
        let wait = pair.is_some() && on_pending.is_some();
        let greet = async {
            let conn = endpoint.connect(addr.clone(), crate::ALPN)
                .await.context("cannot reach the selected device")?;
            anyhow::ensure!(conn.remote_id() == addr.id, "configured peer and TLS identity differ");
            let (mut send, mut recv) = conn.open_bi().await.context("cannot open the tunnel")?;
            write_frame(
                &mut send,
                &Frame::Hello {
                    name: name.to_owned(),
                    pair,
                    receive_ordinary_files,
                    wait_pairing_approval: wait,
                },
            ).await?;
            let response = if wait { read_frame_limited(&mut recv, APPROVAL_HANDSHAKE_FRAME_BYTES).await? }
                else { read_frame(&mut recv).await? };
            Ok::<_, anyhow::Error>((conn, send, recv, response))
        };
        // Waiting for a person extends neither the initial network budget nor
        // the hello/read deadline when no valid pending event ever arrives.
        let (conn, send, mut recv, mut welcome) = if wait {
            tokio::time::timeout(Duration::from_secs(40), greet).await
                .context("connection setup timed out")??
        } else {
            greet.await?
        };
        if let Frame::Event { method, params } = &welcome {
            anyhow::ensure!(wait && method == PENDING_APPROVAL_EVENT && params.is_null(),
                "unexpected pre-approval frame");
            (on_pending.take().expect("opted in callback"))();
            welcome = tokio::time::timeout(
                APPROVAL_WAIT, read_frame_limited(&mut recv, APPROVAL_HANDSHAKE_FRAME_BYTES))
                .await.context("pairing approval expired")??;
        }
        let (peer, peer_name) = match welcome {
            Frame::Welcome {
                id,
                name,
                trusted,
                reason,
            } => {
                if !trusted {
                    // user:“重复使用要被拒绝并给出可读原因”+(服务端说为什么，
                    // 这里就显示那个原因；自己另编一句会把「码过期了」说成「被撤销了」)。
                    let reason = reason.trim().to_owned();
                    if reason.is_empty() {
                        bail!("对端没有接受这台设备，请在电脑的「设备连接」页重新生成二维码");
                    }
                    bail!("{reason}");
                }
                anyhow::ensure!(id == conn.remote_id().to_string(),
                    "welcome identity does not match the authenticated peer");
                (id, name)
            }
            other => bail!("对端先说了别的话：{other:?}"),
        };

        let send = Arc::new(Mutex::new(send));
        let pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Result<serde_json::Value, String>>>>> =
            Arc::new(Mutex::new(HashMap::new()));
        let (event_tx, _) = broadcast::channel(EVENT_BUFFER);
        let alive = Arc::new(AtomicBool::new(true));
        let received_frames = Arc::new(AtomicU64::new(0));
        let terminal = Arc::new(ClientTerminalLatch::default());
        // 断线只有一个出口：读帧失败或心跳判死时把它置 false，所有在等回复的调用当场返回。
        let (lost_tx, _) = watch::channel(true);
        let lost = Arc::new(lost_tx);

        // One reader for the whole connection: replies go to their caller, events go to
        // subscribers, and a closed stream fails every waiting call instead of hanging.
        let reader_pending = Arc::clone(&pending);
        let reader_events = event_tx.clone();
        let reader_conn = conn.clone();
        let reader_alive = Arc::clone(&alive);
        let reader_activity = Arc::clone(&received_frames);
        let reader_lost = Arc::clone(&lost);
        let refusal: Arc<Mutex<Option<String>>> = Arc::new(Mutex::new(None));
        let reader_refusal = Arc::clone(&refusal);
        let reader_terminal = Arc::clone(&terminal);
        tauri_free_spawn(async move {
            loop {
                let frame = read_frame(&mut recv).await;
                if frame.is_ok() {
                    reader_activity.fetch_add(1, Ordering::Relaxed);
                }
                match frame {
                    Ok(Frame::Reply { id, result }) => {
                        if let Some(sender) = reader_pending.lock().await.remove(&id) {
                            let _ = sender.send(Ok(result));
                        }
                    }
                    Ok(Frame::Error { id, code, message }) => {
                        // This ordered, authenticated control stream is the
                        // authority. Record known denials even for a waiting RPC.
                        if code == crate::gate::CODE_REVOKED || code == crate::gate::CODE_UNPAIRED {
                            reader_terminal.record(ClientTerminalCause::AuthorizationDenied);
                        }
                        let message = if code.is_empty() {
                            message
                        } else {
                            format!("[{code}] {message}")
                        };
                        let waiting = reader_pending.lock().await.remove(&id);
                        match waiting {
                            Some(sender) => {
                                let _ = sender.send(Err(message));
                            }
                            // 没有人在等这一条：这是服务端在说「这条连接没权限了」。
                            None => {
                                *reader_refusal.lock().await = Some(message);
                            }
                        }
                    }
                    Ok(Frame::Event { method, params }) => {
                        let _ = reader_events.send(Event { method, params });
                    }
                    Ok(_) => {}
                    Err(error) => {
                        println!("[sunday-p2p] reader stopped: {error:#}");
                        // Only the ordered reader may publish a recoverable
                        // outcome, after processing any preceding denial.
                        let cause = ordered_read_cause(&error, reader_conn.close_reason());
                        reader_terminal.publish_loss(&reader_alive, cause);
                        // user:“撤权后 RPC 一律拒绝，返回明确错误码，不静默通过”+
                        // (服务端可能先发一条「这条连接没权限了」再断开；正在等回复的调用
                        // 要用那个原因收尾，而不是笼统的「对端关闭了流」)。
                        let refusal = reader_refusal.lock().await.clone();
                        let message = refusal.unwrap_or_else(|| error.to_string());
                        for (_, sender) in reader_pending.lock().await.drain() {
                            let _ = sender.send(Err(message.clone()));
                        }
                        let _ = reader_lost.send_replace(false);
                        reader_conn.close(0u32.into(), b"closed");
                        return;
                    }
                }
            }
        });

        // 心跳：一条已经静默断掉的连接既不报错也不会自己关闭，只能靠对端回 Pong 证明它还在。
        // user:“显示和电脑断联了”+(没有这条，下一次操作要等 180 秒超时才发现对方已经没了)。
        let ping_send = Arc::clone(&send);
        let ping_alive = Arc::clone(&alive);
        let ping_activity = Arc::clone(&received_frames);
        let ping_conn = conn.clone();
        let ping_lost = Arc::clone(&lost);
        let ping_terminal = Arc::clone(&terminal);
        tauri_free_spawn(async move {
            let mut beats: u64 = 0;
            let mut probe: Option<HeartbeatProbe> = None;
            loop {
                tokio::time::sleep(PING_EVERY).await;
                if !ping_alive.load(Ordering::SeqCst) {
                    return;
                }
                let received = ping_activity.load(Ordering::Relaxed);
                if let Some(previous) = &probe {
                    if previous.expired(std::time::Instant::now(), received) {
                        ping_terminal.publish_loss(&ping_alive, ClientTerminalCause::Unknown);
                        let _ = ping_lost.send_replace(false);
                        ping_conn.close(0u32.into(), b"heartbeat lost");
                        return;
                    }
                    if received == previous.received_before_send {
                        continue;
                    }
                    probe = None;
                }
                let Ok(mut send) = ping_send.try_lock() else { continue };
                match tokio::time::timeout(IDLE_TIMEOUT, write_frame(&mut send, &Frame::Ping)).await {
                    Ok(Ok(())) => {
                        probe = Some(HeartbeatProbe {
                            sent_at: std::time::Instant::now(),
                            received_before_send: received,
                        });
                        beats += 1;
                        // 诊断：30 秒一行，看清心跳有没有真的发出去。
                        if beats % 6 == 1 {
                            println!("[sunday-p2p] heartbeat #{beats} sent");
                        }
                    }
                    failure => {
                        println!("[sunday-p2p] heartbeat write failed: {failure:?}");
                        ping_terminal.publish_loss(&ping_alive, ClientTerminalCause::Unknown);
                        let _ = ping_lost.send_replace(false);
                        ping_conn.close(0u32.into(), b"heartbeat write failed");
                        return;
                    }
                }
            }
        });

        Ok(Self {
            conn,
            send,
            pending,
            events: event_tx,
            next_id: AtomicU64::new(1),
            alive,
            lost,
            terminal,
            peer_name,
            peer,
            addr,
            refusal,
            receive_ordinary_files,
            file_receiver_installed: AtomicBool::new(false),
        })
    }

    pub fn authenticated_peer(&self) -> String { self.conn.remote_id().to_string() }

    pub async fn crossdesk_signal(&self, session: &str) -> Result<crate::crossdesk_signal::LocalSignal> {
        crate::crossdesk_signal::local_signal(self.conn.clone(), session).await
    }

    pub fn attach_file_receiver(
        &self, expected_peer: &str, allow: crate::file_push::ActiveFileGrant,
        receive: crate::file_push::OrdinaryFileHandler,
    ) -> Result<tokio::task::JoinHandle<()>> {
        anyhow::ensure!(self.receive_ordinary_files && self.is_alive(), "当前连接不支持手机收件");
        anyhow::ensure!(self.authenticated_peer() == expected_peer && self.peer == expected_peer,
            "手机收件的设备身份已经变化");
        anyhow::ensure!(allow() && !self.file_receiver_installed.swap(true, Ordering::SeqCst),
            "手机收件未获当前配对许可");
        Ok(crate::file_push::serve_received_files(self.conn.clone(), allow, receive))
    }

    /// 重连用的地址票据：只说明往哪连，不代表授权。
    ///
    /// user:“已授权设备后续能自动重连，不要求每次重新扇”+(`sunday1:` 形式和老版本一样，手机把它存下来，下次直接拨号；授权由可信名单判定)。
    pub fn resume_ticket(&self) -> Result<String> {
        crate::ticket::encode_ticket(&self.addr)
    }

    /// 隧道是否还活着。
    pub fn is_alive(&self) -> bool {
        self.alive.load(Ordering::SeqCst)
    }

    /// 存活标志本身，给宿主做「断了就告诉界面」的监听。
    pub fn alive_flag(&self) -> Arc<AtomicBool> {
        Arc::clone(&self.alive)
    }

    /// Observe a terminal reason only after the Client has stopped.
    pub fn terminal_cause(&self) -> Option<ClientTerminalCause> {
        if self.alive.load(Ordering::Acquire) { return None; }
        Some(self.terminal.get())
    }

    /// One Core-style call. Matched by id, so a slow answer cannot be taken for the next one.
    ///
    /// `&self`：界面的项目、模型、会话是并发加载的，它们不该因为对方回答慢就互相排队。
    pub async fn call(&self, method: &str, params: serde_json::Value) -> Result<serde_json::Value> {
        self.call_with_timeout(method, params, Duration::from_secs(180)).await
    }

    /// 与 `call` 相同，但这一次等待的上限由调用方决定。
    ///
    /// user:“超时不自动等同于发送失败”+(界面给的预算只影响这一次等待；超时后清理掉
    /// 在途登记，不能让一条迟到的回答永远占着回调表)。
    pub async fn call_with_timeout(
        &self,
        method: &str,
        params: serde_json::Value,
        timeout: Duration,
    ) -> Result<serde_json::Value> {
        self.call_preserving_wait::<UnarmedRestore, _>(method, params, timeout, None).await
    }

    /// Read-only monitor; never sends anything. Only start when an original
    /// paired media session was genuinely admitted, not from a WebView claim.
    #[cfg(any(windows, target_os="android"))]
    pub fn arm_approved_restore_observer(
        &self, endpoint: &iroh::Endpoint, epoch: u64,
    ) -> Option<crate::restore_wake::RelayWakeSession> {
        let peer=self.conn.remote_id();
        if !self.is_alive() || self.peer!=peer.to_string() || epoch==0 { return None; }
        crate::restore_wake::RelayWakeSession::arm(endpoint, &self.conn, peer, epoch)
    }

    /// Same normally scoped call, with one optional transport hint after the
    /// existing request has been completely written. Not a repeated RPC.
    #[cfg(any(windows, target_os="android"))]
    pub async fn call_with_verified_restore_hint<F>(
        &self, method: &str, params: serde_json::Value, timeout: Duration,
        observer: &mut crate::restore_wake::RelayWakeSession, epoch: u64, authorize_enqueue: F,
    ) -> Result<serde_json::Value>
    where F: FnOnce(&mut dyn FnMut() -> bool) -> bool + Send {
        self.call_preserving_wait(method, params, timeout, Some(|id| async move {
            let Some(candidate) = observer.wait_for_peer_ping().await else { return; };
            let peer=self.conn.remote_id();
            let _scheduled=observer.try_schedule(candidate, &self.conn, peer, epoch, |enqueue| {
                // Use the actual request ID, never whether any request exists.
                // Acknowledged, timed-out, different or already revoked means skip.
                let Ok(pending)=self.pending.try_lock() else {return false;};
                if !pending.contains_key(&id) || !self.is_alive() || self.peer!=peer.to_string()
                    || self.conn.close_reason().is_some() {
                    return false;
                }
                authorize_enqueue(enqueue)
            });
        })).await
    }

    async fn call_preserving_wait<F, H>(
        &self, method: &str, params: serde_json::Value, timeout: Duration,
        hint_for_actual_id: Option<F>,
    ) -> Result<serde_json::Value>
    where F: FnOnce(u64) -> H + Send, H: std::future::Future<Output=()> + Send {
        let deadline = tokio::time::Instant::now() + timeout;
        let mut lost = self.lost.subscribe();
        // 已经断了就别发：写进一个死连接的帧不会有回答，只会让界面白等三分钟。
        if !self.alive.load(Ordering::SeqCst) {
            // user:“撤权后 RPC 一律拒绝，返回明确错误码”+(先报服务端给的原因)。
            if let Some(reason) = self.refusal.lock().await.clone() {
                bail!("{reason}");
            }
            bail!("和电脑的连接已经断开");
        }
        let (id, rx) = {
            let mut send = tokio::time::timeout_at(deadline, self.send.lock())
                .await.context("等待发送空位超时")?;
            if !self.is_alive() {
                bail!("和电脑的连接已经断开");
            }
            let id = self.next_id.fetch_add(1, Ordering::SeqCst);
            let (tx, rx) = oneshot::channel();
            tokio::time::timeout_at(deadline, self.pending.lock())
                .await.context("等待发送空位超时")?.insert(id, tx);
            let frame = Frame::Call { id, method: method.to_owned(), params };
            match tokio::time::timeout_at(deadline, write_frame(&mut send, &frame)).await {
                Ok(Ok(())) => (id, rx),
                Ok(Err(error)) => {
                    self.pending.lock().await.remove(&id);
                    if error.is::<iroh::endpoint::WriteError>() {
                        self.close_with_reason(ClientTerminalCause::Unknown, b"rpc write failed");
                    }
                    return Err(error);
                }
                Err(_) => {
                    // 超时可能只写了一部分帧；关闭流，避免后面的请求拼进不完整的帧。
                    self.close_with_reason(ClientTerminalCause::Unknown, b"rpc write timeout");
                    self.pending.lock().await.remove(&id);
                    bail!("向对端发送超时，连接将重新建立");
                }
            }
        };
        // user:“手机端远控电脑连接不稳定，频繁断连”+(断线发生在一轮调用中间时，以前这条
        // 调用要等满 180 秒才报超时，用户只看到卡住；现在连接一断就立刻返回，界面能当场
        // 显示断开并开始重连)。
        let hint=hint_for_actual_id.map(|after_completed_send| after_completed_send(id));
        match scoped_old_reply::wait(rx,&mut lost,deadline,hint).await {
            scoped_old_reply::Outcome::Response(result) => match result {
                Ok(Ok(result)) => Ok(result),
                Ok(Err(message)) => bail!("{message}"),
                Err(_) => bail!("连接已关闭"),
            },
            scoped_old_reply::Outcome::Lost => {
                self.pending.lock().await.remove(&id);
                // 服务端上一刻说过「这条连接没权限了」：把它的原因报出来。
                if let Some(reason) = self.refusal.lock().await.clone() {
                    bail!("{reason}");
                }
                bail!("和电脑的连接断开了：正在重连")
            }
            scoped_old_reply::Outcome::Deadline => {
                self.pending.lock().await.remove(&id);
                bail!("等待对端回答超时")
            }
        }
    }

    /// 这条连接此刻走的是直连还是中继（连接详情里显示）。
    ///
    /// user:“真实路径显示：区分直连/中继”+(每次问都读一次实时快照：打洞可能在连接建立
    /// 几秒后才成功，中继也可能在中途顶上，一次判定写死会一直显示错的)。
    pub fn path(&self) -> PathKind {
        path_snapshot(&self.conn).0
    }

    /// 当前选中路径的往返延迟（毫秒）；手机设备页用它显示连接质量。
    pub fn rtt_ms(&self) -> u64 {
        path_snapshot(&self.conn).1
    }

    /// Report route and RTT from exactly the same path sample.
    pub fn path_snapshot(&self) -> (PathKind, u64) {
        path_snapshot(&self.conn)
    }

    /// 路径变了就回调一次（客户端侧；与 `ServerLink::watch_path` 对称）。
    pub fn watch_path<F>(&self, on_change: F) -> tokio::task::JoinHandle<()>
    where
        F: FnMut(PathKind, u64) + Send + 'static,
    {
        watch_path_events(self.conn.clone(), on_change)
    }

    /// Events pushed by the far side.
    pub fn subscribe(&self) -> broadcast::Receiver<Event> {
        self.events.subscribe()
    }

    pub fn close(&self) {
        self.close_with_reason(ClientTerminalCause::LocalClose, b"done");
    }

    fn close_with_reason(&self, cause: ClientTerminalCause, reason: &[u8]) {
        self.terminal.publish_loss(&self.alive, cause);
        let _ = self.lost.send_replace(false);
        self.conn.close(0u32.into(), reason);
    }
}

/// The ordinary fast handshake slot can be released before a person even
/// sees the desktop prompt. Only this separately bounded state may wait.
pub enum ServerHandshake {
    Ready(ServerLink),
    Waiting(WaitingHandshake),
}

pub struct WaitingHandshake {
    peer: RawHandshake,
    nonce: String,
    request: crate::pair::PendingDevice,
    grants: Arc<Mutex<crate::pair::PairingGrants>>,
    decisions: watch::Receiver<u64>,
    _slot: tokio::sync::SemaphorePermit<'static>,
}

struct RawHandshake {
    conn: iroh::endpoint::Connection,
    send: iroh::endpoint::SendStream,
    recv: iroh::endpoint::RecvStream,
    server_id: String,
    server_name: String,
    peer: String,
    peer_name: String,
    peer_receives_ordinary_files: bool,
    trust: Arc<Mutex<TrustStore>>,
}

impl RawHandshake {
    async fn finish(mut self, admission: crate::gate::Admission) -> Result<ServerLink> {
        let trusted = admission.is_accepted();
        let reason = match admission {
            crate::gate::Admission::Pending { reason }
                | crate::gate::Admission::Rejected { reason, .. } => reason,
            _ => String::new(),
        };
        write_frame(&mut self.send, &Frame::Welcome {
            id: self.server_id, name: self.server_name, trusted, reason,
        }).await?;
        Ok(ServerLink {
            conn: self.conn, send: Arc::new(Mutex::new(self.send)), recv: self.recv,
            peer: self.peer, peer_name: self.peer_name, trusted,
            peer_receives_ordinary_files: self.peer_receives_ordinary_files, trust: self.trust,
        })
    }
}

impl WaitingHandshake {
    pub async fn finish(mut self) -> Result<ServerLink> {
        use crate::pair::PendingResolution;
        use crate::gate::Admission;
        let mut timer = tokio::time::interval(APPROVAL_STORE_RECHECK);
        timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
        let expires = tokio::time::Instant::now() + APPROVAL_WAIT.min(
            Duration::from_secs(self.request.expires_at.saturating_sub(crate::pair::now())));
        let mut preauth_byte = [0u8; 1];
        let decision = loop {
            // No locks or desktop business capabilities are held across this wait.
            // Any sent data (even a ping) before Welcome forfeits the handshake.
            tokio::select! {
                biased;
                _ = self.peer.conn.closed() => bail!("pending pair connection closed"),
                _ = self.peer.recv.read_exact(&mut preauth_byte) => bail!("pre-approval stream ended or sent data"),
                _ = tokio::time::sleep_until(expires) => {
                    break Admission::Rejected { code: crate::gate::CODE_PAIRING_EXPIRED,
                        reason: "[pairing_expired] 等待电脑批准已超时。".to_owned() };
                }
                _ = self.decisions.changed() => {}
                _ = timer.tick() => {}
            }
            let mut trust = self.peer.trust.lock().await;
            let mut grants = self.grants.lock().await;
            let _state = grants.directory().map(crate::pair::state_lock).transpose()?;
            trust.reload_if_stale()?;
            grants.reload_if_stale()?;
            grants.finish_decisions(&mut trust)?;
            match grants.resolve_pending(&self.nonce, &self.peer.peer, &self.request.request_id,
                                             crate::pair::now(), &trust) {
                PendingResolution::Pending => {}
                PendingResolution::Approved => break Admission::Paired,
                PendingResolution::Refused => {
                    break Admission::Rejected { code: crate::gate::CODE_PAIRING_USED,
                        reason: "[pairing_rejected] 电脑没有批准这一次配对，或配对已经失效。".to_owned() };
                }
            }
        };
        self.peer.finish(decision).await
    }
}

#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
pub use crate::relay_control_wake::ScopeEpoch as ControlWakeScope;
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
pub trait ControlRelayOwner: Send + Sync {
    fn capture_current_scope(&self) -> Option<ControlWakeScope>;
    fn with_same_scope(&self, expected: &ControlWakeScope, schedule: &mut dyn FnMut());
}
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
struct ControlRelayWake<'a> {
    endpoint: &'a Endpoint,
    owner: Arc<dyn ControlRelayOwner>,
}
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
enum ControlRelayObservation {
    Home(Option<Vec<iroh::endpoint::RelayStatus>>),
    Path(Option<iroh::endpoint::PathEvent>),
}

#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
fn selected_control_relay_sample(
    conn: &iroh::endpoint::Connection,
    status: &[iroh::endpoint::RelayStatus],
) -> Option<((iroh::endpoint::PathId, iroh::RelayUrl), bool)> {
    if conn.close_reason().is_some() {
        return None;
    }
    let paths = conn.paths();
    let mut selected = paths.iter().filter(|p| p.is_selected());
    let path = selected.next()?;
    if selected.next().is_some() || !path.is_relay() {
        return None;
    }
    let iroh::TransportAddr::Relay(url) = path.remote_addr() else { return None };
    let mut local_home = status.iter().filter(|rs| rs.url() == url);
    let matched = local_home.next()?;
    if local_home.next().is_some() {
        return None;
    }
    Some(((path.id(), url.clone()), matched.is_connected()))
}

/// Accepting side, one connection per `accept`, many connections per server.
pub struct ServerLink {
    conn: iroh::endpoint::Connection,
    send: Arc<Mutex<iroh::endpoint::SendStream>>,
    recv: iroh::endpoint::RecvStream,
    pub peer: String,
    /// 对方在握手时自称的名字：设备清单里显示它，而不是一串节点 id。
    ///
    /// user:“设备切换：多设备时切换当前连接”+(没有名字的话，两台设备的列表只能显示
    /// 两串十六进制，用户没法选对)。
    pub peer_name: String,
    pub trusted: bool,
    peer_receives_ordinary_files: bool,
    /// 可信名单。活跃连接每条调用前都要用它复核一次。
    trust: Arc<Mutex<TrustStore>>,
}

/// 活跃连接多久复核一次。
///
/// user:“用户移除设备后，当前已建立的连接立刻失去操作权限”+(每次调用前都会查；这条定时器负责
/// 「撤销之后对面什么都不做」的情况，让它最多一秒就被断开，而不是一直挂着)。
const REAUTHORIZE_EVERY: Duration = Duration::from_secs(1);

/// 拒绝说明送出之后、真正断链之前留的时间。
///
/// `Connection::close` 不会为已排队但未送达的流数据等一轮确认，紧接着关闭会让对端
/// 只看到「连接断开」而看不到错误码。
const REFUSAL_GRACE: Duration = Duration::from_millis(400);

/// 这条连接现在还能不能调用 Core。
pub(crate) async fn reauthorize(
    trust: &Arc<Mutex<TrustStore>>,
    peer: &str,
) -> Result<(), (&'static str, String)> {
    let mut store = trust.lock().await;
    // user:“撤权同步两处状态：持久信任记录（磁盘）+ 当前活跃连接（内存）”+
    // (宿主改的是磁盘上那份，这里每次都看一眼它有没有变)。
    refreshed_pair_authorization(&mut store, peer).1
}

// Existing reauthorization deliberately keeps its exact error/decision
// behavior. The optional transport hint also requires the reload to succeed.
fn refreshed_pair_authorization(
    store: &mut TrustStore,
    peer: &str,
) -> (bool, Result<(), (&'static str, String)>) {
    let reloaded = store.reload_if_stale().is_ok();
    (reloaded, crate::gate::authorize(store, peer))
}


impl ServerLink {
    /// Waits for one connection and runs the handshake.
    ///
    /// `Ok(None)` 表示端点已经关了，调用方该收工；握手失败则是 `Err`——一次失败只说明
    /// 那一次没成就，不能让调用方连带退出。手机在超时后放弃拨号时，留下的那次握手会
    /// 在服务端超时，这属于正常现象。
    pub async fn accept(
        endpoint: &Endpoint,
        trust: Arc<Mutex<TrustStore>>,
        grants: Arc<Mutex<crate::pair::PairingGrants>>,
        name: &str,
    ) -> Result<Option<Self>> {
        let Some(connecting) = endpoint.accept().await else {
            return Ok(None);
        };
        Self::handshake(endpoint, connecting, trust, grants, name).await.map(Some)
    }

    // user:“全修”+(监听端可以接下一台设备，同时让已接到的设备独立完成握手)。
    pub async fn handshake(
        endpoint: &Endpoint,
        connecting: iroh::endpoint::Incoming,
        trust: Arc<Mutex<TrustStore>>,
        grants: Arc<Mutex<crate::pair::PairingGrants>>,
        name: &str,
    ) -> Result<Self> {
        let conn = connecting.await.context("handshake failed")?;
        Self::handshake_connection(endpoint, conn, trust, grants, name).await
    }

    // user:“跨网p2p吧？跟sundayM同一路径，也方便维护”+(桌面端先分流协议，再进入原有设备握手)。
    pub async fn handshake_connection(
        endpoint: &Endpoint,
        conn: iroh::endpoint::Connection,
        trust: Arc<Mutex<TrustStore>>,
        grants: Arc<Mutex<crate::pair::PairingGrants>>,
        name: &str,
    ) -> Result<Self> {
        match Self::start_handshake(endpoint, conn, trust, grants, name, false).await? {
            ServerHandshake::Ready(link) => Ok(link),
            ServerHandshake::Waiting(_) => unreachable!("ordinary handshake cannot wait"),
        }
    }

    /// Enable the negotiated approval wait only at a caller that releases its
    /// short general admission permit before awaiting the returned object.
    pub async fn handshake_with_approval(
        endpoint: &Endpoint,
        conn: iroh::endpoint::Connection,
        trust: Arc<Mutex<TrustStore>>,
        grants: Arc<Mutex<crate::pair::PairingGrants>>,
        name: &str,
    ) -> Result<ServerHandshake> {
        Self::start_handshake(endpoint, conn, trust, grants, name, true).await
    }

    async fn start_handshake(
        endpoint: &Endpoint,
        conn: iroh::endpoint::Connection,
        trust: Arc<Mutex<TrustStore>>,
        grants: Arc<Mutex<crate::pair::PairingGrants>>,
        name: &str,
        allow_wait: bool,
    ) -> Result<ServerHandshake> {
        use crate::gate::Admission;
        let peer = conn.remote_id().to_string();
        let (send, mut recv) = conn.accept_bi().await.context("no tunnel stream")?;
        let (peer_name, pair, peer_receives_ordinary_files, wait_pairing_approval) =
            match read_frame(&mut recv).await? {
                Frame::Hello {name, pair, receive_ordinary_files, wait_pairing_approval}
                    => (name, pair, receive_ordinary_files, wait_pairing_approval),
                other => bail!("expected hello, got {other:?}"),
            };
        let mut raw = RawHandshake {
            conn, send, recv, server_id: endpoint.id().to_string(), server_name: name.to_owned(),
            peer, peer_name, peer_receives_ordinary_files, trust,
        };
        // Subscribe before checking the durable decision, not after a possible
        // concurrently approved request, so an early notification is retained.
        let decisions = (allow_wait && wait_pairing_approval && pair.is_some())
            .then(crate::pair::decision_notifications);
        let (admission, pending) = {
            let mut store = raw.trust.lock().await;
            let mut current = grants.lock().await;
            let _state = current.directory().map(crate::pair::state_lock).transpose()?;
            store.reload_if_stale()?;
            current.reload_if_stale()?;
            current.finish_decisions(&mut store)?;
            let now = crate::pair::now();
            current.prune(now);
            let admission = crate::gate::admit(&mut store, &mut current,
                &raw.server_id, &raw.peer, &raw.peer_name, pair.as_deref(), now);
            current.save()?;
            let pending = if decisions.is_some() && matches!(&admission, Admission::Pending { .. }) {
                pair.as_deref().and_then(|p| crate::pair::decode_any(p, now).ok())
                    .and_then(|ticket| {
                        current.pending_request(&ticket.nonce, &raw.peer, now)
                            .map(|request| (ticket.nonce, request))
                    })
            } else { None };
            (admission, pending)
        };
        if let (Some(decisions), Some((nonce, request)), Ok(slot)) =
            (decisions, pending, APPROVAL_SLOTS.try_acquire()) {
            write_frame_limited(&mut raw.send, &Frame::Event {
                method: PENDING_APPROVAL_EVENT.to_owned(), params: serde_json::Value::Null,
            }, APPROVAL_HANDSHAKE_FRAME_BYTES).await?;
            return Ok(ServerHandshake::Waiting(WaitingHandshake {
                peer: raw, nonce, request, grants, decisions, _slot: slot,
            }));
        }
        // Older callers and full wait capacity keep the exact original refusal/fallback.
        Ok(ServerHandshake::Ready(raw.finish(admission).await?))
    }

    pub fn file_push_target(&self) -> Option<crate::file_push::FilePushTarget> {
        (self.trusted && self.peer_receives_ordinary_files)
            .then(|| crate::file_push::FilePushTarget::new(self.peer.clone(), self.conn.clone(), Arc::clone(&self.trust)))
    }

    pub fn serve_crossdesk_signal(
        &self,
        port: u16,
        permitted: Arc<dyn Fn(&str) -> bool + Send + Sync>,
    ) -> Option<tokio::task::JoinHandle<()>> {
        self.trusted.then(|| crate::crossdesk_signal::serve(self.conn.clone(), port, permitted))
    }

    /// 这条连接此刻走的是直连还是中继（宿主显示在连接详情里）。
    pub fn path(&self) -> PathKind {
        path_snapshot(&self.conn).0
    }

    /// 当前选中路径的往返延迟（毫秒）。
    pub fn rtt_ms(&self) -> u64 {
        path_snapshot(&self.conn).1
    }

    /// 路径变了就回调一次（直连打洞成功、退回中继、断开）。
    ///
    /// user:“真实路径显示：区分直连/中继”+(打洞是异步的：连接刚建立时可能先走中继，
    /// 几秒后才切到直连。用 iroh 自己的 `path_events` 事件流，而不是定时轮询——没有变化
    /// 就没有唤醒)。返回的句柄随连接关闭自然结束，调用方不需要管理。
    pub fn watch_path<F>(&self, on_change: F) -> tokio::task::JoinHandle<()>
    where
        F: FnMut(PathKind, u64) + Send + 'static,
    {
        watch_path_events(self.conn.clone(), on_change)
    }

    /// Pushes one event to the far side.
    pub async fn send_event(&self, method: &str, params: serde_json::Value) -> Result<()> {
        write_event(&self.send, method, params).await
    }

    /// The write half, for a task that pushes events while `serve` answers calls.
    ///
    /// Frames are written under the same lock, so an event never lands in the middle of a
    /// reply.
    pub fn sender(&self) -> Arc<Mutex<iroh::endpoint::SendStream>> {
        Arc::clone(&self.send)
    }

    /// Serves calls until the peer hangs up, answering with `handler`.
    ///
    /// 每条 Call 各自成任务、谁先答完谁先回，不再一条慢调用挡住后面的全部加载。
    /// user:“远程的时候打开界面要等很久”+(界面启动会并发读项目、模型、设置、大纲；
    /// 以前服务端逐条 await，一条冷启动的写在前面，后面全在排队)。
    pub async fn serve<F, Fut>(self, handler: F) -> Result<()>
    where
        F: Fn(String, serde_json::Value) -> Fut,
        Fut: std::future::Future<Output = Result<serde_json::Value>>,
    {
        self.serve_inner(
            #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
            None,
            handler,
        ).await
    }

    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
    pub async fn serve_with_control_relay_recovery<F, Fut>(
        self, endpoint: &Endpoint, owner: Arc<dyn ControlRelayOwner>, handler: F,
    ) -> Result<()>
    where
        F: Fn(String, serde_json::Value) -> Fut,
        Fut: std::future::Future<Output = Result<serde_json::Value>>,
    {
        let recovery = self.trusted.then_some(ControlRelayWake { endpoint, owner });
        self.serve_inner(recovery, handler).await
    }

    async fn serve_inner<F, Fut>(
        self,
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        relay_recovery: Option<ControlRelayWake<'_>>,
        handler: F,
    ) -> Result<()>
    where
        F: Fn(String, serde_json::Value) -> Fut,
        Fut: std::future::Future<Output = Result<serde_json::Value>>,
    {
        let send = Arc::clone(&self.send);
        let trust = Arc::clone(&self.trust);
        let peer = self.peer.clone();
        let mut recv = self.recv;
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        use iroh::Watcher as _;
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let mut relay_watch = relay_recovery.as_ref().map(|r| r.endpoint.home_relay_status());
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let mut relay_paths = relay_recovery.as_ref().map(|_| self.conn.path_events());
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        let mut relay_edge = crate::relay_control_wake::Edge::new();
        #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
        if let Some(watch) = relay_watch.as_mut() {
            // Initial online only establishes the transport baseline.
            let _ = relay_edge.observe(selected_control_relay_sample(&self.conn, &watch.get()), || None);
        }
        // user:“手机端远控电脑连接不稳定，频繁断连”+(读帧以前直接放在 select! 里，另一条
        // 分支先完成时这个 future 会被取消；QUIC 不接受这种取消，已经读走的那半个帧就丢了，
        // 下一次把半个体的字节当成帧头，读位置从此错乱，服务端会卡在一个永远读不满的长度
        // 上。手机端的写窗口随之堵住，心跳发不出去，最后以「对端长时间没有任何帧」收场。
        // 现在读帧放进独立任务，谁也不取消它；帧通过通道交回主循环)。
        let (frames, mut incoming) = tokio::sync::mpsc::channel::<Result<Frame>>(8);
        let reader = tokio::spawn(async move {
            loop {
                let frame = match tokio::time::timeout(IDLE_TIMEOUT, read_frame(&mut recv)).await {
                    Ok(frame) => frame,
                    Err(_) => Err(anyhow::anyhow!("对端长时间没有任何帧（心跳超时）")),
                };
                let failed = frame.is_err();
                if frames.send(frame).await.is_err() {
                    break;
                }
                if failed {
                    break;
                }
            }
        });

        let mut inflight: FuturesUnordered<_> = FuturesUnordered::new();
        let mut pong_pending = false;
        // 诊断：服务端到底有没有收到心跳。
        let mut pings: u64 = 0;
        // 写也走独立任务：一条几十 MB 的回复不该把读循环按在写上。
        let (outbox, mut outbox_rx) = tokio::sync::mpsc::channel::<Frame>(32);
        let send_for_writer = Arc::clone(&send);
        let writer = tokio::spawn(async move {
            while let Some(frame) = outbox_rx.recv().await {
                let mut send = send_for_writer.lock().await;
                if !matches!(tokio::time::timeout(IDLE_TIMEOUT, write_frame(&mut send, &frame)).await, Ok(Ok(()))) {
                    return;
                }
            }
        });

        let mut recheck = tokio::time::interval(REAUTHORIZE_EVERY);
        recheck.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
        let outcome: Result<()> = loop {
            #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
            let watch_active = relay_watch.is_some();
            #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
            let watch_active = false;
            tokio::select! {
                relay_sample = async {
                    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
                    {
                        let watch = relay_watch.as_mut().expect("relay watch select guard");
                        let paths = relay_paths.as_mut().expect("relay path select guard");
                        // Drain any already available path invalidation first;
                        // a home value must never finish an obsolete cycle.
                        tokio::select! {
                            biased;
                            path = paths.next() => ControlRelayObservation::Path(path),
                            home = watch.updated() => ControlRelayObservation::Home(home.ok()),
                        }
                    }
                    #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
                    { std::future::pending::<()>().await }
                }, if watch_active => {
                    #[cfg(all(target_os = "windows", target_arch = "x86_64"))]
                    {
                        let relay_status = match relay_sample {
                            ControlRelayObservation::Home(Some(value)) => value,
                            ControlRelayObservation::Path(None) | ControlRelayObservation::Home(None) => {
                                relay_watch = None;
                                relay_paths = None;
                                continue;
                            }
                            ControlRelayObservation::Path(Some(iroh::endpoint::PathEvent::Selected { id, .. })) => {
                                relay_edge.invalidate_if(|key| key.0 != id);
                                continue;
                            }
                            ControlRelayObservation::Path(Some(iroh::endpoint::PathEvent::Closed { id, .. })) => {
                                relay_edge.invalidate_if(|key| key.0 == id);
                                continue;
                            }
                            ControlRelayObservation::Path(Some(iroh::endpoint::PathEvent::Lagged { .. })) => {
                                relay_edge.invalidate();
                                continue;
                            }
                            ControlRelayObservation::Path(Some(_)) => continue,
                        };
                        let Some(recovery) = relay_recovery.as_ref() else { continue };
                        let sample = selected_control_relay_sample(&self.conn, &relay_status);
                        if let Some(((id, url), epoch)) = relay_edge.observe(sample, || {
                            recovery.owner.capture_current_scope()
                        }) {
                            // Never queue or wait for a missing permission or a
                            // contested lock. Current application frames retain
                            // their existing FIFO and authorization path.
                            if !incoming.is_empty() || !inflight.is_empty() || pong_pending
                                || self.conn.close_reason().is_some()
                                || self.conn.remote_id().to_string() != peer
                            {
                                continue;
                            }
                            let Ok(mut store) = trust.try_lock() else { continue };
                            let (fresh, permitted) = refreshed_pair_authorization(&mut store, &peer);
                            if fresh && permitted.is_ok() && store.allows_remote_control(&peer)
                            {
                                recovery.owner.with_same_scope(&epoch, &mut || {
                                    // An opportunistic stock PING only. Normal
                                    // traffic/revocation never depends on success.
                                    if incoming.is_empty() && inflight.is_empty() && !pong_pending {
                                        let _ = self.conn.ping_selected_relay_path(id, &url);
                                    }
                                });
                            }
                        }
                    }
                    #[cfg(not(all(target_os = "windows", target_arch = "x86_64")))]
                    let _ = relay_sample;
                },
                _ = outbox.closed() => break Err(anyhow::anyhow!("连接的写入端已关闭")),
                permit = outbox.reserve(), if pong_pending => {
                    if let Ok(permit) = permit {
                        permit.send(Frame::Pong);
                        pong_pending = false;
                    }
                }
                incoming_frame = incoming.recv(), if inflight.len() < MAX_INFLIGHT_REPLIES => {
                    match incoming_frame {
                        // user:“查修”+(区分对端主动退出与传输错误，保留导致关闭的原因)。
                        None => break Err(anyhow::anyhow!("传输读取任务提前结束")),
                        Some(Err(error)) => {
                            if self.conn.close_reason().as_ref().is_some_and(is_orderly_peer_close) {
                                break Ok(());
                            }
                            break Err(error);
                        }
                        Some(Ok(frame)) => match frame {
                            Frame::Call { id, method, params } => {
                                // user:“撤权后 RPC 一律拒绝，返回明确错误码，不静默通过”+
                                // (每条调用前都问一次名单；拒绝时这条调用拿到错误码，
                                // 然后连接被收掉，不会变成一条“没反应”。)
                                if let Err((code, reason)) = reauthorize(&trust, &peer).await {
                                    // 直接写，不走 outbox：这条连接马上要关，排队的那一帧
                                    // 可能随着写任务被 abort 一起丢掉，对端就只看到断开。
                                    let refusal = Frame::Error {
                                        id,
                                        code: code.to_owned(),
                                        message: reason.clone(),
                                    };
                                    {
                                        let mut guard = send.lock().await;
                                        let _ = write_frame(&mut guard, &refusal).await;
                                    }
                                    // user:“撤权后 RPC 一律拒绝，返回明确错误码，不静默通过”+
                                    // (写完立刻 close 会让这一帧在 QUIC 里被丢掉，对端就又只看到
                                    // 「连接断开了」；留一小段时间让它落地)。
                                    tokio::time::sleep(REFUSAL_GRACE).await;
                                    break Err(anyhow::anyhow!("{code}: {reason}"));
                                }
                                let answer = handler(method, params);
                                inflight.push(queue_reply(outbox.clone(), id, answer));
                            }
                            Frame::Ping => {
                                pong_pending = true;
                                pings += 1;
                                if pings % 6 == 1 {
                                    println!("[sunday-p2p] ping #{pings} received");
                                }
                            }
                            Frame::Hello { .. } | Frame::Welcome { .. } => {
                                break Err(anyhow::anyhow!("在一次连接里重复握手"));
                            }
                            other => break Err(anyhow::anyhow!("意外的帧：{other:?}")),
                        },
                    }
                }
                // 对面什么都不发的时候也要能被撤权断开。
                _ = recheck.tick() => {
                    if let Err((code, reason)) = reauthorize(&trust, &peer).await {
                        // user:“撤权后 RPC 一律拒绝，返回明确错误码，不静默通过”+
                        // (对面这一刻可能什么都没在调；先把「为什么」发过去再断开，
                        // 否则它只看到连接断了，会当成网络问题不停重连)。
                        let notice = Frame::Error {
                            id: 0,
                            code: code.to_owned(),
                            message: reason.clone(),
                        };
                        {
                            let mut guard = send.lock().await;
                            let _ = write_frame(&mut guard, &notice).await;
                        }
                        tokio::time::sleep(REFUSAL_GRACE).await;
                        break Err(anyhow::anyhow!("{code}: {reason}"));
                    }
                }
                Some(result) = inflight.next(), if !inflight.is_empty() => {
                    if result.is_err() {
                        break Err(anyhow::anyhow!("连接的写入端已关闭"));
                    }
                }
            }
        };

        drop(outbox);
        writer.abort();
        reader.abort();
        self.conn.close(0u32.into(), b"done");
        outcome
    }

    /// Finish the denial frame without aborting a client that has not read it yet.
    ///
    /// QUIC connection close can discard data even after transport acknowledgement.
    /// The client has received the decision when it closes the connection; an idle
    /// or unresponsive client still cannot keep this denied link alive indefinitely.
    pub async fn finish_denial(self) {
        debug_assert!(!self.trusted);
        if self.send.lock().await.finish().is_ok() {
            let _ = tokio::time::timeout(Duration::from_secs(3), self.conn.closed()).await;
        }
        self.close();
    }

    pub fn close(&self) {
        self.conn.close(0u32.into(), b"done");
    }
}

fn is_orderly_peer_close(error: &iroh::endpoint::ConnectionError) -> bool {
    matches!(error, iroh::endpoint::ConnectionError::ApplicationClosed(close)
        if close.error_code == 0u32.into() && close.reason.as_ref() == b"done")
}

#[test]
fn incident_peer_close_classifies_only_explicit_normal_disconnect() {
    use iroh::endpoint::{ApplicationClose, ConnectionError};
    let closed = |reason: &'static [u8]| ConnectionError::ApplicationClosed(ApplicationClose {
        error_code: 0u32.into(),
        reason: reason.into(),
    });
    assert!(is_orderly_peer_close(&closed(b"done")));
    assert!(!is_orderly_peer_close(&closed(b"heartbeat lost")));
    assert!(!is_orderly_peer_close(&ConnectionError::TimedOut));
}

// user:“全部处理并继续寻找”+(弱网回复排队时等待空位，每个连接只处理有限数量的请求)。
const MAX_INFLIGHT_REPLIES: usize = 32;

async fn queue_reply(
    outbox: tokio::sync::mpsc::Sender<Frame>,
    id: u64,
    answer: impl std::future::Future<Output = Result<serde_json::Value>>,
) -> Result<(), tokio::sync::mpsc::error::SendError<Frame>> {
    let reply = match answer.await {
        Ok(result) => Frame::Reply { id, result },
        Err(error) => Frame::Error { id, code: String::new(), message: error.to_string() },
    };
    outbox.send(reply).await
}

#[tokio::test]
async fn remote_reliability_full_reply_queue_delivers_without_disconnecting() {
    let (outbox, mut replies) = tokio::sync::mpsc::channel(1);
    outbox.send(Frame::Pong).await.unwrap();
    let mut reply = std::pin::pin!(queue_reply(outbox, 7, async { Ok(serde_json::Value::Null) }));
    assert!(futures_util::poll!(&mut reply).is_pending());
    assert!(matches!(replies.recv().await, Some(Frame::Pong)));
    reply.await.unwrap();
    assert!(matches!(replies.recv().await, Some(Frame::Reply { id: 7, .. })));
}

/// Writes one event frame through a shared write half.
pub async fn write_event(
    send: &Arc<Mutex<iroh::endpoint::SendStream>>,
    method: &str,
    params: serde_json::Value,
) -> Result<()> {
    let mut send = send.lock().await;
    write_frame(
        &mut send,
        &Frame::Event {
            method: method.to_owned(),
            params,
        },
    )
    .await
}

/// 订阅一条连接的路径事件流：先报一次当前状态，之后只在真的变了才回调。
fn watch_path_events<F>(conn: iroh::endpoint::Connection, mut on_change: F) -> tokio::task::JoinHandle<()>
where
    F: FnMut(PathKind, u64) + Send + 'static,
{
    tokio::spawn(async move {
        use futures_util::StreamExt as _;
        let mut events = conn.path_events();
        let (mut last, rtt_ms) = path_snapshot(&conn);
        on_change(last, rtt_ms);
        while events.next().await.is_some() {
            let (current, rtt_ms) = path_snapshot(&conn);
            if current != last {
                last = current;
                on_change(current, rtt_ms);
            }
        }
    })
}

/// Spawns a task on whatever async runtime is current.
///
/// The crate is used from Tauri's runtime and from the CLI's; `tokio::spawn` needs the
/// caller to have entered a runtime, which both do.
fn tauri_free_spawn<F>(future: F)
where
    F: std::future::Future<Output = ()> + Send + 'static,
{
    tokio::spawn(future);
}

#[cfg(test)]
mod tests {
    use super::*;

    // user:“电脑也打个新包然后完成验收，我看看操作流程和UI方不方便”+(尚未确认时，
    // 读取稍晚的客户端也要收到真正的等待/拒绝理由，且不能获得会话权限)。
    #[tokio::test]
    async fn desktop_pairing_admission_survives_a_delayed_client_read_without_granting_trust() -> Result<()> {
        use iroh::endpoint::presets;
        use std::net::Ipv4Addr;

        tokio::time::timeout(Duration::from_secs(10), async {
            let local = || {
                Endpoint::builder(presets::Minimal)
                    .relay_mode(iroh::RelayMode::Disabled)
                    .clear_ip_transports()
                    .bind_addr((Ipv4Addr::LOCALHOST, 0))
            };
            let server = local()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?;
            let caller = local()?.bind().await?;
            let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
            let ticket = crate::pair::issue(&address, Duration::from_secs(30), crate::pair::now())?;
            let mut grants = crate::pair::PairingGrants::default();
            grants.record_issued(&ticket.nonce, ticket.expires_at);
            let grants = Arc::new(Mutex::new(grants));
            let trust = Arc::new(Mutex::new(TrustStore::default()));

            for (pair, expected_reason) in [
                (Some(ticket.text.clone()), "等待电脑确认"),
                (None, "还没有配对"),
            ] {
                let test_close_deadline = pair.is_none();
                let (wrote_welcome, written) = tokio::sync::oneshot::channel();
                let host = server.clone();
                let host_trust = trust.clone();
                let host_grants = grants.clone();
                let serve = tokio::spawn(async move {
                    let link = ServerLink::accept(&host, host_trust, host_grants, "test desktop")
                        .await?.context("no test connection")?;
                    assert!(!link.trusted);
                    let _ = wrote_welcome.send(());
                    link.finish_denial().await;
                    Ok::<_, anyhow::Error>(())
                });
                let conn = caller.connect(address.clone(), crate::ALPN).await?;
                let (mut send, mut recv) = conn.open_bi().await?;
                write_frame(&mut send, &Frame::Hello { name: "test tablet".into(), pair, receive_ordinary_files: false, wait_pairing_approval: false }).await?;
                written.await?;
                // The desktop has written its response; a busy client need not read it immediately.
                tokio::time::sleep(Duration::from_millis(150)).await;
                let response = read_frame(&mut recv).await;
                if !test_close_deadline {
                    conn.close(0u32.into(), b"test read complete");
                }
                // For the rejection case, don't close from the client. The host
                // must release the denied link at its own bounded deadline.
                serve.await??;
                match response? {
                    Frame::Welcome { trusted, reason, .. } => {
                        assert!(!trusted);
                        assert!(reason.contains(expected_reason), "{reason}");
                    }
                    other => bail!("expected the desktop's admission reason, got {other:?}"),
                }
            }

            let peer = caller.id().to_string();
            assert!(!trust.lock().await.is_trusted(&peer));
            let grants = grants.lock().await;
            assert!(grants.pending_for(&peer).is_some());
            assert!(!grants.is_used(&ticket.nonce));
            Ok(())
        }).await?
    }

    #[test]
    fn historical_disconnect_pressure_or_a_slow_pong_cannot_expire_an_active_link() {
        let now = std::time::Instant::now();
        let probe = HeartbeatProbe { sent_at: now, received_before_send: 10 };
        assert!(!probe.expired(now + Duration::from_secs(24), 10));
        assert!(probe.expired(now + Duration::from_secs(25), 10));
        assert!(!probe.expired(now + Duration::from_secs(120), 11));
    }

    // user:“p2p 与 relay 的稳定性核查，并按需优化”+(旧票的中继不可用且地址失效时，验证发现和直连，以及发送排队超时)。
    #[tokio::test]
    async fn relay_stability_stale_ticket_recovers_over_direct_and_queue_timeout_keeps_link() -> Result<()> {
        use iroh::address_lookup::memory::MemoryLookup;
        use iroh::endpoint::presets;
        use std::net::{Ipv4Addr, TcpListener};
        let unused = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))?;
        let relay: iroh::RelayUrl = format!("http://{}", unused.local_addr()?).parse()?;
        let lookup = MemoryLookup::new();
        let build = || {
            Endpoint::builder(presets::Minimal)
                .relay_mode(iroh::RelayMode::custom([relay.clone()]))
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let (server, caller) = tokio::time::timeout(Duration::from_secs(10), async {
            Ok::<_, anyhow::Error>((
                build()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?,
                build()?.address_lookup(lookup.clone()).bind().await?,
            ))
        }).await??;
        let mut trust = TrustStore::default();
        trust.trust(&caller.id().to_string(), "test caller");
        let active = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let stale = EndpointAddr::new(server.id()).with_relay_url(relay)
            .with_ip_addr((Ipv4Addr::LOCALHOST, unused.local_addr()?.port()).into());
        lookup.add_endpoint_info(active);
        let server_task = tokio::spawn(async move {
            let link = ServerLink::accept(&server, Arc::new(Mutex::new(trust)),
                Arc::new(Mutex::new(crate::pair::PairingGrants::default())), "test server").await?
                .context("listener closed")?;
            link.serve(|_, params| async move { Ok(params) }).await
        });
        let client = Client::dial(&caller, &crate::ticket::encode_ticket(&stale)?, "caller").await?;
        let held = client.send.lock().await;
        let timeout = Duration::from_millis(30);
        let blocked = tokio::time::timeout(Duration::from_secs(2),
            client.call_with_timeout("echo", serde_json::Value::Null, timeout)).await?;
        assert!(blocked.unwrap_err().to_string().contains("等待发送空位超时"));
        drop(held);
        assert_eq!(client.call_with_timeout("echo", serde_json::json!({"ok":true}),
            Duration::from_secs(2)).await?, serde_json::json!({"ok":true}));
        assert_eq!(client.path(), PathKind::Direct);
        client.close();
        tokio::time::timeout(Duration::from_secs(5), server_task).await???;
        Ok(())
    }

    // user:“p2p 与 relay 的稳定性核查，并按需优化”+(真实公共中继专项，强制禁用直连来确认收发与重连)。
    #[tokio::test]
    #[ignore = "requires access to the public Iroh relays"]
    async fn relay_stability_public_relay_echo_survives_reconnect() -> Result<()> {
        use iroh::endpoint::presets;
        tokio::time::timeout(Duration::from_secs(50), async {
            let server = Endpoint::builder(presets::N0)
                .clear_ip_transports()
                .alpns(vec![crate::ALPN.to_vec()])
                .bind().await?;
            let caller = Endpoint::builder(presets::N0).clear_ip_transports().bind().await?;
            tokio::time::timeout(Duration::from_secs(15), server.online()).await?;
            tokio::time::timeout(Duration::from_secs(15), caller.online()).await?;
            let ticket = crate::ticket::encode_ticket(&server.addr())?;
            let mut trust = TrustStore::default();
            trust.trust(&caller.id().to_string(), "test caller");
            let trust = Arc::new(Mutex::new(trust));
            let grants = Arc::new(Mutex::new(crate::pair::PairingGrants::default()));
            let task = tokio::spawn(async move {
                for _ in 0..2 {
                    let link = ServerLink::accept(&server, trust.clone(), grants.clone(), "test server")
                        .await?.context("relay listener closed")?;
                    link.serve(|_, params| async move { Ok(params) }).await?;
                }
                Ok::<_, anyhow::Error>(())
            });
            for attempt in 1..=2 {
                let client = Client::dial(&caller, &ticket, "caller").await?;
                assert_eq!(client.path(), PathKind::Relay);
                let payload = serde_json::json!({"attempt":attempt, "data":"relay check"});
                assert_eq!(client.call_with_timeout("echo", payload.clone(), Duration::from_secs(5)).await?, payload);
                client.close();
            }
            task.await??;
            Ok(())
        }).await?
    }

    /// Two ephemeral, already trusted endpoints bound only to 127.0.0.1,
    /// with relay disabled. The fixture toggles only the business handler,
    /// never the network. This is not a LAN or WAN performance test.
    #[tokio::test]
    async fn a_direct_loopback_resumes_read_and_single_write_on_the_same_link() -> Result<()> {
        use iroh::endpoint::presets;
        use iroh::EndpointAddr;
        use std::net::Ipv4Addr;

        tokio::time::timeout(Duration::from_secs(12), async {
            let local = || {
                Endpoint::builder(presets::Minimal)
                    .relay_mode(iroh::RelayMode::Disabled)
                    .clear_ip_transports()
                    .bind_addr((Ipv4Addr::LOCALHOST, 0))
            };
            let server = local()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?;
            let caller = local()?.bind().await?;
            let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
            let ticket = crate::ticket::encode_ticket(&address)?;
            let mut trust = TrustStore::default();
            trust.trust(&caller.id().to_string(), "loopback fixture");

            let core_online = Arc::new(AtomicBool::new(true));
            let writes = Arc::new(AtomicU64::new(0));
            let ready = Arc::clone(&core_online);
            let server_writes = Arc::clone(&writes);
            let server_task = tokio::spawn(async move {
                let link = ServerLink::accept(
                    &server,
                    Arc::new(Mutex::new(trust)),
                    Arc::new(Mutex::new(crate::pair::PairingGrants::default())),
                    "loopback fixture",
                )
                .await?
                .context("loopback listener closed")?;
                assert_eq!(link.path(), PathKind::Direct);
                link.serve(move |method, params| {
                    let ready = Arc::clone(&ready);
                    let writes = Arc::clone(&server_writes);
                    async move {
                        anyhow::ensure!(ready.load(Ordering::SeqCst), "fixture core temporarily down");
                        match method.as_str() {
                            "thread/list" => Ok(serde_json::json!({ "threads": ["fixture"] })),
                            "turn/start" => {
                                writes.fetch_add(1, Ordering::SeqCst);
                                Ok(serde_json::json!({ "sent": params["client_message_id"] }))
                            }
                            _ => anyhow::bail!("unknown fixture method"),
                        }
                    }
                })
                .await
            });

            let client = Client::dial(&caller, &ticket, "loopback fixture").await?;
            assert_eq!(client.path_snapshot().0, PathKind::Direct);
            let read = || client.call_with_timeout("thread/list", serde_json::json!({}), Duration::from_secs(2));
            assert_eq!(read().await?["threads"][0], "fixture");

            core_online.store(false, Ordering::SeqCst);
            assert!(read().await.unwrap_err().to_string().contains("fixture core temporarily down"));
            assert!(client.is_alive());
            assert_eq!(client.path_snapshot().0, PathKind::Direct);

            core_online.store(true, Ordering::SeqCst);
            assert_eq!(read().await?["threads"][0], "fixture");
            let result = client
                .call_with_timeout(
                    "turn/start",
                    serde_json::json!({ "client_message_id": "one-explicit-write" }),
                    Duration::from_secs(2),
                )
                .await?;
            assert_eq!(result["sent"], "one-explicit-write");
            assert_eq!(writes.load(Ordering::SeqCst), 1);
            assert_eq!(client.path_snapshot().0, PathKind::Direct);
            client.close();
            server_task.await??;
            Ok(())
        })
        .await?
    }

    #[test]
    fn the_selected_path_and_its_rtt_decide_and_not_a_spare_candidate() {
        assert_eq!(
            selected_path([(false, PathKind::Direct, 8), (true, PathKind::Relay, 42)]),
            (PathKind::Relay, 42),
        );
        assert_eq!(
            selected_path([(false, PathKind::Relay, 42), (true, PathKind::Direct, 8)]),
            (PathKind::Direct, 8),
        );
    }

    #[test]
    fn candidate_only_is_not_an_observed_route() {
        for paths in [
            vec![],
            vec![(false, PathKind::Direct, 6)],
            vec![(false, PathKind::Relay, 43)],
            vec![(false, PathKind::Direct, 6), (false, PathKind::Relay, 43)],
            vec![(true, PathKind::Unknown, 92)],
        ] {
            assert_eq!(selected_path(paths), (PathKind::Unknown, 0));
        }
    }

    /// 标识是给界面、日志与状态通道用的稳定词，来回翻不能变形。
    #[test]
    fn the_labels_round_trip() {
        for kind in [PathKind::Direct, PathKind::Relay, PathKind::Unknown] {
            assert_eq!(PathKind::from_str(kind.as_str()), kind);
        }
        assert_eq!(PathKind::from_str(""), PathKind::Unknown);
        assert_eq!(PathKind::from_str("DIRECT"), PathKind::Unknown);
    }
}

#[cfg(test)]
mod watched_approval_tests {
    use super::*;
    use iroh::endpoint::presets;
    use std::net::Ipv4Addr;

    async fn endpoints() -> Result<(Endpoint, Endpoint, EndpointAddr)> {
        let local = || Endpoint::builder(presets::Minimal)
            .relay_mode(iroh::RelayMode::Disabled).clear_ip_transports()
            .bind_addr((Ipv4Addr::LOCALHOST, 0));
        let host = local()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?;
        let lookup = iroh::address_lookup::memory::MemoryLookup::new();
        let guest = local()?.address_lookup(lookup.clone()).bind().await?;
        let address = EndpointAddr::new(host.id()).with_ip_addr(host.bound_sockets()[0]);
        // Our compact production pairing ticket intentionally excludes direct addresses.
        // Resolve just the known loopback host, without external discovery.
        lookup.add_endpoint_info(address.clone());
        Ok((host, guest, address))
    }

    #[tokio::test]
    async fn watched_pair_releases_general_slot_and_uses_same_stream_after_commit() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(12), async {
            let (host, guest, addr) = endpoints().await?;
            let mut grants = crate::pair::PairingGrants::default();
            let ticket = crate::pair::issue(&addr, Duration::from_secs(25), crate::pair::now())?;
            grants.record_issued(&ticket.nonce, ticket.expires_at);
            let trust = Arc::new(Mutex::new(TrustStore::default()));
            let grants = Arc::new(Mutex::new(grants));
            let remote_trust = trust.clone();
            let remote_grants = grants.clone();
            let verified_peer = guest.id().to_string();
            let expected_peer = verified_peer.clone();
            let (pending_tx, pending_rx) = oneshot::channel();
            let (admitted_tx, admitted_rx) = oneshot::channel();
            let (release_tx, release_rx) = oneshot::channel();
            let server = tokio::spawn(async move {
                // Only one connection is ever accepted by this host.
                let conn = host.accept().await.context("host closed before connect")?.await?;
                let phase = ServerLink::handshake_with_approval(
                    &host, conn, remote_trust, remote_grants, "test pc").await?;
                let ServerHandshake::Waiting(wait) = phase else { bail!("general handshake not separated"); };
                let link = wait.finish().await?;
                assert!(link.trusted && link.peer == expected_peer);
                let _ = admitted_tx.send(());
                let _ = release_rx.await;
                Ok::<_, anyhow::Error>(())
            });
            let (ready_tx, mut ready_rx) = oneshot::channel();
            let dial = tokio::spawn(async move {
                let client = Client::dial_waiting_for_approval(
                    &guest, &ticket.text, "test controller", false,
                    move || { let _ = pending_tx.send(()); },
                ).await?;
                let _ = ready_tx.send(client);
                Ok::<_, anyhow::Error>(())
            });
            if pending_rx.await.is_err() {
                return match dial.await {
                    Ok(Ok(())) => Err(anyhow::anyhow!("new client unexpectedly skipped pending")),
                    Ok(Err(error)) => Err(error.context("initial opted-in greeting did not enter pending")),
                    Err(error) => Err(error.into()),
                };
            }
            assert!(ready_rx.try_recv().is_err());
            {
                let mut store = trust.lock().await;
                let mut grants = grants.lock().await;
                let request = grants.pending_for(&verified_peer).expect("original pending request").request_id.clone();
                assert!(!store.is_trusted(&verified_peer));
                assert!(grants.decide_with_remote_control(
                    &mut store, &verified_peer, &request, true, true, crate::pair::now())?.is_some());
            }
            tokio::time::timeout(Duration::from_secs(1), admitted_rx).await??;
            let client = tokio::time::timeout(Duration::from_secs(1), ready_rx).await??;
            assert!(client.is_alive());
            client.close();
            let _ = release_tx.send(());
            dial.await??;
            server.await??;
            Ok(())
        }).await?
    }

    #[tokio::test]
    async fn opted_in_client_can_fall_back_to_old_pending_refusal() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(8), async {
            let (host, guest, addr) = endpoints().await?;
            let ticket = crate::pair::issue(&addr, Duration::from_secs(20), crate::pair::now())?;
            let mut grants = crate::pair::PairingGrants::default();
            grants.record_issued(&ticket.nonce, ticket.expires_at);
            let server = tokio::spawn(async move {
                let link = ServerLink::accept(&host, Arc::new(Mutex::new(TrustStore::default())),
                    Arc::new(Mutex::new(grants)), "old host").await?.context("no connection")?;
                assert!(!link.trusted);
                link.finish_denial().await;
                Ok::<_, anyhow::Error>(())
            });
            let result = Client::dial_waiting_for_approval(&guest, &ticket.text, "test", false, ||
                panic!("an old host never sends the pre-approval event")).await;
            let error = result.err().context("legacy refusal unexpectedly allowed")?;
            if !error.to_string().contains("等待电脑确认") {
                return Err(error.context("not the old pending refusal"));
            }
            server.await??;
            Ok(())
        }).await?
    }

    #[tokio::test]
    async fn waiting_connection_cannot_send_preapproval_application_messages() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(8), async {
            let (host, guest, addr) = endpoints().await?;
            let ticket = crate::pair::issue(&addr, Duration::from_secs(20), crate::pair::now())?;
            let mut grants = crate::pair::PairingGrants::default();
            grants.record_issued(&ticket.nonce, ticket.expires_at);
            let trust = Arc::new(Mutex::new(TrustStore::default()));
            let server_trust = trust.clone();
            let server = tokio::spawn(async move {
                let conn = host.accept().await.context("no guest")?.await?;
                let phase = ServerLink::handshake_with_approval(
                    &host, conn, server_trust, Arc::new(Mutex::new(grants)), "test").await?;
                let ServerHandshake::Waiting(wait) = phase else { bail!("not waiting on real grant"); };
                assert!(wait.finish().await.is_err());
                Ok::<_, anyhow::Error>(())
            });
            let conn = guest.connect(addr, crate::ALPN).await?;
            let (mut send, mut recv) = conn.open_bi().await?;
            write_frame(&mut send, &Frame::Hello {
                name:"test".to_owned(), pair:Some(ticket.text), receive_ordinary_files:false,
                wait_pairing_approval:true,
            }).await?;
            assert!(matches!(read_frame(&mut recv).await?, Frame::Event {method, ..}
                if method == PENDING_APPROVAL_EVENT));
            write_frame(&mut send, &Frame::Ping).await?;
            server.await??;
            assert!(!trust.lock().await.is_trusted(&guest.id().to_string()));
            Ok(())
        }).await?
    }
}
