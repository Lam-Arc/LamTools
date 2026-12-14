//! Owning adapter from the existing authorized Iroh media connection to
//! the pinned MiniRTC SDK. The routing mode is admitted once per generation.
//! HostOnly is intentionally not a WAN claim.
use crate::{
    iroh::{endpoint::{Connection, LocalTransportAddr}, EndpointId, TransportAddr},
    minirtc_render::SdkPicture,
    minirtc_local_signal::LocalSdkSignal,
    minirtc_managed::{ManagedIceSnapshot, ManagedMediaBinding, ObservedSecureMediaPath, observed_secure_video},
    minirtc_session::{ApprovedLanScope, DirectEvent, DirectNet, DirectOptions, DirectSession,
        ManagedTurnMode, NativeGrant, SessionApi},
    minirtc_signal::{RtcSignalWriter, RtcSignals},
    native_media_wire::MEDIA_ALPN,
};
use anyhow::{anyhow, ensure, Result};
use std::{net::IpAddr, sync::{Arc, atomic::AtomicBool}, time::{Duration, Instant, SystemTime, UNIX_EPOCH}};
use tokio::{sync::{mpsc, Notify}, task::JoinHandle};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct DirectPath { local: IpAddr, remote: IpAddr }

/// From the actual selected path, not a claimed address or the Iroh relay.
/// Mixed and unknown selection fail closed.
pub fn selected_lan(connection: &Connection) -> Option<DirectPath> {
    if connection.alpn() != MEDIA_ALPN || connection.close_reason().is_some() { return None; }
    let snapshot = connection.paths();
    let mut paths = snapshot.iter().filter(|path| path.is_selected());
    let path = paths.next()?;
    if paths.next().is_some() { return None; }
    let LocalTransportAddr::Ip(Some(local)) = path.local_addr() else { return None };
    let TransportAddr::Ip(remote) = path.remote_addr() else { return None };
    validate_pair(*local, remote.ip())
}

fn validate_pair(local: IpAddr, remote: IpAddr) -> Option<DirectPath> {
    let approved = match (local, remote) {
        (IpAddr::V4(a), IpAddr::V4(b)) => {
            (a.is_private() && b.is_private()) || (a.is_link_local() && b.is_link_local())
        }
        (IpAddr::V6(a), IpAddr::V6(b)) => a.is_unique_local() && b.is_unique_local(),
        _ => false,
    };
    approved.then_some(DirectPath { local, remote })
}

// One reader task holds that exact record stream; cancelling it closes the
// generation and never parses a partial payload as the next header.
enum Inbound { Signal(Vec<u8>), Closed }

pub trait RtcSignalTarget {
    fn signal(&mut self, data: &[u8]) -> Result<()>;
    fn event(&mut self) -> Option<DirectEvent>;
    fn signal_failed(&self) -> bool;
}

impl RtcSignalTarget for DirectSession {
    fn signal(&mut self, data: &[u8]) -> Result<()> {
        self.signal(data).map_err(|_| anyhow!("native RTC rejected approved signaling"))
    }
    fn event(&mut self) -> Option<DirectEvent> { self.try_event() }
    fn signal_failed(&self) -> bool { self.signal_failed() }
}

enum RouteHold {
    HostOnly { path: DirectPath, translation: LocalSdkSignal },
    Managed { exact: ManagedMediaBinding, generation: String, loopback_only: bool },
}

/// Shared signaling owner; Windows may move the one native session
/// into the scoped capture worker without opening a second native session.
pub struct RtcTransport {
    connection: Connection,
    route: RouteHold,
    scope: NativeGrant,
    writer: RtcSignalWriter,
    latest_net: Option<DirectNet>,
    latest_net_at: Option<Instant>,
    incoming: mpsc::Receiver<Inbound>,
    reader: JoinHandle<()>,
    wake: Arc<Notify>,
}

pub struct RtcControl {
    transport: RtcTransport,
    session: DirectSession,
}

impl RtcControl {
    /// Call from the host/selected peer composition, after exact peer/session
    /// and generation checks. This does not create a grant.
    ///
    /// # Safety
    /// Caller has live authority over the already paired media lease and
    /// stops the SDK before that grant ceases to be current.
    pub unsafe fn start_granted(
        sdk: Arc<SessionApi>, local: EndpointId, signals: RtcSignals, options: DirectOptions,
    ) -> Result<Self> {
        ensure!(!signals.is_managed(), "managed media must not fall back to HostOnly");
        let connection = signals.connection().clone();
        let path = selected_lan(&connection).ok_or_else(|| anyhow!("paired LAN route not confirmed"))?;
        let peer = signals.peer;
        ensure!(peer == connection.remote_id() && peer != local, "unexpected RTC peer");
        let local_id = local.to_string();
        let remote_id = peer.to_string();
        let generation = signals.generation.as_str().to_owned();
        let scope = unsafe {
            ApprovedLanScope::new_authenticated_lan(
                &local_id, &remote_id, &generation,
                path.local, path.remote,
            )
        }.map_err(|_| anyhow!("RTC grant scope rejected"))?;
        let state = NativeGrant::Direct(scope.clone());
        let session = DirectSession::create(sdk, scope, options)
            .map_err(|_| anyhow!("cannot initialize pinned native RTC session"))?;
        let route = RouteHold::HostOnly { path,
            translation: LocalSdkSignal::new(local_id, remote_id, generation) };
        Self::from_admitted(signals, state, route, session)
    }

    /// Uses one standard ICE media session and the already-admitted Iroh
    /// signaling slot. Native codec, frames, lifecycle and input gates remain
    /// the existing ones. An absent/invalid grant cannot fall back to HostOnly.
    ///
    /// # Safety
    /// Same lease contract as start_granted. The caller must have already
    /// committed its product negotiation to managed on both paired endpoints,
    /// and requested the short-lived snapshot from its verified provisioner
    /// for this exact binding. No direct input/UI/peer claim is provisioning.
    pub unsafe fn start_managed_granted(
        sdk: Arc<SessionApi>, local: EndpointId, signals: RtcSignals, options: DirectOptions,
        snapshot: ManagedIceSnapshot, turn: ManagedTurnMode,
    ) -> Result<Self> {
        ensure!(signals.is_managed(), "managed media not selected by the paired endpoints");
        let exact = signals.managed_media_binding(local)
            .ok_or_else(|| anyhow!("managed media is not the active paired grant"))?;
        let generation = signals.generation.as_str().to_owned();
        let now = SystemTime::now().duration_since(UNIX_EPOCH)?.as_secs().try_into()?;
        let startup = snapshot.prepare(&exact, now, sdk.managed_supported())
            .map_err(|_| anyhow!("managed media provisioning not admitted"))?;
        let state = NativeGrant::Managed {
            binding: exact.clone(), connection: signals.connection().clone(),
            live: Arc::new(AtomicBool::new(true)),
        };
        let loopback_only = startup.loopback_only();
        ensure!(!loopback_only || turn == ManagedTurnMode::UdpOnly,
            "a local-only managed test requires explicit forced UDP relay");
        let session = DirectSession::create_managed(sdk, state.clone(), startup, options, turn, now)
            .map_err(|_| anyhow!("cannot initialize managed native RTC session"))?;
        let route = RouteHold::Managed { exact, generation, loopback_only };
        Self::from_admitted(signals, state, route, session)
    }

    fn from_admitted(
        signals: RtcSignals, scope: NativeGrant, route: RouteHold, mut session: DirectSession,
    ) -> Result<Self> {
        let connection = signals.connection().clone();
        session.start().map_err(|_| anyhow!("cannot start pinned native RTC session"))?;
        let wake = session.event_wakeup();
        let (mut stream, writer) = signals.into_parts();
        let (tx, incoming) = mpsc::channel(4);
        let reader_wake = Arc::clone(&wake);
        let reader = tokio::spawn(async move {
            loop {
                let message = match stream.next().await {
                    Ok(Some(bytes)) => Inbound::Signal(bytes),
                    Ok(None) | Err(_) => Inbound::Closed,
                };
                let closed = matches!(message, Inbound::Closed);
                if tx.send(message).await.is_err() { break; }
                reader_wake.notify_one();
                if closed { break; }
            }
        });
        let transport = RtcTransport { connection, route, scope, writer, latest_net: None, latest_net_at: None,
            incoming, reader, wake };
        Ok(Self { transport, session })
    }

    pub fn wakeup(&self) -> Arc<Notify> { self.transport.wakeup() }
    pub async fn react(&mut self) -> Result<()> { self.transport.react(&mut self.session).await }
    pub fn take_picture(&mut self) -> Option<SdkPicture> { self.session.take_picture() }
    pub fn session(&mut self) -> &mut DirectSession { &mut self.session }
    pub fn native_net(&self) -> Option<DirectNet> { self.transport.latest_net }
    pub fn managed_secure_media(&self) -> Option<ObservedSecureMediaPath> {
        self.transport.managed_secure_media()
    }
    pub fn revoke(&mut self) { self.transport.revoke(); self.session.close(); }
    pub fn into_parts(self) -> (RtcTransport, DirectSession) { (self.transport, self.session) }
}

impl RtcTransport {
    pub fn wakeup(&self) -> Arc<Notify> { Arc::clone(&self.wake) }

    pub fn is_managed(&self) -> bool { matches!(&self.route, RouteHold::Managed { .. }) }

    pub fn owns_connection(&self, current: &Connection) -> bool {
        current.stable_id() == self.connection.stable_id()
            && current.remote_id() == self.connection.remote_id()
            && current.close_reason().is_none()
            && self.check_current_route().is_ok()
    }

    pub fn managed_secure_media(&self) -> Option<ObservedSecureMediaPath> {
        let RouteHold::Managed { exact, .. } = &self.route else { return None };
        self.check_current_route().ok()?;
        if self.latest_net_at?.elapsed() > Duration::from_secs(3) { return None; }
        observed_secure_video(exact, exact, self.latest_net?)
    }

    pub fn check_current_route(&self) -> Result<()> {
        let current = match &self.route {
            RouteHold::HostOnly { path, .. } => selected_lan(&self.connection) == Some(*path),
            RouteHold::Managed { exact, .. } => exact.matches_connection(&self.connection),
        };
        ensure!(self.scope.is_live() && current, "paired RTC route changed");
        Ok(())
    }

    /// Only the notification is a cancellation-safe select target. React runs
    /// outside that select, and drains bounded native and Iroh queues.
    pub async fn react(&mut self, target: &mut impl RtcSignalTarget) -> Result<()> {
        self.check_current_route()?;
        ensure!(!target.signal_failed(), "native RTC signaling stopped");
        for _ in 0..16 {
            match self.incoming.try_recv() {
                Ok(Inbound::Signal(data)) => {
                    if let RouteHold::Managed { generation, loopback_only, .. } = &self.route {
                        require_managed_signal(generation, &data, *loopback_only)?;
                    }
                    target.signal(&data)?;
                }
                Ok(Inbound::Closed) | Err(mpsc::error::TryRecvError::Disconnected) => {
                    return Err(anyhow!("paired RTC signaling ended"));
                }
                Err(mpsc::error::TryRecvError::Empty) => break,
            }
        }
        for _ in 0..16 {
            match target.event() {
                Some(DirectEvent::Signal(data)) => {
                    match &mut self.route {
                        RouteHold::HostOnly { translation, .. } => {
                            for only_local in translation.outgoing(&data)? {
                                self.writer.send(&only_local).await?;
                            }
                        }
                        RouteHold::Managed { generation, loopback_only, .. } => {
                            require_managed_signal(generation, &data, *loopback_only)?;
                            self.writer.send(&data).await?;
                        }
                    }
                }
                Some(DirectEvent::Error(_)) => return Err(anyhow!("native RTC reported a terminal error")),
                Some(DirectEvent::Net(sample)) => {
                    self.latest_net = Some(sample);
                    self.latest_net_at = Some(Instant::now());
                }
                Some(DirectEvent::Status(_)) => (),
                None => break,
            }
        }
        ensure!(!target.signal_failed(), "native RTC signaling stopped");
        Ok(())
    }

    pub fn revoke(&mut self) {
        self.scope.revoke();
        self.connection.close(0u8.into(), b"rtc lease ended");
        self.reader.abort();
    }
}

impl Drop for RtcTransport {
    fn drop(&mut self) { self.revoke(); }
}

// The original SDK checks SDP, ufrag, candidate policy and cryptographic
// readiness. This tiny envelope gate merely prevents legacy translation or
// accidental emission of provisioner config in the paired signaling lane.
fn require_managed_signal(generation: &str, raw: &[u8], loopback_only: bool) -> Result<()> {
    let value: serde_json::Value = serde_json::from_slice(raw)
        .map_err(|_| anyhow!("invalid managed RTC signal"))?;
    let object = value.as_object().ok_or_else(|| anyhow!("invalid managed RTC signal"))?;
    ensure!(value.get("session_id").and_then(serde_json::Value::as_str) == Some(generation),
        "managed RTC signal belongs to another generation");
    let text = |key| value.get(key).and_then(serde_json::Value::as_str).is_some_and(|s| !s.is_empty());
    let valid = match value.get("type").and_then(serde_json::Value::as_str) {
        Some("offer" | "answer") => object.len() == 3 && text("sdp"),
        Some("candidate") => object.len() == 4 && text("ufrag") &&
            (text("candidate") || value.get("end_of_candidates").and_then(serde_json::Value::as_bool) == Some(true)),
        _ => false,
    };
    ensure!(valid, "invalid managed RTC signal envelope");
    if loopback_only {
        if let Some(sdp) = value.get("sdp").and_then(serde_json::Value::as_str) {
            for line in sdp.lines().map(str::trim) {
                if line.starts_with("a=candidate:") {
                    require_loopback_relay_candidate(line)?;
                } else if line.starts_with("c=") {
                    let parts: Vec<_> = line.split_ascii_whitespace().collect();
                    ensure!(parts.len() == 3 && parts[1] == "IP4" &&
                        matches!(parts[2], "127.0.0.1" | "0.0.0.0"), "nonlocal ICE SDP default address");
                } else if line.starts_with("a=remote-candidates:") {
                    return Err(anyhow!("unexpected ICE candidate redirection"));
                } else if line.starts_with("a=rtcp:") {
                    let parts: Vec<_> = line.split_ascii_whitespace().collect();
                    ensure!(parts.len() == 1 || (parts.len() == 4 && parts[2] == "IP4"
                        && parts[3] == "127.0.0.1"), "nonlocal ICE RTCP address");
                }
            }
        }
        if let Some(candidate) = value.get("candidate").and_then(serde_json::Value::as_str) {
            require_loopback_relay_candidate(candidate)?;
        }
    }
    Ok(())
}

fn require_loopback_relay_candidate(candidate: &str) -> Result<()> {
    // Related address fields are diagnostic: only the advertised transport
    // destination on a genuine relay may receive packets in this fixture.
    let parts: Vec<_> = candidate.split_ascii_whitespace().collect();
    ensure!(parts.len() >= 8 && parts[0].starts_with("a=candidate:")
        && parts[2].eq_ignore_ascii_case("udp") && parts[4] == "127.0.0.1"
        && parts[5].parse::<u16>().is_ok_and(|n| n != 0)
        && parts[6] == "typ" && parts[7] == "relay", "nonlocal or nonrelay ICE candidate");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn managed_external_envelope_never_forwards_provisioner_material_or_old_generations() {
        use serde_json::json;
        let bind = "abc123";
        let valid = |j: serde_json::Value| require_managed_signal(bind, &serde_json::to_vec(&j).unwrap(), false);
        assert!(valid(json!({"session_id":bind,"type":"offer","sdp":"v=0"})).is_ok());
        assert!(valid(json!({"session_id":bind,"type":"candidate","ufrag":"abcd","candidate":"a=candidate:test"})).is_ok());
        assert!(valid(json!({"session_id":bind,"type":"candidate","ufrag":"abcd","end_of_candidates":true})).is_ok());
        assert!(valid(json!({"session_id":"old","type":"answer","sdp":"v=0"})).is_err());
        assert!(valid(json!({"session_id":bind,"type":"offer","sdp":"v=0","ice_config_json":"private"})).is_err());
        assert!(valid(json!({"session_id":bind,"type":"candidate","ufrag":"abcd","end_of_candidates":false})).is_err());
        assert!(valid(json!({"session_id":bind,"type":"new_candidate","ufrag":"abcd","sdp":"legacy"})).is_err());
    }

    #[test]
    fn local_managed_fixture_cannot_signal_direct_or_outside_targets() {
        use serde_json::json;
        let candidate = |line| serde_json::to_vec(&json!({
            "session_id":"g","type":"candidate","ufrag":"a","candidate":line
        })).unwrap();
        let sdp = |line| serde_json::to_vec(&json!({"session_id":"g","type":"offer","sdp":line})).unwrap();
        assert!(require_managed_signal("g",&candidate("a=candidate:1 1 UDP 12 127.0.0.1 5000 typ relay"),true).is_ok());
        assert!(require_managed_signal("g",&candidate("a=candidate:1 1 UDP 12 127.0.0.1 5000 typ host"),true).is_err());
        assert!(require_managed_signal("g",&candidate("a=candidate:1 1 UDP 12 192.0.2.1 5000 typ relay"),true).is_err());
        assert!(require_managed_signal("g",&sdp("v=0\r\nc=IN IP4 0.0.0.0\r\n"),true).is_ok());
        assert!(require_managed_signal("g",&sdp("v=0\r\nc=IN IP4 192.0.2.1\r\n"),true).is_err());
        assert!(require_managed_signal("g",&sdp("a=remote-candidates:1 192.0.2.1 5000\r\n"),true).is_err());
    }

    #[test]
    fn only_same_approved_address_family_is_eligible_for_host_only() {
        let chosen = |local: &str, peer: &str| validate_pair(local.parse().unwrap(), peer.parse().unwrap());
        assert!(chosen("192.168.31.1", "192.168.31.2").is_some());
        assert!(chosen("fd12::1", "fd12::2").is_some());
        assert!(chosen("169.254.1.1", "169.254.1.2").is_some());
        assert!(chosen("127.0.0.1", "127.0.0.2").is_none());
        assert!(chosen("192.168.1.1", "23.21.4.5").is_none());
        assert!(chosen("192.168.1.1", "fd12::2").is_none());
        assert!(chosen("192.168.1.1", "169.254.1.1").is_none());
        assert!(chosen("fe80::1", "fe80::2").is_none());
    }
}
