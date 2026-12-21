//! Android's ordinary receive projection for the existing transfer engine.
//! All application paths stay inside this module and the native SAF save handler.
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    collections::{HashMap, VecDeque},
    fs,
    io::{Read, Write},
    path::{Component, Path, PathBuf},
    sync::{Arc, Mutex},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use sunday_p2p::file_push::{ActiveFileGrant, OrdinaryFileHandler};
use sunday_p2p::transfer::{self, Progress, ProgressSink, ReceiveTransfers, Receiver, TransferError};

const MAX_PRIVATE_BYTES: u64 = 1024 * 1024 * 1024;
const MAX_UNSAVED: usize = 8;
const MAX_HISTORIC_ROWS: usize = 24;
const READY_LIFETIME: Duration = Duration::from_secs(24 * 60 * 60);
const RECEIPT_BYTES: u64 = 128 * 1024;
const MAX_TOKEN: usize = 128;
const RECEIPTS: &str = "transfer-receipts-v1.json";
type Key = (String, String);

#[derive(Eq, PartialEq, Clone)]
struct Grant { peer: String, generation: u64 }
struct Row {
    peer: String,
    progress: Progress,
    received_path: Option<PathBuf>,
    saved: bool,
    saving: bool,
    at: SystemTime,
}
#[derive(Eq, PartialEq, Clone, Serialize, Deserialize)]
struct Source { name: String, size: u64, version: String }
#[derive(Default)]
struct State {
    active: Option<Grant>, rows: HashMap<Key, Row>, sources: HashMap<Key, Source>,
    terminal_dirty: bool,
}

pub struct AndroidIncomingFiles {
    root: PathBuf,
    limit: u64,
    state: Mutex<State>,
    receiver: ReceiveTransfers,
    events: Mutex<VecDeque<(String, Progress)>>,
    previous_private: Mutex<Vec<PreviousFile>>,
}

fn lock<T>(value: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    value.lock().unwrap_or_else(|e| e.into_inner())
}

impl AndroidIncomingFiles {
    pub fn new(root: PathBuf, trusted: impl Fn(&str) -> bool) -> Arc<Self> {
        Self::restore(root, MAX_PRIVATE_BYTES, trusted)
    }

    #[cfg(test)]
    fn with_limit(root: PathBuf, limit: u64) -> Arc<Self> {
        Self::restore(root, limit, |_| false)
    }

    fn restore(root: PathBuf, limit: u64, trusted: impl Fn(&str) -> bool) -> Arc<Self> {
        let mut previous_private = find_previous_files(&root);
        let state = restore_terminals(&root, trusted);
        previous_private.retain(|staged| !state.rows.values().any(|row| row.received_path.as_ref() == Some(&staged.path)));
        Arc::new(Self { root, limit, state: Mutex::new(state),
            receiver: ReceiveTransfers::default(), events: Mutex::new(VecDeque::new()),
            previous_private: Mutex::new(previous_private) })
    }

    pub fn clear_link(&self) {
        lock(&self.state).active = None;
    }

    pub fn grant(self: &Arc<Self>, peer: String, generation: u64) -> (ActiveFileGrant, OrdinaryFileHandler) {
        let current = Grant { peer, generation };
        lock(&self.state).active = Some(current.clone());
        let book = Arc::clone(self);
        let scope = current.clone();
        let allow: ActiveFileGrant = Arc::new(move || lock(&book.state).active.as_ref() == Some(&scope));
        // Do not put the application's Arc in its own receiver's progress sinks.
        let view = Arc::downgrade(self);
        let origin = current.peer.clone();
        let sink: ProgressSink = Arc::new(move |status| {
            if let Some(book) = view.upgrade() { lock(&book.events).push_back((origin.clone(), status)); }
        });
        let inbox = Receiver::for_peer(&self.root, true, sink, self.receiver.clone(), current.peer.clone());
        let book = Arc::clone(self);
        let handle: OrdinaryFileHandler = Arc::new(move |method, params| book.route(&current, &inbox, method, params));
        (allow, handle)
    }

    fn route(&self, from: &Grant, inbox: &Receiver, method: &str, params: &Value) -> Result<Value, TransferError> {
        let mut view = lock(&self.state);
        if view.active.as_ref() != Some(from) {
            return Err(TransferError::new(transfer::CODE_UNTRUSTED, "这台电脑不再是当前已配对设备"));
        }
        // Hold the small per-inbox gate through each bounded block, so a
        // retired same-peer generation cannot pass a new scope's check.
        if fs::symlink_metadata(&self.root).is_ok_and(|entry| !entry.is_dir() || entry.file_type().is_symlink()) {
            return Err(TransferError::new(transfer::CODE_DISK, "手机私有暂存不可用"));
        }
        self.receiver.sweep_stale();
        self.apply_events(&mut view);
        self.expire_ready(&mut view);
        let mut original = None;
        if method == transfer::METHOD_OFFER {
            if let (Some(id), Some(bytes), Some(name)) = (params["id"].as_str(), params["size"].as_u64(), params["name"].as_str()) {
                let version = params["sourceVersion"].as_str().unwrap_or("");
                if id.len() > MAX_TOKEN || version.len() > MAX_TOKEN {
                    return Err(TransferError::new(transfer::CODE_BAD_REQUEST, "传输编号或来源信息过长"));
                }
                let key = (from.peer.clone(), id.to_owned());
                let source = Source {
                    name: transfer::sanitize_file_name(name)?, size: bytes, version: version.to_owned(),
                };
                if let Some(row) = view.rows.get(&key) {
                    if row.progress.state == "cancelled" {
                        return Err(TransferError::new(transfer::CODE_CANCELLED, "接收方取消了传输"));
                    }
                    if row.progress.state == "completed" {
                        if params["resume"].as_bool() == Some(true) && view.sources.get(&key) == Some(&source) {
                            let receipt = json!({"completed":{"id":id,"name":row.progress.name,"size":row.progress.total}});
                            self.persist(&mut view)?;
                            return Ok(receipt);
                        }
                        return Err(TransferError::new(transfer::CODE_BUSY, "传输编号已经使用"));
                    }
                }
                let existing = view.rows.get(&key).is_some_and(reserved);
                original = Some((key, source));
                if !existing {
                    let in_use = view.rows.values().filter(|row| reserved(row));
                    let allocated = in_use.clone().map(|row| row.progress.total).fold(0u64,u64::saturating_add);
                    let from_previous_run = lock(&self.previous_private).iter().map(|item| item.size)
                        .fold(0u64, u64::saturating_add);
                    if in_use.count() >= MAX_UNSAVED
                        || allocated.saturating_add(bytes).saturating_add(from_previous_run) > self.limit
                    {
                        return Err(TransferError::new(transfer::CODE_DISK, "手机收件暂存空间不足，先保存已有文件"));
                    }
                }
            }
        }
        let result = inbox.handle(method, params);
        self.apply_events(&mut view);
        if result.is_ok() {
            if let Some((key, source)) = original { view.sources.insert(key, source); }
            if method == transfer::METHOD_COMPLETE {
                let key = (from.peer.clone(), params["id"].as_str().unwrap_or("").to_owned());
                if !view.rows.get(&key).is_some_and(|row| row.received_path.is_some() || row.saved) {
                    return Err(TransferError::new(transfer::CODE_DISK, "已接收文件无法进入手机暂存"));
                }
                self.persist(&mut view)?;
            } else if method == transfer::METHOD_CANCEL {
                let _ = self.persist(&mut view);
            }
        }
        result
    }

    pub fn requested_cancel(&self, peer: &str, id: &str) -> bool {
        let mut view = lock(&self.state);
        let changed = self.receiver.cancel_receiving_for_peer(peer, id).is_some();
        self.apply_events(&mut view);
        if changed { let _ = self.persist(&mut view); }
        changed
    }

    pub fn forget_peer(&self, peer: &str) {
        let mut view = lock(&self.state);
        if view.active.as_ref().is_some_and(|grant| grant.peer == peer) { view.active = None; }
        let keys: Vec<_> = view.rows.keys().filter(|(sender, _)| sender == peer).cloned().collect();
        for key in keys {
            let _ = self.receiver.cancel_receiving_for_peer(peer, &key.1);
            if let Some(path) = view.rows.remove(&key).and_then(|row| row.received_path) {
                let _ = fs::remove_file(path);
            }
            view.sources.remove(&key);
        }
        lock(&self.events).retain(|(sender, _)| sender != peer);
        view.terminal_dirty = true;
        let _ = self.persist(&mut view);
    }

    pub fn sweep(&self) {
        let mut view = lock(&self.state);
        self.receiver.sweep_stale();
        self.apply_events(&mut view);
        self.expire_ready(&mut view);
        if self.persist(&mut view).is_ok() { Self::prune_saved(&mut view); }
    }

    fn prune_saved(view: &mut State) {
        for row in view.rows.values_mut().filter(|row| row.saved) {
            if let Some(path) = row.received_path.take() {
                if fs::remove_file(&path).is_err() && path.is_file() { row.received_path = Some(path); }
            }
        }
    }

    fn apply_events(&self, view: &mut State) {
        for (peer, mut update) in lock(&self.events).drain(..) {
            let key = (peer.clone(), update.transfer_id.clone());
            let path = if update.state == "completed" {
                let path = PathBuf::from(&update.path);
                path.strip_prefix(&self.root).ok()
                    .and_then(|name| checked_private_file(&self.root, name, update.total))
            } else { None };
            update.path.clear();
            view.terminal_dirty |= terminal(&update);
            view.rows.insert(key, Row {
                peer, progress: update, saved: false, saving: false, received_path: path, at: SystemTime::now(),
            });
        }
        while view.rows.len() > MAX_HISTORIC_ROWS {
            let Some(key) = view.rows.iter().filter(|(_,row)| !reserved(row))
                .min_by_key(|(_,row)| row.at).map(|(key,_)| key.clone()) else { break };
            if let Some(row) = view.rows.remove(&key) { view.terminal_dirty |= terminal(&row.progress); }
            view.sources.remove(&key);
        }
    }

    fn expire_ready(&self, view: &mut State) {
        self.expire_after(view, READY_LIFETIME);
    }

    fn expire_after(&self, view: &mut State, age_limit: Duration) {
        lock(&self.previous_private).retain(|entry| {
            if entry.updated.elapsed().is_ok_and(|age| age >= age_limit) {
                return fs::remove_file(&entry.path).is_err() && entry.path.is_file();
            }
            true
        });
        for row in view.rows.values_mut() {
            if !row.saving && row.at.elapsed().is_ok_and(|age| age >= age_limit) {
                if let Some(path) = row.received_path.take() {
                    if fs::remove_file(&path).is_err() && path.is_file() { row.received_path = Some(path); }
                    view.terminal_dirty = true;
                }
            }
        }
    }

    fn persist(&self, view: &mut State) -> Result<(), TransferError> {
        if view.terminal_dirty {
            persist_terminals(&self.root, view)
                .map_err(|_| TransferError::new(transfer::CODE_DISK, "手机无法保存收件记录，请检查可用空间"))?;
            view.terminal_dirty = false;
        }
        Ok(())
    }

    pub fn snapshot(&self) -> Vec<Value> {
        let view = lock(&self.state);
        let mut rows: Vec<_> = view.rows.values().collect();
        rows.sort_by_key(|row| row.at);
        rows.into_iter().map(|row| {
            let mut record = serde_json::to_value(&row.progress).unwrap_or_else(|_| json!({}));
            record["id"] = json!(row.progress.transfer_id);
            record["expectedPeer"] = json!(row.peer);
            record["saveState"] = json!(if row.saving { "saving" } else if row.saved { "saved" }
                else if row.received_path.is_some() { "ready" } else { "" });
            record
        }).collect()
    }

    pub fn begin_save(self: &Arc<Self>, peer: &str, id: &str) -> Result<SaveLease, String> {
        let mut view = lock(&self.state);
        self.expire_ready(&mut view);
        let key = (peer.to_owned(), id.to_owned());
        let row = view.rows.get_mut(&key).filter(|row| !row.saving && !row.saved)
            .ok_or_else(|| "这个文件暂时不能保存".to_owned())?;
        let path = row.received_path.clone().filter(|path| path.strip_prefix(&self.root).ok()
            .and_then(|name| checked_private_file(&self.root, name, row.progress.total)).is_some())
            .ok_or_else(|| "这个文件还没有下载完成或已经过期".to_owned())?;
        row.saving = true;
        Ok(SaveLease { book: Arc::clone(self), key, source: path, display: row.progress.name.clone(), finished: false })
    }
}

fn reserved(row: &Row) -> bool {
    row.received_path.is_some() || matches!(row.progress.state.as_str(), "offered" | "transferring")
}

// Persist only terminal rows of this exact TransferBook. No new protocol,
// device registry or business index; in-progress bytes remain owned by Receiver.
#[derive(Serialize, Deserialize)]
struct TerminalReceipt {
    peer: String,
    progress: Progress,
    at: u64,
    source: Option<Source>,
    private_name: Option<PathBuf>,
    saved: bool,
}

fn terminal(progress: &Progress) -> bool {
    matches!(progress.state.as_str(), "completed" | "cancelled")
}

fn restore_terminals(root: &Path, trusted: impl Fn(&str) -> bool) -> State {
    let mut state = State::default();
    if !directory(root) { return state; }
    let receipt = root.join(RECEIPTS);
    let Ok(meta) = fs::symlink_metadata(&receipt) else { return state; };
    if !meta.is_file() || meta.file_type().is_symlink() || meta.len() > RECEIPT_BYTES { return state; }
    let Ok(file) = fs::File::open(receipt) else { return state; };
    let mut raw = Vec::new();
    if file.take(RECEIPT_BYTES + 1).read_to_end(&mut raw).is_err() || raw.len() as u64 > RECEIPT_BYTES { return state; }
    let Ok(rows) = serde_json::from_slice::<Vec<TerminalReceipt>>(&raw) else { return state; };
    for mut entry in rows.into_iter().take(MAX_HISTORIC_ROWS) {
        let Some(at) = UNIX_EPOCH.checked_add(Duration::from_secs(entry.at)) else { continue; };
        if !at.elapsed().is_ok_and(|age| age < READY_LIFETIME)
            || !trusted(&entry.peer) || entry.progress.direction != "receive"
            || entry.progress.transfer_id.is_empty() || entry.progress.transfer_id.len() > MAX_TOKEN
        { continue; }
        let key = (entry.peer.clone(), entry.progress.transfer_id.clone());
        if state.rows.contains_key(&key) { continue; }
        let received_path = match (entry.progress.state.as_str(), entry.saved) {
            ("completed", false) => {
                let Some(path) = entry.private_name.as_deref()
                    .and_then(|name| checked_private_file(root, name, entry.progress.total)) else { continue; };
                let ready = state.rows.values().filter_map(|row| row.received_path.as_ref());
                if ready.clone().count() >= MAX_UNSAVED || ready.clone().any(|existing| existing == &path) { continue; }
                Some(path)
            }
            ("completed", true) | ("cancelled", false) => None,
            _ => continue,
        };
        entry.progress.path.clear();
        if let Some(source) = entry.source { state.sources.insert(key.clone(), source); }
        state.rows.insert(key, Row { peer: entry.peer, progress: entry.progress,
            received_path, saved: entry.saved, saving: false, at });
    }
    state
}

fn persist_terminals(root: &Path, state: &State) -> std::io::Result<()> {
    let mut rows: Vec<_> = state.rows.iter().filter_map(|(key, row)| {
        let name = row.received_path.as_deref().and_then(|path| path.strip_prefix(root).ok());
        if !terminal(&row.progress) || (row.progress.state == "completed" && !row.saved && name.is_none()) {
            return None;
        }
        let mut progress = row.progress.clone();
        progress.path.clear();
        if progress.state == "cancelled" { progress.message = "已取消".into(); }
        Some(TerminalReceipt {
            peer: row.peer.clone(), progress, at: row.at.duration_since(UNIX_EPOCH).ok()?.as_secs(),
            source: state.sources.get(key).cloned(),
            private_name: if row.saved { None } else { name.map(Path::to_owned) }, saved: row.saved,
        })
    }).collect();
    rows.sort_by_key(|row| std::cmp::Reverse(row.at));
    rows.truncate(MAX_HISTORIC_ROWS);
    let bytes = serde_json::to_vec(&rows).map_err(std::io::Error::other)?;
    if bytes.len() as u64 > RECEIPT_BYTES || !directory(root) {
        return Err(std::io::Error::other("unavailable private transfer receipt directory"));
    }
    let pending = root.join("transfer-receipts-v1.tmp");
    let _ = fs::remove_file(&pending);
    let mut file = fs::OpenOptions::new().write(true).create_new(true).open(&pending)?;
    file.write_all(&bytes)?;
    file.sync_all()?;
    drop(file);
    fs::rename(pending, root.join(RECEIPTS))
}

fn directory(path: &Path) -> bool {
    fs::symlink_metadata(path).is_ok_and(|entry| entry.is_dir() && !entry.file_type().is_symlink())
}

fn checked_private_file(root: &Path, relative: &Path, bytes: u64) -> Option<PathBuf> {
    let mut parts = relative.components();
    let Some(Component::Normal(day)) = parts.next() else { return None; };
    let Some(Component::Normal(name)) = parts.next() else { return None; };
    let date = day.to_str()?;
    if parts.next().is_some() || date.len() != 10
        || !date.bytes().enumerate().all(|(i, b)| if i == 4 || i == 7 { b == b'-' } else { b.is_ascii_digit() })
        || !directory(root) || !directory(&root.join(day))
    { return None; }
    let path = root.join(day).join(name);
    let meta = fs::symlink_metadata(&path).ok()?;
    (meta.is_file() && !meta.file_type().is_symlink() && meta.len() == bytes).then_some(path)
}

struct PreviousFile {
    path: PathBuf,
    size: u64,
    updated: SystemTime,
}

// Incomplete/unsaved copies left by a stopped app never bypass the next run's
// quota. Inspect only the original receiver's dated directories inside this
// private app cache. Stale copies are later removed without walking elsewhere.
fn find_previous_files(root: &Path) -> Vec<PreviousFile> {
    if !fs::symlink_metadata(root).is_ok_and(|entry| entry.is_dir() && !entry.file_type().is_symlink()) {
        return Vec::new();
    }
    let Ok(days) = fs::read_dir(root) else { return Vec::new() };
    let mut previous = Vec::new();
    for day in days.flatten() {
        let name = day.file_name();
        let encoded = name.to_string_lossy();
        if encoded.len() != 10 || !encoded.bytes().enumerate().all(|(i, byte)| {
            if i == 4 || i == 7 { byte == b'-' } else { byte.is_ascii_digit() }
        }) { continue; }
        if !day.file_type().is_ok_and(|kind| kind.is_dir() && !kind.is_symlink()) { continue; }
        let Ok(files) = fs::read_dir(day.path()) else { continue };
        for file in files.flatten() {
            let path = file.path();
            let Ok(meta) = fs::symlink_metadata(&path) else { continue };
            if !meta.is_file() || meta.file_type().is_symlink() { continue; }
            previous.push(PreviousFile { path, size: meta.len(), updated: meta.modified().unwrap_or_else(|_| SystemTime::now()) });
        }
    }
    previous
}

pub struct SaveLease {
    book: Arc<AndroidIncomingFiles>,
    key: Key,
    source: PathBuf,
    display: String,
    finished: bool,
}
impl SaveLease {
    pub fn source(&self) -> &Path { &self.source }
    pub fn display(&self) -> &str { &self.display }
    pub fn finish(&mut self, saved: bool) {
        let mut view = lock(&self.book.state);
        if let Some(row) = view.rows.get_mut(&self.key) {
            row.saving = false;
            if saved { row.saved = true; view.terminal_dirty = true; }
        }
        // Record explicit success before deleting the private original.
        if saved && self.book.persist(&mut view).is_ok() {
            AndroidIncomingFiles::prune_saved(&mut view);
        }
        self.finished = true;
    }
}
impl Drop for SaveLease {
    fn drop(&mut self) { if !self.finished { self.finish(false); } }
}

#[cfg(test)]
mod tests {
    use super::*;

    use serde_json::json;
    use std::sync::atomic::{AtomicU64, Ordering};

    fn synthetic_root(label: &str) -> PathBuf {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        std::env::temp_dir().join(format!("inbox-{}-{}-{label}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)))
    }

    fn offer(id: &str, size: u64) -> Value {
        json!({"id":id,"name":"普通合成件.bin","size":size,"resume":true,"sourceVersion":"fixture"})
    }

    #[test]
    fn phone_quota_refuses_a_normal_item_before_it_has_a_private_reservation() {
        let root = synthetic_root("quota");
        let inbox = AndroidIncomingFiles::with_limit(root.clone(), 40);
        let (_, route) = inbox.grant("pc-a".into(), 1);
        assert!(route(transfer::METHOD_OFFER, &offer("above-limit", 41)).is_err());
        assert!(!root.exists());
        assert!(route(transfer::METHOD_OFFER, &offer("filling-quota", 33)).is_ok());
        assert!(route(transfer::METHOD_OFFER, &offer("over-quota", 8)).is_err());
        assert!(inbox.requested_cancel("pc-a", "filling-quota"));
        assert!(route(transfer::METHOD_OFFER, &offer("free-again", 8)).is_ok());
        inbox.requested_cancel("pc-a", "free-again");
    }

    #[test]
    fn switching_between_pcs_does_not_mix_cancel_or_write_for_equal_transfer_ids() {
        let inbox = AndroidIncomingFiles::with_limit(synthetic_root("switch"), 16);
        let (valid_a, a) = inbox.grant("pc-a".into(), 1);
        a(transfer::METHOD_OFFER, &offer("same-id", 4)).unwrap();
        let (_, b) = inbox.grant("pc-b".into(), 2);
        assert!(!valid_a());
        assert_eq!(a(transfer::METHOD_OFFER, &offer("old-link", 1)).unwrap_err().code(), transfer::CODE_UNTRUSTED);
        b(transfer::METHOD_OFFER, &offer("same-id", 3)).unwrap();
        assert!(inbox.requested_cancel("pc-a", "same-id"));
        assert!(b(transfer::METHOD_CHUNK, &json!({"id":"same-id","seq":0,"data":"AQID"})).is_ok());
        let done = b(transfer::METHOD_COMPLETE, &json!({"id":"same-id"})).unwrap();
        assert_eq!(fs::read(done["path"].as_str().unwrap()).unwrap(), [1,2,3]);
        assert!(inbox.begin_save("pc-a", "same-id").is_err());
        let receipt = inbox.begin_save("pc-b", "same-id").unwrap();
        assert_eq!(receipt.display(), "普通合成件 (2).bin");
        assert!(inbox.snapshot().iter().all(|row| row.get("path").is_none()));
    }

    #[test]
    fn same_authenticated_pc_resumes_after_redial_and_lost_completion_is_idempotent() {
        let inbox = AndroidIncomingFiles::with_limit(synthetic_root("resume"), 9);
        let (_, a) = inbox.grant("pc-a".into(), 1);
        a(transfer::METHOD_OFFER, &offer("item", 3)).unwrap();
        a(transfer::METHOD_CHUNK, &json!({"id":"item","seq":0,"data":"CQgH"})).unwrap();
        inbox.clear_link();
        let (valid, retry) = inbox.grant("pc-a".into(), 2);
        assert!(valid());
        assert_eq!(retry(transfer::METHOD_OFFER, &offer("item", 3)).unwrap()["received"], 3);
        assert_eq!(a(transfer::METHOD_COMPLETE, &json!({"id":"item"})).unwrap_err().code(), transfer::CODE_UNTRUSTED);
        retry(transfer::METHOD_COMPLETE, &json!({"id":"item"})).unwrap();
        let ack = retry(transfer::METHOD_OFFER, &offer("item", 3)).unwrap();
        assert_eq!(ack["completed"]["size"], 3);
        assert!(ack["completed"].get("path").is_none());
        assert!(retry(transfer::METHOD_OFFER, &offer("item", 5)).is_err());
        let chosen = inbox.begin_save("pc-a", "item").unwrap();
        let source = chosen.source().to_owned();
        drop(chosen); // Cancel the system picker without losing the normal received file.
        assert_eq!(fs::read(&source).unwrap(), [9,8,7]);
        let mut saved = inbox.begin_save("pc-a", "item").unwrap();
        saved.finish(true);
        assert!(!source.exists());
        assert_eq!(inbox.snapshot()[0]["saveState"], "saved");
    }

    #[test]
    fn previous_process_cache_cannot_bypass_the_same_phone_quota() {
        let root = synthetic_root("restart-quota");
        let day = root.join("2026-12-05");
        fs::create_dir_all(&day).unwrap();
        let old = day.join("synthetic-unclaimed.bin");
        fs::write(&old, [0u8; 5]).unwrap();
        let inbox = AndroidIncomingFiles::with_limit(root, 8);
        let (_, receive) = inbox.grant("pc-a".into(), 1);
        assert!(receive(transfer::METHOD_OFFER, &offer("only-three-left", 4)).is_err());
        lock(&inbox.previous_private)[0].updated = SystemTime::now() - READY_LIFETIME;
        inbox.sweep();
        assert!(!old.exists());
        assert!(receive(transfer::METHOD_OFFER, &offer("freed-space", 8)).is_ok());
    }

    #[test]
    fn late_unfinished_file_cleanup_is_scoped_to_the_private_receiver() {
        let root = synthetic_root("ready-expiry");
        let inbox = AndroidIncomingFiles::with_limit(root, 8);
        let (_, receive) = inbox.grant("pc-a".into(), 1);
        receive(transfer::METHOD_OFFER, &offer("expiring", 1)).unwrap();
        receive(transfer::METHOD_CHUNK, &json!({"id":"expiring","seq":0,"data":"AQ=="})).unwrap();
        let result = receive(transfer::METHOD_COMPLETE, &json!({"id":"expiring"})).unwrap();
        let path = PathBuf::from(result["path"].as_str().unwrap());
        inbox.expire_after(&mut lock(&inbox.state), Duration::ZERO);
        assert!(!path.exists());
        assert!(inbox.begin_save("pc-a", "expiring").is_err());
    }

    fn complete_private_book(book: &Arc<AndroidIncomingFiles>, peer: &str, id: &str) -> PathBuf {
        let (_, call) = book.grant(peer.into(), 1);
        call(transfer::METHOD_OFFER, &offer(id, 1)).unwrap();
        call(transfer::METHOD_CHUNK, &json!({"id":id,"seq":0,"data":"Bw=="})).unwrap();
        let receipt = call(transfer::METHOD_COMPLETE, &json!({"id":id})).unwrap();
        PathBuf::from(receipt["path"].as_str().unwrap())
    }

    #[test]
    fn restart_recovers_trusted_ready_receipt_without_replaying_save_or_double_counting() {
        let root = synthetic_root("recover-restart");
        let sender = "pc-a";
        let path = complete_private_book(&AndroidIncomingFiles::with_limit(root.clone(), 2), sender, "ready");
        let book = AndroidIncomingFiles::restore(root.clone(), 2, |peer| peer == sender);
        assert_eq!(book.snapshot()[0]["saveState"], "ready");
        assert_eq!(fs::read(&path).unwrap(), [7]);
        let (_, call) = book.grant(sender.into(), 9);
        assert_eq!(call(transfer::METHOD_OFFER, &offer("ready", 1)).unwrap()["completed"]["size"], 1);
        assert!(call(transfer::METHOD_OFFER, &offer("fits", 1)).is_ok());
        assert!(book.requested_cancel(sender, "fits"));
        let mut explicit_save = book.begin_save(sender, "ready").unwrap();
        explicit_save.finish(true);
        drop(book);
        let reloaded = AndroidIncomingFiles::restore(root, 2, |peer| peer == sender);
        let list = reloaded.snapshot();
        assert!(!path.exists());
        assert!(list.iter().any(|row| row["id"] == "ready" && row["saveState"] == "saved"));
        assert!(reloaded.begin_save(sender, "ready").is_err());
        let (_, call) = reloaded.grant(sender.into(), 10);
        assert_eq!(call(transfer::METHOD_OFFER, &offer("fits", 1)).unwrap_err().code(), transfer::CODE_CANCELLED);
    }

    #[test]
    fn missing_expired_and_untrusted_entries_are_not_exposed_as_ready() {
        let root = synthetic_root("restart-scope");
        let book = AndroidIncomingFiles::with_limit(root.clone(), 10);
        let missing = complete_private_book(&book, "trusted", "missing");
        let expired = complete_private_book(&book, "trusted", "expired");
        let untrusted = complete_private_book(&book, "forgotten", "foreign");
        fs::remove_file(missing).unwrap();
        {
            let mut view = lock(&book.state);
            view.rows.get_mut(&("trusted".into(), "expired".into())).unwrap().at = SystemTime::now() - READY_LIFETIME;
            view.terminal_dirty = true;
            book.persist(&mut view).unwrap();
        }
        drop(book);
        let reloaded = AndroidIncomingFiles::restore(root, 10, |peer| peer == "trusted");
        assert!(reloaded.snapshot().is_empty());
        assert!(reloaded.begin_save("trusted", "expired").is_err());
        assert!(reloaded.begin_save("forgotten", "foreign").is_err());
        assert!(expired.is_file() && untrusted.is_file()); // private orphan quota/TTL, no export
    }

    #[test]
    fn forget_one_paired_sender_does_not_remove_another_senders_receipt() {
        let root = synthetic_root("restart-forget");
        let book = AndroidIncomingFiles::with_limit(root.clone(), 5);
        let forgotten = complete_private_book(&book, "forgotten", "same");
        let other = complete_private_book(&book, "trusted", "same");
        book.forget_peer("forgotten");
        drop(book);
        let reloaded = AndroidIncomingFiles::restore(root, 5, |peer| peer == "trusted");
        assert!(!forgotten.exists());
        assert_eq!(fs::read(&other).unwrap(), [7]);
        assert_eq!(reloaded.snapshot().len(), 1);
        assert_eq!(reloaded.snapshot()[0]["expectedPeer"], "trusted");
    }
}
