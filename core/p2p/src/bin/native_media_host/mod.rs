use anyhow::{bail, ensure, Context, Result};
use reqwest::{header::CONTENT_TYPE, Client, Response};
use std::{io::Write, path::Path, sync::{Arc, Mutex as SyncMutex}, time::Duration};
use sunday_p2p::{
    iroh::endpoint::{Connection, ConnectionError},
    native_media_wire::{self as media, MediaId, MediaMode, MediaRequest, PaintReceipt},
    trust::TrustStore,
};
use tokio::{sync::{Mutex, OwnedSemaphorePermit}, time::timeout};

mod native_reservation;
mod rtc_capture;
mod rtc_host;
mod time_anchor;
mod trace;
use trace::{Correlation, LocalOutcome, StreamTrace};

const ROOT: &str = "/api/core/native-remote-desktop/video";
const OPEN: Duration = Duration::from_secs(2);
const FRAME: Duration = Duration::from_millis(850);
const HEADER: usize = 33;
const MAX_PAYLOAD: usize = 2 * 1024 * 1024;
const MEDIA_TYPE: &str = "application/vnd.sunday.video-v2";

pub(crate) fn enabled() -> bool {
    std::env::var("SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE").ok().as_deref() == Some("1")
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum EndReason {
    CoreFrameWaitTimeout,
    CoreFrameStreamEndedOrFailed,
    FrameWriteTimeout,
    FrameWriteFailed,
    ProofIdleTimeout,
    ProofReadTimeout,
    ProofReadFailed,
    ProofReplyTimeout,
    ProofReplyFailed,
    CoreProofRequestFailed,
    CoreProofForbidden,
    CoreProofRouteMissing,
    CoreProofConflict,
    CoreProofOtherStatus,
    CoreProofUnexpectedResponse,
    GrantReloadFailed,
    GrantNoLongerPresent,
    LinkClosed,
    PeerApplicationClose,
    LocalLinkClose,
    LinkTimeout,
    LinkReset,
    OtherLinkClose,
    BeginFailed,
}

impl EndReason {
    fn label(self) -> &'static str {
        use EndReason::*;
        match self {
            CoreFrameWaitTimeout => "core_frame_wait_timeout",
            CoreFrameStreamEndedOrFailed => "core_frame_stream_ended_or_failed",
            FrameWriteTimeout => "frame_write_timeout",
            FrameWriteFailed => "frame_write_failed",
            ProofIdleTimeout => "proof_idle_timeout",
            ProofReadTimeout => "proof_read_timeout",
            ProofReadFailed => "proof_read_failed",
            ProofReplyTimeout => "proof_reply_timeout",
            ProofReplyFailed => "proof_reply_failed",
            CoreProofRequestFailed => "core_proof_request_failed",
            CoreProofForbidden => "core_proof_http_403",
            CoreProofRouteMissing => "core_proof_http_404",
            CoreProofConflict => "core_proof_http_409",
            CoreProofOtherStatus => "core_proof_other_status",
            CoreProofUnexpectedResponse => "core_proof_unexpected_response",
            GrantReloadFailed => "grant_reload_failed",
            GrantNoLongerPresent => "grant_no_longer_present",
            LinkClosed => "link_closed",
            PeerApplicationClose => "peer_application_close",
            LocalLinkClose => "local_link_close",
            LinkTimeout => "link_timeout",
            LinkReset => "link_reset",
            OtherLinkClose => "other_link_close",
            BeginFailed => "media_begin_failed",
        }
    }

    // A single QUIC close can wake accept_bi, send or closed first. Normalize
    // only transport-related returns. A proven deadline, host/source failure,
    // or Core decision must not be misclassified by a concurrent link close.
    fn with_transport(self, close: Option<&ConnectionError>) -> Self {
        use EndReason::*;
        if !matches!(self, FrameWriteFailed | ProofReadFailed | ProofReplyFailed | LinkClosed) {
            return self;
        }
        match close {
            Some(ConnectionError::ApplicationClosed(_)) => PeerApplicationClose,
            Some(ConnectionError::LocallyClosed) => LocalLinkClose,
            Some(ConnectionError::TimedOut) => LinkTimeout,
            Some(ConnectionError::Reset) => LinkReset,
            Some(_) => OtherLinkClose,
            None => self,
        }
    }
}

fn write_reason(error: &anyhow::Error, reply: bool) -> EndReason {
    let elapsed = error.downcast_ref::<tokio::time::error::Elapsed>().is_some();
    match (reply, elapsed) {
        (false, false) => EndReason::FrameWriteFailed,
        (false, true) => EndReason::FrameWriteTimeout,
        (true, false) => EndReason::ProofReplyFailed,
        (true, true) => EndReason::ProofReplyTimeout,
    }
}

fn proof_read_reason(error: &anyhow::Error) -> EndReason {
    match error.downcast_ref::<media::DrawnReadTimeout>() {
        Some(media::DrawnReadTimeout::NoNewProofStream) => EndReason::ProofIdleTimeout,
        Some(media::DrawnReadTimeout::IncompleteProof) => EndReason::ProofReadTimeout,
        None => EndReason::ProofReadFailed,
    }
}

fn core_http_failure(status: u16) -> EndReason {
    match status {
        403 => EndReason::CoreProofForbidden,
        404 => EndReason::CoreProofRouteMissing,
        409 => EndReason::CoreProofConflict,
        _ => EndReason::CoreProofOtherStatus,
    }
}

#[derive(Debug, PartialEq, Eq)]
enum ConfirmOutcome {
    Ready,
    Superseded,
    Declined(EndReason),
}

impl ConfirmOutcome {
    fn declined(&self) -> Option<EndReason> {
        match self { Self::Declined(reason) => Some(*reason), _ => None }
    }
}

#[derive(Clone)]
struct CoreMedia {
    client: Client,
    root: String,
    token: String,
    bridge: String,
}

impl CoreMedia {
    fn new(port: u16, token: &str, bridge: &str) -> Result<Self> {
        ensure!(port > 0 && !bridge.is_empty(), "native media Core is not ready");
        // Iroh's reqwest feature set intentionally has no global TLS provider.
        // Configure this loopback-only client locally; it has no trusted roots
        // and accepts neither redirects nor a proxy.
        let tls = rustls::ClientConfig::builder_with_provider(std::sync::Arc::new(
            rustls::crypto::ring::default_provider(),
        )).with_safe_default_protocol_versions()?
            .with_root_certificates(rustls::RootCertStore::empty())
            .with_no_client_auth();
        let client = Client::builder().no_proxy().http1_only()
            .tls_backend_preconfigured(tls)
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(OPEN)
            .build()?;
        Ok(Self { client, root: format!("http://127.0.0.1:{port}{ROOT}"),
                  token: token.to_owned(), bridge: bridge.to_owned() })
    }

    fn request(&self, method: reqwest::Method, verb: &str, peer: &str, session: &MediaId) -> reqwest::RequestBuilder {
        let request = self.client.request(method, format!("{}/{verb}", self.root))
            .header("X-Sunday-Remote-Bridge", &self.bridge)
            .header("X-Sunday-Remote-Peer", peer)
            .header("X-Sunday-Remote-Session", session.as_str());
        if self.token.is_empty() { request } else { request.bearer_auth(&self.token) }
    }

    async fn open(&self, peer: &str, session: &MediaId) -> Result<(MediaId, Frames, Option<Correlation>)> {
        let response = timeout(OPEN, self.request(reqwest::Method::GET, "stream", peer, session).send()).await??;
        ensure!(response.status().as_u16() == 200, "Core declined native media");
        ensure!(response.headers().get(CONTENT_TYPE).and_then(|v| v.to_str().ok()) == Some(MEDIA_TYPE),
                "Core does not serve native media");
        let generation = response.headers().get("X-Sunday-Video-Generation")
            .and_then(|value| value.to_str().ok()).context("Core returned no video generation")?;
        let scope = Correlation::read(response.headers());
        Ok((MediaId::parse(generation)?, Frames { response, buffer: Vec::new(), cursor: 0 }, scope))
    }

    async fn confirm(&self, peer: &str, session: &MediaId, generation: &MediaId, receipt: PaintReceipt) -> Result<ConfirmOutcome> {
        let body = serde_json::to_vec(&serde_json::json!({
            "generation": generation.as_str(), "receipt": receipt.hex(),
        }))?;
        let response = timeout(OPEN, self.request(reqwest::Method::POST, "drawn", peer, session)
            .header(CONTENT_TYPE, "application/json")
            .body(body).send()).await??;
        let status = response.status().as_u16();
        if status != 200 {
            return Ok(ConfirmOutcome::Declined(core_http_failure(status)));
        }
        if response.headers().get(CONTENT_TYPE).and_then(|v| v.to_str().ok()) != Some("application/json") {
            return Ok(ConfirmOutcome::Declined(EndReason::CoreProofUnexpectedResponse));
        }
        let mut response = response;
        let mut body = Vec::new();
        while let Some(chunk) = timeout(OPEN, response.chunk()).await?? {
            ensure!(body.len() + chunk.len() <= 64, "unexpected paint response");
            body.extend_from_slice(&chunk);
        }
        let proof: serde_json::Value = serde_json::from_slice(&body)?;
        let ready = proof["ready"].as_bool() == Some(true);
        // The old heartbeat may race with a refresh on a different QUIC
        // stream. Core has accepted its delivery without renewing input;
        // don't let that harmless race close the media connection.
        let superseded = proof["ready"].as_bool() == Some(false)
            && proof["superseded"].as_bool() == Some(true);
        Ok(if ready { ConfirmOutcome::Ready } else if superseded { ConfirmOutcome::Superseded }
           else { ConfirmOutcome::Declined(EndReason::CoreProofUnexpectedResponse) })
    }
}

struct Frames {
    response: Response,
    buffer: Vec<u8>,
    cursor: usize,
}

impl Frames {
    async fn need(&mut self, length: usize) -> Result<()> {
        while self.buffer.len() - self.cursor < length {
            let Some(chunk) = self.response.chunk().await? else { bail!("Core ended the media stream") };
            ensure!(chunk.len() <= MAX_PAYLOAD + HEADER, "Core media chunk is too large");
            if self.cursor != 0 {
                self.buffer.drain(..self.cursor);
                self.cursor = 0;
            }
            ensure!(self.buffer.len() + chunk.len() <= (MAX_PAYLOAD + HEADER) * 2,
                    "Core media buffer exhausted");
            self.buffer.extend_from_slice(&chunk);
        }
        Ok(())
    }

    async fn next(&mut self) -> Result<(&[u8], usize)> {
        self.need(HEADER).await?;
        let header = &self.buffer[self.cursor..self.cursor + HEADER];
        ensure!(&header[..4] == b"SCV2" && header[16] <= 1, "invalid local media frame");
        let size = u32::from_be_bytes(header[4..8].try_into()?) as usize;
        ensure!((1..=MAX_PAYLOAD).contains(&size), "invalid local media size");
        let length = HEADER + size;
        self.need(length).await?;
        let from = self.cursor;
        self.cursor += length;
        let buffered_after = self.buffer.len() - self.cursor;
        Ok((&self.buffer[from..self.cursor], buffered_after))
    }
}

// Only the current authenticated viewer owns the media path. In-flight
// openings are bounded independently so an abruptly vanished UDP client does
// not consume the sole viewer slot until QUIC notices it.
#[derive(Clone, Default)]
pub(crate) struct MediaSlots {
    opening: Arc<Mutex<()>>,
    active: Arc<SyncMutex<Option<Arc<ActiveViewer>>>>,
}

struct ActiveViewer {
    peer: String,
    session: MediaId,
    link: Connection,
}

struct ActiveGuard {
    state: Arc<SyncMutex<Option<Arc<ActiveViewer>>>>,
    viewer: Arc<ActiveViewer>,
}

impl Drop for ActiveGuard {
    fn drop(&mut self) {
        if let Ok(mut active) = self.state.lock() {
            if active.as_ref().is_some_and(|viewer| Arc::ptr_eq(viewer, &self.viewer)) {
                *active = None;
            }
        }
    }
}

/// One authorization/active-slot boundary for both transports. The Core
/// lease is obtained by the caller while Holding this opening guard. A failed
/// open cannot acquire a second media slot or retire a different grant.
struct MediaOpening<'a> {
    slots: &'a MediaSlots,
    _gate: tokio::sync::MutexGuard<'a, ()>,
    trust: TrustStore,
    peer: String,
    connection: usize,
    session: MediaId,
}

impl MediaSlots {
    async fn open_as<'a>(
        &'a self, dir: &Path, link: &Connection, session: &MediaId,
    ) -> Result<Option<MediaOpening<'a>>> {
        // Own identity comes only from Iroh; packets/headers do not choose it.
        let peer = link.remote_id().to_string();
        let connection = link.stable_id();
        let mut trust = TrustStore::load(dir)?;
        if !trust.allows_remote_control(&peer) {
            return Ok(None);
        }
        let gate = timeout(OPEN, self.opening.lock()).await?;
        trust.reload_if_stale()?;
        if !trust.allows_remote_control(&peer) || link.close_reason().is_some() {
            return Ok(None);
        }
        let occupied = self.active.lock()
            .map_err(|_| anyhow::anyhow!("media slot unavailable"))?.clone();
        if let Some(previous) = occupied {
            // A duplicate open on this transport must not replace and close
            // the connection that would also carry its own grant/reply.
            if previous.link.stable_id() == connection
                || ((previous.peer != peer || &previous.session != session)
                    && trust.allows_remote_control(&previous.peer))
            {
                return Ok(None);
            }
        }
        Ok(Some(MediaOpening { slots: self, _gate: gate, trust, peer, connection,
            session: session.clone() }))
    }
}

impl MediaOpening<'_> {
    fn still_authorized(&mut self) -> Result<bool> {
        self.trust.reload_if_stale()?;
        Ok(self.trust.allows_remote_control(&self.peer))
    }

    fn matches_transport(&self, link: &Connection) -> bool {
        link.stable_id() == self.connection && link.close_reason().is_none()
            && link.remote_id().to_string() == self.peer
    }

    fn install(&self, link: &Connection) -> Result<ActiveGuard> {
        ensure!(self.matches_transport(link), "media connection differs from opening");
        let viewer = Arc::new(ActiveViewer {
            peer: self.peer.clone(),
            session: self.session.clone(),
            link: link.clone(),
        });
        let previous = self.slots.active.lock()
            .map_err(|_| anyhow::anyhow!("media slot unavailable"))?
            .replace(viewer.clone());
        let active = ActiveGuard { state: Arc::clone(&self.slots.active), viewer };
        if let Some(previous) = previous {
            previous.link.close(0u8.into(), b"media generation replaced");
        }
        Ok(active)
    }

    fn finish(self) -> TrustStore {
        self.trust
    }
}

/// Only the existing trusted host may move public media onto this endpoint.
/// Both the existing Rust pairing record and the running Core grant govern it.
#[derive(Clone)]
pub(crate) enum MediaProfile {
    Encoded,
    Native(Option<Arc<rtc_host::WindowsRtc>>),
}

impl MediaProfile {
    pub(crate) fn configured(local: sunday_p2p::iroh::EndpointId) -> Self {
        if std::env::var("SUNDAY_REMOTE_BACKEND").ok().as_deref() != Some("minirtc") {
            return Self::Encoded;
        }
        Self::Native(rtc_host::WindowsRtc::load(local).ok().map(Arc::new))
    }
}

#[cfg(test)]
pub(crate) async fn serve(link: Connection, dir: &Path, port: u16, token: &str, bridge: &str,
                          slots: &MediaSlots, admission: Option<OwnedSemaphorePermit>) -> Result<()> {
    serve_profile(link, dir, port, token, bridge, slots, admission, MediaProfile::Encoded).await
}

pub(crate) async fn serve_profile(link: Connection, dir: &Path, port: u16, token: &str, bridge: &str,
                          slots: &MediaSlots, admission: Option<OwnedSemaphorePermit>,
                          profile: MediaProfile) -> Result<()> {
    let mut request = MediaRequest::read(&link).await?;
    let peer = request.peer.to_string();
    let session = request.session.clone();
    let Some(mut opening) = slots.open_as(dir, &link, &session).await? else {
        request.reject().await?;
        return Ok(());
    };
    let core = CoreMedia::new(port, token, bridge)?;
    match (request.mode(), profile) {
        (MediaMode::MiniRtc, MediaProfile::Native(Some(rtc))) => {
            return rtc_host::serve(rtc, link, request, opening, core, admission).await;
        }
        (MediaMode::Scv2, MediaProfile::Encoded) => (),
        _ => {
            // No alternate transport/decoder is selected for a failed generation.
            request.reject().await?;
            return Ok(());
        }
    }
    let (generation, mut frames, scope) = match core.open(&peer, &session).await {
        Ok(value) => value,
        Err(_) => {
            request.reject().await?;
            return Ok(());
        }
    };
    // Revocation while opening Core must not activate the media connection.
    if !opening.still_authorized()? {
        request.reject().await?;
        return Ok(());
    }
    // Core accepted this exact grant. Only now may the media slot change owners.
    let _active = opening.install(&link)?;
    let mut trace = StreamTrace::admit(scope, &generation);
    if let Err(error) = request.begin(&generation).await {
        trace.close(EndReason::BeginFailed.label());
        return Err(error);
    }
    trace.transport_open();
    let mut trust = opening.finish();
    drop(admission);
    // A task-local mutable bool is borrowed by the ACK future; no atomic or
    // additional synchronization is needed to read it after select drops it.
    let stream = async {
        let mut frame_trace = trace.observe_frames(&link);
        loop {
            let (packet, buffered_after) = timeout(FRAME, frames.next()).await
                .map_err(|error| (EndReason::CoreFrameWaitTimeout, error.into()))?
                .map_err(|error| (EndReason::CoreFrameStreamEndedOrFailed, error))?;
            frame_trace.core_read(packet, buffered_after);
            trust.reload_if_stale().map_err(|error| (EndReason::GrantReloadFailed, error))?;
            if !trust.allows_remote_control(&peer) {
                return Err::<(), _>((EndReason::GrantNoLongerPresent, anyhow::anyhow!("media permission no longer active")));
            }
            let bytes = packet.len();
            match request.write_picture_observed(packet, || frame_trace.before_local_write()).await {
                Ok(()) => {
                    frame_trace.end_local_write(LocalOutcome::AcceptedByLocalQuic);
                    trace.frame(bytes);
                }
                Err(error) => {
                    let reason = write_reason(&error, false);
                    frame_trace.end_local_write(if reason == EndReason::FrameWriteTimeout {
                        LocalOutcome::LocalWriteTimeout
                    } else { LocalOutcome::LocalWriteFailed });
                    return Err((reason, error));
                }
            }
        }
    };
    let mut acked_picture = false;
    let acks = async {
        let mut trust = TrustStore::load(dir).map_err(|error| (EndReason::GrantReloadFailed, error))?;
        loop {
            let (receipt, reply) = media::read_drawn_with_idle(&link, &generation, Duration::from_secs(9)).await
                .map_err(|error| (proof_read_reason(&error), error))?;
            trust.reload_if_stale().map_err(|error| (EndReason::GrantReloadFailed, error))?;
            let outcome = if trust.allows_remote_control(&peer) {
                core.confirm(&peer, &session, &generation, receipt).await
                    .map_err(|error| (EndReason::CoreProofRequestFailed, error))?
            } else {
                ConfirmOutcome::Declined(EndReason::GrantNoLongerPresent)
            };
            let declined = outcome.declined();
            // Keep sending the same wire-level reply. If that write also fails,
            // preserve the already-observed rejection rather than call it link loss.
            media::reply_drawn(reply, declined.is_none()).await
                .map_err(|error| (declined.unwrap_or_else(|| write_reason(&error, true)), error))?;
            if let Some(reason) = declined {
                return Err::<(), _>((reason, anyhow::anyhow!("media permission no longer active")));
            }
            acked_picture = true;
            trace.ack(outcome == ConfirmOutcome::Superseded);
        }
    };
    let (reason, result) = tokio::select! {
        Err((reason, error)) = stream => (reason, Err(error)),
        Err((reason, error)) = acks => (reason, Err(error)),
        _ = link.closed() => (EndReason::LinkClosed, Ok(())),
    };
    let reason = reason.with_transport(link.close_reason().as_ref());
    trace.close(reason.label());
    // Scalar, static labels only, once per admitted generation. No IDs,
    // errors/remote close text, packet data, file paths or network addresses.
    let _ = writeln!(std::io::stderr().lock(),
        "native_media_broker_end reason={} had_ack_reply={}", reason.label(), acked_picture);
    link.close(0u8.into(), b"media ended");
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::Ipv4Addr;
    use sunday_p2p::iroh::{self, endpoint::presets::Minimal, Endpoint, EndpointAddr};
    use tokio::io::{AsyncReadExt, AsyncWriteExt};

    #[test]
    fn proven_core_or_deadline_takes_precedence_over_incidental_close() {
        use EndReason::*;
        for reason in [CoreFrameWaitTimeout, CoreFrameStreamEndedOrFailed,
            ProofIdleTimeout, ProofReadTimeout, FrameWriteTimeout,
            CoreProofConflict, CoreProofForbidden, GrantNoLongerPresent] {
            assert_eq!(reason.with_transport(Some(&ConnectionError::LocallyClosed)), reason);
        }
        for reason in [LinkClosed, ProofReadFailed, ProofReplyFailed, FrameWriteFailed] {
            assert_eq!(reason.with_transport(Some(&ConnectionError::TimedOut)), LinkTimeout);
            assert_eq!(reason.with_transport(Some(&ConnectionError::Reset)), LinkReset);
            assert_eq!(reason.with_transport(None), reason);
        }
    }

    async fn request_from(stream: &mut tokio::net::TcpStream, with_body: bool) -> Result<String> {
        let mut buf = Vec::new();
        let mut payload_size = 0;
        let head_end = loop {
            let byte = stream.read_u8().await?;
            buf.push(byte);
            ensure!(buf.len() <= 4096, "unexpected test request header");
            if buf.ends_with(b"\r\n\r\n") { break buf.len() }
        };
        if with_body {
            payload_size = std::str::from_utf8(&buf)?.lines()
                .find_map(|line| line.to_ascii_lowercase().strip_prefix("content-length: ")
                    .and_then(|value| value.parse().ok())).context("fixture request missing body")?;
        }
        ensure!(payload_size <= 1024, "unexpected test request body");
        buf.resize(head_end + payload_size, 0);
        stream.read_exact(&mut buf[head_end..]).await?;
        Ok(String::from_utf8(buf)?.to_ascii_lowercase())
    }

    #[tokio::test]
    async fn native_broker_streams_over_same_authenticated_loopback_and_checks_each_receipt() -> Result<()> {
        let bind = || {
            Endpoint::builder(Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports()
                .bind_addr((Ipv4Addr::LOCALHOST, 0))
        };
        let server = bind()?.alpns(vec![media::MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = bind()?.bind().await?;
        let peer = viewer.id().to_string();
        let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let id = address.id;
        let listener = tokio::net::TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await?;
        let port = listener.local_addr()?.port();
        let dir = std::env::temp_dir().join(format!("sunday-media-broker-fixture-{}", viewer.id()));
        std::fs::create_dir(&dir)?;
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(self.0.join("p2p-trust.json"));
                let _ = std::fs::remove_dir(&self.0);
            }
        }
        let _cleanup = Cleanup(dir.clone());
        let mut trust = TrustStore::load(&dir)?;
        trust.trust(&peer, "synthetic viewer");
        assert!(trust.set_remote_control(&peer, true));
        trust.save()?;
        let session = MediaId::parse("1111111111111111111111")?;
        let generation = MediaId::parse("2222222222222222222222")?;
        let receipt = PaintReceipt::from_hex(&"03".repeat(16))?;
        let make_frame = |ts: u64| {
            let mut result = vec![0; HEADER + 3];
            result[..4].copy_from_slice(b"SCV2");
            result[4..8].copy_from_slice(&3u32.to_be_bytes());
            result[8..16].copy_from_slice(&ts.to_be_bytes());
            if ts <= 2 {
                result[16] = 1;
                result[17..HEADER].fill(if ts == 1 { 3 } else { 4 });
            }
            result[HEADER..].copy_from_slice(b"avc");
            result
        };
        let fixed_peer = peer.clone();
        let local = tokio::spawn(async move {
            let (mut stream, _) = listener.accept().await?;
            let headers = request_from(&mut stream, false).await?;
            assert!(headers.starts_with("get /api/core/native-remote-desktop/video/stream http/1.1"));
            assert!(headers.contains(&format!("x-sunday-remote-peer: {fixed_peer}")));
            assert!(headers.contains("x-sunday-remote-session: 1111111111111111111111"));
            assert!(headers.contains("x-sunday-remote-bridge: synthetic-local-token"));
            stream.write_all(b"HTTP/1.1 200 OK\r\ncontent-type: application/vnd.sunday.video-v2\r\nx-sunday-video-generation: 2222222222222222222222\r\nx-sunday-media-diagnostic-id: 0123aabc\r\nx-sunday-media-diagnostic-ordinal: 42\r\ntransfer-encoding: chunked\r\n\r\n").await?;
            let pump = tokio::spawn(async move {
                let mut ts = 1;
                loop {
                    let packet = make_frame(ts);
                    // Transport chunk boundaries must not be assumed to be frame boundaries.
                    for slab in [&packet[..9], &packet[9..]] {
                        stream.write_all(format!("{:x}\r\n", slab.len()).as_bytes()).await?;
                        stream.write_all(slab).await?;
                        stream.write_all(b"\r\n").await?;
                    }
                    ts += 1;
                    tokio::time::sleep(Duration::from_millis(40)).await;
                }
                #[allow(unreachable_code)]
                Ok::<_, anyhow::Error>(())
            });
            for (wanted, body) in [
                ("03", r#"{"ready":true}"#),
                ("03", r#"{"ready":false,"superseded":true}"#),
                ("04", r#"{"ready":true}"#),
            ] {
                let (mut acknowledgments, _) = listener.accept().await?;
                let proof = request_from(&mut acknowledgments, true).await?;
                assert!(proof.starts_with("post /api/core/native-remote-desktop/video/drawn http/1.1"));
                assert!(proof.contains(&format!("x-sunday-remote-peer: {fixed_peer}")));
                assert!(proof.contains(r#""generation":"2222222222222222222222""#));
                assert!(proof.contains(&wanted.repeat(16)));
                acknowledgments.write_all(format!(
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\nconnection: close\r\n\r\n{body}",
                    body.len()).as_bytes()).await?;
            }
            Ok::<_, anyhow::Error>(pump)
        });
        let listen = tokio::spawn(async move {
            let tcp = server.accept().await.context("no synthetic caller")?.await?;
            let slots = MediaSlots::default();
            serve(tcp, &dir, port, "", "synthetic-local-token", &slots, None).await
        });
        let mut pipe = media::ViewerPipe::open(&viewer, address, id, session).await?;
        assert_eq!(pipe.generation, generation);
        assert_eq!(pipe.next_frame().await?, make_frame(1));
        assert!(pipe.drawn(receipt.clone()).await?);
        assert_eq!(pipe.next_frame().await?, make_frame(2));
        // The real viewer's renewed ACK (5s) must not be mistaken for a stalled
        // opener (3s). Read frames while waiting so backpressure is not the cause.
        let renewed = tokio::time::Instant::now() + Duration::from_millis(3100);
        while tokio::time::Instant::now() < renewed {
            timeout(FRAME, pipe.next_frame()).await??;
        }
        assert!(pipe.drawn(receipt).await?); // A superseded old heartbeat must not kill the stream.
        assert!(pipe.drawn(PaintReceipt::from_hex(&"04".repeat(16))?).await?);
        let pump = local.await??;
        assert!(trust.set_remote_control(&peer, false));
        trust.save()?;
        let done = timeout(Duration::from_secs(2), listen).await??;
        assert!(done.is_err());
        assert!(trust.is_trusted(&peer));
        pump.abort();
        Ok(())
    }
    #[tokio::test]
    async fn same_iroh_peer_and_live_grant_can_handoff_while_old_quic_remains_open() -> Result<()> {
        use std::sync::atomic::{AtomicUsize, Ordering};

        let bind = || Endpoint::builder(Minimal).relay_mode(iroh::RelayMode::Disabled)
            .clear_ip_transports().bind_addr((Ipv4Addr::LOCALHOST, 0));
        let server = bind()?.alpns(vec![media::MEDIA_ALPN.to_vec()]).bind().await?;
        let viewer = bind()?.bind().await?;
        let other = bind()?.bind().await?;
        let address = EndpointAddr::new(server.id()).with_ip_addr(server.bound_sockets()[0]);
        let peer = viewer.id().to_string();
        let other_peer = other.id().to_string();
        let localhost = tokio::net::TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).await?;
        let port = localhost.local_addr()?.port();
        let dir = std::env::temp_dir().join(format!("sunday-media-handoff-fixture-{}", viewer.id()));
        std::fs::create_dir(&dir)?;
        struct Cleanup(std::path::PathBuf);
        impl Drop for Cleanup {
            fn drop(&mut self) {
                let _ = std::fs::remove_file(self.0.join("p2p-trust.json"));
                let _ = std::fs::remove_dir(&self.0);
            }
        }
        let _cleanup = Cleanup(dir.clone());
        let mut trust = TrustStore::load(&dir)?;
        for paired in [&peer, &other_peer] {
            trust.trust(paired, "synthetic paired device");
            assert!(trust.set_remote_control(paired, true));
        }
        trust.save()?;
        let calls = Arc::new(AtomicUsize::new(0));
        let accepted = calls.clone();
        let local = tokio::spawn(async move {
            let mut tasks = tokio::task::JoinSet::new();
            loop {
                let (mut socket, _) = localhost.accept().await?;
                let accepted = accepted.clone();
                tasks.spawn(async move {
                    let req = request_from(&mut socket, false).await?;
                    assert!(req.starts_with("get /api/core/native-remote-desktop/video/stream http/1.1"));
                    let count = accepted.fetch_add(1, Ordering::SeqCst);
                    let generation = ["2222222222222222222222", "3333333333333333333333", "4444444444444444444444"][count];
                    socket.write_all(format!("HTTP/1.1 200 OK\r\ncontent-type: {MEDIA_TYPE}\r\nx-sunday-video-generation: {generation}\r\ntransfer-encoding: chunked\r\n\r\n").as_bytes()).await?;
                    let mut ts = 1u64;
                    loop {
                        let mut packet = [0; 36];
                        packet[..4].copy_from_slice(b"SCV2");
                        packet[4..8].copy_from_slice(&3u32.to_be_bytes());
                        packet[8..16].copy_from_slice(&ts.to_be_bytes());
                        if ts == 1 { packet[16] = 1; packet[17..HEADER].fill(5) }
                        packet[HEADER..].copy_from_slice(b"avc");
                        socket.write_all(b"24\r\n").await?;
                        socket.write_all(&packet).await?;
                        socket.write_all(b"\r\n").await?;
                        ts += 1;
                        tokio::time::sleep(Duration::from_millis(40)).await;
                    }
                    #[allow(unreachable_code)]
                    Ok::<_, anyhow::Error>(())
                });
            }
            #[allow(unreachable_code)]
            Ok::<_, anyhow::Error>(())
        });
        let listening = tokio::spawn(async move {
            let slots = MediaSlots::default();
            let mut tasks = tokio::task::JoinSet::new();
            while let Some(incoming) = server.accept().await {
                let connection = incoming.await?;
                let dir = dir.clone();
                let slots = slots.clone();
                tasks.spawn(async move { serve(connection, &dir, port, "", "fixture-token", &slots, None).await });
            }
            Ok::<_, anyhow::Error>(())
        });
        let grant = MediaId::parse("1111111111111111111111")?;
        let other_grant = MediaId::parse("5555555555555555555555")?;
        let mut old = media::ViewerPipe::open(&viewer, address.clone(), address.id, grant.clone()).await?;
        old.next_frame().await?;
        assert!(media::ViewerPipe::open(&other, address.clone(), address.id, grant.clone()).await.is_err());
        assert!(media::ViewerPipe::open(&viewer, address.clone(), address.id, other_grant.clone()).await.is_err());
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        old.next_frame().await?;
        // Simulate a viewer replacement before QUIC has detected any loss.
        // Keep the old object and its connection live, with no close sent.
        let mut resumed = timeout(Duration::from_millis(750),
            media::ViewerPipe::open(&viewer, address.clone(), address.id, grant)).await??;
        assert_ne!(old.generation, resumed.generation);
        resumed.next_frame().await?;
        assert_eq!(calls.load(Ordering::SeqCst), 2);
        assert!(old.drawn(PaintReceipt::from_hex(&"05".repeat(16))?).await.is_err());
        assert!(trust.set_remote_control(&peer, false));
        trust.save()?;
        let mut next = media::ViewerPipe::open(&other, address.clone(), address.id, other_grant).await?;
        next.next_frame().await?;
        assert_eq!(calls.load(Ordering::SeqCst), 3);
        assert!(resumed.drawn(PaintReceipt::from_hex(&"05".repeat(16))?).await.is_err());
        listening.abort();
        local.abort();
        Ok(())
    }

}
