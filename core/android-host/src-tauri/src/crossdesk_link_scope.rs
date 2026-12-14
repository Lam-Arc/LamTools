//! Transport-side prerequisites for an original remote desktop session.
pub(crate) fn admits(
    expected: &str,
    selected: &str,
    authenticated: &str,
    epoch: u64,
    live: bool,
    has_resume: bool,
) -> bool {
    !expected.is_empty()
        && expected == selected
        && expected == authenticated
        && epoch != 0
        && i64::try_from(epoch).is_ok()
        && live
        && has_resume
}

pub(crate) fn current(epoch: u64, current_epoch: u64, live: bool) -> bool {
    epoch != 0 && epoch == current_epoch && live
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paired_authenticated_link_is_eligible_without_chat_or_agent_state() {
        assert!(admits("peer", "peer", "peer", 4, true, true));
    }

    #[test]
    fn unrelated_unproved_or_dead_links_cannot_enter() {
        assert!(!admits("peer", "other", "peer", 4, true, true));
        assert!(!admits("peer", "peer", "other", 4, true, true));
        assert!(!admits("peer", "peer", "peer", 4, true, false));
        assert!(!admits("peer", "peer", "peer", 4, false, true));
        assert!(!admits("peer", "peer", "peer", 0, true, true));
        assert!(!admits("peer", "peer", "peer", u64::MAX, true, true));
    }

    #[test]
    fn teardown_or_generation_change_still_immediately_invalidates_retained_context() {
        assert!(current(4, 4, true));
        assert!(!current(4, 5, true));
        assert!(!current(4, 4, false));
        assert!(!current(0, 0, true));
    }
}
