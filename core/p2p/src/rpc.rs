//! 远程的 JSON-RPC 转发。
//!
//! user:“连上电脑了之后也没有出现项目”“报错 transport RPC error peer closed stream”+
//! (界面加载项目、会话、工作台快照走的是 Core 的 JSON-RPC，不是 REST；隧道以前只转发了
//! REST 和事件，所有 RPC 都落在「未知方法」上，于是手机连着电脑却是一片空)。
//!
//! One WebSocket to the local Core's app-server, opened once per tunnel connection. The
//! socket is split: one task reads replies and matches them by id, another writes requests.
//! Neither blocks the other, and the event pump keeps its own socket.

use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

use anyhow::{bail, Context, Result};
use futures_util::{SinkExt as _, StreamExt as _};
use serde_json::{json, Value};
use tokio::sync::{broadcast, mpsc, oneshot, Mutex};
use tokio_tungstenite::tungstenite::Message;

type Job = (String, Value, oneshot::Sender<Result<Value>>);
type Pending = Arc<Mutex<HashMap<u64, oneshot::Sender<Result<Value>>>>>;

/// A live JSON-RPC bridge to the local Core.
pub struct CoreRpc {
    jobs: mpsc::Sender<Job>,
    /// 这条桥自己那次 `initialize` 的答复。
    ///
    /// user:“我这里显示的是暂无可用模型”+(界面在远程模式下也会发一次 initialize，而
    /// Core 一条连接只允许介绍一次；不留这份答复，界面之后每条 RPC 都会被拒成
    /// 「Already initialized」，模型、权限、插件就永远是空的)。
    initialized: Value,
    /// Core 推到这条连接上的通知。
    ///
    /// user:“显示和电脑断联了”“请立即回复你好没反应”+(Core 只把会话的流式事件推给
    /// 「订阅了这个会话」的连接；另开一条没订阅的 socket 永远收不到 item/delta，手机上
    /// 于是发得出去、看不见回复。请求和事件共用这条订阅过的连接，事件从这里转发出去)。
    events: broadcast::Sender<Value>,
    /// 这条桥的 Core socket 是否已经断开。
    ///
    /// user:“电脑那边一重启，手机上就全是错，只能重新配对”+(Core 换端口重启时这条
    /// WebSocket 会断，reader 退出、jobs 通道关闭；调用方如果不知道桥已经死了，就会一直
    /// 往一个空通道里投任务。这里留一个标志，让上层能重建而不是永久报错)。
    dead: Arc<AtomicBool>,
}

impl CoreRpc {
    /// Connects to `ws://127.0.0.1:{port}/app-server` and completes the handshake.
    pub async fn connect(port: u16, token: &str) -> Result<Self> {
        Self::connect_from(port, token, 0, None).await
    }

    /// user:“事件泵重连不带游标”+(这条桥也会在 Core 重启后重建。重建时没有位点，Core
    /// 只从「现在」开始推送，断掉那几秒的 journal 事件就补不回来；宿主把上一次看到的
    /// `seq` 与会话交回来，Core 就会从那里续订)。
    pub async fn connect_from(
        port: u16,
        token: &str,
        last_seen_seq: u64,
        thread: Option<&str>,
    ) -> Result<Self> {
        use tokio_tungstenite::tungstenite::client::IntoClientRequest;

        let url = format!("ws://127.0.0.1:{port}/api/core/app-server");
        let mut request = url.as_str().into_client_request().context("RPC 通道地址不合法")?;
        if !token.is_empty() {
            request.headers_mut().insert(
                "authorization",
                format!("Bearer {token}")
                    .parse()
                    .map_err(|_| anyhow::anyhow!("invalid bearer token"))?,
            );
        }
        // user:“查修”+(Windows 套接字缓冲区暂时耗尽时，有限退避后再连本机 Core)。
        let mut retries = [Duration::from_millis(250), Duration::from_secs(1)].into_iter();
        let mut socket = loop {
            match tokio_tungstenite::connect_async(request.clone()).await {
                Ok((socket, _)) => break socket,
                Err(error) => match retries.next().filter(|_| socket_buffers_exhausted(&error)) {
                    Some(delay) => tokio::time::sleep(delay).await,
                    None => return Err(error).context("无法连接到本机 Core 的 RPC 通道"),
                },
            }
        };

        // The Core pushes nothing to a client that has not introduced itself.
        socket
            .send(Message::Text(
                json!({
                    "jsonrpc": "2.0",
                    "id": 0,
                    "method": "initialize",
                    "params": crate::events::initialize_params(last_seen_seq, thread),
                })
                .to_string()
                .into(),
            ))
            .await
            .context("cannot send the initialize frame")?;

        // 先收下这次握手的答复，再开始转发。
        let initialized = loop {
            let message = socket
                .next()
                .await
                .context("Core 在握手期间关闭了 RPC 通道")?
                .context("握手时读取 Core 的答复失败")?;
            let text = match message {
                Message::Text(text) => text.to_string(),
                Message::Binary(bytes) => String::from_utf8_lossy(&bytes).to_string(),
                Message::Ping(_) | Message::Pong(_) | Message::Frame(_) => continue,
                Message::Close(_) => bail!("Core 在握手时关闭了 RPC 通道"),
            };
            let Ok(value) = serde_json::from_str::<Value>(&text) else { continue };
            if value.get("id").and_then(Value::as_u64) != Some(0) {
                // 握手期间的推送不关这次答复的事。
                continue;
            }
            if let Some(error) = value.get("error") {
                let message = error
                    .get("message")
                    .and_then(Value::as_str)
                    .unwrap_or("Core 拒绝了 initialize");
                bail!("{message}");
            }
            break value.get("result").cloned().unwrap_or(Value::Null);
        };

        // user:“断线恢复后不得漏事件”+(Core 的 `initialize.lastSeenSeq` 只记日志，真正
        // 回放 journal 的是 `thread/resume`；桥重建时位点已经知道，就把这条补上，
        // 否则断线期间的审批/后台事件只能等界面自己重新打开会话才补)。
        if last_seen_seq > 0 {
            if let Some(thread) = thread.filter(|thread| !thread.is_empty()) {
                socket
                    .send(Message::Text(resume_request(thread, last_seen_seq).to_string().into()))
                    .await
                    .context("cannot send the resume frame")?;
            }
        }

        let (events, _) = broadcast::channel::<Value>(4096);
        let events_for_reader = events.clone();
        let dead = Arc::new(AtomicBool::new(false));
        let dead_for_reader = Arc::clone(&dead);
        let (mut sink, mut stream) = socket.split();
        let pending: Pending = Arc::new(Mutex::new(HashMap::new()));
        let (jobs, mut inbox) = mpsc::channel::<Job>(64);

        // One reader for the whole bridge: replies go to their caller; notifications are
        // already handled by the event pump on its own socket.
        let reader_pending = Arc::clone(&pending);
        let (reader_finished, mut reader_done) = oneshot::channel();
        let reader = tokio::spawn(async move {
            while let Some(message) = stream.next().await {
                let Ok(message) = message else { break };
                let text = match message {
                    Message::Text(text) => text.to_string(),
                    Message::Binary(bytes) => String::from_utf8_lossy(&bytes).to_string(),
                    Message::Ping(_) | Message::Pong(_) | Message::Frame(_) => continue,
                    Message::Close(_) => break,
                };
                let Ok(value) = serde_json::from_str::<Value>(&text) else { continue };
                let Some(id) = value.get("id").and_then(|id| id.as_u64()) else {
                    // 没有 id 的是推送（item/delta、状态变化）：交给事件转发，不在这里丢。
                    if value.get("method").is_some() {
                        let _ = events_for_reader.send(value);
                    }
                    continue;
                };
                let Some(sender) = reader_pending.lock().await.remove(&id) else { continue };
                if let Some(error) = value.get("error") {
                    let message = error
                        .get("message")
                        .and_then(|text| text.as_str())
                        .unwrap_or("Core 返回了一个错误")
                        .to_owned();
                    let _ = sender.send(Err(anyhow::anyhow!("{message}")));
                    continue;
                }
                let _ = sender.send(Ok(value.get("result").cloned().unwrap_or(Value::Null)));
            }
            // The socket died: fail everything still waiting instead of hanging forever,
            // and tell the owner so the next call can rebuild the bridge.
            dead_for_reader.store(true, Ordering::SeqCst);
            for (_, sender) in reader_pending.lock().await.drain() {
                let _ = sender.send(Err(anyhow::anyhow!("与 Core 的 RPC 通道已断开")));
            }
            let _ = reader_finished.send(());
        });

        let writer_pending = Arc::clone(&pending);
        let writer_dead = Arc::clone(&dead);
        tokio::spawn(async move {
            // user:“手机端远控电脑连接不稳定，频繁断连”+(桥空闲时只有读半边在跑，写半边
            // 不发任何东西：链路层的 Pong 攒在发送队列里，NAT 与移动网络会静默丢掉这条
            // 连接，下一次 RPC 撞上的就是一个死 socket。每 10 秒发一个 WebSocket Ping，
            // 让写方向一直有真实流量，也顺手验证对端还在；发不出去就当场把桥标死)。
            let mut keepalive = tokio::time::interval(Duration::from_secs(10));
            keepalive.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
            // 第一个 tick 立即返回，先吃掉它，否则连接刚建好就发一次心跳。
            keepalive.tick().await;
            loop {
                tokio::select! {
                    _ = &mut reader_done => break,
                    job = inbox.recv() => {
                        let Some((method, params, answer)) = job else { break };
                        let id = next_id();
                        writer_pending.lock().await.insert(id, answer);
                        let frame = json!({
                            "jsonrpc": "2.0",
                            "id": id,
                            "method": method,
                            "params": params,
                        })
                        .to_string();
                        if sink.send(Message::Text(frame.into())).await.is_err() {
                            if let Some(sender) = writer_pending.lock().await.remove(&id) {
                                let _ = sender.send(Err(anyhow::anyhow!("向 Core 发送 RPC 失败")));
                            }
                            break;
                        }
                    }
                    _ = keepalive.tick() => {
                        if sink.send(Message::Ping(Vec::new().into())).await.is_err() {
                            break;
                        }
                    }
                }
            }
            // 写半边退出同样说明这条桥不能用了。以前只置读那边的标志，写这边退出之后
            // `is_dead()` 还是 false，上层就不会重建，之后每条 RPC 都报「RPC 通道已关闭」，
            // 一直错到重新配对为止。
            writer_dead.store(true, Ordering::SeqCst);
            // user:“查修”+(关闭桥时释放 WebSocket 的读写两半，避免重连和回放累积旧套接字)。
            let _ = tokio::time::timeout(Duration::from_millis(250), sink.close()).await;
            reader.abort();
            for (_, sender) in writer_pending.lock().await.drain() {
                let _ = sender.send(Err(anyhow::anyhow!("与 Core 的 RPC 通道已断开")));
            }
        });

        Ok(Self { jobs, initialized, events, dead })
    }

    /// Core 那边的 socket 是否已经断开（需要重建）。
    pub fn is_dead(&self) -> bool {
        self.dead.load(Ordering::SeqCst)
    }

    /// 这条 Core 连接上的推送流。界面订阅的会话一经 `thread/resume` 生效，进度就来了。
    pub fn subscribe_events(&self) -> broadcast::Receiver<Value> {
        self.events.subscribe()
    }

    /// 远程界面的 `initialize` 该得到的答复。
    ///
    /// 界面每次连接、每次重载都会发一次；桥把它换成同一条 Core 连接上的那次握手结果，
    /// 既满足协议，也不会让 Core 因为“第二次介绍”而拒绝后续所有调用。
    pub fn initialize_result(&self) -> Value {
        self.initialized.clone()
    }

    /// One JSON-RPC call, answered by the Core on the shared socket.
    pub async fn call(&self, method: &str, params: Value) -> Result<Value> {
        let (answer, waiter) = oneshot::channel();
        self.jobs
            .send((method.to_owned(), params, answer))
            .await
            .context("RPC 通道已关闭")?;
        match tokio::time::timeout(Duration::from_secs(120), waiter).await {
            Ok(Ok(result)) => result,
            Ok(Err(_)) => bail!("Core 没有回答这条 RPC"),
            Err(_) => bail!("等待 Core 回答超时"),
        }
    }
}

fn socket_buffers_exhausted(error: &tokio_tungstenite::tungstenite::Error) -> bool {
    matches!(error, tokio_tungstenite::tungstenite::Error::Io(source) if source.raw_os_error() == Some(10055))
}

/// The frame that asks Core to replay a thread from the position we last applied.
///
/// user:“断线恢复后不得漏事件”+(只带 `lastSeenSeq` 的 initialize 不会触发回放；
/// 真正把 journal 取回来的是这条 `thread/resume`)。
fn resume_request(thread: &str, last_seen_seq: u64) -> Value {
    json!({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "thread/resume",
        "params": {
            "thread_id": thread,
            "last_seen_seq": last_seen_seq,
            // user:“按需分页传”+(桥启动只恢复订阅，后台事件泵负责分页补传)。
            "include_snapshot": false,
            "limit": 1,
            "replay_page_bytes": 64 * 1024,
        },
    })
}

/// Ids only have to be unique per socket; a monotonic value also keeps logs readable.
fn next_id() -> u64 {
    static COUNTER: AtomicU64 = AtomicU64::new(1);
    COUNTER.fetch_add(1, Ordering::SeqCst)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn historical_disconnect_retries_only_socket_buffer_exhaustion() {
        assert!(socket_buffers_exhausted(&tokio_tungstenite::tungstenite::Error::Io(
            std::io::Error::from_raw_os_error(10055),
        )));
        assert!(!socket_buffers_exhausted(&tokio_tungstenite::tungstenite::Error::Io(
            std::io::Error::from_raw_os_error(10061),
        )));
    }

    #[tokio::test]
    async fn historical_disconnect_dropping_core_bridge_closes_its_socket() -> Result<()> {
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0)).await?;
        let port = listener.local_addr()?.port();
        let server = tokio::spawn(async move {
            let (socket, _) = listener.accept().await?;
            let mut socket = tokio_tungstenite::accept_async(socket).await?;
            let initialize = socket.next().await.context("missing initialize")??;
            assert!(initialize.to_text()?.contains("initialize"));
            socket.send(Message::Text(r#"{"jsonrpc":"2.0","id":0,"result":{}}"#.into())).await?;
            let closed = socket.next().await;
            assert!(matches!(closed, Some(Ok(Message::Close(_))) | Some(Err(_)) | None));
            Ok::<_, anyhow::Error>(())
        });
        let bridge = tokio::time::timeout(Duration::from_secs(3), CoreRpc::connect(port, "")).await??;
        drop(bridge);
        tokio::time::timeout(Duration::from_secs(3), server).await???;
        Ok(())
    }

    /// user:“断线恢复后不得漏事件”+(桥重建时带着上次的位点补一条 thread/resume)。
    #[test]
    fn a_rebuilt_bridge_asks_for_the_missed_events() {
        let frame = resume_request("thread-1", 42);
        assert_eq!(frame["method"], "thread/resume");
        assert_eq!(frame["params"]["thread_id"], "thread-1");
        assert_eq!(frame["params"]["last_seen_seq"], 42);
    }
}
