//! Ordinary files flowing from an already paired PC towards its connected phone.
//! A dedicated stream on the authenticated connection carries only the existing
//! file/* calls; it is not a second connection, listener, or reverse Core RPC.
use anyhow::{bail, Result};
use serde_json::Value;
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Mutex;

use crate::link::{read_frame_limited, reauthorize, write_frame_limited, Frame};
use crate::transfer::{self, InterruptedCall, TransferError};
use crate::TrustStore;

const FRAME_LIMIT: usize = 384 * 1024; // 256 KiB shared chunk + Base64 and its small envelope.
const TIMEOUT: Duration = Duration::from_secs(25);

pub type OrdinaryFileHandler =
    Arc<dyn Fn(&str, &Value) -> std::result::Result<Value, TransferError> + Send + Sync>;
pub type ActiveFileGrant = Arc<dyn Fn() -> bool + Send + Sync>;

#[derive(Clone)]
pub struct FilePushTarget {
    peer: String,
    conn: iroh::endpoint::Connection,
    trust: Arc<Mutex<TrustStore>>,
}
impl FilePushTarget {
    pub(crate) fn new(
        peer: String,
        conn: iroh::endpoint::Connection,
        trust: Arc<Mutex<TrustStore>>,
    ) -> Self {
        Self { peer, conn, trust }
    }

    pub fn peer(&self) -> &str { &self.peer }

    pub async fn open(&self) -> Result<FilePushStream> {
        self.check_pair().await?;
        let (send, recv) = io_timeout(self.conn.open_bi()).await?;
        Ok(FilePushStream { target: self.clone(), send, recv, next_id: 1 })
    }

    async fn check_pair(&self) -> Result<()> {
        if let Err((code, message)) = reauthorize(&self.trust, &self.peer).await {
            bail!("[{code}] {message}");
        }
        Ok(())
    }
}

pub struct FilePushStream {
    target: FilePushTarget,
    send: iroh::endpoint::SendStream,
    recv: iroh::endpoint::RecvStream,
    next_id: u64,
}

impl FilePushStream {
    pub async fn call(&mut self, method: String, params: Value) -> Result<Value> {
        anyhow::ensure!(transfer::is_transfer_method(&method), "这里只能传输普通文件");
        self.target.check_pair().await?;
        let id = self.next_id;
        self.next_id += 1;
        let request = Frame::Call { id, method, params };
        io_timeout(write_frame_limited(&mut self.send, &request, FRAME_LIMIT)).await?;
        match io_timeout(read_frame_limited(&mut self.recv, FRAME_LIMIT)).await? {
            Frame::Reply { id: received, result } if received == id => Ok(result),
            Frame::Error { id: received, code, message } if received == id => bail!("[{code}] {message}"),
            _ => bail!("手机没有返回此文件分块的回执"),
        }
    }
}

async fn io_timeout<F, V, E>(task: F) -> Result<V>
where
    F: std::future::Future<Output = std::result::Result<V, E>>,
    E: Into<anyhow::Error>,
{
    tokio::time::timeout(TIMEOUT, task).await
        .map_err(|error| InterruptedCall(error.into()))?
        .map_err(|error| InterruptedCall(error.into()).into())
}

pub(crate) fn serve_received_files(
    conn: iroh::endpoint::Connection,
    allowed: ActiveFileGrant,
    handle: OrdinaryFileHandler,
) -> tokio::task::JoinHandle<()> {
    tokio::spawn(async move {
        // At most one reverse file stream is handled at a time. Each chunk's
        // disk work is off the main tunnel's async reader and has a small cap.
        while let Ok((mut send, mut recv)) = conn.accept_bi().await {
            while let Ok(frame) = io_timeout(read_frame_limited(&mut recv, FRAME_LIMIT)).await {
                let Frame::Call { id, method, params } = frame else { break };
                let answer = if !transfer::is_transfer_method(&method) {
                    Frame::Error { id, code: "file_bad_request".into(), message: "这里只能接收普通文件".into() }
                } else {
                    let allowed = Arc::clone(&allowed);
                    let handle = Arc::clone(&handle);
                    match tokio::task::spawn_blocking(move || -> Result<Value, (&'static str, String)> {
                        if !allowed() {
                            return Err((transfer::CODE_UNTRUSTED, "这台电脑不再是当前已配对设备".to_owned()));
                        }
                        match handle(&method, &params) {
                            Ok(mut reply) => {
                                // The phone's private path is not a recipient capability.
                                if method == transfer::METHOD_COMPLETE {
                                    if let Some(map) = reply.as_object_mut() { map.remove("path"); }
                                }
                                if let Some(done) = reply.get_mut("completed").and_then(Value::as_object_mut) {
                                    done.remove("path");
                                }
                                Ok(reply)
                            }
                            Err(error) => {
                                let message = if error.code() == transfer::CODE_DISK {
                                    "手机存储不足或暂存不可用".to_owned()
                                } else { error.message().to_owned() };
                                Err((error.code(), message))
                            }
                        }
                    }).await {
                        Ok(Ok(result)) => Frame::Reply { id, result },
                        Ok(Err((code, message))) => Frame::Error { id, code: code.to_owned(), message },
                        Err(_) => break,
                    }
                };
                if io_timeout(write_frame_limited(&mut send, &answer, FRAME_LIMIT)).await.is_err() { break; }
            }
            let _ = send.finish();
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{link::{Client, ServerLink}, transfer::{Receiver, ReceiveTransfers, METHOD_OFFER}};
    use iroh::{endpoint::presets, Endpoint, EndpointAddr};
    use serde_json::json;
    use std::{fs, net::Ipv4Addr, path::PathBuf, sync::atomic::{AtomicBool, AtomicU64, Ordering}};

    fn temp_case(label: &str) -> Result<PathBuf> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let root = std::env::temp_dir().join(format!("sunday-file-push-{}-{label}-{}",
            std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&root)?;
        Ok(root)
    }

    async fn local_pair(receive_capability: bool) -> Result<(
        Endpoint, Client, Option<FilePushTarget>, tokio::task::JoinHandle<Result<()>>,
    )> {
        let local = || Endpoint::builder(presets::Minimal).relay_mode(iroh::RelayMode::Disabled)
            .clear_ip_transports().bind_addr((Ipv4Addr::LOCALHOST, 0));
        let desktop = local()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?;
        let phone = local()?.bind().await?;
        let address = EndpointAddr::new(desktop.id()).with_ip_addr(desktop.bound_sockets()[0]);
        let ticket = crate::ticket::encode_ticket(&address)?;
        let mut trust = TrustStore::default();
        trust.trust(&phone.id().to_string(), "synthetic phone");
        let (ready, target) = tokio::sync::oneshot::channel();
        let control = tokio::spawn(async move {
            let link = ServerLink::accept(&desktop, Arc::new(Mutex::new(trust)),
                Arc::new(Mutex::new(crate::pair::PairingGrants::default())),
                "synthetic desktop").await?.ok_or_else(|| anyhow::anyhow!("test listener closed"))?;
            let _ = ready.send(link.file_push_target());
            link.serve(|method, value| async move {
                anyhow::ensure!(method == "echo", "unexpected test control method");
                Ok(value)
            }).await
        });
        let phone_client = if receive_capability {
            Client::dial_for_file_receiver(&phone, &ticket, "synthetic phone").await?
        } else {
            Client::dial(&phone, &ticket, "synthetic older phone").await?
        };
        Ok((phone, phone_client, target.await?, control))
    }

    #[tokio::test]
    async fn ordinary_pc_file_uses_existing_paired_link_and_never_returns_the_phone_path() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(15), async {
            let root = temp_case("normal")?;
            let original = root.join("合成原件.bin");
            let payload = (0..(transfer::CHUNK_BYTES + 11)).map(|i| (i % 251) as u8).collect::<Vec<_>>();
            fs::write(&original, &payload)?;
            let (_phone, phone, target, control) = local_pair(true).await?;
            let identity = phone.authenticated_peer();
            let paths = Arc::new(std::sync::Mutex::new(Vec::new()));
            let observe = paths.clone();
            let sink: transfer::ProgressSink = Arc::new(move |row| {
                if row.state == "completed" { observe.lock().unwrap().push(row.path); }
            });
            let receiver = Receiver::for_peer(root.join("private"), true, sink, Default::default(), identity.clone());
            let handler: OrdinaryFileHandler = Arc::new(move |method, params| receiver.handle(method, params));
            let incoming = phone.attach_file_receiver(&identity, Arc::new(|| true), handler)?;
            let stream = Arc::new(Mutex::new(target.unwrap().open().await?));
            let respond = |method, params| {
                let stream = Arc::clone(&stream);
                async move { stream.lock().await.call(method, params).await }
            };
            let send_progress = transfer::null_sink();
            let (done, reply) = tokio::join!(
                transfer::send_file_with_id(respond, &original, None, Some("fixture"), &send_progress),
                phone.call("echo", json!({"still":"one-control-link"})),
            );
            let done = done?;
            assert_eq!(reply?, json!({"still":"one-control-link"}));
            assert_eq!(done.name, "合成原件.bin");
            assert!(done.remote_path.is_empty());
            let private_path = paths.lock().unwrap()[0].clone();
            assert_eq!(fs::read(private_path)?, payload);
            phone.close();
            incoming.await?;
            control.await??;
            Ok(())
        }).await?
    }

    #[tokio::test]
    async fn a_stale_current_peer_grant_rejects_normal_offer_before_opening_private_staging() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(10), async {
            let root = temp_case("stale-pair")?.join("not-created");
            let (_phone, phone, target, control) = local_pair(true).await?;
            let identity = phone.authenticated_peer();
            let receiver = Receiver::for_peer(&root, true, transfer::null_sink(), ReceiveTransfers::default(), identity.clone());
            let member = Arc::new(AtomicBool::new(true));
            let current = member.clone();
            let incoming = phone.attach_file_receiver(&identity,
                Arc::new(move || current.load(Ordering::Acquire)),
                Arc::new(move |method, params| receiver.handle(method, params)))?;
            member.store(false, Ordering::Release); // simulate switching the selected workbench device.
            let mut stream = target.unwrap().open().await?;
            let outcome = stream.call(METHOD_OFFER.to_owned(), json!({"id":"retired","name":"fixture.bin","size":1})).await;
            assert!(outcome.unwrap_err().to_string().contains(transfer::CODE_UNTRUSTED));
            assert!(!root.exists());
            phone.close();
            incoming.await?;
            control.await??;
            Ok(())
        }).await?
    }

    #[tokio::test]
    async fn an_older_phone_does_not_show_a_reverse_file_target() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(10), async {
            let (_phone, phone, target, control) = local_pair(false).await?;
            assert!(target.is_none());
            assert_eq!(phone.call("echo", json!("old normal client")).await?, json!("old normal client"));
            phone.close();
            control.await??;
            Ok(())
        }).await?
    }
}
