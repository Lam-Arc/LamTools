// A host acknowledgement proves input only for the current local owner, and
// cannot extend the grant beyond a short bound measured from request creation.
use std::time::{Duration, Instant};

pub(super) const INPUT_POLL: Duration = Duration::from_millis(500);
// 说明：(给跨网确认留出半秒往返时间，仍按请求发起时刻计算原来的 1.1 秒有效期)。
pub(super) const INPUT_TIMEOUT: Duration = Duration::from_millis(550);
pub(super) const INPUT_TTL: Duration = Duration::from_millis(1100);

#[derive(Clone, Default)]
pub(super) struct InputLease {
    started: bool,
    watching: bool,
    until: Option<Instant>,
    published: bool,
}

impl InputLease {
    pub(super) fn start(&mut self) -> bool {
        if self.started {
            return false;
        }
        self.started = true;
        self.watching = true;
        true
    }
    pub(super) fn stop(&mut self) {
        self.watching = false;
        self.until = None;
        self.published = false;
    }
    pub(super) fn watching(&self) -> bool {
        self.watching
    }
    pub(super) fn allows(&self, now: Instant) -> bool {
        self.watching && self.until.is_some_and(|until| now < until)
    }
    // The caller has already reselected the exact handle/epoch after await.
    // A stop does not permit a second observer or a delayed positive reply.
    pub(super) fn apply(&mut self, sent: Instant, now: Instant, granted: bool) -> Option<bool> {
        if !self.watching {
            return None;
        }
        // A scheduling gap across expiry is a real revocation. Do not renew
        // on the same observation: Kotlin must invalidate previously queued
        // native events before a subsequent verified sample may reopen input.
        let expired = self.published && !self.allows(now);
        self.until =
            if !expired && granted && sent <= now && now.duration_since(sent) < INPUT_TIMEOUT {
                sent.checked_add(INPUT_TTL)
            } else {
                None
            };
        let value = self.allows(now);
        if value == self.published {
            return None;
        }
        self.published = value;
        Some(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    // 说明：(跨网确认耗时半秒仍在原有效期内，明确拒绝或过期仍立即停用)。
    #[test]
    fn cross_network_renewal_inside_original_deadline() {
        let t = Instant::now();
        let mut lease = InputLease::default();
        assert!(lease.start());
        assert_eq!(lease.apply(t, t, true), Some(true));
        let sent = t + INPUT_POLL;
        assert_eq!(lease.apply(sent, sent + Duration::from_millis(500), true), None);
        assert!(lease.allows(t + Duration::from_millis(1200)));
        assert!(!lease.allows(sent + Duration::from_millis(1100)));
        assert_eq!(lease.apply(sent + INPUT_POLL, sent + INPUT_POLL, false), Some(false));
        assert!(!lease.allows(sent + INPUT_POLL));
    }
    #[test]
    fn current_proof_renews_but_deny_or_timeout_revokes() {
        let mut lease = InputLease::default();
        let t = Instant::now();
        assert!(!lease.allows(t));
        assert!(lease.start());
        assert!(!lease.start());
        assert_eq!(
            lease.apply(t, t + Duration::from_millis(20), true),
            Some(true)
        );
        assert!(lease.allows(t + INPUT_TTL - Duration::from_millis(1)));
        assert!(!lease.allows(t + INPUT_TTL));
        let next = t + INPUT_POLL;
        assert_eq!(
            lease.apply(next, next + Duration::from_millis(30), true),
            None
        );
        assert!(lease.allows(next + INPUT_TTL - Duration::from_millis(1)));
        let later = next + INPUT_POLL;
        assert_eq!(lease.apply(later, later, false), Some(false));
        assert!(!lease.allows(later));
        assert_eq!(lease.apply(later, later, true), Some(true));
        let timeout = later + INPUT_POLL;
        assert_eq!(
            lease.apply(timeout, timeout + INPUT_TIMEOUT, true),
            Some(false)
        );
        assert!(!lease.allows(timeout + INPUT_TIMEOUT));
    }
    #[test]
    fn expiry_gap_rejects_old_queue_before_reopening() {
        let mut lease = InputLease::default();
        let t = Instant::now();
        assert!(lease.start());
        assert!(lease.watching());
        assert_eq!(lease.apply(t, t, true), Some(true));
        let gap = t + INPUT_TTL;
        assert!(!lease.allows(gap));
        assert_eq!(lease.apply(gap, gap, true), Some(false));
        assert!(!lease.allows(gap));
        let next = gap + INPUT_POLL;
        assert_eq!(lease.apply(next, next, true), Some(true));
    }
    #[test]
    fn stop_invalidates_delayed_proof_and_requires_a_new_owner() {
        let mut old = InputLease::default();
        let t = Instant::now();
        assert!(old.start());
        old.stop();
        assert_eq!(old.apply(t, t, true), None);
        assert!(!old.allows(t));
        assert!(!old.start());
        let mut next = InputLease::default();
        assert!(next.start());
        assert!(!next.allows(t));
        assert_eq!(next.apply(t, t, false), None);
        assert_eq!(next.apply(t + Duration::from_millis(10), t, true), None);
    }
}
