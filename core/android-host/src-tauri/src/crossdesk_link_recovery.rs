use std::time::{Duration, Instant};

const TTL: Duration = Duration::from_secs(30);
pub(super) const MAX_WIRE_INTEGER: u64 = 9_007_199_254_740_991;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(super) enum Phase {
    Observing,
    Closing,
    Ready,
    Claimed(Option<u64>),
}

/// A bounded, exact one-use observation. The native adapter owns the real
/// Client/peer/live proof and invalidates this on pause, exit or revocation.
#[derive(Debug)]
pub(super) struct Scope {
    pub handle: u64,
    pub epoch: u64,
    expires_at: Instant,
    phase: Phase,
}

impl Scope {
    pub fn new(handle: u64, epoch: u64, now: Instant) -> Option<Self> {
        ((1..=MAX_WIRE_INTEGER).contains(&handle) && (1..MAX_WIRE_INTEGER).contains(&epoch))
            .then(|| Self { handle, epoch, expires_at: now + TTL, phase: Phase::Closing })
    }

    pub fn observe(handle: u64, epoch: u64, now: Instant) -> Option<Self> {
        let mut scope = Self::new(handle, epoch, now)?;
        scope.phase = Phase::Observing;
        Some(scope)
    }

    pub fn ready_after_observed_close(&mut self, now: Instant) -> bool {
        self.change(Phase::Observing, Phase::Ready, now)
    }

    pub fn phase(&self, now: Instant) -> Option<Phase> {
        (now < self.expires_at).then_some(self.phase)
    }

    pub fn ready(&mut self, now: Instant) -> bool {
        self.change(Phase::Closing, Phase::Ready, now)
    }

    pub fn claim(&mut self, now: Instant) -> bool {
        self.change(Phase::Ready, Phase::Claimed(None), now)
    }

    pub fn advance(&mut self, next: u64, now: Instant) -> bool {
        self.epoch.checked_add(1) == Some(next) && next <= MAX_WIRE_INTEGER
            && self.change(Phase::Claimed(None), Phase::Claimed(Some(next)), now)
    }

    fn change(&mut self, previous: Phase, next: Phase, now: Instant) -> bool {
        if self.phase(now) != Some(previous) {
            return false;
        }
        self.phase = next;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_after_exact_close_then_one_claim_then_exact_next_epoch() {
        let now = Instant::now();
        let mut scope = Scope::new(52, 12, now).unwrap();
        assert!(!scope.claim(now));
        assert!(scope.ready(now));
        assert!(!scope.ready(now));
        assert!(scope.claim(now));
        assert!(!scope.claim(now));
        assert!(!scope.advance(12, now));
        assert!(!scope.advance(14, now));
        assert!(scope.advance(13, now));
        assert!(!scope.advance(13, now));
        assert_eq!(scope.phase(now), Some(Phase::Claimed(Some(13))));
    }

    #[test]
    fn observing_is_never_a_claim_and_promotion_does_not_extend_expiry() {
        let now = Instant::now();
        let mut scope = Scope::observe(52, 12, now).unwrap();
        assert_eq!(scope.phase(now), Some(Phase::Observing));
        assert!(!scope.claim(now));
        assert!(!scope.ready(now));
        let later = now + TTL - Duration::from_millis(1);
        assert!(scope.ready_after_observed_close(later));
        assert!(!scope.ready_after_observed_close(later));
        assert_eq!(scope.phase(now + TTL), None);
        assert!(!scope.claim(now + TTL));
    }

    #[test]
    fn timeout_is_fail_closed_at_boundary_and_never_wraps() {
        let now = Instant::now();
        let mut scope = Scope::new(52, 12, now).unwrap();
        assert!(scope.ready(now));
        assert!(scope.claim(now + TTL - Duration::from_millis(1)));
        assert_eq!(scope.phase(now + TTL), None);
        assert!(!scope.advance(13, now + TTL));
        assert!(Scope::new(0, 1, now).is_none());
        assert!(Scope::new(1, MAX_WIRE_INTEGER, now).is_none());
    }
}
