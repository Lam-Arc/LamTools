use std::time::Duration;
use serde_json::json;
use sunday_p2p::Client;

/// Keep the common direct-route budget. For slow relays allow two sampled
/// round trips plus a second of server/queue time, bounded to 15 seconds.
/// This is only ordinary Core readiness, never an input-permission lease.
pub(super) fn core_probe_budget(rtt_ms: u64) -> Duration {
    Duration::from_millis(rtt_ms.saturating_mul(2).saturating_add(1_000).clamp(5_000, 15_000))
}

/// A foreground ping measures the Core, not the health of the authenticated
/// QUIC connection. The command using this helper owns the status publication.
pub(super) async fn probe_core(client: &Client, budget: Duration) -> bool {
    // A deadline or Core-level error is not evidence of transport loss.
    // Client's reader, heartbeat and frame-write logic already terminate
    // actually failed links. Do not turn a slow business RPC into a local close.
    client.call_with_timeout("ping", json!({}), budget).await.is_ok()
}

/// A queued ordinary dial may arrive after an earlier status snapshot was
/// taken. Reuse only the same actually selected, live, locally trusted peer.
pub(super) fn reusable_ambient_client(
    client: &Client, expected_peer: &str, selected_epoch: Option<u64>,
    current_epoch: u64, trusted: bool,
) -> bool {
    trusted && current_epoch != 0 && selected_epoch == Some(current_epoch) &&
        !expected_peer.is_empty() && client.is_alive() &&
        client.peer == expected_peer && client.authenticated_peer() == expected_peer
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{net::Ipv4Addr, sync::Arc};
    use anyhow::{Context, Result};
    use sunday_p2p::{ALPN, ServerLink, TrustStore, iroh, pair};
    use iroh::{Endpoint, EndpointAddr};
    use iroh::endpoint::presets;
    use tokio::sync::Mutex;

    #[test]
    fn ordinary_probe_budget_covers_the_observed_relay_without_unbounded_waits() {
        assert_eq!(core_probe_budget(0), Duration::from_secs(5));
        assert_eq!(core_probe_budget(719), Duration::from_secs(5));
        assert_eq!(core_probe_budget(2054), Duration::from_millis(5108));
        assert_eq!(core_probe_budget(3635), Duration::from_millis(8270));
        assert_eq!(core_probe_budget(u64::MAX), Duration::from_secs(15));
    }

    #[tokio::test(flavor = "multi_thread", worker_threads = 2)]
    async fn late_foreground_probe_keeps_the_authenticated_client() -> Result<()> {
        tokio::time::timeout(Duration::from_secs(8), async {
            let local = || Endpoint::builder(presets::Minimal)
                .relay_mode(iroh::RelayMode::Disabled)
                .clear_ip_transports().bind_addr((Ipv4Addr::LOCALHOST, 0));
            let host = local()?.alpns(vec![ALPN.to_vec()]).bind().await?;
            let phone = local()?.bind().await?;
            let addr = EndpointAddr::new(host.id()).with_ip_addr(host.bound_sockets()[0]);
            let ticket = sunday_p2p::encode_ticket(&addr)?;
            let mut trust = TrustStore::default();
            trust.trust(&phone.id().to_string(), "test phone");
            let server = tokio::spawn(async move {
                let client = ServerLink::accept(&host, Arc::new(Mutex::new(trust)),
                    Arc::new(Mutex::new(pair::PairingGrants::default())), "test host")
                    .await?.context("test listener closed")?;
                client.serve(|method, _| async move {
                    if method == "ping" {
                        // Delay Core only. The QUIC stream remains healthy.
                        tokio::time::sleep(Duration::from_millis(250)).await;
                    }
                    Ok(json!({"ok": true}))
                }).await
            });
            let client = Client::dial(&phone, &ticket, "test phone").await?;
            let peer = client.peer.clone();
            assert!(reusable_ambient_client(&client, &peer, Some(1), 1, true));
            assert!(!reusable_ambient_client(&client, &peer, Some(1), 2, true));
            assert!(!reusable_ambient_client(&client, &peer, Some(1), 1, false));
            assert!(!reusable_ambient_client(&client, "different-peer", Some(1), 1, true));
            assert!(!probe_core(&client, Duration::from_millis(80)).await);
            assert!(client.is_alive(), "a slow Core reply must not explicitly close its authenticated tunnel");
            assert!(client.call_with_timeout("settings.get", json!({}), Duration::from_secs(2))
                .await?["ok"].as_bool().unwrap());
            assert!(probe_core(&client, Duration::from_secs(2)).await);
            assert!(client.is_alive());
            assert!(reusable_ambient_client(&client, &peer, Some(1), 1, true));
            client.close();
            assert!(!reusable_ambient_client(&client, &peer, Some(1), 1, true));
            server.await??;
            Ok(())
        }).await?
    }
}
