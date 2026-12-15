// (扫码、授权、当前连接缺一不可，无需重复输密码)。
use super::*;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::SeqCst};
const SESSION: &str = "1234567890123456789012";
const TARGET: &str = "123456789";
const CONTROLLER: &str = "234567890";
fn peer() -> String {
    "d".repeat(64)
}
fn trust() -> String {
    "b".repeat(64)
}
#[derive(Default)]
struct Host {
    generation: AtomicU64,
    roster: Mutex<Pairs>,
    sealed: AtomicU64,
    fail: AtomicBool,
    restart: AtomicBool,
}
impl Native for Host {
    fn current(&self) -> Result<HostId> {
        Ok(HostId {
            generation: self.generation.load(SeqCst),
            alias: TARGET.into(),
            login_key: "c".repeat(64),
        })
    }
    fn replace(&self, pairs: &Pairs) -> Result<()> {
        *self.roster.lock().unwrap() = pairs.clone();
        Ok(())
    }
    fn input_granted(&self, _: &HostId, _: &str, _: &str) -> bool {
        false
    }
    fn supports_paired_join(&self) -> bool {
        true
    }
    fn seal_join(
        &self,
        id: &HostId,
        wire: &str,
        key: &str,
        session: &str,
        modulus: &[u8; 256],
    ) -> Result<[u8; 256]> {
        assert!(self.current()?.eq(id));
        assert_eq!(id.generation, 91);
        assert_eq!(wire, format!("C-{CONTROLLER}"));
        assert_eq!(key, trust());
        assert_eq!(session, SESSION);
        assert_eq!(self.roster.lock().unwrap().get(wire), Some(&trust()));
        assert!(modulus==&[171;256] || modulus==&[173;256]);
        self.sealed.fetch_add(1, SeqCst);
        if self.restart.load(SeqCst) {
            self.generation.fetch_add(1, SeqCst);
        }
        ensure!(!self.fail.load(SeqCst), "no active host");
        Ok([195; 256])
    }
}
#[derive(Default)]
struct Core {
    hold: AtomicBool,
    entered: tokio::sync::Notify,
    revoked: AtomicBool,
    count: AtomicU64,
    rotate: AtomicBool,
    omit: AtomicBool,
    stop: AtomicBool,
}
impl Bridge for Core {
    async fn post(&self, op: Route, scope: Option<(&str, &str)>, body: Value) -> Result<Value> {
        if let Some((p, s)) = scope {
            ensure!(
                p == peer() && s == SESSION && !self.revoked.load(SeqCst),
                "not allowed"
            )
        }
        assert!(body.get("joinKey").is_none() && body.get("joinTicket").is_none());
        Ok(match op {
            Route::Host => json!({"accepted":true}),
            Route::ManagedTarget => {
                json!({"realm":OFFICIAL_SIGNAL_HOST,"port":OFFICIAL_SIGNAL_PORT,"transmissionId":TARGET})
            }
            Route::ManagedBind => {
                ensure!(
                    body == json!({"controllerId":CONTROLLER,"nativeTrustPublicKey":trust()}),
                    "mismatch"
                );
                json!({"accepted":true,"controllerId":CONTROLLER,"nativeTrustPublicKey":trust()})
            }
            Route::Pairs => {
                if self.omit.load(SeqCst) {
                    json!({"pairs":[]})
                } else {
                    json!({"pairs":[{"registeredControllerId":CONTROLLER,"nativeTrustPublicKey":trust()}]})
                }
            }
            Route::Bound => {
                if self.hold.load(SeqCst) {
                    self.entered.notify_one();
                    std::future::pending::<()>().await;
                }
                json!({"accepted":true})
            },
            Route::InputScope => {
                let n = self.count.fetch_add(1, SeqCst);
                ensure!(!(self.stop.load(SeqCst) && n > 0), "revoked during join");
                json!({"generation":(if self.rotate.load(SeqCst)&&n>0{"e"}else{"a"}).repeat(32),"controllerId":CONTROLLER,"nativeTrustPublicKey":trust()})
            }
            _ => anyhow::bail!("unexpected"),
        })
    }
}
type Test = Broker<Host, Core>;
fn setup() -> Test {
    let x = Test {
        native: Host::default(),
        core: Core::default(),
        state: Mutex::default(),
        serial: tokio::sync::Mutex::new(()),
    };
    x.native.generation.store(91, SeqCst);
    x
}
async fn request(x: &Test) -> Value {
    let v = x
        .rpc_with_deployment(
            true,
            Some(71),
            &peer(),
            "crossdesk/managed-target",
            &json!({"sessionId":SESSION,"pairedJoin":1}),
            SignalDeployment::OfficialApproved,
        )
        .await
        .unwrap();
    assert!(hex(v["joinTicket"].as_str().unwrap(), 64));
    json!({"sessionId":SESSION,"controllerId":CONTROLLER,"nativeTrustPublicKey":trust(),"joinKey":"ab".repeat(256),"joinTicket":v["joinTicket"]})
}
async fn bind(x: &Test, v: &Value, link: u64) -> Result<Value> {
    x.rpc_with_deployment(
        true,
        Some(link),
        &peer(),
        "crossdesk/managed-bind",
        v,
        SignalDeployment::OfficialApproved,
    )
    .await
}
#[tokio::test]
async fn paired_join_one_use_does_not_grant_input() {
    let x = setup();
    let v = request(&x).await;
    let first=bind(&x,&v,71).await.unwrap();
    assert!(exact(&first,&["accepted","sealedJoin","refreshTicket"]));
    assert_eq!(first["sealedJoin"],"c3".repeat(256));
    assert!(hex(field(&first,"refreshTicket").unwrap(),64));
    assert!(bind(&x, &v, 71).await.is_err());
    assert_eq!(x.native.sealed.load(SeqCst), 1);
    assert_eq!(
        x.rpc_with_deployment(
            true,
            Some(71),
            &peer(),
            "crossdesk/input-state",
            &json!({"sessionId":SESSION}),
            SignalDeployment::OfficialApproved
        )
        .await
        .unwrap(),
        json!({"granted":false})
    );
}
#[tokio::test]
async fn paired_join_denies_unpaired_or_other_link_lease_host_and_expired() {
    for mode in 0..12 {
        let x = setup();
        let mut v = request(&x).await;
        match mode {
            0 => x.core.revoked.store(true, SeqCst),
            1 => x.core.omit.store(true, SeqCst),
            2 => v["sessionId"] = json!("2".repeat(22)),
            3 => v["joinKey"] = json!("00".repeat(256)),
            4 => v["joinTicket"] = json!("0".repeat(64)),
            5 => v["nativeTrustPublicKey"] = json!("0".repeat(64)),
            6 => x.native.generation.store(92, SeqCst),
            7 => {
                x.state
                    .lock()
                    .unwrap()
                    .pending_join
                    .get_mut(&peer())
                    .unwrap()
                    .deadline = Instant::now()
            }
            8 => {
                let _ = request(&x).await;
            }
            9 => v["password"] = json!("never"),
            10 => v["controllerId"] = json!(TARGET),
            _ => {}
        }
        assert!(
            bind(&x, &v, if mode == 11 { 72 } else { 71 })
                .await
                .is_err(),
            "mode {mode}"
        );
        assert_eq!(x.native.sealed.load(SeqCst), 0, "mode {mode}");
    }
    let x = setup();
    let v = request(&x).await;
    for (trusted, link, p, dep) in [
        (false, Some(71), peer(), SignalDeployment::OfficialApproved),
        (true, None, peer(), SignalDeployment::OfficialApproved),
        (
            true,
            Some(71),
            "f".repeat(64),
            SignalDeployment::OfficialApproved,
        ),
        (true, Some(71), peer(), SignalDeployment::Private),
    ] {
        assert!(x
            .rpc_with_deployment(trusted, link, &p, "crossdesk/managed-bind", &v, dep)
            .await
            .is_err());
    }
    assert_eq!(x.native.sealed.load(SeqCst), 0);
}
#[tokio::test]
async fn paired_join_revalidates_before_releasing_opaque_reply() {
    for mode in 0..4 {
        let x = setup();
        let v = request(&x).await;
        match mode {
            0 => x.native.fail.store(true, SeqCst),
            1 => x.native.restart.store(true, SeqCst),
            2 => x.core.rotate.store(true, SeqCst),
            _ => x.core.stop.store(true, SeqCst),
        }
        assert!(bind(&x, &v, 71).await.is_err());
        assert!(bind(&x, &v, 71).await.is_err());
        assert_eq!(x.native.sealed.load(SeqCst), 1);
        assert!(
            x.native.roster.lock().unwrap().is_empty(),
            "failed enrollment must not leave a grant"
        );
    }
}
#[tokio::test]
async fn paired_join_keeps_existing_clients_compatible() {
    let x = setup();
    let v = x
        .rpc_with_deployment(
            true,
            Some(71),
            &peer(),
            "crossdesk/managed-target",
            &json!({"sessionId":SESSION}),
            SignalDeployment::OfficialApproved,
        )
        .await
        .unwrap();
    assert!(v.get("joinTicket").is_none());
    let old = json!({"sessionId":SESSION,"controllerId":CONTROLLER,"nativeTrustPublicKey":trust()});
    assert_eq!(bind(&x, &old, 71).await.unwrap(), json!({"accepted":true}));
    assert_eq!(x.native.sealed.load(SeqCst), 0);
}

#[tokio::test]
async fn refresh_only_once_on_the_exact_same_current_pair_without_rebinding() {
    for mode in 0..14 {
        let x=setup();
        let mut v=request(&x).await;
        let first=bind(&x,&v,71).await.unwrap();
        let first_ticket=v["joinTicket"].clone();
        v["joinTicket"]=first["refreshTicket"].clone();
        assert_ne!(v["joinTicket"],first_ticket);
        v["joinKey"]=json!("ad".repeat(256));
        let other_link=mode==2;
        match mode {
            0 => {},
            1 => x.core.revoked.store(true,SeqCst),
            2 => {},
            3 => x.core.rotate.store(true,SeqCst),
            4 => v["joinKey"]=json!("ab".repeat(256)),
            5 => v["controllerId"]=json!("345678901"),
            6 => v["nativeTrustPublicKey"]=json!("7".repeat(64)),
            7 => x.native.generation.store(95,SeqCst),
            8 => x.state.lock().unwrap().pending_join.get_mut(&peer()).unwrap().deadline=Instant::now(),
            9 => x.withdraw(&peer(),Some(71)),
            10 => x.withdraw(&peer(),None),
            11 => { x.core.omit.store(true,SeqCst);x.tick().await; },
            12 => { x.withdraw(&peer(),Some(72)); },
            13 => x.close(),
            _=>unreachable!()
        }
        let result=bind(&x,&v,if other_link{72}else{71}).await;
        if mode==0 || mode==12 {
            let r=result.unwrap(); assert!(exact(&r,&["accepted","sealedJoin"]));
            assert_eq!(x.native.sealed.load(SeqCst),2);
            assert!(bind(&x,&v,71).await.is_err());
            assert_eq!(x.native.sealed.load(SeqCst),2);
            let again=x.rpc_with_deployment(true,Some(71),&peer(),"crossdesk/managed-target",
                &json!({"sessionId":SESSION,"pairedJoin":1}),SignalDeployment::OfficialApproved).await;
            assert!(again.is_err(),"no repeated grants in the same lease");
        } else {
            assert!(result.is_err(),"mode {mode}");
            assert_eq!(x.native.sealed.load(SeqCst),1,"mode {mode}");
            if matches!(mode,9|10|11|13) {assert!(x.native.roster.lock().unwrap().is_empty());}
        }
    }
}

#[tokio::test]
async fn canceled_provisional_public_join_removes_native_roster_before_unlock() {
    let x = setup();
    let v = request(&x).await;
    x.core.hold.store(true,SeqCst);
    {
        let call=bind(&x,&v,71);
        tokio::pin!(call);
        tokio::select!{
            _=x.core.entered.notified()=>{},
            _=&mut call=>panic!("should not reach a receipt"),
            _=tokio::time::sleep(Duration::from_secs(1))=>panic!("did not reach bound"),
        }
        assert_eq!(x.native.roster.lock().unwrap().len(),1);
    }
    assert!(x.native.roster.lock().unwrap().is_empty());
    assert!(x.state.lock().unwrap().scopes.is_empty());
    assert_eq!(x.native.sealed.load(SeqCst),0);
    x.core.hold.store(false,SeqCst);
    assert!(bind(&x,&v,71).await.is_err()); // spent challenge
}
#[tokio::test]
async fn authorized_scope_holds_local_lease_until_native_withdrawal() {
    let dir=std::env::temp_dir().join(format!("sunday-grant-test-{}-{}",std::process::id(),
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
    std::fs::create_dir(&dir).unwrap();
    let mut trust=sunday_p2p::trust::TrustStore::load(&dir).unwrap();
    trust.trust(&peer(),"Tablet"); trust.set_remote_control(&peer(),true); trust.save().unwrap();
    let x=setup();
    let v=request(&x).await;
    let pass=drain::reserve(&dir,&peer()).unwrap();
    x.rpc_under_permit(true,Some(71),&peer(),"crossdesk/managed-bind",&v,
        SignalDeployment::OfficialApproved,Some(pass)).await.unwrap();
    assert_eq!(x.native.roster.lock().unwrap().len(),1);
    trust.set_remote_control(&peer(),false);trust.save().unwrap();
    assert!(drain::reserve(&dir,&peer()).is_err());
    x.withdraw(&peer(),Some(19));
    assert_eq!(x.native.roster.lock().unwrap().len(),1);
    std::thread::scope(|scope|{
        let t=scope.spawn(||drain::wait_for_withdrawal(&dir,&peer()));
        std::thread::sleep(Duration::from_millis(40));
        assert!(!t.is_finished());
        x.withdraw(&peer(),None);
        t.join().unwrap().unwrap();
        assert!(x.native.roster.lock().unwrap().is_empty());
        assert!(x.state.lock().unwrap().pending_join.is_empty());
    });
}
