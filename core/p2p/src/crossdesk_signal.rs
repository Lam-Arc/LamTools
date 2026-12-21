//! Carries CrossDesk's original TLS signaling on an already paired Iroh link.
use anyhow::{ensure, Result};
use iroh::endpoint::{Connection, RecvStream, SendStream};
use std::{net::Ipv4Addr, sync::Arc, time::Duration};
use tokio::{
    io::{self, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    task::JoinHandle,
    time,
};

const PROTOCOL: &[u8] = b"sunday-crossdesk-wss-1\n";
const SESSION_LEN: usize = 22;
const OPEN_TIMEOUT: Duration = Duration::from_secs(5);

fn valid_session(session: &str) -> bool {
    session.len() == SESSION_LEN
        && session
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
}

pub struct LocalSignal {
    port: u16,
    worker: JoinHandle<()>,
}

impl LocalSignal {
    pub fn port(&self) -> u16 {
        self.port
    }
}

impl Drop for LocalSignal {
    fn drop(&mut self) {
        self.worker.abort();
    }
}

pub(crate) async fn local_signal(link: Connection, session: &str) -> Result<LocalSignal> {
    ensure!(
        valid_session(session) && link.close_reason().is_none(),
        "Remote control link is unavailable"
    );
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await?;
    let port = listener.local_addr()?.port();
    let session = session.to_owned();
    let task_link = link.clone();
    let worker = tokio::spawn(async move {
        loop {
            let socket = tokio::select! {
                _ = link.closed() => break,
                accepted = listener.accept() => match accepted {
                    Ok((socket, _)) => socket,
                    Err(_) => break,
                },
            };
            let exchange = async {
                let (mut send, recv) = time::timeout(OPEN_TIMEOUT, task_link.open_bi()).await??;
                time::timeout(OPEN_TIMEOUT, async {
                    send.write_all(PROTOCOL).await?;
                    send.write_all(session.as_bytes()).await
                })
                .await??;
                bridge(socket, send, recv).await
            };
            tokio::select! {
                _ = link.closed() => break,
                _ = exchange => {},
            }
        }
    });
    Ok(LocalSignal { port, worker })
}

pub(crate) fn serve(
    link: Connection,
    owner_port: u16,
    permitted: Arc<dyn Fn(&str) -> bool + Send + Sync>,
) -> JoinHandle<()> {
    tokio::spawn(async move {
        // user:“其余依旧使用 sunday 本身”+(沿用现有 Iroh 连接，只把原版信令转交本机 CrossDesk 服务)。
        while let Ok((send, mut recv)) = link.accept_bi().await {
            let hello = time::timeout(OPEN_TIMEOUT, read_session(&mut recv)).await;
            let Ok(Ok(session)) = hello else { continue };
            if !permitted(&session) {
                continue;
            }
            let Ok(Ok(socket)) = time::timeout(
                OPEN_TIMEOUT,
                TcpStream::connect((Ipv4Addr::LOCALHOST, owner_port)),
            )
            .await
            else {
                continue;
            };
            let monitor = async {
                let mut checks = time::interval(Duration::from_secs(1));
                while permitted(&session) {
                    checks.tick().await;
                }
            };
            tokio::select! {
                _ = link.closed() => break,
                _ = monitor => {},
                _ = bridge(socket, send, recv) => {},
            }
        }
    })
}

async fn read_session(recv: &mut RecvStream) -> Result<String> {
    let mut hello = [0; PROTOCOL.len() + SESSION_LEN];
    recv.read_exact(&mut hello).await?;
    ensure!(hello.starts_with(PROTOCOL), "Wrong signal protocol");
    let session = std::str::from_utf8(&hello[PROTOCOL.len()..])?;
    ensure!(valid_session(session), "Wrong signal session");
    Ok(session.to_owned())
}

async fn bridge(socket: TcpStream, mut send: SendStream, mut recv: RecvStream) -> Result<()> {
    let (mut tcp_read, mut tcp_write) = socket.into_split();
    let to_iroh = async {
        io::copy(&mut tcp_read, &mut send).await?;
        send.finish()?;
        Ok::<(), anyhow::Error>(())
    };
    let to_tcp = async {
        io::copy(&mut recv, &mut tcp_write).await?;
        tcp_write.shutdown().await?;
        Ok::<(), anyhow::Error>(())
    };
    tokio::try_join!(to_iroh, to_tcp)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Client, PairingGrants, ServerLink, TrustStore};
    use iroh::{endpoint::presets::Minimal, Endpoint, EndpointAddr, RelayMode};
    use std::sync::atomic::{AtomicBool, Ordering};
    use tokio::{io::AsyncReadExt, sync::Mutex};

    #[tokio::test]
    async fn current_paired_signal_is_bidirectional_and_closes_on_revoke() -> Result<()> {
        time::timeout(Duration::from_secs(10), async {
            let local = || {
                Endpoint::builder(Minimal)
                    .relay_mode(RelayMode::Disabled)
                    .clear_ip_transports()
                    .bind_addr((Ipv4Addr::LOCALHOST, 0))
            };
            let host = local()?.alpns(vec![crate::ALPN.to_vec()]).bind().await?;
            let viewer = local()?.bind().await?;
            let address = EndpointAddr::new(host.id()).with_ip_addr(host.bound_sockets()[0]);
            let ticket = crate::encode_ticket(&address)?;
            let mut trust = TrustStore::default();
            trust.trust(&viewer.id().to_string(), "viewer");
            let owner = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await?;
            let port = owner.local_addr()?.port();
            let allowed = Arc::new(AtomicBool::new(true));
            let gate = Arc::clone(&allowed);
            let host_task = tokio::spawn(async move {
                let link = ServerLink::accept(
                    &host,
                    Arc::new(Mutex::new(trust)),
                    Arc::new(Mutex::new(PairingGrants::default())),
                    "host",
                )
                .await?
                .unwrap();
                let task = link
                    .serve_crossdesk_signal(
                        port,
                        Arc::new(move |session| {
                            gate.load(Ordering::Acquire) && session == "0123456789012345678901"
                        }),
                    )
                    .unwrap();
                let result = link.serve(|_, value| async move { Ok(value) }).await;
                task.abort();
                result
            });
            let client = Client::dial(&viewer, &ticket, "viewer").await?;
            let signal = client.crossdesk_signal("0123456789012345678901").await?;
            let mut viewer_socket =
                TcpStream::connect((Ipv4Addr::LOCALHOST, signal.port())).await?;
            viewer_socket.write_all(b"offer").await?;
            let (mut owner_socket, _) = owner.accept().await?;
            let mut offer = [0; 5];
            owner_socket.read_exact(&mut offer).await?;
            assert_eq!(&offer, b"offer");
            owner_socket.write_all(b"answer").await?;
            let mut answer = [0; 6];
            viewer_socket.read_exact(&mut answer).await?;
            assert_eq!(&answer, b"answer");
            allowed.store(false, Ordering::Release);
            assert_eq!(owner_socket.read(&mut offer).await?, 0);
            assert_eq!(viewer_socket.read(&mut answer).await?, 0);
            let signal = client.crossdesk_signal("2222222222222222222222").await?;
            let mut viewer_socket =
                TcpStream::connect((Ipv4Addr::LOCALHOST, signal.port())).await?;
            assert_eq!(viewer_socket.read(&mut answer).await?, 0);
            assert!(time::timeout(Duration::from_millis(100), owner.accept())
                .await
                .is_err());
            drop(client);
            viewer.close().await;
            let _ = host_task.await?;
            Ok(())
        })
        .await?
    }
}
