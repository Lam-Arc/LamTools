//! The handset host's single outgoing ordinary-file task; transport state stays
//! in the shared P2P engine and the existing device-page status stream.
use std::{
    collections::VecDeque,
    sync::{Arc, Mutex, atomic::{AtomicBool, Ordering}},
};
use serde_json::{json, Value};
use sunday_p2p::transfer::{Progress, ProgressSink};
use tokio::sync::Notify;

#[derive(Default)]
pub struct SendBook(Mutex<Inner>);

#[derive(Default)]
struct Inner {
    active: Option<(String, String, Arc<Stop>)>,
    rows: VecDeque<(String, Progress)>,
}

#[derive(Default)]
pub struct Stop {
    pub stopped: AtomicBool,
    changed: Notify,
}

impl Stop {
    pub fn request(&self) {
        self.stopped.store(true, Ordering::Release);
        self.changed.notify_one();
    }

    pub async fn wait(&self) {
        if !self.stopped.load(Ordering::Acquire) {
            self.changed.notified().await;
        }
    }
}

pub struct SendLease {
    book: Arc<SendBook>,
    id: String,
    pub stop: Arc<Stop>,
    finished: bool,
}

impl SendBook {
    pub fn begin(self: &Arc<Self>, id: &str, peer: &str) -> Result<SendLease, String> {
        let mut inner = self.0.lock().unwrap_or_else(|p| p.into_inner());
        if inner.active.is_some() {
            return Err("已有文件正在发送，请等待完成或取消".to_owned());
        }
        if inner.rows.iter().any(|(_, row)| row.transfer_id == id) {
            return Err("文件传输编号已经使用".to_owned());
        }
        let stop = Arc::new(Stop::default());
        inner.active = Some((id.to_owned(), peer.to_owned(), Arc::clone(&stop)));
        if inner.rows.len() >= 16 { inner.rows.pop_front(); }
        inner.rows.push_back((peer.to_owned(), Progress {
            transfer_id: id.to_owned(), direction: "send".to_owned(),
            name: "准备发送文件".to_owned(), total: 0, transferred: 0, percent: 0,
            state: "offered".to_owned(), code: String::new(),
            message: "正在等待文件选择或准备文件".to_owned(), path: String::new(),
        }));
        Ok(SendLease { book: Arc::clone(self), id: id.to_owned(), stop, finished: false })
    }

    pub fn request_cancel(&self, id: &str, peer: &str) -> bool {
        let inner = self.0.lock().unwrap_or_else(|p| p.into_inner());
        if let Some((active_id, active_peer, stop)) = &inner.active {
            if active_id == id && active_peer == peer {
                stop.request();
                return true;
            }
        }
        false
    }

    pub fn snapshot(&self) -> Vec<Value> {
        let inner = self.0.lock().unwrap_or_else(|p| p.into_inner());
        inner.rows.iter().map(|(peer, row)| {
            let mut value = serde_json::to_value(row).unwrap_or_else(|_| json!({}));
            value["id"] = json!(row.transfer_id);
            value["expectedPeer"] = json!(peer);
            value
        }).collect()
    }
}

impl SendLease {
    pub fn sink(&self) -> ProgressSink {
        let book = Arc::clone(&self.book);
        let id = self.id.clone();
        Arc::new(move |mut update| {
            // The remote receipt's PC-local path is not a mobile filepath.
            update.path.clear();
            let mut inner = book.0.lock().unwrap_or_else(|p| p.into_inner());
            if inner.active.as_ref().is_some_and(|(active, _, _)| active == &id) {
                if let Some((_, row)) = inner.rows.iter_mut().find(|(_, row)| row.transfer_id == id) {
                    *row = update;
                }
            }
        })
    }

    /// Complete only a row not already finalized by the shared sender.
    pub fn finish(&mut self, end: &str, message: &str) {
        let mut inner = self.book.0.lock().unwrap_or_else(|p| p.into_inner());
        if let Some((_, row)) = inner.rows.iter_mut().find(|(_, row)| row.transfer_id == self.id) {
            if matches!(row.state.as_str(), "offered" | "transferring") {
                row.state = end.to_owned();
                row.message = message.to_owned();
                if end == "cancelled" { row.code = "file_cancelled".to_owned(); }
            }
        }
        inner.active = None;
        self.finished = true;
    }
}

impl Drop for SendLease {
    fn drop(&mut self) {
        if !self.finished {
            self.stop.request();
            self.finish("cancelled", "文件发送已取消");
        }
    }
}
