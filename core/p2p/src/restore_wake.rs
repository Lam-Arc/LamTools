//! Passive scoped relay recovery for the existing authorized control connection.
//! The owning Join/STOP (or specific authenticated server work) must do its usual
//! trust, current-instance, and pending-request checks; this is a transport hint only.
#![cfg(any(windows, target_os = "android"))]

use iroh::{
    endpoint::{Connection, RelayStatus, RelayWakeEpoch, SelectedRelayKey, WeakConnectionHandle},
    Endpoint, EndpointId, RelayUrl, Watcher,
};
use std::time::{Duration, Instant};
use tokio::sync::watch;

const FRESH_FOR: Duration = Duration::from_secs(3);

fn current(status: &[RelayStatus], url: &RelayUrl) -> Option<RelayWakeEpoch> {
    let mut same = status.iter().filter(|s| s.url()==url);
    let only = same.next()?;
    if same.next().is_some() || !only.is_connected() { return None; }
    Some(only.relay_wake_epoch())
}

#[derive(Debug, PartialEq, Eq)]
struct Cycle { started: u64, consumed: u64, incarnation: u64, armed: Instant }
impl Cycle {
    fn permits(&self, status: RelayWakeEpoch, ping: Instant, now: Instant) -> bool {
        if status.incarnation != self.incarnation || status.outage <= self.started
            || status.outage <= self.consumed || status.outage == u64::MAX {
            return false;
        }
        let (Some(down),Some(up)) = (status.disconnected,status.restored) else { return false };
        self.armed <= down && down < up && up <= ping && ping <= now
            && now.saturating_duration_since(up) <= FRESH_FOR
    }
}

/// A passive witness owned by exactly one authentic Join/session. Not cloneable,
/// does not keep the endpoint or connection alive, does not run a background task.
pub struct RelayWakeSession {
    peer: EndpointId,
    generation: u64,
    connection: WeakConnectionHandle,
    key: SelectedRelayKey,
    latest_home: Box<dyn FnMut() -> Vec<RelayStatus> + Send + Sync>,
    pings: watch::Receiver<Option<Instant>>,
    cycle: Cycle,
}

/// The single observed cycle eligible to wake. Not a permission or request receipt.
#[derive(Debug)]
pub struct WakeCandidate { status: RelayWakeEpoch, ping: Instant }

impl RelayWakeSession {
    /// Register during the existing authenticated Join on the actual current peer/epoch,
    /// while the same exact relay is selected and locally connected. Sends nothing.
    pub fn arm(endpoint: &Endpoint, conn: &Connection, peer: EndpointId, generation: u64) -> Option<Self> {
        if conn.remote_id()!=peer || conn.close_reason().is_some() { return None; }
        let key=conn.selected_relay_key()?;
        let mut home=endpoint.home_relay_status();
        let initial=current(&home.get(),key.url())?;
        if initial.incarnation==0 || initial.incarnation==u64::MAX {return None;}
        let armed=Instant::now();
        let pings=conn.watch_selected_relay_peer_ping(&key)?;
        // Reject scope changes or a pre-arm race rather than borrowing another cycle.
        if current(&home.get(),key.url())? != initial || conn.selected_relay_key()? != key {
            return None;
        }
        Some(Self {
            peer,generation,connection:conn.weak_handle(),key,latest_home:Box::new(move || home.get()),pings,
            cycle:Cycle{started:initial.outage,consumed:initial.outage,incarnation:initial.incarnation,armed}
        })
    }

    /// One capacity-one transport notification. The old RPC/reply must be polled
    /// first by the caller (biased select), and must bound its lifetime. Cancelled
    /// watches do not consume a permit; rejected/stale samples cannot be scheduled.
    pub async fn wait_for_peer_ping(&mut self) -> Option<WakeCandidate> {
        loop {
            // Drop the watch read guard before any Noq/selection lock: the
            // existing driver may publish under its connection mutex.
            let ping = *self.pings.borrow_and_update();
            if let Some(ping) = ping {
                let home=(self.latest_home)();
                if let Some(status)=current(&home,self.key.url()) {
                    if self.cycle.permits(status,ping,Instant::now()) {
                        let conn=self.connection.upgrade()?;
                        if conn.remote_id()!=self.peer || conn.selected_relay_key()? != self.key { return None; }
                        return Some(WakeCandidate {status,ping});
                    }
                } else if home.iter().all(|s|s.url()!=self.key.url()) {
                    return None;
                }
            }
            self.pings.changed().await.ok()?;
        }
    }

    /// Recheck the same actual connection instance, peer, current application
    /// epoch, latest home cycle, exact continuously selected path and fresh hint.
    /// Caller also holds its exact pending waiter/owner/trust scope while supplying
    /// the last synchronous gate; no await, no UI state or request/permission creation.
    /// Unsuccessful scheduling still consumes this outage's attempt.
    pub fn try_schedule(&mut self, candidate:WakeCandidate, live:&Connection,
        peer:EndpointId, epoch:u64,
        with_authorized_exact_owner:impl FnOnce(&mut dyn FnMut()->bool)->bool)->bool {
        if self.peer!=peer || live.remote_id()!=peer || self.generation!=epoch { return false; }
        let Some(owned)=self.connection.upgrade() else {return false};
        if !owned.is_same_live_connection(live) { return false; }
        let mut entered=false;
        let mut scheduled=false;
        let _approved=with_authorized_exact_owner(&mut || {
            if entered {return false;}
            entered=true;
            let home=(self.latest_home)();
            let Some(status)=current(&home,self.key.url()) else {return false};
            if status!=candidate.status || !self.cycle.permits(status,candidate.ping,Instant::now()) {return false;}
            self.cycle.consumed=status.outage;
            scheduled=live.ping_bound_relay_path(&self.key);
            scheduled
        });
        scheduled
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn case()->(Cycle,RelayWakeEpoch,Instant,Instant) {
        let base=Instant::now();
        let c=Cycle{started:4,consumed:4,incarnation:7,armed:base};
        let s=RelayWakeEpoch{incarnation:7,outage:5,disconnected:Some(base+Duration::from_millis(20)),restored:Some(base+Duration::from_secs(1))};
        (c,s,base+Duration::from_millis(1020),base+Duration::from_millis(1030))
    }
    #[test] fn new_cycle_allows_one_attempt_then_a_second_distinct_outage() {
        let (mut c,mut s,p,n)=case();
        assert!(c.permits(s,p,n));c.consumed=5;
        assert!(!c.permits(s,p,n));
        s.outage=6;s.disconnected=Some(n);s.restored=Some(n+Duration::from_millis(100));
        assert!(c.permits(s,n+Duration::from_millis(110),n+Duration::from_millis(130)));
        assert!(!c.permits(s,p,n));
    }
    #[test] fn rejects_stale_early_initial_future_and_expired() {
        let (c,s,p,n)=case();
        for bad in [
            RelayWakeEpoch{incarnation:8,..s},
            RelayWakeEpoch{outage:4,..s},
            RelayWakeEpoch{outage:u64::MAX,..s},
            RelayWakeEpoch{restored:None,..s},
            RelayWakeEpoch{disconnected:None,..s},
            RelayWakeEpoch{disconnected:s.restored,..s},
        ] {assert!(!c.permits(bad,p,n));}
        assert!(!c.permits(s,s.disconnected.unwrap(),n));
        assert!(!c.permits(s,n+Duration::from_secs(1),n));
        assert!(!c.permits(s,p,n+FRESH_FOR));
    }
    #[test] fn delayed_detection_preserves_real_receive_order_without_polling() {
        let (c,s,p,n)=case();
        assert!(c.permits(s,p,n+Duration::from_secs(2)));
        let later=RelayWakeEpoch{outage:s.outage+1,disconnected:Some(n),restored:None,..s};
        assert!(!c.permits(later,p,n+Duration::from_secs(2)));
    }
}
