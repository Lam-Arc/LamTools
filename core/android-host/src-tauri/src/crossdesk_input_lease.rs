// A host acknowledgement proves input only for the current local owner, and
// cannot extend the grant beyond a short bound measured from request creation.
use std::time::{Duration, Instant};

// The proof's original 1.1 s maximum age is unchanged. A shorter request
// deadline than a common relay RTT (e.g. 711 ms) previously made every valid
// positive response unusable. Overlap a small bounded number of read-only
// probes, so a fresh reply can arrive before the preceding proof expires.
pub(super) const INPUT_POLL: Duration = Duration::from_millis(250);
pub(super) const INPUT_TIMEOUT: Duration = Duration::from_millis(1050);
pub(super) const INPUT_TTL: Duration = Duration::from_millis(1100);
pub(super) const INPUT_MAX_PENDING: usize = 5;

pub(super) fn input_poll_delay(misses: u32) -> Duration {
    match misses {
        0..=2 => INPUT_POLL,
        3..=5 => Duration::from_millis(500),
        _ => Duration::from_secs(1),
    }
}

#[derive(Clone, Default)]
pub(super) struct InputLease {
    started: bool,
    watching: bool,
    until: Option<Instant>,
    published: bool,
    last_positive_sent: Option<Instant>,
    refused_through: Option<Instant>,
}

impl InputLease {
    pub(super) fn start(&mut self) -> bool {
        if self.started { return false; }
        self.started = true;
        self.watching = true;
        true
    }
    pub(super) fn stop(&mut self) {
        self.watching = false;
        self.until = None;
        self.published = false;
    }
    pub(super) fn watching(&self) -> bool { self.watching }
    pub(super) fn allows(&self, now: Instant) -> bool {
        self.watching && self.until.is_some_and(|until| now < until)
    }
    fn refuse(&mut self, now: Instant) -> Option<bool> {
        self.refused_through = Some(self.refused_through.map_or(now, |old| old.max(now)));
        self.until = None;
        let was_published = std::mem::replace(&mut self.published, false);
        was_published.then_some(false)
    }
    // A clock tick can withdraw the UI witness independently of network
    // completions. Input commands still check allows() against exact expiry.
    pub(super) fn expire(&mut self, now: Instant) -> Option<bool> {
        if self.watching && self.published && !self.allows(now) { self.refuse(now) }
        else { None }
    }
    // Exact native owner/epoch and transport are rechecked by caller after
    // every await. Never use a reply sent before a refusal or expiry to reopen
    // input, even when overlapping requests complete out of order.
    pub(super) fn apply(&mut self, sent: Instant, now: Instant, granted: bool) -> Option<bool> {
        if !self.watching { return None; }
        if !granted || sent > now || now.duration_since(sent) >= INPUT_TIMEOUT {
            return self.refuse(now);
        }
        if let Some(change) = self.expire(now) { return Some(change); }
        if self.refused_through.is_some_and(|cutoff| sent <= cutoff) ||
            self.last_positive_sent.is_some_and(|last| sent <= last) {
            return None;
        }
        self.last_positive_sent = Some(sent);
        self.until = sent.checked_add(INPUT_TTL);
        let value = self.allows(now);
        if value == self.published { return None; }
        self.published = value;
        Some(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn overlapping_711ms_relay_proofs_keep_original_expiry() {
        let t=Instant::now(); let mut lease=InputLease::default(); assert!(lease.start());
        let latency=Duration::from_millis(711);
        assert_eq!(lease.apply(t,t+latency,true),Some(true));
        let sent=t+INPUT_POLL;
        assert_eq!(lease.apply(sent,sent+latency,true),None);
        assert!(lease.allows(t+INPUT_TTL));
        assert!(lease.allows(sent+INPUT_TTL-Duration::from_millis(1)));
        assert!(!lease.allows(sent+INPUT_TTL));
        assert_eq!(lease.expire(sent+INPUT_TTL),Some(false));
    }
    #[test]
    fn refusal_rejects_all_overlapping_positive_replies_sent_before_it() {
        let t=Instant::now(); let mut lease=InputLease::default(); assert!(lease.start());
        assert_eq!(lease.apply(t,t,true),Some(true));
        let refused=t+Duration::from_millis(700);
        assert_eq!(lease.apply(t+INPUT_POLL,refused,false),Some(false));
        assert_eq!(lease.apply(t+Duration::from_millis(500),refused+Duration::from_millis(80),true),None);
        assert!(!lease.allows(refused+Duration::from_millis(80)));
        let fresh=refused+Duration::from_millis(100);
        assert_eq!(lease.apply(fresh,fresh+Duration::from_millis(711),true),Some(true));
    }
    #[test]
    fn old_positive_after_newer_positive_cannot_shorten_or_extend_proof() {
        let t=Instant::now(); let mut lease=InputLease::default(); assert!(lease.start());
        let newer=t+INPUT_POLL;
        assert_eq!(lease.apply(newer,newer+Duration::from_millis(200),true),Some(true));
        assert_eq!(lease.apply(t,t+Duration::from_millis(600),true),None);
        assert!(lease.allows(newer+INPUT_TTL-Duration::from_millis(1)));
        assert!(!lease.allows(newer+INPUT_TTL));
    }
    #[test]
    fn expired_or_very_high_latency_is_never_authority() {
        let t=Instant::now(); let mut lease=InputLease::default(); assert!(lease.start());
        assert_eq!(lease.apply(t,t,true),Some(true));
        let gap=t+INPUT_TTL;
        assert_eq!(lease.expire(gap),Some(false));
        assert!(!lease.allows(gap));
        assert_eq!(lease.apply(t+INPUT_POLL,gap,true),None);
        let new=gap+INPUT_POLL;
        assert_eq!(lease.apply(new,new+Duration::from_millis(2054),true),None);
        assert!(!lease.allows(new+Duration::from_millis(2054)));
        let retry=new+Duration::from_secs(3);
        assert_eq!(lease.apply(retry,retry+Duration::from_millis(711),true),Some(true));
    }
    #[test]
    fn stop_invalidates_delayed_proof_and_requires_new_owner() {
        let t=Instant::now(); let mut old=InputLease::default(); assert!(old.start());
        old.stop(); assert_eq!(old.apply(t,t,true),None); assert!(!old.allows(t)); assert!(!old.start());
        let mut new=InputLease::default(); assert!(new.start()); assert_eq!(new.apply(t,t,false),None);
        assert_eq!(new.apply(t+Duration::from_millis(10),t,true),None);
    }
    #[test]
    fn probe_backoff_is_bounded_after_repeated_failures() {
        assert_eq!(input_poll_delay(0),Duration::from_millis(250));
        assert_eq!(input_poll_delay(3),Duration::from_millis(500));
        assert_eq!(input_poll_delay(6),Duration::from_secs(1));
        assert_eq!(input_poll_delay(u32::MAX),Duration::from_secs(1));
        assert!(INPUT_MAX_PENDING <= 5);
    }
    #[test]
    fn wall_clock_delay_injection_delivers_fresh_711ms_samples() {
        use std::sync::mpsc;
        let (tx,rx)=mpsc::channel();
        for i in 0..4 {
            let tx=tx.clone();
            std::thread::spawn(move || {
                std::thread::sleep(INPUT_POLL * i);
                let sent=Instant::now();
                std::thread::sleep(Duration::from_millis(711));
                tx.send((sent,Instant::now())).unwrap();
            });
        }
        drop(tx); let mut lease=InputLease::default(); assert!(lease.start());
        for (i,(sent,arrived)) in rx.into_iter().enumerate() {
            assert!(arrived.duration_since(sent)>=Duration::from_millis(711));
            if i>0 { assert!(lease.allows(arrived), "The previous proof must still be fresh at next relay response"); }
            let changed=lease.apply(sent,arrived,true);
            assert_eq!(changed,if i==0{Some(true)}else{None});
            assert!(lease.allows(arrived));
        }
    }
}
