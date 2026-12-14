//! Media framing on the existing authenticated Iroh endpoint. This module does
//! not grant permissions; the host checks its trust record and Core session.

use anyhow::{bail, ensure, Context, Result};
use iroh::{
    endpoint::{Connection, ReadError, ReadExactError, RecvStream, SendStream},
    Endpoint, EndpointAddr, EndpointId,
};
use std::time::Duration;
use tokio::time::timeout;

#[derive(Debug)]
pub struct MediaTransportInterrupted;

impl std::fmt::Display for MediaTransportInterrupted {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("native media transport interrupted")
    }
}
impl std::error::Error for MediaTransportInterrupted {}

fn media_read_error(error: ReadExactError, at_unit_start: bool) -> anyhow::Error {
    if matches!(
        &error,
        ReadExactError::ReadError(ReadError::ConnectionLost(_))
    ) || (at_unit_start && matches!(&error, ReadExactError::FinishedEarly(0)))
    {
        MediaTransportInterrupted.into()
    } else {
        error.into()
    }
}

pub const MEDIA_ALPN: &[u8] = b"sunday/media/2";
const OPEN: &[u8; 4] = b"SCV2";
const DRAWN: &[u8; 4] = b"SCA2";
const HEADER: usize = 33;
const LIMIT: usize = 2 * 1024 * 1024;
const OPEN_LIMIT: Duration = Duration::from_secs(3);
const FRAME_LIMIT: Duration = Duration::from_millis(1250);
const WRITE_LIMIT: Duration = Duration::from_millis(450);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MediaId([u8; 22]);

impl MediaId {
    pub fn parse(raw: &str) -> Result<Self> {
        Self::from_bytes(
            raw.as_bytes()
                .try_into()
                .context("invalid media identifier length")?,
        )
    }

    fn from_bytes(bytes: [u8; 22]) -> Result<Self> {
        ensure!(
            bytes
                .iter()
                .all(|b| b.is_ascii_alphanumeric() || *b == b'-' || *b == b'_'),
            "invalid media identifier"
        );
        Ok(Self(bytes))
    }

    pub fn as_str(&self) -> &str {
        std::str::from_utf8(&self.0).expect("validated ASCII")
    }
}

/// A diagnostic join tag, not a credential or proof.
pub fn media_trace_flow_tag(generation: &MediaId) -> String {
    use sha2::{Digest, Sha256};
    let mut hash = Sha256::new();
    hash.update(b"sunday-trace-flow-v1:");
    hash.update(generation.as_str().as_bytes());
    let digest = hash.finalize();
    let mut out = String::with_capacity(24);
    use std::fmt::Write;
    for byte in &digest[..12] {
        let _ = write!(&mut out, "{byte:02x}");
    }
    out
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "lowercase")]
pub enum MediaRoute {
    Direct,
    Relay,
    Mixed,
    #[default]
    Unknown,
}

/// Sanitized properties of this authenticated media connection's selected
/// transmission path. RTT is QUIC's current estimate, not a video or input ACK.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MediaTransportTelemetry {
    pub route: MediaRoute,
    pub rtt_us: Option<u64>,
}

/// Return only sanitized properties; never use a separate control connection.
pub fn media_transport_telemetry(conn: &Connection) -> MediaTransportTelemetry {
    if conn.alpn() != MEDIA_ALPN || conn.close_reason().is_some() {
        return MediaTransportTelemetry::default();
    }
    let paths = conn.paths();
    let mut direct = false;
    let mut relay = false;
    let mut selected = None;
    let mut selected_count = 0;
    for path in paths.iter().filter(|p| p.is_selected()) {
        selected_count += 1;
        direct |= path.is_ip();
        relay |= path.is_relay();
        if path.is_ip() || path.is_relay() {
            selected = Some(path.id());
        }
    }
    let route = match (direct, relay) {
        (true, false) => MediaRoute::Direct,
        (false, true) => MediaRoute::Relay,
        (true, true) => MediaRoute::Mixed,
        (false, false) => MediaRoute::Unknown,
    };
    // Open-but-unselected relay coexistence does not mean Mixed. A single
    // estimate is not representative of multiple selected paths.
    let rtt_us = if selected_count == 1 {
        selected
            .and_then(|id| conn.rtt(id))
            .and_then(|rtt| u64::try_from(rtt.as_micros()).ok())
    } else {
        None
    };
    MediaTransportTelemetry { route, rtt_us }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct PaintReceipt([u8; 16]);

impl PaintReceipt {
    pub fn from_hex(value: &str) -> Result<Self> {
        ensure!(
            value.len() == 32
                && value
                    .bytes()
                    .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
            "invalid paint receipt"
        );
        let mut proof = [0; 16];
        for (i, slot) in proof.iter_mut().enumerate() {
            *slot = u8::from_str_radix(&value[i * 2..i * 2 + 2], 16)?;
        }
        ensure!(proof != [0; 16], "empty receipt");
        Ok(Self(proof))
    }

    pub fn hex(&self) -> String {
        self.0.iter().map(|byte| format!("{byte:02x}")).collect()
    }
}

pub struct ViewerPipe {
    conn: Connection,
    recv: RecvStream,
    pub peer: EndpointId,
    pub session: MediaId,
    pub generation: MediaId,
    last: Option<u64>,
}

impl ViewerPipe {
    pub async fn open(
        endpoint: &Endpoint,
        address: EndpointAddr,
        expected_peer: EndpointId,
        session: MediaId,
    ) -> Result<Self> {
        ensure!(address.id == expected_peer, "viewer peer changed");
        timeout(OPEN_LIMIT, async {
            let conn = endpoint.connect(address, MEDIA_ALPN).await?;
            ensure!(conn.remote_id() == expected_peer, "unexpected media peer");
            let (mut send, mut recv) = conn.open_bi().await?;
            send.write_all(OPEN).await?;
            send.write_all(&session.0).await?;
            send.finish()?;
            let mut status = [0; 1];
            recv.read_exact(&mut status).await?;
            ensure!(status == [1], "video unavailable");
            let mut generation = [0; 22];
            recv.read_exact(&mut generation).await?;
            Ok(Self {
                conn,
                recv,
                peer: expected_peer,
                session,
                generation: MediaId::from_bytes(generation)?,
                last: None,
            })
        })
        .await
        .context("opening video timed out")?
    }

    pub async fn next_frame(&mut self) -> Result<Vec<u8>> {
        let mut header = [0; HEADER];
        let out = timeout(FRAME_LIMIT, async {
            self.recv
                .read_exact(&mut header)
                .await
                .map_err(|e| media_read_error(e, true))?;
            let size = validate_header(&header)?;
            let mut out = vec![0; HEADER + size];
            out[..HEADER].copy_from_slice(&header);
            self.recv
                .read_exact(&mut out[HEADER..])
                .await
                .map_err(|e| media_read_error(e, false))?;
            Ok::<_, anyhow::Error>(out)
        })
        .await
        .map_err(|_| MediaTransportInterrupted)??;
        let timestamp = u64::from_be_bytes(header[8..16].try_into().unwrap());
        let has_receipt = header[17..].iter().any(|b| *b != 0);
        ensure!(
            self.last.is_none_or(|old| timestamp > old),
            "stale video clock"
        );
        // The first complete IDR must prove this media generation. An
        // authorized in-place refresh may carry a new receipt on a later
        // key picture; the existing header validation still forbids receipts
        // on delta frames, and Core accepts only that generation's current proof.
        ensure!(
            self.last.is_some() || has_receipt,
            "first picture receipt missing"
        );
        self.last = Some(timestamp);
        Ok(out)
    }

    pub fn transport_telemetry(&self) -> MediaTransportTelemetry {
        media_transport_telemetry(&self.conn)
    }

    pub fn acknowledger(&self) -> PaintAckPort {
        PaintAckPort {
            conn: self.conn.clone(),
            generation: self.generation.clone(),
        }
    }

    pub async fn drawn(&self, receipt: PaintReceipt) -> Result<bool> {
        self.acknowledger().drawn(receipt).await
    }
}

#[derive(Clone)]
pub struct PaintAckPort {
    conn: Connection,
    generation: MediaId,
}

impl PaintAckPort {
    pub fn close(&self) {
        self.conn.close(0u8.into(), b"viewer ended");
    }
    /// A second bidirectional stream on this same connection keeps receipt
    /// acknowledgments separate from the single encoded video byte stream.
    pub async fn drawn(&self, receipt: PaintReceipt) -> Result<bool> {
        timeout(OPEN_LIMIT, async {
            let (mut send, mut recv) = self.conn.open_bi().await?;
            send.write_all(DRAWN).await?;
            send.write_all(&self.generation.0).await?;
            send.write_all(&receipt.0).await?;
            send.finish()?;
            let mut response = [0; 1];
            recv.read_exact(&mut response).await?;
            Ok(response == [1])
        })
        .await
        .context("confirming video timed out")?
    }
}

impl Drop for ViewerPipe {
    fn drop(&mut self) {
        self.conn.close(0u8.into(), b"viewer ended");
    }
}

fn validate_header(header: &[u8; HEADER]) -> Result<usize> {
    ensure!(&header[..4] == OPEN, "invalid media frame");
    let size = u32::from_be_bytes(header[4..8].try_into().unwrap()) as usize;
    ensure!(
        (1..=LIMIT).contains(&size) && header[16] <= 1,
        "invalid media frame size or flag"
    );
    ensure!(
        header[16] == 1 || header[17..].iter().all(|b| *b == 0),
        "invalid receipt placement"
    );
    Ok(size)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MediaMode {
    Scv2,
    MiniRtc,
}

pub struct MediaRequest {
    pub peer: EndpointId,
    pub session: MediaId,
    send: SendStream,
    rtc: Option<(Connection, RecvStream, crate::minirtc_signal::RtcAdmission)>,
}

impl MediaRequest {
    pub async fn read(link: &Connection) -> Result<Self> {
        let (send, mut recv) = timeout(OPEN_LIMIT, link.accept_bi()).await??;
        let mut request = [0; 26];
        timeout(OPEN_LIMIT, recv.read_exact(&mut request)).await??;
        let rtc = match &request[..4] {
            magic if magic == OPEN => None,
            magic if magic == crate::minirtc_signal::OPEN =>
                Some((link.clone(), recv, crate::minirtc_signal::RtcAdmission::HostOnly)),
            magic if magic == crate::minirtc_signal::OPEN_MANAGED =>
                Some((link.clone(), recv, crate::minirtc_signal::RtcAdmission::Managed)),
            _ => bail!("invalid media request"),
        };
        Ok(Self {
            peer: link.remote_id(),
            session: MediaId::from_bytes(request[4..].try_into().unwrap())?,
            send,
            rtc,
        })
    }

    pub fn mode(&self) -> MediaMode {
        if self.rtc.is_some() { MediaMode::MiniRtc } else { MediaMode::Scv2 }
    }

    /// The broker must already have authorized the exact paired peer/session
    /// and reserved this generation before calling this transition.
    pub async fn begin_rtc(mut self, generation: &MediaId) -> Result<crate::minirtc_signal::RtcSignals> {
        let (link, recv, mode) = self.rtc.take().context("not an RTC media request")?;
        ensure!(mode == crate::minirtc_signal::RtcAdmission::HostOnly, "HostOnly media not selected");
        let mut accepted = [0; 23];
        accepted[0] = 1;
        accepted[1..].copy_from_slice(&generation.0);
        timeout(WRITE_LIMIT, self.send.write_all(&accepted)).await??;
        Ok(crate::minirtc_signal::RtcSignals::new(link, self.session, generation.clone(), mode, self.send, recv))
    }

    pub fn wants_managed_rtc(&self) -> bool {
        self.rtc.as_ref().is_some_and(|(_, _, mode)| *mode == crate::minirtc_signal::RtcAdmission::Managed)
    }

    /// A configured local broker may disclose short-lived credentials only to
    /// its current paired viewer, after the actual application/Core grant.
    pub async fn begin_managed_rtc(
        mut self, generation: &MediaId, local: EndpointId,
        provisioner: &crate::minirtc_managed::HostManagedIce,
    ) -> Result<(crate::minirtc_signal::RtcSignals, crate::minirtc_managed::ManagedIceSnapshot,
                 crate::minirtc_session::ManagedTurnMode)> {
        use crate::minirtc_managed::{self as managed, ManagedMediaBinding};
        let (link, recv, mode) = self.rtc.take().context("not an RTC media request")?;
        ensure!(mode == crate::minirtc_signal::RtcAdmission::Managed &&
            link.alpn() == MEDIA_ALPN && link.close_reason().is_none() && link.remote_id() == self.peer,
            "managed media is not the current paired grant");
        let binding = ManagedMediaBinding::new(local, self.peer, self.session.clone(),
            generation.clone(), link.stable_id()).context("invalid managed media grant")?;
        let now = managed::current_unix_s().map_err(|_| anyhow::anyhow!("unavailable RTC time"))?;
        let (snapshot, turn, wire) = provisioner.issue(binding, now)
            .map_err(|_| anyhow::anyhow!("managed RTC provisioning unavailable"))?;
        let mut accepted = [0; 28];
        accepted[0] = 1;
        accepted[1..23].copy_from_slice(&generation.0);
        accepted[23] = turn as u8;
        accepted[24..].copy_from_slice(&u32::try_from(wire.len())?.to_be_bytes());
        timeout(WRITE_LIMIT, async {
            self.send.write_all(&accepted).await?;
            self.send.write_all(wire).await?;
            Ok::<(), anyhow::Error>(())
        }).await??;
        let signals = crate::minirtc_signal::RtcSignals::new(
            link, self.session, generation.clone(), mode, self.send, recv);
        Ok((signals, snapshot, turn))
    }

    /// Only the hosting composition may call begin after the existing trust
    /// and the application's session have both been validated.
    pub async fn begin(&mut self, generation: &MediaId) -> Result<()> {
        ensure!(self.mode() == MediaMode::Scv2, "SCV2 is not selected");
        timeout(WRITE_LIMIT, async {
            self.send.write_all(&[1]).await?;
            self.send.write_all(&generation.0).await
        })
        .await??;
        Ok(())
    }

    pub async fn reject(mut self) -> Result<()> {
        timeout(WRITE_LIMIT, self.send.write_all(&[0])).await??;
        self.send.finish()?;
        Ok(())
    }

    pub async fn write_picture(&mut self, packet: &[u8]) -> Result<()> {
        self.write_picture_observed(packet, || ()).await
    }

    /// Observe the actual local write boundary after validation. Completion of
    /// this future means local acceptance or failure, not peer delivery.
    pub async fn write_picture_observed(
        &mut self,
        packet: &[u8],
        before_write: impl FnOnce(),
    ) -> Result<()> {
        ensure!(self.mode() == MediaMode::Scv2, "SCV2 is not selected");
        ensure!(packet.len() >= HEADER, "short media header");
        ensure!(
            validate_header(packet[..HEADER].try_into().unwrap())? == packet.len() - HEADER,
            "partial media picture"
        );
        before_write();
        timeout(WRITE_LIMIT, self.send.write_all(packet)).await??;
        Ok(())
    }
}

pub async fn read_drawn(
    link: &Connection,
    generation: &MediaId,
) -> Result<(PaintReceipt, SendStream)> {
    read_drawn_with_idle(link, generation, OPEN_LIMIT).await
}

/// Local diagnostic contexts only; the existing I/O and time budgets are unchanged.
#[derive(Clone, Copy, Debug)]
pub enum DrawnReadTimeout {
    NoNewProofStream,
    IncompleteProof,
}
impl std::fmt::Display for DrawnReadTimeout {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(match self {
            Self::NoNewProofStream => "waiting for a new media proof stream timed out",
            Self::IncompleteProof => "waiting for the remainder of a media proof timed out",
        })
    }
}

pub async fn read_drawn_with_idle(
    link: &Connection,
    generation: &MediaId,
    idle: Duration,
) -> Result<(PaintReceipt, SendStream)> {
    let (send, mut recv) = timeout(idle, link.accept_bi())
        .await
        .context(DrawnReadTimeout::NoNewProofStream)??;
    let mut message = [0; 42];
    timeout(OPEN_LIMIT, recv.read_exact(&mut message))
        .await
        .context(DrawnReadTimeout::IncompleteProof)??;
    if &message[..4] != DRAWN || message[4..26] != generation.0 || message[26..] == [0; 16] {
        reply_drawn(send, false).await?;
        bail!("paint does not match this media generation");
    }
    Ok((PaintReceipt(message[26..].try_into().unwrap()), send))
}

pub async fn reply_drawn(mut send: SendStream, accepted: bool) -> Result<()> {
    timeout(WRITE_LIMIT, send.write_all(&[u8::from(accepted)])).await??;
    send.finish()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use iroh::endpoint::presets::Minimal;
    use std::net::Ipv4Addr;

    fn packet() -> Vec<u8> {
        let mut h = [0; HEADER];
        h[..4].copy_from_slice(OPEN);
        h[4..8].copy_from_slice(&3u32.to_be_bytes());
        h[8..16].copy_from_slice(&10u64.to_be_bytes());
        h[16] = 1;
        h[17..].fill(1);
        [h.as_slice(), b"abc"].concat()
    }

    #[test]
    fn media_frame_sizes_and_receipts_are_bounded() {
        let frame = packet();
        assert_eq!(
            validate_header(frame[..HEADER].try_into().unwrap()).unwrap(),
            3
        );
        assert!(PaintReceipt::from_hex(&"01".repeat(16)).is_ok());
        assert!(PaintReceipt::from_hex(&"00".repeat(16)).is_err());
        let mut delta: [u8; HEADER] = frame[..HEADER].try_into().unwrap();
        delta[16] = 0;
        assert!(validate_header(&delta).is_err());
    }

    #[test]
    fn flow_trace_tag_matches_cross_language_sha256_fixture() -> Result<()> {
        let g = MediaId::parse("2222222222222222222222")?;
        let g2 = MediaId::parse("0000000000000000000000")?;
        assert_eq!(media_trace_flow_tag(&g), "1d9eaf937a9d1299ecf103f1");
        assert_eq!(media_trace_flow_tag(&g2), "dac04ead428422e17beef91e");
        assert!(!media_trace_flow_tag(&g).contains(g.as_str()));
        Ok(())
    }

    #[tokio::test]
    async fn connected_control_transport_never_reports_a_media_route() -> Result<()> {
        const CONTROL: &[u8] = b"trace-test/control";
        let local = || {
            Endpoint::builder(Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let server = local()?.alpns(vec![CONTROL.to_vec()]).bind().await?;
        let client = local()?.bind().await?;
        let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let accept = tokio::spawn(async move {
            let link = server.accept().await.context("no fixture caller")?.await?;
            assert_eq!(
                media_transport_telemetry(&link),
                MediaTransportTelemetry::default()
            );
            let _ = timeout(OPEN_LIMIT, link.closed()).await;
            Ok::<_, anyhow::Error>(())
        });
        let link = client.connect(address, CONTROL).await?;
        assert_eq!(
            media_transport_telemetry(&link),
            MediaTransportTelemetry::default()
        );
        link.close(0u8.into(), b"done");
        accept.await??;
        Ok(())
    }

    #[tokio::test]
    async fn messaging_only_peer_has_no_video_stream() -> Result<()> {
        let make = || {
            Endpoint::builder(Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let server = make()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = make()?.bind().await?;
        let addr = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let peer = viewer.id();
        let mut trust = crate::TrustStore::default();
        trust.trust(&peer.to_string(), "messaging-only fixture");
        let task = tokio::spawn(async move {
            let conn = server.accept().await.context("no caller")?.await?;
            let request = MediaRequest::read(&conn).await?;
            assert_eq!(request.peer, peer);
            assert!(
                trust.is_trusted(&peer.to_string())
                    && !trust.allows_remote_control(&peer.to_string())
            );
            request.reject().await?;
            let _ = timeout(OPEN_LIMIT, conn.closed()).await;
            Ok::<_, anyhow::Error>(())
        });
        let scope = MediaId::parse("1234567890123456789012")?;
        assert!(ViewerPipe::open(&viewer, addr.clone(), addr.id, scope)
            .await
            .is_err());
        task.await??;
        Ok(())
    }

    #[tokio::test]
    async fn paired_peer_and_scope_on_one_loopback_iroh_connection() -> Result<()> {
        let make = || {
            Endpoint::builder(Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let server = make()?.alpns(vec![MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = make()?.bind().await?;
        let addr = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let selected = MediaId::parse("1234567890123456789012")?;
        let generation = MediaId::parse("2222222222222222222222")?;
        let viewer_id = viewer.id();
        let host_session = selected.clone();
        let host_generation = generation.clone();
        let mut trust = crate::TrustStore::default();
        trust.trust(&viewer_id.to_string(), "fixture");
        assert!(trust.set_remote_control(&viewer_id.to_string(), true));
        let server_task = tokio::spawn(async move {
            let conn = server.accept().await.context("no video caller")?.await?;
            let mut req = MediaRequest::read(&conn).await?;
            assert_eq!(req.peer, viewer_id);
            assert!(trust.allows_remote_control(&req.peer.to_string()));
            assert_eq!(req.session, host_session);
            req.begin(&host_generation).await?;
            req.write_picture(&packet()).await?;
            let (receipt, reply) = read_drawn(&conn, &host_generation).await?;
            assert_eq!(receipt, PaintReceipt([1; 16]));
            reply_drawn(reply, true).await?;
            let mut refreshed = packet();
            refreshed[8..16].copy_from_slice(&11u64.to_be_bytes());
            refreshed[17..HEADER].fill(2);
            req.write_picture(&refreshed).await?;
            let (receipt, reply) = read_drawn(&conn, &host_generation).await?;
            assert_eq!(receipt, PaintReceipt([2; 16]));
            reply_drawn(reply, true).await?;
            let _ = timeout(OPEN_LIMIT, conn.closed()).await;
            Ok::<_, anyhow::Error>(())
        });
        assert!(
            ViewerPipe::open(&viewer, addr.clone(), viewer.id(), selected.clone())
                .await
                .is_err()
        );
        let mut pipe = ViewerPipe::open(&viewer, addr.clone(), addr.id, selected.clone()).await?;
        assert_eq!(pipe.session, selected);
        assert_eq!(pipe.generation, generation);
        assert_eq!(pipe.next_frame().await?, packet());
        assert!(pipe.drawn(PaintReceipt([1; 16])).await?);
        let sampled = pipe.transport_telemetry();
        assert_eq!(sampled.route, MediaRoute::Direct);
        assert!(sampled.rtt_us.is_some_and(|value| value > 0));
        let sanitized = serde_json::to_value(sampled)?;
        assert_eq!(sanitized.as_object().map(|obj| obj.len()), Some(2));
        assert_eq!(sanitized["route"], "direct");
        assert!(sanitized["rttUs"].is_u64());
        let refreshed = pipe.next_frame().await?;
        assert_eq!(pipe.generation, generation);
        assert_eq!(&refreshed[17..HEADER], &[2; 16]);
        assert!(pipe.drawn(PaintReceipt([2; 16])).await?);
        drop(pipe);
        server_task.await??;
        Ok(())
    }
}

#[cfg(test)]
mod transport_end_classification_tests {
    use super::*;

    #[test]
    fn only_a_clean_unit_boundary_is_a_retryable_graceful_end() {
        assert!(media_read_error(ReadExactError::FinishedEarly(0), true)
            .is::<MediaTransportInterrupted>());
        assert!(!media_read_error(ReadExactError::FinishedEarly(7), true)
            .is::<MediaTransportInterrupted>());
        assert!(!media_read_error(ReadExactError::FinishedEarly(0), false)
            .is::<MediaTransportInterrupted>());
        assert!(
            !media_read_error(ReadExactError::ReadError(ReadError::ClosedStream), true)
                .is::<MediaTransportInterrupted>()
        );
    }
}
