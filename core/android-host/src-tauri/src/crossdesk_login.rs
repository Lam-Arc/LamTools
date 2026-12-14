use super::{SecretKey, UNAVAILABLE};
use std::path::Path;
pub(super) struct SigningScope {
    pub(super) actor: SecretKey,
    pub(super) controller: String,
    pub(super) public: String,
}

pub(super) fn is_hex(s: &str, n: usize) -> bool {
    s.len() == n
        && s.bytes()
            .all(|x| x.is_ascii_digit() || (b'a'..=b'f').contains(&x))
}
pub(super) fn valid_id(s: &str) -> bool {
    (1..=61).contains(&s.len())
        && s.bytes()
            .all(|x| x.is_ascii_alphanumeric() || x == b'-' || x == b'_')
}
pub(super) fn encoded_public(actor: &SecretKey) -> String {
    actor
        .public()
        .as_bytes()
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect()
}

// Independent random Ed25519 key, not the device's Iroh identity or the original
// C++ trust seed. Android supplies its backup-excluded app directory.
#[path = "crossdesk_signing_store.rs"]
mod signing_store;

pub(super) fn load_signer(base: &Path) -> Result<SecretKey, &'static str> {
    signing_store::read_or_publish(base, || SecretKey::generate().to_bytes())
        .map(|seed| SecretKey::from_bytes(&seed))
        .map_err(|_| UNAVAILABLE)
}

pub(super) fn proper_login(bytes: &[u8], scope: &SigningScope) -> bool {
    if bytes.len() > 1024 {
        return false;
    }
    let Ok(parts) = serde_json::from_slice::<[String; 4]>(bytes) else {
        return false;
    };
    parts[0] == "crossdesk.device-login.v1"
        && parts[1] == format!("C-{}", scope.controller)
        && parts[2] == scope.public
        && is_hex(&parts[3], 64)
        && serde_json::to_vec(&parts).ok().as_deref() == Some(bytes)
}
