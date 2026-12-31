use std::{
    error::Error,
    io,
    net::TcpListener,
    process::Child,
    sync::{
        atomic::{AtomicBool, Ordering},
        Mutex,
    },
};

type StartupResult<T> = Result<T, Box<dyn Error>>;

#[derive(Default)]
pub(crate) struct BackendState {
    pub(crate) api_base: Mutex<Option<String>>,
    startup_error: Mutex<Option<String>>,
    pub(crate) child: Mutex<Option<Child>>,
    #[cfg(windows)]
    pub(crate) backend_job: Mutex<Option<std::os::windows::io::OwnedHandle>>,
    pub(crate) quitting: AtomicBool,
}

// user:“优化现有的，但是不加新功能”+(重启期间撤下旧地址，重启失败后明确告知调用方。)
impl BackendState {
    pub(crate) fn endpoint(&self) -> Result<String, String> {
        let base = self.api_base.lock().map_err(|_| "backend state lock failed")?;
        if self.quitting.load(Ordering::SeqCst) {
            return Err("app is quitting".into());
        }
        if let Some(address) = base.as_ref() {
            return Ok(address.clone());
        }
        let error = self.startup_error.lock().map_err(|_| "backend state lock failed")?;
        Err(error.clone().unwrap_or_else(|| "backend not yet started".to_owned()))
    }

    pub(crate) fn publish(&self, address: &str) -> bool {
        let Ok(mut base) = self.api_base.lock() else { return false };
        if self.quitting.load(Ordering::SeqCst) { return false; }
        if let Ok(mut error) = self.startup_error.lock() {
            *error = None;
        }
        *base = Some(address.to_owned());
        true
    }

    // The watcher holds the child lock until the address and process job are retired.
    pub(crate) fn withdraw(&self) -> Option<String> {
        self.api_base.lock().ok()?.take()
    }

    pub(crate) fn fail(&self, reason: String) -> bool {
        let Ok(base) = self.api_base.lock() else { return false };
        if self.quitting.load(Ordering::SeqCst) || base.is_some() { return false; }
        if let Ok(mut error) = self.startup_error.lock() {
            *error = Some(reason);
        }
        true
    }
}

pub(crate) fn pick_port(preferred: Option<u16>, dev_port: Option<u16>) -> io::Result<u16> {
    // Port zero asks the OS to allocate a port. Never publish zero itself.
    for port in [preferred, dev_port].into_iter().flatten() {
        if port != 0 && TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return Ok(port);
        }
    }
    Ok(TcpListener::bind("127.0.0.1:0")?.local_addr()?.port())
}

pub(crate) fn probe_while_running(
    mut check: impl FnMut() -> StartupResult<()>,
    probe: impl FnOnce() -> bool,
) -> StartupResult<bool> {
    check()?;
    if !probe() { return Ok(false); }
    check()?;
    Ok(true)
}

pub fn retry_port_conflict<T>(mut start: impl FnMut() -> StartupResult<T>, mut cleanup: impl FnMut()) -> StartupResult<T> {
    // user:“调查并检修 constant 内 sunday 出现过的所有报错，整理并给出方案，然后修复，不要出错”+(空闲端口检查与后端监听之间存在竞争，只有确认的端口冲突才清理重试，最多三次)。
    for attempt in 0..3 {
        match start() {
            Ok(value) => return Ok(value),
            Err(error) => {
                let conflict = error.downcast_ref::<io::Error>()
                    .is_some_and(|cause| cause.kind() == io::ErrorKind::AddrInUse);
                if !conflict || attempt == 2 { return Err(error); }
                cleanup();
            }
        }
    }
    unreachable!("bounded startup loop always returns")
}

pub fn exited_backend_error(port: u16, status: impl std::fmt::Display) -> Box<dyn Error> {
    match TcpListener::bind(("127.0.0.1", port)) {
        Err(error) if error.kind() == io::ErrorKind::AddrInUse =>
            io::Error::new(io::ErrorKind::AddrInUse, format!("backend exited ({status}); port {port} was taken")).into(),
        _ => io::Error::other(format!("backend exited before readiness ({status})")).into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;

    #[test]
    fn recovery_withdraws_the_address_and_keeps_terminal_failure_visible() {
        let state = BackendState::default();
        assert!(state.publish("http://127.0.0.1:81"));
        let previous = state.withdraw();
        assert_eq!(previous.as_deref(), Some("http://127.0.0.1:81"));
        assert_eq!(state.endpoint().unwrap_err(), "backend not yet started");
        assert!(state.fail("restart failed".to_owned()));
        assert_eq!(state.endpoint().unwrap_err(), "restart failed");
        assert!(state.api_base.lock().unwrap().is_none());
    }

    #[test]
    fn stale_failure_cannot_hide_a_replacement_or_override_quitting() {
        let state = BackendState::default();
        assert!(state.publish("http://127.0.0.1:81"));
        state.withdraw();
        assert!(state.publish("http://127.0.0.1:82"));
        assert!(!state.fail("late failure".to_owned()));
        assert_eq!(state.endpoint().unwrap(), "http://127.0.0.1:82");
        state.quitting.store(true, Ordering::SeqCst);
        state.withdraw();
        assert!(!state.publish("http://127.0.0.1:83"));
        assert!(!state.fail("shutdown".to_owned()));
        assert_eq!(state.endpoint().unwrap_err(), "app is quitting");
    }

    #[test]
    fn a_successful_probe_needs_a_live_child_before_and_after_the_response() {
        let running = Cell::new(true);
        let check = || -> StartupResult<()> {
            if running.get() { Ok(()) } else { Err("gone".into()) }
        };
        assert!(!probe_while_running(check, || false).unwrap());
        assert!(probe_while_running(check, || true).unwrap());
        let result = probe_while_running(check, || {
            running.set(false);
            true
        });
        assert_eq!(result.unwrap_err().to_string(), "gone");
        assert!(probe_while_running(check, || panic!("child already exited")).is_err());
    }

    #[test]
    fn zero_or_busy_preferences_use_an_assigned_port() {
        let occupied = TcpListener::bind("127.0.0.1:0").unwrap();
        let busy = occupied.local_addr().unwrap().port();
        assert_ne!(pick_port(None, Some(0)).unwrap(), 0);
        let fallback = pick_port(Some(busy), Some(busy)).unwrap();
        assert_ne!(fallback, 0);
        assert_ne!(fallback, busy);
    }

    // user:“调查并检修 constant 内 sunday 出现过的所有报错，整理并给出方案，然后修复，不要出错”+(启动端口竞争可有限重试；其他失败立即保留原因，重试前须清理上次进程)。
    #[test]
    fn retries_address_conflict_after_cleanup() {
        let starts = Cell::new(0);
        let cleanups = Cell::new(0);
        let result = retry_port_conflict(|| {
            starts.set(starts.get() + 1);
            if starts.get() == 1 { return Err(io::Error::from(io::ErrorKind::AddrInUse).into()); }
            assert_eq!(cleanups.get(), 1);
            Ok("ready")
        }, || cleanups.set(cleanups.get() + 1));
        assert_eq!(result.unwrap(), "ready");
        assert_eq!(starts.get(), 2);
    }

    #[test]
    fn repeated_conflicts_stop_after_three_attempts() {
        let starts = Cell::new(0);
        let result: StartupResult<()> = retry_port_conflict(|| {
            starts.set(starts.get() + 1);
            Err(io::Error::from(io::ErrorKind::AddrInUse).into())
        }, || {});
        assert!(result.is_err());
        assert_eq!(starts.get(), 3);
    }

    #[test]
    fn other_startup_failures_are_not_retried() {
        let starts = Cell::new(0);
        let result: StartupResult<()> = retry_port_conflict(|| {
            starts.set(starts.get() + 1);
            Err(io::Error::from(io::ErrorKind::PermissionDenied).into())
        }, || panic!("non-retryable failure must stay intact"));
        assert_eq!(result.unwrap_err().downcast_ref::<io::Error>().unwrap().kind(), io::ErrorKind::PermissionDenied);
        assert_eq!(starts.get(), 1);
    }

    #[test]
    fn exited_child_with_occupied_port_is_a_conflict() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let error = exited_backend_error(listener.local_addr().unwrap().port(), 3);
        assert_eq!(error.downcast_ref::<io::Error>().unwrap().kind(), io::ErrorKind::AddrInUse);
    }
}
