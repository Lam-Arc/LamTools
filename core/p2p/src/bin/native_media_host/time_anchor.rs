use std::{sync::OnceLock, time::Instant};
// The Win32 ABI for these two functions is a single LARGE_INTEGER out slot
// and a BOOL result. Bind them locally, rather than enabling an unrelated
// Performance feature on all transitive Windows runtime dependencies.
#[link(name = "kernel32")]
unsafe extern "system" {
    fn QueryPerformanceCounter(value: *mut i64) -> i32;
    fn QueryPerformanceFrequency(value: *mut i64) -> i32;
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) struct HostAnchor {
    pub origin_us: u64,
    /// Includes conversion rounding and one QPC tick of cross-thread margin.
    pub bracket_us: [u64; 2],
}
impl HostAnchor {
    pub const CLOCK: &'static str = "windows_qpc";
}

static QPC_HZ: OnceLock<Option<u64>> = OnceLock::new();

fn micros(ticks: i64, frequency: u64) -> Option<u64> {
    let ticks = u128::try_from(ticks).ok()?;
    (ticks * 1_000_000)
        .checked_div(frequency.into())?
        .try_into()
        .ok()
}
fn read_qpc(frequency: u64) -> Option<u64> {
    let mut ticks: i64 = 0;
    // Kernel32 writes one initialized stack slot; no borrowed pointer is kept.
    if unsafe { QueryPerformanceCounter(&raw mut ticks) } == 0 {
        return None;
    }
    micros(ticks, frequency)
}
fn frequency() -> Option<u64> {
    *QPC_HZ.get_or_init(|| {
        let mut frequency: i64 = 0;
        if unsafe { QueryPerformanceFrequency(&raw mut frequency) } != 0 && frequency > 0 {
            Some(frequency as u64)
        } else {
            None
        }
    })
}
fn bracket(before: u64, after: u64, frequency: u64) -> Option<HostAnchor> {
    if frequency == 0 {
        return None;
    }
    let interval = after.checked_sub(before)?;
    let tick_margin_us = 1_000_000u64.div_ceil(frequency);
    let bracket_us = [
        before.saturating_sub(tick_margin_us),
        after.checked_add(tick_margin_us)?.checked_add(1)?,
    ];
    Some(HostAnchor {
        origin_us: before + interval / 2,
        bracket_us,
    })
}

/// Windows Rust Instant and CPython time.monotonic_ns both use this machine's
/// QPC, but sample the exact Rust origin between two absolute readings rather
/// than treating separate, sequential calls as simultaneous. Never use this
/// anchor to subtract clocks on different hosts.
pub(super) fn capture_instant(enabled: bool) -> (Instant, Option<HostAnchor>) {
    let Some(hz) = (if enabled { frequency() } else { None }) else {
        return (Instant::now(), None);
    };
    let before = read_qpc(hz);
    let started = Instant::now();
    let after = read_qpc(hz);
    let anchor = before.zip(after).and_then(|(a, b)| bracket(a, b, hz));
    (started, anchor)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bracket_is_conservative_for_quantization_and_slow_sampling() {
        assert_eq!(micros(12_345_678, 10_000_000), Some(1_234_567));
        assert_eq!(micros(-1, 10_000_000), None);
        assert_eq!(micros(1, 0), None);
        assert_eq!(bracket(10, 9, 10_000_000), None);
        assert_eq!(bracket(10, u64::MAX, 10_000_000), None);
        assert_eq!(
            bracket(10, 20, 10_000_000),
            Some(HostAnchor {
                origin_us: 15,
                bracket_us: [9, 22]
            })
        );
    }

    #[test]
    fn real_windows_host_qpc_brackets_rust_origin() {
        let hz = frequency().expect("Windows performance frequency");
        let before = read_qpc(hz).unwrap();
        let (_, a) = capture_instant(true);
        let after = read_qpc(hz).unwrap();
        let a = a.expect("real QPC host anchor");
        assert!(before <= a.origin_us && a.origin_us <= after);
        assert!(a.bracket_us[0] <= a.origin_us && a.origin_us <= a.bracket_us[1]);
        assert_eq!(capture_instant(false).1, None);
    }
}
