//! Conservative Windows-only edge detector for an existing control link.
use std::sync::Arc;

/// Local identity of one already-committed native binding. This token never
/// crosses IPC and carries no identity, address, key, lease string or authority.
#[derive(Clone)]
pub struct ScopeEpoch(Arc<()>);

impl ScopeEpoch {
    pub fn new() -> Self {
        Self(Arc::new(()))
    }
}

impl PartialEq for ScopeEpoch {
    fn eq(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.0, &other.0)
    }
}
impl Eq for ScopeEpoch {}

pub(crate) struct Edge<P: Eq> {
    key: Option<P>,
    connected: bool,
    armed: Option<ScopeEpoch>,
}

impl<P: Eq + Clone> Edge<P> {
    pub(crate) fn new() -> Self {
        Self { key: None, connected: false, armed: None }
    }

    pub(crate) fn invalidate(&mut self) {
        self.key = None;
        self.connected = false;
        self.armed = None;
    }

    pub(crate) fn invalidate_if(&mut self, obsolete: impl FnOnce(&P) -> bool) {
        if self.key.as_ref().is_some_and(obsolete) {
            self.invalidate();
        }
    }

    // State from the true local home-relay watcher only. If the selected
    // path/URL changed, disappeared, or never showed an explicit outage,
    // no wake is synthesized. The scope is learned only on the falling edge.
    pub(crate) fn observe(
        &mut self,
        sample: Option<(P, bool)>,
        scope_at_loss: impl FnOnce() -> Option<ScopeEpoch>,
    ) -> Option<(P, ScopeEpoch)> {
        let Some((key, up)) = sample else {
            self.invalidate();
            return None;
        };
        if self.key.as_ref() != Some(&key) {
            self.key = Some(key);
            self.connected = up;
            self.armed = None;
            return None;
        }
        let previous = self.connected;
        self.connected = up;
        if previous && !up {
            self.armed = scope_at_loss();
        } else if !previous && up {
            return self.armed.take().map(|epoch| (key, epoch));
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn initial_online_idle_recovery_missing_or_new_path_never_fire() {
        let mut edge = Edge::new();
        let old = (1, "relay-a");
        let new_route = (1, "relay-b");
        let same_relay_new_path = (2, "relay-a");
        let scope = ScopeEpoch::new();
        assert!(edge.observe(Some((old, false)), || Some(scope.clone())).is_none());
        assert!(edge.observe(Some((old, true)), || Some(scope.clone())).is_none());
        assert!(edge.observe(Some((old, false)), || None).is_none());
        assert!(edge.observe(Some((old, true)), || Some(scope.clone())).is_none());
        for change in [None, Some((new_route, true)), Some((same_relay_new_path, true))] {
            assert!(edge.observe(Some((old, false)), || Some(scope.clone())).is_none());
            assert!(edge.observe(change, || Some(scope.clone())).is_none());
            assert!(edge.observe(Some((old, true)), || Some(scope.clone())).is_none());
        }
    }

    #[test]
    fn one_actual_outage_once_repeat_again_same_scope_and_skip_replacement() {
        let mut edge = Edge::new();
        let path = (1, "relay-a");
        let same = ScopeEpoch::new();
        let replaced = ScopeEpoch::new();
        assert!(edge.observe(Some((path, true)), || None).is_none());
        for _ in 0..2 {
            assert!(edge.observe(Some((path, false)), || Some(same.clone())).is_none());
            // A duplicate down update must not replace the original recorded scope.
            assert!(edge.observe(Some((path, false)), || Some(replaced.clone())).is_none());
            // The same selected PathId and closure of an unrelated path
            // do not change this old relay's lifetime.
            edge.invalidate_if(|tracked| tracked.0 != path.0);
            edge.invalidate_if(|tracked| tracked.0 == 9);
            let (found, saved) = edge.observe(Some((path, true)), || None).unwrap();
            assert_eq!(found, path);
            assert!(saved == same);
            assert!(saved != replaced);
            assert!(edge.observe(Some((path, true)), || Some(same.clone())).is_none());
        }
    }
    #[test]
    fn path_invalidations_prevent_finishing_an_armed_cycle() {
        let mut edge=Edge::new();
        let path=(1,"one");
        let owner=ScopeEpoch::new();
        let _=edge.observe(Some((path,true)),||None);
        let _=edge.observe(Some((path,false)),||Some(owner));
        edge.invalidate_if(|key| key.0!=2); // Another PathId was selected.
        assert!(edge.observe(Some((path,true)),||None).is_none());
    }
}
