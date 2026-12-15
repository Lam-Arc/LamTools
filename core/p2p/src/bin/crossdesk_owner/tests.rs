use super::*;
#[test]
fn profile_port_and_realm_are_explicit_same_core_config_or_fail_closed() {
    assert_eq!(
        local_endpoint(br#"{"realm":"localhost","port":4853}"#).unwrap(),
        ("localhost".into(), 4853)
    );
    for raw in [
        br#"{}"#.as_slice(),
        br#"{"realm":"localhost","port":"4853"}"#,
        br#"{"realm":"localhost","port":0}"#,
        br#"{"realm":"not-in-scope.example","port":4853}"#,
    ] {
        assert!(local_endpoint(raw).is_err());
    }
}
#[test]
fn inbound_service_remains_loopback_while_both_original_clients_use_same_dns() {
    let cfg = br#"{"realm":"localhost","port":4853,"clientEndpoint":{"realm":"desk.example.org","port":443}}"#;
    assert_eq!(local_endpoint(cfg).unwrap(), ("desk.example.org".into(), 443));
    for realm in ["localhost", "127.0.0.1", "https://desk.example.org", "bad..example.org", "-bad.example.org"] {
        let cfg = format!(r#"{{"realm":"localhost","port":4853,"clientEndpoint":{{"realm":"{realm}","port":443}}}}"#);
        assert!(local_endpoint(cfg.as_bytes()).is_err());
    }
}
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
const LEASE: &str = "AAAAAAAAAAAAAAAAAAAAAA";
fn key(c: char) -> String {
    std::iter::repeat_n(c, 64).collect()
}
fn native_row() -> Value {
    json!({"registeredControllerId":"12345678","nativeTrustPublicKey":key('b')})
}
#[derive(Default)]
struct TestHost {
    generation: AtomicU64,
    refuse: AtomicBool,
    proof: AtomicBool,
    one_proof_only: AtomicBool,
    syntax_upper: AtomicBool,
    official_alias: AtomicBool,
    proof_reads: AtomicU64,
    rows: Mutex<Pairs>,
}
impl Native for TestHost {
    fn current(&self) -> Result<HostId> {
        let generation = self.generation.load(Ordering::SeqCst);
        ensure!(generation > 0, "unsigned guest");
        Ok(HostId {
            generation,
            alias: if self.official_alias.load(Ordering::SeqCst) { "123456789" } else { "fixture-host" }.into(),
            login_key: key('d'),
        })
    }
    fn replace(&self, rows: &Pairs) -> Result<()> {
        ensure!(
            rows.is_empty() || !self.refuse.load(Ordering::SeqCst),
            "native declined"
        );
        *self.rows.lock().unwrap() = rows.clone();
        Ok(())
    }
    fn input_granted(&self, host: &HostId, wire: &str, native_key: &str) -> bool {
        let consumed = self.proof_reads.fetch_add(1, Ordering::SeqCst);
        self.proof.load(Ordering::SeqCst) && self.current().as_ref().ok() == Some(host)
            && !(self.one_proof_only.load(Ordering::SeqCst) && consumed != 0)
            && wire == "C-12345678" && native_key == key('b')
    }
    fn password_input_upper_ascii(&self, host:&HostId) -> bool {
        self.syntax_upper.load(Ordering::SeqCst) && self.current().as_ref().ok()==Some(host)
    }

}
struct TestCore {
    ops: Mutex<Vec<Route>>,
    rows: Mutex<Value>,
    fail_snapshot: AtomicBool,
    extra: AtomicBool,
    changed_input_generation: AtomicBool,
}
impl Bridge for TestCore {
    async fn post(&self, r: Route, scope: Option<(&str, &str)>, body: Value) -> Result<Value> {
        assert_eq!(r.private(), scope.is_none());
        if let Some((peer, lease)) = scope {
            assert_eq!(peer, key('a'));
            assert_eq!(lease, LEASE);
        }
        self.ops.lock().unwrap().push(r);
        match r {
            Route::Host => {
                assert!(body==json!({"hostAlias":"fixture-host","hostLoginPublicKey":key('d')}) ||
                        body==json!({"hostAlias":"123456789","hostLoginPublicKey":key('d')}));
                Ok(json!({"accepted":true}))
            }
            Route::Enroll => {
                assert_eq!(body, json!({"loginPublicKey":key('c')}));
                let mut value = json!({"registeredControllerId":"12345678","registeredWssPublicKey":key('c'),
                                    "realm":"localhost","port":4853,"transmissionId":"fixture-host"});
                if self.extra.load(Ordering::SeqCst) {
                    value["unexpected"] = json!(true);
                }
                Ok(value)
            }
            Route::Bind => {
                assert_eq!(body, json!({"nativeTrustPublicKey":key('b')}));
                Ok(
                    json!({"accepted":true,"controllerId":"12345678","nativeTrustPublicKey":key('b')}),
                )
            }
            Route::Pairs => {
                assert_eq!(body, json!({}));
                ensure!(!self.fail_snapshot.load(Ordering::SeqCst), "offline");
                Ok(self.rows.lock().unwrap().clone())
            }
            Route::Bound => {
                assert_eq!(
                    body,
                    json!({"peer":key('a'),"sessionId":LEASE,"controllerId":"12345678","nativeTrustPublicKey":key('b')})
                );
                Ok(json!({"accepted":true}))
            }
            Route::InputScope => {
                assert_eq!(body, json!({}));
                let mut value = json!({"controllerId":"12345678","nativeTrustPublicKey":key('b'),
                                       "generation":"a".repeat(32)});
                if self.changed_input_generation.load(Ordering::SeqCst)
                    && self.ops.lock().unwrap().iter().filter(|op| **op == Route::InputScope).count() % 2 == 0 {
                    value["generation"] = json!("b".repeat(32));
                }
                Ok(value)
            }
            Route::Intent => {
                assert_eq!(body, json!({}));
                Ok(json!({"intentHandle":"e".repeat(32)}))
            }
            Route::Clipboard => {
                assert!(body.get("generation").is_some());
                Ok(if body.get("text").is_some() { json!({"ok":true}) } else { json!({"text":"验证"}) })
            }
            Route::ManagedTarget => {
                assert_eq!(body,json!({}));
                if self.extra.load(Ordering::SeqCst) { anyhow::bail!("revoked synthetic grant"); }
                Ok(json!({"realm":OFFICIAL_SIGNAL_HOST,"port":OFFICIAL_SIGNAL_PORT,"transmissionId":"123456789"}))
            }
            Route::ManagedBind | Route::ManagedPolicy => anyhow::bail!("not a fixture Core path"),
            Route::Join => {
                assert_eq!(body, json!({"intentHandle":"e".repeat(32)}));
                Ok(json!({"accepted":true}))
            }
        }
    }
}
type Subject = Broker<TestHost, TestCore>;
fn subject() -> Subject {
    let x = Broker {
        native: TestHost::default(),
        core: TestCore {
            ops: Mutex::default(),
            rows: Mutex::new(json!({"pairs":[native_row()]})),
            fail_snapshot: AtomicBool::new(false),
            extra: AtomicBool::new(false),
            changed_input_generation: AtomicBool::new(false),
        },
        state: Mutex::default(),
        serial: tokio::sync::Mutex::new(()),
    };
    x.native.generation.store(5, Ordering::SeqCst);
    x
}
async fn bind(x: &Subject) -> Result<Value> {
    x.rpc(
        true,
        &key('a'),
        "crossdesk/native-bind",
        &json!({"sessionId":LEASE,"nativeTrustPublicKey":key('b')}),
    )
    .await
}
#[tokio::test]
async fn original_host_identity_then_scoped_enroll_only_projects_expected_fields() {
    let x = subject();
    let p = json!({"sessionId":LEASE,"loginPublicKey":key('c')});
    let a = x
        .rpc(true, &key('a'), "crossdesk/native-enroll", &p)
        .await
        .unwrap();
    assert_eq!(a["transmissionId"], "fixture-host");
    assert_eq!(
        *x.core.ops.lock().unwrap(),
        vec![Route::Host, Route::Enroll]
    );
    x.core.extra.store(true, Ordering::SeqCst);
    assert!(x
        .rpc(true, &key('a'), "crossdesk/native-enroll", &p)
        .await
        .is_err());
    x.core.ops.lock().unwrap().clear();
    x.native.generation.store(0, Ordering::SeqCst);
    assert!(x
        .rpc(true, &key('a'), "crossdesk/native-enroll", &p)
        .await
        .is_err());
    assert!(x.core.ops.lock().unwrap().is_empty());
}
#[tokio::test]
async fn only_four_secret_free_scoped_requests_and_no_arbitrary_peer_body_or_unknown_method() {
    let x = subject();
    let payload = json!({"sessionId":LEASE});
    for p in [
        json!({"sessionId":LEASE,"peer":key('a')}),
        json!({"sessionId":LEASE,"realm":"foo"}),
        json!({}),
    ] {
        assert!(x
            .rpc(true, &key('a'), "crossdesk/verified-intent", &p)
            .await
            .is_err());
    }
    for r in [
        "crossdesk/native-host",
        "crossdesk/native-bound",
        "crossdesk/native-pairs",
        "crossdesk/other",
    ] {
        assert!(x.rpc(true, &key('a'), r, &payload).await.is_err());
    }
    assert!(x
        .rpc(false, &key('a'), "crossdesk/verified-intent", &payload)
        .await
        .is_err());
    assert!(x
        .rpc(true, "bad", "crossdesk/verified-intent", &payload)
        .await
        .is_err());
    assert!(x.core.ops.lock().unwrap().is_empty());
    assert!(decode(
        "crossdesk/paired-join",
        &json!({"sessionId":LEASE,"intentHandle":key('e')})
    )
    .is_err());
}
#[tokio::test]
async fn bound_is_committed_only_after_original_dll_accepts_the_authorized_tuple() {
    let x = subject();
    x.native.refuse.store(true, Ordering::SeqCst);
    assert!(bind(&x).await.is_err());
    assert_eq!(*x.core.ops.lock().unwrap(), vec![Route::Bind, Route::Pairs]);
    assert!(x.native.rows.lock().unwrap().is_empty());
    x.native.refuse.store(false, Ordering::SeqCst);
    x.core.ops.lock().unwrap().clear();
    assert_eq!(bind(&x).await.unwrap(), json!({"accepted":true}));
    assert_eq!(
        *x.core.ops.lock().unwrap(),
        vec![Route::Bind, Route::Pairs, Route::Bound]
    );
    assert_eq!(
        x.native.rows.lock().unwrap().get("C-12345678"),
        Some(&key('b'))
    );
    *x.core.rows.lock().unwrap() = json!({"pairs":[]});
    x.tick().await;
    assert!(x.native.rows.lock().unwrap().is_empty());
    x.core.ops.lock().unwrap().clear();
    assert!(bind(&x).await.is_err());
    assert!(!x.core.ops.lock().unwrap().contains(&Route::Bound));
}
#[tokio::test]
async fn on_core_failure_or_stale_snapshot_or_owner_exit_native_grant_is_withdrawn() {
    let x = subject();
    bind(&x).await.unwrap();
    x.core.fail_snapshot.store(true, Ordering::SeqCst);
    x.tick().await;
    assert!(x.native.rows.lock().unwrap().is_empty());
    x.core.fail_snapshot.store(false, Ordering::SeqCst);
    bind(&x).await.unwrap();
    x.expire(Instant::now() + WATCHDOG + Duration::from_secs(1));
    assert!(x.native.rows.lock().unwrap().is_empty());
    bind(&x).await.unwrap();
    x.native.generation.store(0, Ordering::SeqCst);
    x.tick().await;
    assert!(x.native.rows.lock().unwrap().is_empty());
    x.native.generation.store(12, Ordering::SeqCst);
    bind(&x).await.unwrap();
    x.close();
    assert!(x.native.rows.lock().unwrap().is_empty());
    assert!(bind(&x).await.is_err());
}
#[tokio::test]
async fn short_intent_is_not_a_log_and_join_only_returns_ack() {
    let x = subject();
    bind(&x).await.unwrap();
    let intent = x
        .rpc(
            true,
            &key('a'),
            "crossdesk/verified-intent",
            &json!({"sessionId":LEASE}),
        )
        .await
        .unwrap();
    assert_eq!(intent, json!({"intentHandle":"e".repeat(32)}));
    let joined = x
        .rpc(
            true,
            &key('a'),
            "crossdesk/paired-join",
            &json!({"sessionId":LEASE,"intentHandle":intent["intentHandle"]}),
        )
        .await
        .unwrap();
    assert_eq!(joined, json!({"accepted":true}));
}
#[test]
fn duplicate_leases_share_one_wire_but_conflicting_keys_never_reach_the_dll() {
    assert_eq!(
        pairs(&json!({"pairs":[native_row(),native_row()]}))
            .unwrap()
            .len(),
        1
    );
    let mut other = native_row();
    other["nativeTrustPublicKey"] = json!(key('c'));
    assert!(pairs(&json!({"pairs":[native_row(),other]})).is_err());
    assert!(pairs(
        &json!({"pairs":[{"nativeTrustPublicKey":key('b'),"registeredControllerId":"C-123"}]})
    )
    .is_err());
}

#[tokio::test]
async fn on_original_wss_generation_change_previous_local_scope_is_not_resurrected() {
    let x = subject();
    bind(&x).await.unwrap();
    x.native.generation.store(6, Ordering::SeqCst);
    x.tick().await;
    assert!(x.native.rows.lock().unwrap().is_empty());
    assert!(x
        .rpc(
            true,
            &key('a'),
            "crossdesk/verified-intent",
            &json!({"sessionId":LEASE})
        )
        .await
        .is_err());
    assert!(!x.core.ops.lock().unwrap().contains(&Route::Intent));
    bind(&x).await.unwrap();
    assert!(x
        .rpc(
            true,
            &key('a'),
            "crossdesk/verified-intent",
            &json!({"sessionId":LEASE})
        )
        .await
        .is_ok());
}
#[tokio::test]
async fn fixed_loopback_transport_sends_trusted_scope_only_on_paired_route() {
    use tokio::io::{AsyncReadExt, AsyncWriteExt};
    async fn once(op: Route, paired: bool) -> Value {
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", 0))
            .await
            .unwrap();
        let port = listener.local_addr().unwrap().port();
        let mock = tokio::spawn(async move {
            let (mut s, _) = listener.accept().await.unwrap();
            let mut bytes = Vec::new();
            loop {
                let mut buf = [0; 1024];
                let n = s.read(&mut buf).await.unwrap();
                assert_ne!(n, 0);
                bytes.extend_from_slice(&buf[..n]);
                if bytes.windows(4).any(|v| v == b"\r\n\r\n") {
                    break;
                }
            }
            let data = std::str::from_utf8(&bytes).unwrap().to_ascii_lowercase();
            assert!(data.starts_with(&format!(
                "post /api/core/native-remote-desktop/{} http/1.1\r\n",
                op.path()
            )));
            assert!(data.contains("\r\nx-sunday-remote-bridge: synthetic-test-only\r\n"));
            assert_eq!(
                data.contains(&format!("\r\nx-sunday-remote-peer: {}\r\n", key('a'))),
                paired
            );
            assert_eq!(data.contains("\r\nx-sunday-remote-session:"), paired);
            s.write_all(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{\"ok\":true}").await.unwrap();
        });
        let c = Loopback {
            client: loopback_client().unwrap(),
            port,
            bearer: String::new(),
            proof: "synthetic-test-only".into(),
        };
        let peer = key('a');
        let v = c
            .post(op, paired.then_some((peer.as_str(), LEASE)), json!({}))
            .await
            .unwrap();
        mock.await.unwrap();
        v
    }
    assert_eq!(once(Route::Pairs, false).await, json!({"ok":true}));
    assert_eq!(once(Route::Intent, true).await, json!({"ok":true}));
}


#[tokio::test]
async fn original_input_requires_current_native_proof_plus_same_core_and_host_generation() {
    let x = subject();
    async fn input(x: &Subject) -> Value {
        x.rpc(true, &key('a'), "crossdesk/input-state", &json!({"sessionId": LEASE}))
            .await.unwrap()
    }
    assert_eq!(input(&x).await, json!({"granted":false}));
    assert!(bind(&x).await.is_ok());
    assert_eq!(input(&x).await, json!({"granted":false}), "Core scope is not native proof");
    x.native.proof.store(true, Ordering::SeqCst);
    assert_eq!(input(&x).await, json!({"granted":true}));
    x.core.ops.lock().unwrap().clear();
    x.core.changed_input_generation.store(true, Ordering::SeqCst);
    assert_eq!(input(&x).await, json!({"granted":false}), "Core grant changed during native read");
    x.core.changed_input_generation.store(false, Ordering::SeqCst);
    x.native.proof_reads.store(0, Ordering::SeqCst);
    x.native.one_proof_only.store(true, Ordering::SeqCst);
    assert_eq!(input(&x).await, json!({"granted":false}), "original proof lost after Core check");
    x.native.one_proof_only.store(false, Ordering::SeqCst);
    x.native.generation.store(6, Ordering::SeqCst);
    assert_eq!(input(&x).await, json!({"granted":false}), "WSS epoch cannot inherit proof");
    assert!(x.rpc(false, &key('a'), "crossdesk/input-state", &json!({"sessionId": LEASE})).await.is_err());
    assert!(decode("crossdesk/input-state", &json!({"sessionId": LEASE, "wire": "C-12345678"})).is_err());
}


#[tokio::test]
async fn original_input_gate_cannot_queue_past_its_client_deadline() {
    let x = subject();
    let _held = x.serial.lock().await;
    let reply = tokio::time::timeout(Duration::from_millis(390),
        x.rpc(true, &key('a'), "crossdesk/input-state", &json!({"sessionId": LEASE})))
        .await.unwrap().unwrap();
    assert_eq!(reply, json!({"granted":false}));
    assert!(x.core.ops.lock().unwrap().is_empty());
}


#[tokio::test]
async fn relay_recovery_is_bound_to_only_the_committed_native_owner_link() {
    let x=subject();
    let peer=key('a');
    let request=json!({"sessionId": LEASE, "nativeTrustPublicKey": key('b')});
    assert!(x.current_control_recovery_scope(&peer,17).is_none());
    x.rpc_on_link(true,Some(17),&peer,"crossdesk/native-bind",&request).await.unwrap();
    let prior=x.current_control_recovery_scope(&peer,17).unwrap();
    assert!(x.current_control_recovery_scope(&peer,18).is_none());
    assert!(x.current_control_recovery_scope(&key('e'),17).is_none());
    // An idempotent bind cannot mint a new scope on the same valid lease/link.
    x.rpc_on_link(true,Some(17),&peer,"crossdesk/native-bind",&request).await.unwrap();
    assert!(x.current_control_recovery_scope(&peer,17)==Some(prior.clone()));
    // Moving the actual lease to the parallel new link invalidates the old
    // recovery witness even if the peer and the lease string are unchanged.
    x.rpc_on_link(true,Some(18),&peer,"crossdesk/native-bind",&request).await.unwrap();
    assert!(x.current_control_recovery_scope(&peer,17).is_none());
    assert!(x.current_control_recovery_scope(&peer,18)!=Some(prior.clone()));
    let mut scheduled=0;
    x.with_control_recovery_scope(&peer,17,&prior,&mut ||scheduled+=1);
    assert_eq!(scheduled,0);
    let current=x.current_control_recovery_scope(&peer,18).unwrap();
    x.with_control_recovery_scope(&peer,18,&current,&mut ||scheduled+=1);
    assert_eq!(scheduled,1);
    let held=x.state.lock().unwrap();
    assert!(x.current_control_recovery_scope(&peer,18).is_none());
    drop(held);
    x.native.generation.store(2, Ordering::SeqCst);
    assert!(x.current_control_recovery_scope(&peer,18).is_none());
}

#[tokio::test]
async fn relay_recovery_never_extends_a_watchdog_or_cleared_scope() {
    let x=subject();
    let peer=key('a');
    let request=json!({"sessionId": LEASE, "nativeTrustPublicKey": key('b')});
    x.rpc_on_link(true,Some(17),&peer,"crossdesk/native-bind",&request).await.unwrap();
    assert!(x.current_control_recovery_scope(&peer,17).is_some());
    x.state.lock().unwrap().deadline=Some(Instant::now());
    assert!(x.current_control_recovery_scope(&peer,17).is_none());
    x.close();
    assert!(x.current_control_recovery_scope(&peer,17).is_none());
}

#[tokio::test]
async fn password_policy_requires_prior_target_same_link_and_single_use() {
    let x=subject();
    x.native.official_alias.store(true,Ordering::SeqCst);
    x.native.syntax_upper.store(true,Ordering::SeqCst);
    let peer=key('a');
    let v=json!({"sessionId":LEASE});
    let cfg=SignalDeployment::OfficialApproved;
    let read="crossdesk/managed-password-policy";
    let take="crossdesk/managed-target";
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
    let old=x.rpc_with_deployment(true,Some(7),&peer,take,&v,cfg).await.unwrap();
    assert_eq!(old,json!({"realm":OFFICIAL_SIGNAL_HOST,"port":OFFICIAL_SIGNAL_PORT,"transmissionId":"123456789"}));
    assert!(x.rpc_with_deployment(true,Some(8),&peer,read,&v,cfg).await.is_err());
    assert!(x.rpc_with_deployment(false,Some(7),&peer,read,&v,cfg).await.is_err());
    let other=json!({"sessionId":"BBBBBBBBBBBBBBBBBBBBBB"});
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&other,cfg).await.is_err());
    let r=x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.unwrap();
    assert_eq!(r,json!({"transmissionId":"123456789","passwordInputPolicy":"ascii-upper-6-v1"}));
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
}
#[tokio::test]
async fn password_policy_revoked_legacy_or_native_rotation_cannot_claim_uppercase() {
    let x=subject();
    x.native.official_alias.store(true,Ordering::SeqCst);
    let v=json!({"sessionId":LEASE});
    let peer=key('a');
    let cfg=SignalDeployment::OfficialApproved;
    let take="crossdesk/managed-target";
    let read="crossdesk/managed-password-policy";
    x.rpc_with_deployment(true,Some(7),&peer,take,&v,cfg).await.unwrap();
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
    x.native.syntax_upper.store(true,Ordering::SeqCst);
    x.rpc_with_deployment(true,Some(7),&peer,take,&v,cfg).await.unwrap();
    x.native.generation.fetch_add(1,Ordering::SeqCst);
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
    x.rpc_with_deployment(true,Some(7),&peer,take,&v,cfg).await.unwrap();
    x.core.extra.store(true,Ordering::SeqCst);
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
    x.core.extra.store(false,Ordering::SeqCst);
    assert!(x.rpc_with_deployment(true,Some(7),&peer,read,&v,cfg).await.is_err());
}

// (剪贴板必须是当前会话的小段纯文本，不能携带自定义授权)。
#[test]
fn crossdesk_clipboard_contract() {
    let method="crossdesk/clipboard";
    for value in [json!({"sessionId":LEASE}),json!({"sessionId":LEASE,"text":"复制"})] {
        assert!(decode(method,&value).is_ok());
    }
    for value in [json!({"sessionId":LEASE,"text":""}),json!({"sessionId":LEASE,"text":"a".repeat(1537)}),
        json!({"sessionId":LEASE,"generation":key('a')}),json!({"sessionId":LEASE,"text":42})] {
        assert!(decode(method,&value).is_err());
    }
}

#[tokio::test]
async fn crossdesk_clipboard_contract_requires_native_admission() {
    let x=subject();
    let params=json!({"sessionId":LEASE});
    assert!(bind(&x).await.is_ok());
    assert!(x.rpc(true,&key('a'),"crossdesk/clipboard",&params).await.is_err());
    assert!(!x.core.ops.lock().unwrap().contains(&Route::Clipboard));
    x.native.proof.store(true,Ordering::SeqCst);
    assert_eq!(x.rpc(true,&key('a'),"crossdesk/clipboard",&params).await.unwrap(),json!({"text":"验证"}));
    assert_eq!(x.rpc(true,&key('a'),"crossdesk/clipboard",&json!({"sessionId":LEASE,"text":"发送"})).await.unwrap(),json!({"ok":true}));
}
