//! (同一连接换目录，新件去新位置、旧件和续传不受影响)。
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use base64::{engine::general_purpose::STANDARD as B64, Engine};
use serde_json::{json, Value};
use sunday_p2p::transfer::{
    self, null_sink, ReceiveTransfers, Receiver, METHOD_CHUNK, METHOD_COMPLETE, METHOD_OFFER,
};
use sunday_p2p_status::inbox;

struct Fixture {
    base: PathBuf,
    state: PathBuf,
    default: PathBuf,
    a: PathBuf,
    b: PathBuf,
}
impl Fixture {
    fn new() -> Self {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let base =
            std::env::temp_dir().join(format!("sunday-inbox-{}-{nonce}", std::process::id()));
        fs::create_dir(&base).unwrap();
        let dirs = Self {
            state: base.join("Sunday/p2p"),
            default: base.join("Sunday/received"),
            a: base.join("收件 A"),
            b: base.join("Inbox B"),
            base,
        };
        for p in [&dirs.state, &dirs.a, &dirs.b] {
            fs::create_dir_all(p).unwrap();
        }
        dirs
    }
    fn receiver(&self) -> Receiver {
        Receiver::for_peer(
            &self.default,
            true,
            null_sink(),
            ReceiveTransfers::default(),
            "phone".into(),
        )
        .with_desktop_inbox(self.state.clone())
    }
}
impl Drop for Fixture {
    fn drop(&mut self) {
        if self.base.parent() == Some(std::env::temp_dir().as_path())
            && self
                .base
                .file_name()
                .unwrap()
                .to_string_lossy()
                .starts_with("sunday-inbox-")
        {
            let _ = fs::remove_dir_all(&self.base);
        }
    }
}
async fn send(receiver: &Receiver, src: &Path, id: &str) -> PathBuf {
    let call = |method: String, value: Value| {
        std::future::ready(receiver.handle(&method, &value).map_err(anyhow::Error::new))
    };
    let sent = transfer::send_file_with_id(call, src, Some("讲义.bin"), Some(id), &null_sink())
        .await
        .unwrap();
    PathBuf::from(sent.remote_path)
}
#[tokio::test]
async fn desktop_inbox_live_upload_restart_reset_and_rename() {
    let env = Fixture::new();
    let rx = env.receiver();
    let src = env.base.join("local.bin");
    let payload: Vec<u8> = (0..transfer::CHUNK_BYTES * 2 + 31)
        .map(|i| (i % 251) as u8)
        .collect();
    fs::write(&src, &payload).unwrap();
    let first = send(&rx, &src, "old").await;
    assert_eq!(first.parent().unwrap().parent().unwrap(), env.default);
    assert_eq!(first.parent().unwrap().file_name().unwrap().len(), 10);
    let initial = inbox::read(&env.state).unwrap();
    assert_eq!(initial.path, env.default);
    assert!(!initial.custom);
    let configured = inbox::choose(&env.state, Some(&env.a)).unwrap();
    assert!(configured.custom);
    assert_eq!(configured.path, env.a);
    assert!(configured.previous.contains(&env.default));
    assert_eq!(send(&rx, &src, "second").await, env.a.join("讲义.bin"));
    drop(rx);
    let after_restart = env.receiver();
    assert_eq!(
        send(&after_restart, &src, "third").await,
        env.a.join("讲义 (2).bin")
    );
    assert_eq!(inbox::read(&env.state).unwrap().path, env.a);
    inbox::choose(&env.state, Some(&env.b)).unwrap();
    let latest = send(&after_restart, &src, "fourth").await;
    assert_eq!(latest, env.b.join("讲义.bin"));
    let restored = inbox::choose(&env.state, None).unwrap();
    assert!(!restored.custom);
    assert_eq!(restored.previous, vec![env.b.clone(), env.a.clone()]);
    let default_again = send(&after_restart, &src, "fifth").await;
    assert_eq!(
        default_again.parent().unwrap().parent().unwrap(),
        env.default
    );
    for path in [
        first,
        env.a.join("讲义.bin"),
        env.a.join("讲义 (2).bin"),
        latest,
        default_again,
    ] {
        assert_eq!(fs::read(path).unwrap(), payload);
    }
}
#[test]
fn desktop_inbox_resume_and_replay_keep_original_target_when_path_changes() {
    let env = Fixture::new();
    inbox::choose(&env.state, Some(&env.a)).unwrap();
    let rx = env.receiver();
    let offer = json!({"id":"stable","size":3,"name":"abc.txt","resume":true,"sourceVersion":"v","folder":"../ignored"});
    rx.handle(METHOD_OFFER, &offer).unwrap();
    rx.handle(
        METHOD_CHUNK,
        &json!({"id":"stable","seq":0,"data":B64.encode(b"a")}),
    )
    .unwrap();
    inbox::choose(&env.state, Some(&env.b)).unwrap();
    fs::remove_dir(&env.b).unwrap();
    assert_eq!(rx.handle(METHOD_OFFER, &offer).unwrap()["received"], 1);
    rx.handle(
        METHOD_CHUNK,
        &json!({"id":"stable","seq":1,"data":B64.encode(b"bc")}),
    )
    .unwrap();
    let receipt = rx.handle(METHOD_COMPLETE, &json!({"id":"stable"})).unwrap();
    assert_eq!(
        PathBuf::from(receipt["path"].as_str().unwrap()),
        env.a.join("abc.txt")
    );
    assert_eq!(fs::read(env.a.join("abc.txt")).unwrap(), b"abc");
    assert_eq!(
        rx.handle(METHOD_OFFER, &offer).unwrap()["completed"],
        receipt
    );
    let err = rx
        .handle(METHOD_OFFER, &json!({"id":"next","size":0,"name":"no.txt"}))
        .unwrap_err();
    assert_eq!(err.code(), transfer::CODE_DISK);
    assert!(!env.b.exists() && !env.default.exists());
}
#[test]
fn desktop_inbox_bad_choice_or_configuration_never_silently_redirects() {
    let env = Fixture::new();
    inbox::choose(&env.state, Some(&env.a)).unwrap();
    let file = env.base.join("not-a-folder");
    fs::write(&file, b"x").unwrap();
    for bad in [
        &file,
        Path::new("../relative"),
        &env.state,
        &env.base.join("gone"),
    ] {
        assert!(inbox::choose(&env.state, Some(bad)).is_err());
        assert_eq!(inbox::read(&env.state).unwrap().path, env.a);
    }
    fs::write(env.state.join("inbox-v1.json"), b"invalid").unwrap();
    assert!(inbox::read(&env.state).is_err());
    let rx = env.receiver();
    let err = rx
        .handle(
            METHOD_OFFER,
            &json!({"id":"malformed","size":1,"name":"gone.txt"}),
        )
        .unwrap_err();
    assert_eq!(err.code(), transfer::CODE_DISK);
    assert!(!env.default.exists());
    assert_eq!(inbox::choose(&env.state, None).unwrap().path, env.default);
}
#[test]
fn desktop_inbox_does_not_change_other_receivers_or_grant_a_peer_access() {
    let env = Fixture::new();
    inbox::choose(&env.state, Some(&env.a)).unwrap();
    let other = env.base.join("ordinary");
    let rx = Receiver::new(&other, true, null_sink());
    let v = json!({"id":"isolated","size":0,"name":"hello.txt"});
    rx.handle(METHOD_OFFER, &v).unwrap();
    let stored = rx.handle(METHOD_COMPLETE, &v).unwrap();
    assert!(Path::new(stored["path"].as_str().unwrap()).starts_with(&other));
    let denied =
        Receiver::new(&env.default, false, null_sink()).with_desktop_inbox(env.state.clone());
    assert_eq!(
        denied.handle(METHOD_OFFER, &v).unwrap_err().code(),
        transfer::CODE_UNTRUSTED
    );
    assert_eq!(fs::read_dir(&env.a).unwrap().count(), 0);
}

#[test]
fn desktop_inbox_opens_only_current_and_previous_local_directories() {
    let env = Fixture::new();
    assert!(!env.default.exists());
    assert!(inbox::folder_to_open(&env.state, &env.a).is_err());
    inbox::choose(&env.state, Some(&env.a)).unwrap();
    assert_eq!(inbox::folder_to_open(&env.state, &env.a).unwrap(), env.a);
    assert_eq!(
        inbox::folder_to_open(&env.state, &env.default).unwrap(),
        env.default
    );
    assert!(env.default.is_dir());
    inbox::choose(&env.state, Some(&env.b)).unwrap();
    assert_eq!(inbox::folder_to_open(&env.state, &env.a).unwrap(), env.a);
    assert!(inbox::folder_to_open(&env.state, &env.state).is_err());
    fs::remove_dir(&env.a).unwrap();
    fs::write(&env.a, b"not a folder").unwrap();
    assert!(inbox::folder_to_open(&env.state, &env.a).is_err());
    fs::remove_dir(&env.b).unwrap();
    assert!(!inbox::read(&env.state).unwrap().available);
    assert!(inbox::folder_to_open(&env.state, &env.b).is_err());
    assert!(!env.b.exists());
}
