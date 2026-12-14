//! Internal, same-lease admission for the managed MiniRTC adapter.
//!
//! No network API, address override, credentials provider, or UI. The existing
//! paired media owner binds the grant. A verified configured provisioning
//! source supplies a fresh opaque ICE v1 snapshot. The pinned native SDK owns
//! the full RFC endpoint parser, nominated routes, and ICE/DTLS processing.
use crate::{iroh::EndpointId, minirtc_session::ManagedTurnMode, native_media_wire::MediaId};
use serde_json::Value;

pub(crate) const MAX_SNAPSHOT: usize = 64 * 1024;
const MARGIN_SECONDS: i64 = 5;
const MAX_SERVER_ROWS: usize = 16;
const MAX_URLS: usize = 32;

/// Only the existing authenticated media opening can construct this value.
/// A broker must also retain its Core lease check at actual SDK startup.
#[derive(Clone, PartialEq, Eq)]
pub struct ManagedMediaBinding {
    local: EndpointId,
    peer: EndpointId,
    session: MediaId,
    generation: MediaId,
    connection: usize,
}

impl ManagedMediaBinding {
    pub(crate) fn identities(&self) -> (String, String, String) {
        (self.local.to_string(), self.peer.to_string(), self.generation.as_str().to_owned())
    }

    pub(crate) fn matches_connection(&self, connection: &crate::iroh::endpoint::Connection) -> bool {
        connection.alpn() == crate::native_media_wire::MEDIA_ALPN
            && connection.close_reason().is_none()
            && connection.remote_id() == self.peer
            && connection.stable_id() == self.connection
    }

    pub(crate) fn new(
        local: EndpointId, peer: EndpointId, session: MediaId, generation: MediaId, connection: usize,
    ) -> Option<Self> {
        (local != peer).then_some(Self { local, peer, session, generation, connection })
    }
}

/// No Debug or serde export: the snapshot can contain temporary network
/// credentials. Never put it in UI, lifecycle diagnostics, or persistent files.
pub struct ManagedIceSnapshot {
    grant: ManagedMediaBinding,
    expires_unix_s: i64,
    loopback_only: bool,
    private_wire: Vec<u8>,
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ManagedIceError {
    Malformed,
    Expired,
    WrongGrant,
    UnsupportedSdk,
}

impl ManagedIceSnapshot {
    /// # Safety
    /// This must have been received from the verified host-approved signaling
    /// provisioner for exactly this grant. It must not be built from an
    /// arbitrary ICE message from a peer or WebView. The authority itself
    /// belongs to the caller's actual Iroh peer and live Core grant.
    pub unsafe fn from_verified_provisioner(
        grant: ManagedMediaBinding, opaque_ice: &[u8], now_unix_s: i64,
    ) -> Result<Self, ManagedIceError> {
        let (expires_unix_s, loopback_only) = validate_wire(opaque_ice, now_unix_s)?;
        Ok(Self { grant, expires_unix_s, loopback_only, private_wire: opaque_ice.to_vec() })
    }

    /// Prepare exactly one startup. No legacy or HostOnly fallback.
    pub fn prepare(
        mut self, current: &ManagedMediaBinding, now_unix_s: i64, verified_managed_sdk_present: bool,
    ) -> Result<ManagedIceStartup, ManagedIceError> {
        if self.grant != *current {
            return Err(ManagedIceError::WrongGrant);
        }
        if !fresh(self.expires_unix_s, now_unix_s) {
            return Err(ManagedIceError::Expired);
        }
        if !verified_managed_sdk_present {
            return Err(ManagedIceError::UnsupportedSdk);
        }
        Ok(ManagedIceStartup { grant: self.grant.clone(), expires_unix_s: self.expires_unix_s,
            loopback_only: self.loopback_only, private_wire: std::mem::take(&mut self.private_wire) })
    }
}

impl Drop for ManagedIceSnapshot {
    fn drop(&mut self) { self.private_wire.fill(0); }
}

/// Locally configured desktop provisioner. Not a discovery mechanism: no
/// default servers, no network access, no credentials read from other apps.
/// The paired broker issues a snapshot only for its authoritative Core grant.
pub struct HostManagedIce {
    private_wire: Vec<u8>,
    turn: ManagedTurnMode,
}

impl HostManagedIce {
    /// # Safety
    /// This is an explicit deployment setting in the host process, not content
    /// controlled by a peer, downloaded URL, model provider, or UI parameter.
    pub unsafe fn from_deployment_config(raw: &[u8], now: i64) -> Result<Self, ManagedIceError> {
        if !(1..=MAX_SNAPSHOT + 256).contains(&raw.len()) {
            return Err(ManagedIceError::Malformed);
        }
        let envelope: Value = serde_json::from_slice(raw).map_err(|_| ManagedIceError::Malformed)?;
        let object = envelope.as_object().ok_or(ManagedIceError::Malformed)?;
        if object.len() != 2 {
            return Err(ManagedIceError::Malformed);
        }
        let turn = match envelope.get("turn_mode").and_then(Value::as_str) {
            Some("disabled") => ManagedTurnMode::Disabled,
            Some("auto") => ManagedTurnMode::Auto,
            Some("udp") => ManagedTurnMode::UdpOnly,
            Some("tcp") => ManagedTurnMode::TcpOnly,
            _ => return Err(ManagedIceError::Malformed),
        };
        let wire = serde_json::to_vec(envelope.get("ice").ok_or(ManagedIceError::Malformed)?)
            .map_err(|_| ManagedIceError::Malformed)?;
        let (_, loopback_only) = validate_wire(&wire, now)?;
        if loopback_only && turn != ManagedTurnMode::UdpOnly {
            return Err(ManagedIceError::Malformed);
        }
        Ok(Self { private_wire: wire, turn })
    }

    pub(crate) fn issue<'a>(
        &'a self, grant: ManagedMediaBinding, now: i64,
    ) -> Result<(ManagedIceSnapshot, ManagedTurnMode, &'a [u8]), ManagedIceError> {
        let snapshot = unsafe { ManagedIceSnapshot::from_verified_provisioner(grant, &self.private_wire, now) }?;
        Ok((snapshot, self.turn, &self.private_wire))
    }
}

impl Drop for HostManagedIce {
    fn drop(&mut self) { self.private_wire.fill(0); }
}

pub fn current_unix_s() -> Result<i64, ManagedIceError> {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .ok().and_then(|v| v.as_secs().try_into().ok()).ok_or(ManagedIceError::Expired)
}

fn validate_wire(opaque_ice: &[u8], now_unix_s: i64) -> Result<(i64, bool), ManagedIceError> {
        // A small envelope check here binds validity and size. Detailed URL,
        // protocol, TURN policy and duplicate validation stay in the original
        // SDK's ParseIceServerConfiguration rather than a second parser.
        if !(1..=MAX_SNAPSHOT).contains(&opaque_ice.len()) {
            return Err(ManagedIceError::Malformed);
        }
        let raw: Value = serde_json::from_slice(opaque_ice).map_err(|_| ManagedIceError::Malformed)?;
        if raw.get("version").and_then(Value::as_i64) != Some(1) {
            return Err(ManagedIceError::Malformed);
        }
        let id = raw.get("id").and_then(Value::as_str).ok_or(ManagedIceError::Malformed)?;
        if id.is_empty() || id.len() > 64 || !id.bytes().all(|ch| ch.is_ascii_hexdigit() || ch == b'-') {
            return Err(ManagedIceError::Malformed);
        }
        let servers = raw.get("servers").and_then(Value::as_array).ok_or(ManagedIceError::Malformed)?;
        if servers.is_empty() || servers.len() > MAX_SERVER_ROWS {
            return Err(ManagedIceError::Malformed);
        }
        let mut expire = raw.get("expires_at").and_then(Value::as_i64).ok_or(ManagedIceError::Malformed)?;
        let mut count = 0;
        let mut saw_loopback = false;
        let mut all_loopback_forced_udp = true;
        for item in servers {
            let raw_urls = item.get("urls").ok_or(ManagedIceError::Malformed)?;
            let values: Vec<&str> = if let Some(url) = raw_urls.as_str() {
                vec![url]
            } else {
                let items = raw_urls.as_array().ok_or(ManagedIceError::Malformed)?;
                if items.len() > MAX_URLS {
                    return Err(ManagedIceError::Malformed);
                }
                items.iter().map(|item| item.as_str().ok_or(ManagedIceError::Malformed))
                    .collect::<Result<_, _>>()?
            };
            if values.is_empty() { return Err(ManagedIceError::Malformed); }
            count += values.len();
            for url in &values {
                let fixture_host = url.split_once(':').map(|(_, tail)| tail)
                    .is_some_and(|tail| tail.starts_with("127.") || tail.starts_with("[::1]"));
                saw_loopback |= fixture_host;
                all_loopback_forced_udp &= url.strip_prefix("turn:127.0.0.1:")
                    .and_then(|tail| tail.strip_suffix("?transport=udp"))
                    .and_then(|port| port.parse::<u16>().ok()).is_some_and(|port| port != 0);
            }
            if count > MAX_URLS { return Err(ManagedIceError::Malformed); }
            // Prefix recognition is only to enforce TURN-secrets lifetime,
            // not to normalize an address, choose a relay, or parse candidates.
            if values.iter().any(|row| row.starts_with("turn:")) {
                let turn_expiry = item.get("expires_at").and_then(Value::as_i64)
                    .ok_or(ManagedIceError::Malformed)?;
                for key in ["username", "credential"] {
                    let secret = item.get(key).and_then(Value::as_str).ok_or(ManagedIceError::Malformed)?;
                    if secret.is_empty() || secret.len() > 512 || secret.as_bytes().contains(&0) {
                        return Err(ManagedIceError::Malformed);
                    }
                }
                expire = expire.min(turn_expiry);
            }
            if values.iter().any(|url| !url.starts_with("stun:") && !url.starts_with("turn:")) {
                return Err(ManagedIceError::Malformed);
            }
        }
        if !fresh(expire, now_unix_s) {
            return Err(ManagedIceError::Expired);
        }
        // A private controlled loopback deployment cannot be mixed with
        // external servers, STUN or a wildcard listener.
        if saw_loopback && !all_loopback_forced_udp { return Err(ManagedIceError::Malformed); }
        Ok((expire, saw_loopback))
}

/// Single-use bootstrap data for the verified native FFI owner, not an
/// externally observable start of signaling, a TURN allocation, or a route.
pub struct ManagedIceStartup {
    grant: ManagedMediaBinding,
    expires_unix_s: i64,
    loopback_only: bool,
    private_wire: Vec<u8>,
}

impl ManagedIceStartup {
    pub(crate) fn loopback_only(&self) -> bool { self.loopback_only }

    pub(crate) fn authorizes(&self, binding: &ManagedMediaBinding, now: i64) -> bool {
        &self.grant == binding && fresh(self.expires_unix_s, now)
    }

    /// Consume in the managed SDK adapter only. Do not log or persist.
    pub fn launch_with<T>(mut self, invoke_verified_adapter: impl FnOnce(&[u8]) -> T) -> T {
        let result = invoke_verified_adapter(&self.private_wire);
        // Short lifetime best-effort wipe; never cache across Core generations.
        self.private_wire.fill(0);
        result
    }
}

impl Drop for ManagedIceStartup {
    fn drop(&mut self) { self.private_wire.fill(0); }
}

/// Safe report from a matching local SDK generation; not Iroh route
/// telemetry or TURN preferences. Works before final native UI presentation,
/// and never opens input or declares a usable remote view.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum ObservedSecureMediaPath {
    PeerToPeer,
    Relayed,
}

pub fn observed_secure_video(
    snapshot_for: &ManagedMediaBinding, live: &ManagedMediaBinding,
    sample: crate::minirtc_session::DirectNet,
) -> Option<ObservedSecureMediaPath> {
    if snapshot_for != live || sample.srtp != 1
        || (sample.sent_packets == 0 && sample.received_packets == 0) {
        return None;
    }
    match sample.traversal {
        0 => Some(ObservedSecureMediaPath::PeerToPeer),
        1 => Some(ObservedSecureMediaPath::Relayed),
        _ => None,
    }
}

fn fresh(expire: i64, now: i64) -> bool {
    now > 0 && now.checked_add(MARGIN_SECONDS).is_some_and(|floor| expire > floor)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::iroh::SecretKey;

    fn lease(connection: usize) -> ManagedMediaBinding {
        let local: SecretKey = [3u8; 32].into();
        let remote: SecretKey = [4u8; 32].into();
        ManagedMediaBinding::new(
            local.public(), remote.public(),
            MediaId::parse("1111111111111111111111").unwrap(),
            MediaId::parse("2222222222222222222222").unwrap(), connection,
        ).unwrap()
    }

    fn sample(exp: u64, relay_exp: u64) -> Vec<u8> {
        serde_json::to_vec(&serde_json::json!({
            "version":1, "id":"abba-1", "expires_at":exp, "servers":[
                {"urls":"stun:local-example.invalid:3478"},
                {"urls":["turn:local-example.invalid:3478?transport=udp"],"username":"not-live",
                    "credential":"fixture-only","expires_at":relay_exp}
            ]
        })).unwrap()
    }

    #[test]
    fn only_exact_live_generation_and_verified_sdk_receive_opaque_bytes() {
        let first = lease(7);
        let next = lease(8);
        let raw = sample(100, 90);
        let prepare = |binding: &ManagedMediaBinding, now, abi| unsafe {
            ManagedIceSnapshot::from_verified_provisioner(first.clone(), &raw, 50)
        }.unwrap().prepare(binding, now, abi);
        assert_eq!(prepare(&next, 60, true).err(), Some(ManagedIceError::WrongGrant));
        assert_eq!(prepare(&first, 60, false).err(), Some(ManagedIceError::UnsupportedSdk));
        assert_eq!(prepare(&first, 85, true).err(), Some(ManagedIceError::Expired));
        prepare(&first, 84, true).unwrap().launch_with(|bytes| assert_eq!(bytes, &raw));
    }

    #[test]
    fn relay_requires_nominated_sdk_route_authenticated_generation_srtp_and_video() {
        let active = lease(51);
        let stale = lease(52);
        let mut stats = crate::minirtc_session::DirectNet {
            traversal: 1, srtp: 0, sent_bps: 0, received_bps: 0,
            sent_packets: 0, received_packets: 0, rtt_ms: -1.0, loss_fraction: -1.0,
        };
        assert_eq!(observed_secure_video(&active, &active, stats), None);
        stats.srtp = 1;
        assert_eq!(observed_secure_video(&active, &active, stats), None);
        stats.received_packets = 7;
        assert_eq!(observed_secure_video(&stale, &active, stats), None);
        assert_eq!(observed_secure_video(&active, &active, stats), Some(ObservedSecureMediaPath::Relayed));
        stats.traversal = 0;
        assert_eq!(observed_secure_video(&active, &active, stats), Some(ObservedSecureMediaPath::PeerToPeer));
        stats.traversal = 2;
        assert_eq!(observed_secure_video(&active, &active, stats), None);
    }

    #[test]
    fn expiry_margin_and_long_or_incomplete_inputs_fail_closed() {
        assert!(!fresh(i64::MAX, i64::MAX - 3));
        let now = 50;
        let rejected = |input: &[u8]| unsafe {
            ManagedIceSnapshot::from_verified_provisioner(lease(1), input, now)
        };
        assert_eq!(rejected(&sample(80, 55)).err(), Some(ManagedIceError::Expired));
        assert_eq!(rejected(&[b' '; MAX_SNAPSHOT + 1]).err(), Some(ManagedIceError::Malformed));
        assert_eq!(rejected(br#"{"version":1,"id":"00","expires_at":100,"servers":[{"urls":"turn:example.invalid"}]}"#).err(),
            Some(ManagedIceError::Malformed));
    }
}
