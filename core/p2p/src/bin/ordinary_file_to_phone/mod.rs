//! Local host commands for the existing ordinary-file sender on a phone's
//! current authenticated connection. This pipe is not a remote command surface.
use std::{
    collections::HashMap, path::PathBuf,
    sync::{Arc, Mutex, atomic::{AtomicBool, Ordering}},
};
use anyhow::anyhow;
use serde_json::{json, Value};
use sunday_p2p::{file_push::{FilePushStream, FilePushTarget}, transfer};
use sunday_p2p_status::{PhoneFileCommand, StatusEvent};

type ActiveTargets = HashMap<String, (u64, Option<FilePushTarget>)>;
type Job = (String, String, Arc<AtomicBool>);

#[derive(Clone, Default)]
pub struct Phones {
    targets: Arc<Mutex<ActiveTargets>>,
    job: Arc<Mutex<Option<Job>>>,
}
pub struct LinkEntry { phones: Phones, peer: String, link: u64 }

impl Drop for LinkEntry {
    fn drop(&mut self) {
        let mut targets = self.phones.targets.lock().unwrap_or_else(|p| p.into_inner());
        if targets.get(&self.peer).is_some_and(|(id, _)| *id == self.link) {
            targets.remove(&self.peer);
        }
    }
}

impl Phones {
    pub fn add(&self, peer: String, link: u64, target: Option<FilePushTarget>) -> LinkEntry {
        let mut targets = self.targets.lock().unwrap_or_else(|p| p.into_inner());
        if targets.get(&peer).is_none_or(|(id, _)| *id <= link) {
            targets.insert(peer.clone(), (link, target));
        }
        LinkEntry { phones: self.clone(), peer, link }
    }

    fn active(&self, peer: &str) -> Option<(u64, FilePushTarget)> {
        let book = self.targets.lock().unwrap_or_else(|p| p.into_inner());
        let (link, target) = book.get(peer)?;
        target.clone().map(|target| (*link, target))
    }

    pub fn receives_on(&self, peer: &str, link: u64) -> bool {
        self.active(peer).is_some_and(|(active, _)| active == link)
    }

    pub fn dispatch(&self, command: PhoneFileCommand) -> bool {
        let mut slot = self.job.lock().unwrap_or_else(|p| p.into_inner());
        match command {
            PhoneFileCommand::Cancel { id, peer } => {
                if let Some((current, target, cancelled)) = &*slot {
                    if current == &id && target == &peer { cancelled.store(true, Ordering::Release);
                        return true; }
                }
            }
            PhoneFileCommand::Send { id, peer, source, name } => {
                let valid_id = id.len() == 32 && id.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c));
                if !valid_id { return false; }
                if let Some((active, bound, _)) = slot.as_ref() {
                    if active == &id { return bound == &peer; }
                }
                if slot.is_some() {
                    show_terminal(&id, &name, "failed", transfer::CODE_BUSY, "请先等正在发送的文件完成");
                    return false;
                }
                if self.active(&peer).is_none() {
                    show_terminal(&id, &name, "failed", transfer::CODE_NOT_FOUND, "手机没有在当前配对连接上准备好收件");
                    return false;
                }
                let cancelled = Arc::new(AtomicBool::new(false));
                *slot = Some((id.clone(), peer.clone(), Arc::clone(&cancelled)));
                let phones = self.clone();
                tokio::spawn(async move {
                    let _release = SlotDrop(phones.clone(), id.clone());
                    phones.send(id, peer, source, name, cancelled).await;
                });
                return true;
            }
        }
        false
    }

    async fn send(&self, id: String, peer: String, source: PathBuf, name: String, cancelled: Arc<AtomicBool>) {
        let shared: Arc<tokio::sync::Mutex<Option<(u64, FilePushStream)>>> = Default::default();
        let destination = peer.clone();
        let transfer_id = id.clone();
        let transport = |method: String, params: Value| {
            let shared = Arc::clone(&shared);
            let stopped = Arc::clone(&cancelled);
            let phones = self.clone();
            let peer = destination.clone();
            let id = transfer_id.clone();
            async move {
                let mut stream = shared.lock().await;
                if stopped.load(Ordering::Acquire) {
                    if let Some((current, target)) = phones.active(&peer) {
                        if !stream.as_ref().is_some_and(|(link,_)| *link == current) {
                            *stream = target.open().await.ok().map(|pipe| (current, pipe));
                        }
                        if let Some((_, pipe)) = stream.as_mut() {
                            let _ = pipe.call(transfer::METHOD_CANCEL.to_owned(), json!({"id":id,"reason":"电脑取消了传输"})).await;
                        }
                    }
                    return Err(anyhow!("[file_cancelled] 已取消"));
                }
                let (link, target) = phones.active(&peer).ok_or_else(|| transfer::InterruptedCall(anyhow!("手机已经断开")))?;
                if !stream.as_ref().is_some_and(|(active,_)| *active == link) {
                    *stream = Some((link, target.open().await?));
                }
                let reply = stream.as_mut().expect("checked stream").1.call(method, params).await;
                if reply.as_ref().err().is_some_and(|e| e.is::<transfer::InterruptedCall>()) {
                    stream.take();
                }
                reply
            }
        };
        let shown = Arc::new(AtomicBool::new(false));
        let updated = Arc::clone(&shown);
        let sink: transfer::ProgressSink = Arc::new(move |progress| {
            updated.store(true, Ordering::Release);
            show(progress);
        });
        let display_name = if name.trim().is_empty() { None } else { Some(name.as_str()) };
        let result = transfer::send_file_with_id(transport, &source, display_name, Some(&id), &sink).await;
        if let Err(error) = result {
            if !shown.load(Ordering::Acquire) {
                show_terminal(&id, &name, "failed", error.code(), error.message());
            }
        }
    }
}

struct SlotDrop(Phones, String);
impl Drop for SlotDrop {
    fn drop(&mut self) {
        let mut slot = self.0.job.lock().unwrap_or_else(|p| p.into_inner());
        if slot.as_ref().is_some_and(|(id, _, _)| id == &self.1) { *slot = None; }
    }
}
fn show(progress: transfer::Progress) {
    super::status(StatusEvent::Transfer {
        transfer_id: progress.transfer_id, direction: progress.direction,
        name: progress.name, total: progress.total, transferred: progress.transferred,
        percent: progress.percent, state: progress.state, code: progress.code,
        message: progress.message, path: String::new(),
    });
}
fn show_terminal(id: &str, name: &str, state: &str, code: &str, message: &str) {
    show(transfer::Progress {
        transfer_id: id.to_owned(), direction: "send".to_owned(), name: name.to_owned(),
        total: 0, transferred: 0, percent: 0, state: state.to_owned(), code: code.to_owned(),
        message: message.to_owned(), path: String::new(),
    });
}
