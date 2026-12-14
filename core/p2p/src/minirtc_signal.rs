//! Bounded MiniRTC signaling, attached to the paired Sunday media session.
//! This lane creates neither authority nor a video player. No raw frame, input
//! or presentation proof is carried here.
use anyhow::{bail, ensure, Context, Result};
use iroh::{
    endpoint::{Connection, ReadExactError, RecvStream, SendStream},
    Endpoint, EndpointAddr, EndpointId,
};
use std::time::Duration;
use tokio::time::timeout;

use crate::{
    minirtc_managed::{ManagedIceSnapshot, MAX_SNAPSHOT, current_unix_s},
    minirtc_session::ManagedTurnMode,
    native_media_wire::{MediaId, MEDIA_ALPN},
};

pub(crate) const OPEN: &[u8; 4] = b"SCR1";
pub(crate) const OPEN_MANAGED: &[u8; 4] = b"SCR2";
const OPEN_LIMIT: Duration = Duration::from_secs(3);
const RECORD_LIMIT: Duration = Duration::from_secs(5);
const SIGNAL: u8 = 1;
const TERMINAL: u8 = 2;
const MAX_SIGNAL: usize = 256 * 1024;
const MAX_RECORDS: usize = 256;
const MAX_TOTAL: usize = 1024 * 1024;

#[derive(Default)]
struct Budget {
    records: usize,
    total: usize,
}
impl Budget {
    fn check(&self, len: usize) -> Result<()> {
        ensure!(len > 0 && len <= MAX_SIGNAL, "invalid RTC signal length");
        ensure!(
            self.records < MAX_RECORDS && len <= MAX_TOTAL - self.total,
            "RTC signaling budget exhausted"
        );
        Ok(())
    }

    fn accept(&mut self, len: usize) {
        self.records += 1;
        self.total += len;
    }
}

fn require_signal_json(data: &[u8]) -> Result<()> {
    let shape = serde_json::from_slice::<serde_json::Value>(data);
    ensure!(
        shape.is_ok_and(|value| value.is_object()),
        "invalid RTC signal JSON"
    );
    Ok(())
}

/// One paired connection and one accepted Core generation for its entire life.
pub struct RtcSignals {
    pub peer: EndpointId,
    pub session: MediaId,
    pub generation: MediaId,
    mode: RtcAdmission,
    reader: RtcSignalReader,
    writer: RtcSignalWriter,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum RtcAdmission { HostOnly, Managed }

impl RtcSignals {
    /// Uses the same Iroh endpoint, ALPN and expected peer as the selected
    /// paired device. Failure never selects a different backend.
    pub async fn open(
        endpoint: &Endpoint,
        addr: EndpointAddr,
        expected_peer: EndpointId,
        session: MediaId,
    ) -> Result<Self> {
        ensure!(addr.id == expected_peer, "RTC viewer peer changed");
        timeout(OPEN_LIMIT, async {
            let link = endpoint.connect(addr, MEDIA_ALPN).await?;
            ensure!(
                link.remote_id() == expected_peer,
                "unexpected RTC media peer"
            );
            let (mut send, mut recv) = link.open_bi().await?;
            let mut request = [0; 26];
            request[..4].copy_from_slice(OPEN);
            request[4..].copy_from_slice(session.as_str().as_bytes());
            send.write_all(&request).await?;
            let mut status = [0; 1];
            recv.read_exact(&mut status).await?;
            ensure!(status == [1], "RTC media unavailable");
            let mut generation = [0; 22];
            recv.read_exact(&mut generation).await?;
            let generation = MediaId::parse(std::str::from_utf8(&generation)?)?;
            Ok(Self::new(link, session, generation, RtcAdmission::HostOnly, send, recv))
        })
        .await
        .context("opening RTC signaling timed out")?
    }

    /// Only this already-authenticated paired host can provision the remote
    /// viewer. A first-flight rejection is terminal for this attempt; no
    /// legacy or HostOnly fallback. No ICE bytes traverse the web bridge.
    pub async fn open_managed(
        endpoint: &Endpoint, addr: EndpointAddr, expected_peer: EndpointId, session: MediaId,
    ) -> Result<(Self, ManagedIceSnapshot, ManagedTurnMode)> {
        ensure!(addr.id == expected_peer, "RTC viewer peer changed");
        timeout(OPEN_LIMIT, async {
            let link = endpoint.connect(addr, MEDIA_ALPN).await?;
            ensure!(link.remote_id() == expected_peer, "unexpected RTC media peer");
            let (mut send, mut recv) = link.open_bi().await?;
            let mut request = [0; 26];
            request[..4].copy_from_slice(OPEN_MANAGED);
            request[4..].copy_from_slice(session.as_str().as_bytes());
            send.write_all(&request).await?;
            let mut status = [0; 1];
            recv.read_exact(&mut status).await?;
            ensure!(status == [1], "managed RTC media unavailable");
            let mut generation = [0; 22];
            recv.read_exact(&mut generation).await?;
            let generation = MediaId::parse(std::str::from_utf8(&generation)?)?;
            let mut prefix = [0; 5];
            recv.read_exact(&mut prefix).await?;
            let len = u32::from_be_bytes(prefix[1..].try_into()?) as usize;
            ensure!((1..=MAX_SNAPSHOT).contains(&len), "invalid provisioned RTC snapshot size");
            let turn = match prefix[0] {
                0 => ManagedTurnMode::Disabled, 1 => ManagedTurnMode::Auto,
                2 => ManagedTurnMode::UdpOnly, 3 => ManagedTurnMode::TcpOnly,
                _ => return Err(anyhow::anyhow!("invalid provisioned RTC routing policy")),
            };
            let mut wire = vec![0; len];
            let result = async {
                recv.read_exact(&mut wire).await?;
                let signals = Self::new(link, session, generation, RtcAdmission::Managed, send, recv);
                let exact = signals.managed_media_binding(endpoint.id())
                    .context("provisioned media is not the active paired grant")?;
                let now = current_unix_s().map_err(|_| anyhow::anyhow!("unavailable RTC time"))?;
                let snapshot = unsafe { ManagedIceSnapshot::from_verified_provisioner(exact, &wire, now) }
                    .map_err(|_| anyhow::anyhow!("paired host ICE snapshot not admitted"))?;
                Ok((signals, snapshot, turn))
            }.await;
            wire.fill(0);
            result
        }).await.context("opening managed RTC signaling timed out")?
    }

    pub(crate) fn is_managed(&self) -> bool { self.mode == RtcAdmission::Managed }

    pub(crate) fn new(
        link: Connection,
        session: MediaId,
        generation: MediaId,
        mode: RtcAdmission,
        send: SendStream,
        recv: RecvStream,
    ) -> Self {
        Self {
            peer: link.remote_id(),
            session,
            generation,
            mode,
            reader: RtcSignalReader {
                link: link.clone(),
                recv,
                budget: Budget::default(),
                phase: Phase::Ready,
            },
            writer: RtcSignalWriter {
                link,
                send,
                budget: Budget::default(),
                phase: Phase::Ready,
            },
        }
    }

    /// Freeze the authenticated peer/session/generation for the locally
    /// provisioned managed ICE plan. No path/relay assumption is made here.
    /// Does not create Core authority or turn the current Direct SDK managed.
    pub fn managed_media_binding(
        &self, local: EndpointId,
    ) -> Option<crate::minirtc_managed::ManagedMediaBinding> {
        let link = self.connection();
        if link.alpn() != MEDIA_ALPN || link.close_reason().is_some()
            || link.remote_id() != self.peer {
            return None;
        }
        crate::minirtc_managed::ManagedMediaBinding::new(
            local, self.peer, self.session.clone(), self.generation.clone(), link.stable_id(),
        )
    }

    pub fn connection(&self) -> &Connection {
        &self.reader.link
    }

    pub fn into_parts(self) -> (RtcSignalReader, RtcSignalWriter) {
        (self.reader, self.writer)
    }
}

#[derive(PartialEq, Eq)]
enum Phase {
    Ready,
    InFlight,
    Terminal,
    Failed,
}

/// Keep this on one owner task, not as a repeatedly cancelled select branch.
/// If a partial read is cancelled, this lane cannot be read again or rebound
/// to a newer session; a caller may close the current paired connection.
pub struct RtcSignalReader {
    link: Connection,
    recv: RecvStream,
    budget: Budget,
    phase: Phase,
}

impl RtcSignalReader {
    pub async fn next(&mut self) -> Result<Option<Vec<u8>>> {
        match self.phase {
            Phase::Terminal => return Ok(None),
            Phase::Ready => {}
            _ => {
                self.link.close(0u8.into(), b"rtc signal closed");
                bail!("RTC signaling reader closed or interrupted");
            }
        }
        self.phase = Phase::InFlight;
        match self.read_record().await {
            Ok(Some(data)) => {
                self.budget.accept(data.len());
                self.phase = Phase::Ready;
                Ok(Some(data))
            }
            Ok(None) => {
                self.phase = Phase::Terminal;
                Ok(None)
            }
            Err(e) => {
                self.phase = Phase::Failed;
                self.link.close(0u8.into(), b"rtc signal closed");
                Err(e)
            }
        }
    }

    async fn read_record(&mut self) -> Result<Option<Vec<u8>>> {
        // Idle signaling is normal once negotiated. Only the interval after
        // starting a record has a deadline; explicit terminal must be last.
        let mut kind = [0; 1];
        self.recv
            .read_exact(&mut kind)
            .await
            .context("RTC signal closed without terminal")?;
        timeout(RECORD_LIMIT, async {
            let mut length = [0; 4];
            self.recv
                .read_exact(&mut length)
                .await
                .context("truncated RTC signal header")?;
            let len = u32::from_be_bytes(length) as usize;
            match kind[0] {
                SIGNAL => {
                    self.budget.check(len)?;
                    let mut data = vec![0; len];
                    self.recv
                        .read_exact(&mut data)
                        .await
                        .context("truncated RTC signal payload")?;
                    require_signal_json(&data)?;
                    Ok(Some(data))
                }
                TERMINAL if len == 0 => {
                    let mut trailing = [0; 1];
                    match self.recv.read_exact(&mut trailing).await {
                        Err(ReadExactError::FinishedEarly(0)) => Ok(None),
                        Ok(()) => bail!("trailing data after RTC signal terminal"),
                        Err(error) => {
                            Err(error).context("RTC signal terminal did not finish cleanly")
                        }
                    }
                }
                _ => bail!("invalid RTC signal record"),
            }
        })
        .await
        .context("RTC signal record timed out")?
    }
}

impl Drop for RtcSignalReader {
    fn drop(&mut self) {
        if self.phase != Phase::Terminal {
            self.link.close(0u8.into(), b"rtc signal closed");
        }
    }
}

/// One ordered direction of SDK JSON; no transport address fields are added.
pub struct RtcSignalWriter {
    link: Connection,
    send: SendStream,
    budget: Budget,
    phase: Phase,
}

impl RtcSignalWriter {
    fn check_open(&self) -> Result<()> {
        if self.phase != Phase::Ready {
            if self.phase == Phase::InFlight {
                self.link.close(0u8.into(), b"rtc signal closed");
            }
            bail!("RTC signaling writer closed or interrupted");
        }
        Ok(())
    }

    pub async fn send(&mut self, data: &[u8]) -> Result<()> {
        self.check_open()?;
        self.budget.check(data.len())?;
        require_signal_json(data)?;
        self.phase = Phase::InFlight;
        let written = timeout(RECORD_LIMIT, async {
            let mut header = [0; 5];
            header[0] = SIGNAL;
            header[1..].copy_from_slice(&(data.len() as u32).to_be_bytes());
            self.send.write_all(&header).await?;
            self.send.write_all(data).await
        })
        .await
        .context("writing RTC signal timed out")
        .and_then(|value| value.context("writing RTC signal failed"));
        self.finish_write(written, false)?;
        self.budget.accept(data.len());
        Ok(())
    }

    pub async fn finish(&mut self) -> Result<()> {
        if self.phase == Phase::Terminal {
            return Ok(());
        }
        self.check_open()?;
        self.phase = Phase::InFlight;
        let written = timeout(RECORD_LIMIT, async {
            self.send.write_all(&[TERMINAL, 0, 0, 0, 0]).await?;
            self.send.finish()?;
            Ok::<(), anyhow::Error>(())
        })
        .await
        .context("writing RTC terminal timed out")
        .and_then(|value| value);
        self.finish_write(written, true)
    }

    fn finish_write(&mut self, result: Result<()>, terminal: bool) -> Result<()> {
        self.phase = match (&result, terminal) {
            (Ok(()), true) => Phase::Terminal,
            (Ok(()), false) => Phase::Ready,
            _ => {
                self.link.close(0u8.into(), b"rtc signal closed");
                Phase::Failed
            }
        };
        result
    }
}

impl Drop for RtcSignalWriter {
    fn drop(&mut self) {
        if self.phase != Phase::Terminal {
            self.link.close(0u8.into(), b"rtc signal closed");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::native_media_wire::{MediaMode, MediaRequest};
    use iroh::endpoint::presets::Minimal;
    use std::net::Ipv4Addr;

    async fn pair() -> Result<(Endpoint, Endpoint, EndpointAddr)> {
        let local = || {
            Endpoint::builder(Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let host = local()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = local()?.bind().await?;
        let addr = EndpointAddr::new(host.id()).with_ip_addr(host.bound_sockets()[0]);
        Ok((host, viewer, addr))
    }

    fn scope() -> MediaId {
        MediaId::parse("1234567890123456789012").unwrap()
    }
    fn generation() -> MediaId {
        MediaId::parse("2222222222222222222222").unwrap()
    }

    #[test]
    fn minirtc_signal_budget_and_json_are_bounded() -> Result<()> {
        let mut bytes = Budget::default();
        assert!(bytes.check(0).is_err());
        assert!(bytes.check(MAX_SIGNAL + 1).is_err());
        for _ in 0..4 {
            bytes.check(MAX_SIGNAL)?;
            bytes.accept(MAX_SIGNAL);
        }
        assert!(bytes.check(1).is_err());
        let mut records = Budget::default();
        for _ in 0..MAX_RECORDS {
            records.check(2)?;
            records.accept(2);
        }
        assert!(records.check(2).is_err());
        for bad in [
            &b""[..],
            &b"[]"[..],
            &b"1"[..],
            &b"{bad}"[..],
            &b"{} {}"[..],
        ] {
            assert!(require_signal_json(bad).is_err());
        }
        assert!(require_signal_json(br#"{"type":"offer","session_id":"fixture"}"#).is_ok());
        Ok(())
    }

    #[tokio::test]
    async fn minirtc_signal_only_on_accepted_paired_session() -> Result<()> {
        timeout(Duration::from_secs(12), async {
            let (host, viewer, addr) = pair().await?;
            let viewer_id = viewer.id();
            let host_id = host.id();
            let serve = tokio::spawn(async move {
                // Host verifies identity and current Core session before its
                // private commit operation; a different scope gets no lane.
                for accepted in [false, true] {
                    let link = host.accept().await.context("no RTC viewer")?.await?;
                    let mut request = MediaRequest::read(&link).await?;
                    assert_eq!(request.mode(), MediaMode::MiniRtc);
                    assert_eq!(request.peer, viewer_id);
                    if !accepted {
                        assert_ne!(request.session, scope());
                        request.reject().await?;
                        let _ = link.closed().await;
                        continue;
                    }
                    assert_eq!(request.session, scope());
                    assert!(request.begin(&generation()).await.is_err());
                    assert!(request
                        .write_picture(b"ignored test payload")
                        .await
                        .is_err());
                    let lane = request.begin_rtc(&generation()).await?;
                    assert_eq!(lane.generation, generation());
                    let (mut rx, mut tx) = lane.into_parts();
                    assert_eq!(rx.next().await?, Some(br#"{"type":"offer"}"#.to_vec()));
                    assert_eq!(rx.next().await?, Some(br#"{"type":"candidate"}"#.to_vec()));
                    assert_eq!(rx.next().await?, None);
                    tx.send(br#"{"type":"answer"}"#).await?;
                    tx.finish().await?;
                    let _ = link.closed().await;
                }
                Ok::<_, anyhow::Error>(())
            });
            assert!(RtcSignals::open(&viewer, addr.clone(), viewer_id, scope())
                .await
                .is_err());
            assert!(RtcSignals::open(
                &viewer,
                addr.clone(),
                host_id,
                MediaId::parse("3333333333333333333333")?
            )
            .await
            .is_err());
            let lane = RtcSignals::open(&viewer, addr, host_id, scope()).await?;
            assert_eq!(lane.connection().remote_id(), host_id);
            assert_eq!(lane.session, scope());
            assert_eq!(lane.generation, generation());
            let shutdown = lane.connection().clone();
            let (mut rx, mut tx) = lane.into_parts();
            tx.send(br#"{"type":"offer"}"#).await?;
            tx.send(br#"{"type":"candidate"}"#).await?;
            tx.finish().await?;
            assert!(tx.send(br#"{"type":"offer"}"#).await.is_err());
            assert_eq!(rx.next().await?, Some(br#"{"type":"answer"}"#.to_vec()));
            assert_eq!(rx.next().await?, None);
            shutdown.close(0u8.into(), b"test complete");
            serve.await??;
            Ok::<_, anyhow::Error>(())
        })
        .await?
    }

    async fn send_malformed(host: Endpoint, wire: Vec<u8>) -> Result<()> {
        let link = host.accept().await.context("no test caller")?.await?;
        let (mut tx, mut rx) = link.accept_bi().await?;
        let mut opening = [0; 26];
        rx.read_exact(&mut opening).await?;
        let mut accepted = vec![1];
        accepted.extend_from_slice(generation().as_str().as_bytes());
        tx.write_all(&accepted).await?;
        tx.write_all(&wire).await?;
        tx.finish()?;
        let _ = link.closed().await;
        Ok(())
    }

    #[tokio::test]
    async fn minirtc_signal_rejects_partial_oversize_invalid_and_abrupt_close() -> Result<()> {
        for wire in [
            vec![],
            vec![SIGNAL, 0, 0],
            vec![SIGNAL, 0, 0, 0, 0],
            vec![SIGNAL, 0, 4, 0, 1],
            vec![SIGNAL, 0, 0, 0, 2, b'{'],
            vec![SIGNAL, 0, 0, 0, 2, b'[', b']'],
            vec![TERMINAL, 0, 0, 0, 0, 1],
        ] {
            timeout(Duration::from_secs(6), async {
                let (host, viewer, addr) = pair().await?;
                let serve = tokio::spawn(send_malformed(host, wire));
                let lane = RtcSignals::open(&viewer, addr.clone(), addr.id, scope()).await?;
                let (mut rx, tx) = lane.into_parts();
                assert!(rx.next().await.is_err());
                assert!(rx.next().await.is_err());
                drop(tx);
                serve.await??;
                Ok::<_, anyhow::Error>(())
            })
            .await??;
        }
        Ok(())
    }

    #[tokio::test]
    async fn minirtc_signal_cancelled_partial_read_cannot_resume_on_the_tail() -> Result<()> {
        timeout(Duration::from_secs(8), async {
            let (host, viewer, addr) = pair().await?;
            let (sent, waiting) = tokio::sync::oneshot::channel();
            let server = tokio::spawn(async move {
                let link = host.accept().await.context("no test caller")?.await?;
                let (mut tx, mut rx) = link.accept_bi().await?;
                let mut opening = [0; 26];
                rx.read_exact(&mut opening).await?;
                let mut accepted = vec![1];
                accepted.extend_from_slice(generation().as_str().as_bytes());
                tx.write_all(&accepted).await?;
                tx.write_all(&[SIGNAL, 0, 0, 0, 4, b'{']).await?;
                let _ = sent.send(());
                let _ = link.closed().await;
                Ok::<_, anyhow::Error>(())
            });
            let lane = RtcSignals::open(&viewer, addr.clone(), addr.id, scope()).await?;
            let (mut rx, _tx) = lane.into_parts();
            waiting.await?;
            assert!(timeout(Duration::from_millis(40), rx.next()).await.is_err());
            assert!(rx.next().await.is_err());
            server.await??;
            Ok::<_, anyhow::Error>(())
        })
        .await?
    }
}
