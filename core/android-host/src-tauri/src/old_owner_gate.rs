use std::sync::Arc;

// The runtime constructs this predicate from TerminalOwner and the exact
// Client selected by P2pState. No caller can manufacture a TerminalOwner.
#[allow(clippy::too_many_arguments)]
pub(super) fn matches<T, E>(
    witnessed_client: &Arc<T>, actual_client: &Arc<T>, witnessed_source: &Arc<E>, current_source: &Arc<E>,
    old_epoch: u64, selected_epoch: u64, checked_call_epoch: u64,
    witnessed_id: &str, strict_stop_id: &str,
    paired_peer: &str, expected_peer: &str, authenticated_peer: &str,
    old_observing: bool, client_live: bool, owner_active_recovery: bool,
) -> bool {
    old_epoch > 0 && old_epoch == selected_epoch && old_epoch == checked_call_epoch
        && old_epoch <= 9_007_199_254_740_991
        && !witnessed_id.is_empty() && witnessed_id == strict_stop_id
        && !paired_peer.is_empty() && paired_peer == expected_peer && paired_peer == authenticated_peer
        && Arc::ptr_eq(witnessed_client, actual_client)
        && Arc::ptr_eq(witnessed_source, current_source)
        && old_observing && client_live && owner_active_recovery
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Owner {
        client: Arc<()>, source: Arc<()>, epoch: u64, session: &'static str, peer: &'static str,
    }
    fn test(r: &Owner, c: &Owner, phased: bool, live: bool, permitted: bool) -> bool {
        matches(&r.client,&c.client,&r.source,&c.source,r.epoch,c.epoch,c.epoch,
            r.session,c.session,r.peer,c.peer,"p",phased,live,permitted)
    }
    fn pair() -> (Owner,Owner) {
        let c=Arc::new(());
        let s=Arc::new(());
        (Owner{client:c.clone(),source:s.clone(),epoch:2,session:"original",peer:"p"},
         Owner{client:c,source:s,epoch:2,session:"original",peer:"p"})
    }
    #[test] fn actual_owned_client_and_observation() {
        let (r,c)=pair(); assert!(test(&r,&c,true,true,true));
        assert!(!matches(&r.client,&c.client,&r.source,&c.source,2,2,3,"original","original","p","p","p",true,true,true));
    }
    #[test] fn stale_hidden_closed_or_revoked_control_does_not_hint() {
        let (r,c)=pair();
        for (phased,live,permitted) in [(false,true,true),(true,false,true),(true,true,false)] {
            assert!(!test(&r,&c,phased,live,permitted));
        }
    }
    #[test] fn same_endpoint_new_connection_or_selection_is_not_old_one() {
        let (r,mut c)=pair();
        c.client=Arc::new(());
        assert!(!test(&r,&c,true,true,true));
        c.client=Arc::clone(&r.client);
        c.source=Arc::new(());
        assert!(!test(&r,&c,true,true,true));
        c.source=Arc::clone(&r.source);
        c.epoch+=1;
        assert!(!test(&r,&c,true,true,true));
    }
    #[test] fn same_link_other_session_or_wrong_peer_is_not_granted() {
        let (r,mut c)=pair();
        c.session="different";
        assert!(!test(&r,&c,true,true,true));
        c.session=r.session;
        c.peer="different";
        assert!(!test(&r,&c,true,true,true));
    }
}
