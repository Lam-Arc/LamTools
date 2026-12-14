use rustls::crypto::{ring, CryptoProvider};

pub(crate) fn install_ring_if_unset() {
    // Keep an already selected process default. A concurrent successful install is fine.
    if CryptoProvider::get_default().is_none() {
        let _ = ring::default_provider().install_default();
    }
}
