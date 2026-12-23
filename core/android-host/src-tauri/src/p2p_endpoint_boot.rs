//! One process-owned preparation for the Android Iroh endpoint.
use std::{sync::Mutex, time::Duration};
use tokio::{sync::watch, time::Instant};

pub(crate) const STATE_WAIT_LIMIT: Duration = Duration::from_secs(5);

/// State contention and endpoint readiness have different owners. Only
/// the shared async endpoint uses the caller's remaining dial budget.
pub(crate) struct PreparationDeadline(Instant);

impl PreparationDeadline {
    pub(crate) fn new(deadline: Instant) -> Self { Self(deadline) }

    pub(crate) fn state_wait(&self) -> Instant {
        self.0.min(Instant::now() + STATE_WAIT_LIMIT)
    }

    pub(crate) fn endpoint_wait(&self) -> Instant { self.0 }
}


type Outcome<T> = Option<Result<T, String>>;

/// Ready endpoints are kept for the process. A timed-out UI caller is not
/// the owner and must not cancel preparation or create a second endpoint.
pub(crate) struct EndpointBootstrap<T> {
    slot: Mutex<Option<watch::Receiver<Outcome<T>>>>,
}

impl<T> Default for EndpointBootstrap<T> {
    fn default() -> Self {
        Self { slot: Mutex::new(None) }
    }
}

impl<T: Clone + Send + Sync + 'static> EndpointBootstrap<T> {
    pub(crate) async fn get(
        &self,
        prepare: impl FnOnce() -> Result<T, String> + Send + 'static,
    ) -> Result<T, String> {
        let (mut rx, launch) = {
            let mut slot = self.slot.lock().unwrap_or_else(|error| error.into_inner());
            let adopt = slot.as_ref().is_some_and(|current| match current.borrow().as_ref() {
                Some(result) => result.is_ok(),
                None => current.has_changed().is_ok(),
            });
            if adopt {
                (slot.as_ref().expect("adopted slot").clone(), None)
            } else {
                let (tx, rx) = watch::channel(None);
                *slot = Some(rx.clone());
                (rx, Some(tx))
            }
        };
        if let Some(tx) = launch {
            // Android interface enumeration and framework metadata can block
            // while polling the bind future. They may not occupy a Tokio
            // command worker or a connection/client state lock.
            tokio::task::spawn_blocking(move || {
                tx.send_replace(Some(prepare()));
            });
        }
        loop {
            if let Some(result) = rx.borrow_and_update().as_ref() {
                return result.clone();
            }
            rx.changed().await.map_err(|_| "连接准备中断，请重试。".to_owned())?;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        sync::{atomic::{AtomicUsize, Ordering}, Arc, Barrier},
        time::Duration,
    };

    #[tokio::test]
    async fn quick_start_keeps_its_budget_but_manual_endpoint_is_not_capped_by_mutex_budget() {
        let short = Instant::now() + Duration::from_millis(100);
        let manual = Instant::now() + Duration::from_secs(45);
        assert_eq!(PreparationDeadline::new(short).state_wait(), short);
        assert_eq!(PreparationDeadline::new(short).endpoint_wait(), short);
        let plan = PreparationDeadline::new(manual);
        assert!(plan.state_wait() < manual);
        assert_eq!(plan.endpoint_wait(), manual);
    }

    #[tokio::test]
    async fn concurrent_callers_reuse_one_prepared_value() {
        let shared = EndpointBootstrap::default();
        let runs = AtomicUsize::new(0);
        // Each caller owns a possible factory, but exactly one can start it.
        let r = Arc::new(runs);
        let a = r.clone();
        let b = r.clone();
        let (lhs, rhs) = tokio::join!(
            shared.get(move || { a.fetch_add(1, Ordering::SeqCst); Ok(41) }),
            shared.get(move || { b.fetch_add(1, Ordering::SeqCst); Ok(42) })
        );
        assert_eq!(lhs, rhs);
        assert_eq!(r.load(Ordering::SeqCst), 1);
        assert_eq!(shared.get(|| panic!("ready endpoint must be reused")).await, lhs);
    }

    #[tokio::test]
    async fn caller_timeout_never_kills_or_duplicates_active_preparation() {
        let shared = EndpointBootstrap::default();
        let entered = Arc::new(AtomicUsize::new(0));
        let seen = entered.clone();
        let release = Arc::new(Barrier::new(2));
        let worker = release.clone();
        let first = shared.get(move || {
            seen.fetch_add(1, Ordering::SeqCst);
            worker.wait();
            Ok(41)
        });
        assert!(tokio::time::timeout(Duration::from_millis(25), first).await.is_err());
        // Another unrelated operation still runs even on a single async worker.
        tokio::task::spawn_blocking(move || release.wait()).await.unwrap();
        assert_eq!(shared.get(|| panic!("existing in-flight preparation must survive")).await, Ok(41));
        assert_eq!(entered.load(Ordering::SeqCst), 1);
    }

    #[tokio::test]
    async fn background_bind_uses_the_caller_runtime_for_long_lived_actors() {
        let shared = EndpointBootstrap::default();
        let handle = tokio::runtime::Handle::current();
        let (send, receive) = tokio::sync::oneshot::channel::<()>();
        let (announce, done) = tokio::sync::oneshot::channel::<u8>();
        let ready = shared.get(move || handle.block_on(async move {
            tokio::time::sleep(Duration::from_millis(5)).await;
            tokio::spawn(async move {
                if receive.await.is_ok() { let _ = announce.send(42); }
            });
            Ok(1)
        })).await;
        assert_eq!(ready, Ok(1));
        send.send(()).unwrap();
        assert_eq!(tokio::time::timeout(Duration::from_millis(100), done).await.unwrap().unwrap(), 42);
    }

    #[tokio::test]
    async fn a_real_failure_is_not_cached_and_may_be_retried() {
        let shared = EndpointBootstrap::default();
        let first = shared.get(|| Err("failed".to_owned())).await;
        assert_eq!(first, Err("failed".into()));
        assert_eq!(shared.get(|| Ok(40)).await, Ok(40));
    }

    #[tokio::test]
    async fn worker_teardown_returns_error_and_next_attempt_has_a_clean_slot() {
        let shared = EndpointBootstrap::default();
        assert!(shared.get(|| -> Result<u8, String> { panic!("fixture worker stopped"); }).await.is_err());
        assert_eq!(shared.get(|| Ok(40)).await, Ok(40));
    }
}
