//! Adapts only the pinned SDK's own outgoing callbacks to its Direct receiver.
//! MiniRTC's shared IceTransport emits managed-server envelopes even inside
//! InitDirect. ReceiveDirect deliberately accepts an authenticated generation,
//! rejects message-supplied identities, and uses a different candidate shape.
//! Incoming peer signaling NEVER passes through this adapter.
use anyhow::{ensure, anyhow, Result};
use serde_json::{json, Value};
use std::collections::VecDeque;

const MAX_SIGNAL: usize = 256 * 1024;
const MAX_SDP: usize = 128 * 1024;
const MAX_PENDING: usize = 128;

pub(crate) struct LocalSdkSignal {
    local: String,
    remote: String,
    generation: String,
    description_ufrag: Option<String>,
    pending: VecDeque<(String, Option<String>)>,
    end_seen: bool,
}

impl LocalSdkSignal {
    pub(crate) fn new(local: String, remote: String, generation: String) -> Self {
        Self { local, remote, generation, description_ufrag: None, pending: VecDeque::new(), end_seen: false }
    }

    pub(crate) fn outgoing(&mut self, raw: &[u8]) -> Result<Vec<Vec<u8>>> {
        ensure!((1..=MAX_SIGNAL).contains(&raw.len()), "invalid native signal size");
        let value: Value = serde_json::from_slice(raw).map_err(|_| anyhow!("invalid native signal envelope"))?;
        let envelope = value.as_object().ok_or_else(|| anyhow!("invalid native signal object"))?;
        let field = |key: &str| envelope.get(key).and_then(Value::as_str);
        ensure!(
            field("transmission_id") == Some(self.generation.as_str())
            && field("user_id") == Some(self.local.as_str())
            && field("remote_user_id") == Some(self.remote.as_str()),
            "native signal does not belong to this adapter"
        );
        let sdp = field("sdp").ok_or_else(|| anyhow!("native signal body missing"))?;
        match field("type") {
            Some(kind @ ("offer" | "answer")) => {
                ensure!(envelope.len() == 5 && self.description_ufrag.is_none()
                    && (1..=MAX_SDP).contains(&sdp.len()), "invalid local description");
                let ufrag = sdp_ufrag(sdp)?;
                // The SDP is never parsed/re-serialized for transmission.
                // Preserve the exact verified original. In particular, do
                // not make up a fingerprint or any local/remote ICE address.
                let mut result = vec![serde_json::to_vec(&json!({
                    "type":kind, "session_id":self.generation, "sdp":sdp
                }))?];
                while let Some((candidate, claimed)) = self.pending.pop_front() {
                    result.push(make_candidate(&self.generation, ufrag, &candidate, claimed.as_deref())?);
                }
                self.description_ufrag = Some(ufrag.to_owned());
                Ok(result)
            }
            Some("new_candidate") => {
                ensure!(envelope.len() == 6 && !self.end_seen && (1..=2048).contains(&sdp.len()),
                    "invalid local ICE callback");
                let claimed = field("ufrag").ok_or_else(|| anyhow!("local ICE credential missing"))?;
                ensure!(claimed.is_empty() || valid_ufrag(claimed), "invalid local ICE credential");
                self.end_seen = end_marker(sdp);
                let Some(ufrag) = self.description_ufrag.as_deref() else {
                    // The original SDK can dispatch a native candidate prior
                    // to its SDP on another worker. Direct v1 answerers need
                    // the description first; preserve original candidate order.
                    ensure!(self.pending.len() < MAX_PENDING, "local ICE queue exceeds budget");
                    self.pending.push_back((sdp.to_owned(), (!claimed.is_empty()).then(|| claimed.to_owned())));
                    return Ok(Vec::new());
                };
                Ok(vec![make_candidate(&self.generation, ufrag, sdp,
                    (!claimed.is_empty()).then_some(claimed))?])
            }
            _ => Err(anyhow!("unexpected native signal kind")),
        }
    }
}

fn end_marker(sdp: &str) -> bool {
    matches!(sdp, "a=end-of-candidates" | "a=end-of-candidates\r\n")
}

fn valid_ufrag(value: &str) -> bool {
    !value.is_empty() && value.len() <= 256 && value.bytes().all(|byte|
        byte.is_ascii_graphic()
    )
}

fn sdp_ufrag(sdp: &str) -> Result<&str> {
    let mut found = None;
    for line in sdp.lines() {
        if let Some(value) = line.strip_prefix("a=ice-ufrag:") {
            ensure!(valid_ufrag(value) && found.is_none_or(|other| other == value), "invalid local SDP ICE generation");
            found = Some(value);
        }
    }
    found.ok_or_else(|| anyhow!("local SDP has no ICE generation"))
}

fn make_candidate(session: &str, ufrag: &str, candidate: &str, claimed: Option<&str>) -> Result<Vec<u8>> {
    ensure!(claimed.is_none_or(|claimed| claimed == ufrag), "local ICE generation changed");
    let value = if end_marker(candidate) {
        json!({"type":"candidate", "session_id":session, "ufrag":ufrag, "end_of_candidates":true})
    } else {
        ensure!(candidate.starts_with("a=candidate:") || candidate.starts_with("candidate:"),
            "invalid local ICE candidate record");
        json!({"type":"candidate", "session_id":session, "ufrag":ufrag, "candidate":candidate})
    };
    Ok(serde_json::to_vec(&value)?)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn format() -> LocalSdkSignal { LocalSdkSignal::new("local".into(), "peer".into(), "g".into()) }
    fn offer(sdp: &str) -> Vec<u8> {
        serde_json::to_vec(&json!({"type":"offer", "transmission_id":"g", "user_id":"local",
            "remote_user_id":"peer", "sdp":sdp})).unwrap()
    }
    fn candidate(sdp: &str, ufrag: &str) -> Vec<u8> {
        serde_json::to_vec(&json!({"type":"new_candidate", "transmission_id":"g", "user_id":"local",
            "remote_user_id":"peer", "sdp":sdp,"ufrag":ufrag})).unwrap()
    }
    #[test]
    fn preserves_original_sdp_and_orders_local_sdk_callbacks() {
        let mut t = format();
        let body = "v=0\r\na=ice-ufrag:test\r\na=fingerprint:sha-256 proof\r\n";
        let c = "a=candidate:1 1 UDP 10 192.168.1.2 12345 typ host\r\n";
        assert!(t.outgoing(&candidate(c, "")).unwrap().is_empty());
        assert!(t.outgoing(&candidate("a=end-of-candidates\r\n", "test")).unwrap().is_empty());
        let records = t.outgoing(&offer(body)).unwrap();
        let out: Vec<Value> = records.iter().map(|bytes| serde_json::from_slice(bytes).unwrap()).collect();
        assert_eq!(out[0], json!({"type":"offer","session_id":"g","sdp":body}));
        assert_eq!(out[1], json!({"type":"candidate","session_id":"g","ufrag":"test","candidate": c}));
        assert_eq!(out[2], json!({"type":"candidate","session_id":"g","ufrag":"test","end_of_candidates":true}));
        assert!(t.outgoing(&candidate(c,"test")).is_err());
    }
    #[test]
    fn rejects_other_scope_and_mixed_ice_credentials() {
        let mut t = format();
        let body = "v=0\r\na=ice-ufrag:test\r\n";
        let other = offer(body);
        let mut other: Value = serde_json::from_slice(&other).unwrap();
        other["transmission_id"] = json!("other");
        assert!(t.outgoing(&serde_json::to_vec(&other).unwrap()).is_err());
        assert!(t.outgoing(&candidate("a=end-of-candidates\r\n","other")).unwrap().is_empty());
        assert!(t.outgoing(&offer(body)).is_err());
    }
}
