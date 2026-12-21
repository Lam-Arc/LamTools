//! Local cancellation belongs to a UI pairing attempt, never to the current app connection.
use std::{
    collections::HashMap,
    future::Future,
    sync::{Arc, Mutex, Weak},
    time::{Duration, Instant},
};
use tokio::sync::watch;

const CANCELLED: &str = "已取消这一次配对。";
const LOCAL_ATTEMPT_TTL: Duration = Duration::from_secs(125);
const MAX_LOCAL_ATTEMPTS: usize = 64;

struct Entry<T> {
    stop: watch::Sender<bool>,
    linked: Option<Weak<T>>,
    expiry: Instant,
}

pub(crate) struct PairWaitBook<T>(Mutex<HashMap<String, Entry<T>>>);

impl<T> Default for PairWaitBook<T> {
    fn default() -> Self { Self(Mutex::new(HashMap::new())) }
}

pub(crate) struct PairWait<'a, T> {
    book: &'a PairWaitBook<T>,
    id: &'a str,
    stop: watch::Receiver<bool>,
}

fn check_id(id: &str) -> Result<(), String> {
    if id.len() == 32 && id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        Ok(())
    } else {
        Err("配对操作标识不正确。".into())
    }
}

impl<T> PairWaitBook<T> {
    fn entries(&self) -> std::sync::MutexGuard<'_, HashMap<String, Entry<T>>> {
        let mut entries = self.0.lock().unwrap_or_else(|error| error.into_inner());
        let now = Instant::now();
        entries.retain(|_, value| value.expiry > now);
        entries
    }

    pub(crate) fn begin<'a>(&'a self, id: &'a str) -> Result<PairWait<'a, T>, String> {
        check_id(id)?;
        let mut entries = self.entries();
        if let Some(entry) = entries.get(id) {
            return Err(if *entry.stop.borrow() { CANCELLED } else { "这次配对已经提交。" }.into());
        }
        if entries.len() >= MAX_LOCAL_ATTEMPTS {
            return Err("配对操作太频繁，请稍后再试。".into());
        }
        let (stop, rx) = watch::channel(false);
        entries.insert(id.to_owned(), Entry { stop, linked: None, expiry: Instant::now() + LOCAL_ATTEMPT_TTL });
        Ok(PairWait { book: self, id, stop: rx })
    }

    pub(crate) fn cancel(&self, id: &str) -> Result<Option<Arc<T>>, String> {
        check_id(id)?;
        let mut entries = self.entries();
        if let Some(entry) = entries.get_mut(id) {
            entry.stop.send_replace(true);
            return Ok(entry.linked.as_ref().and_then(Weak::upgrade));
        }
        if entries.len() >= MAX_LOCAL_ATTEMPTS {
            return Err("当前没有可取消的这一次配对。".into());
        }
        // Cancel may reach IPC before start. Remember only this bounded
        // local attempt ID (never a device identity or an invitation).
        let (stop, _) = watch::channel(true);
        entries.insert(id.to_owned(), Entry { stop, linked: None, expiry: Instant::now() + LOCAL_ATTEMPT_TTL });
        Ok(None)
    }
}

impl<T> PairWait<'_, T> {
    pub(crate) fn active(&self) -> Result<(), String> {
        if self.stop.has_changed().is_err() || *self.stop.borrow() {
            Err(CANCELLED.into())
        } else {
            Ok(())
        }
    }

    // If cancellation races an accepted Welcome, only this new exact Client
    // may be closed. It cannot close another pairing, saved PC, or viewer.
    pub(crate) fn attach(&self, value: &Arc<T>) -> Result<(), String> {
        let mut entries = self.book.entries();
        let entry = entries.get_mut(self.id).ok_or_else(|| CANCELLED.to_owned())?;
        if *entry.stop.borrow() { return Err(CANCELLED.into()); }
        entry.linked = Some(Arc::downgrade(value));
        Ok(())
    }

    async fn cancelled(&self) {
        let mut rx = self.stop.clone();
        loop {
            if *rx.borrow_and_update() { return; }
            if rx.changed().await.is_err() { return; }
        }
    }
}

pub(crate) async fn until_pair_cancelled<T, F: Future>(
    wait: Option<&PairWait<'_, T>>, future: F,
) -> Result<F::Output, String> {
    if let Some(op) = wait {
        tokio::select! {
            biased;
            _ = op.cancelled() => Err(CANCELLED.into()),
            value = future => Ok(value),
        }
    } else {
        Ok(future.await)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: &str = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
    const B: &str = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

    #[tokio::test]
    async fn before_start_cancel_cannot_turn_into_a_later_dial() {
        let book = PairWaitBook::<u64>::default();
        assert!(book.cancel(A).unwrap().is_none());
        assert!(book.begin(A).is_err());
        assert!(book.begin(B).is_ok());
    }

    #[tokio::test]
    async fn active_wait_is_cancelled_without_waiting_for_a_network_result() {
        let book = PairWaitBook::<u64>::default();
        let op = book.begin(A).unwrap();
        let waiting = until_pair_cancelled(Some(&op), std::future::pending::<()>());
        let (result, _) = tokio::join!(waiting, async { book.cancel(A).unwrap(); });
        assert_eq!(result, Err(CANCELLED.into()));
        assert!(op.attach(&Arc::new(4)).is_err());
    }

    #[test]
    fn late_cancel_points_only_at_the_exact_new_link() {
        let book = PairWaitBook::default();
        let left = book.begin(A).unwrap();
        let right = book.begin(B).unwrap();
        let a = Arc::new(1);
        let b = Arc::new(2);
        left.attach(&a).unwrap();
        right.attach(&b).unwrap();
        assert!(Arc::ptr_eq(&book.cancel(A).unwrap().unwrap(), &a));
        assert!(right.active().is_ok());
    }

    #[test]
    fn invalid_duplicate_and_unbound_attempts_never_gain_a_link() {
        let book = PairWaitBook::<u64>::default();
        assert!(book.cancel("A").is_err());
        assert!(book.begin("short").is_err());
        assert!(book.begin(A).is_ok());
        assert!(book.begin(A).is_err());
        assert!(book.cancel(B).unwrap().is_none());
    }
}
