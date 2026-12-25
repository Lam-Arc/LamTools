from lamtools_core.computer_use.snapshots import SnapshotHistory


def tree(version, *, epoch="A", truncated=False, events=(0, 0)):
    return dict(epoch=epoch, version=version, snapshot=version, truncated=truncated,
                event_before=events[0], event_after=events[1])


def rows(*refs):
    return tuple((ref, ref + " Button long enough to make incremental observations useful") for ref in refs)


def test_incremental_reconstructs_full_projection_after_skipping_version():
    history = SnapshotHistory()
    original = rows("e1", "e2", "e3", "e4", "e5", "e6", "e7", "e8")
    full = history.observe(11, tree(1), 260, original, None)
    changed = rows("e1", "e3", "e4", "e6", "e7", "e8", "e9", "e5")
    history.observe(11, tree(2), 260, original, full.snapshot.token)
    delta = history.observe(11, tree(3), 260, changed, full.snapshot.token)
    assert delta.mode == "delta"
    assert delta.apply(full.snapshot) == changed
    assert delta.removed == ("e2",)
    assert delta.order is not None
    assert delta.updated == (changed[6],)


def test_full_on_cross_window_restart_limits_or_event_race():
    history = SnapshotHistory(capacity=4)
    original = rows("e1", "e2", "e3", "e4")
    first = history.observe(11, tree(1), 260, original, None)
    base = first.snapshot.token
    assert history.observe(22, tree(2), 260, original, base).mode == "full"
    assert history.observe(11, tree(2, epoch="B"), 260, original, base).mode == "full"
    assert history.observe(11, tree(3), 100, original, base).mode == "full"
    assert history.observe(11, tree(4, truncated=True), 260, original, base).mode == "full"
    assert history.observe(11, tree(5, events=(1, 2)), 260, original, base).mode == "full"
    assert history.observe(11, tree(6), 260, original, base).mode == "full"


def test_unchanged_requires_fresh_projection_not_event_count():
    history = SnapshotHistory()
    original = rows("e1", "e2", "e3", "e4")
    first = history.observe(11, tree(1), 260, original, None)
    unchanged = history.observe(11, tree(2), 260, original, first.snapshot.token)
    assert unchanged.mode == "delta"
    assert "unchanged" in unchanged.render()
    assert unchanged.apply(first.snapshot) == original
    # A provider can omit events. Always diff the actual observed rows.
    changed = original[:-1] + (("e4", "e4 Button renamed"),)
    changed_delta = history.observe(11, tree(3), 260, changed, unchanged.snapshot.token)
    assert changed_delta.apply(unchanged.snapshot) == changed
    assert changed_delta.updated == (changed[-1],)


def test_secure_node_name_is_never_projected():
    from lamtools_core.computer_use.tools import _format_nodes
    row = _format_nodes([dict(ref="e7", role="Edit", name="private test value", secure=True,
                              bounds=[1, 2, 3, 4])])
    assert "private test value" not in row
    assert "secure" in row
