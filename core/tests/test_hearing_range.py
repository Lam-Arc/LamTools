import numpy as np
import pytest
from lamtools_voice import hearing_range as v


def rows(a=0.6, d=0.25, neg=0.3):
    return [
        (
            160 * i,
            i % 2,
            ((a, d, neg), (0.2, -0.1, -0.2), (0.2, -0.1, -0.2), (0.2, -0.1, -0.2)),
        )
        for i in range(6)
    ]


def test_adjacent_dual_vote():
    line = [(i * 160, "other") for i in range(6)]
    assert v.adjust(line, rows())[2][1] == "user"
    assert v.adjust(line, rows()[::2]) == line
    assert v.adjust(line, rows(d=0.01)) == line
    assert v.adjust(line, rows(neg=-0.1)) == line
    assert v.adjust(line, rows()[:2]) == line
    assert v.adjust(line, []) == line
    assert all(role == "other" for _, role in line)


def test_no_opposite_votes_no_missing_anchors():
    line = [(320, "unknown"), (6400, "unknown")]
    assert v.adjust(line, [(t, i, k[::-1] if i else k) for t, i, k in rows()]) == line
    assert v.adjust(line, rows())[1] == line[1]
    assert v.adjust([(1200, "user")], rows()) == [(1200, "user")]


def test_fixed_dimensions_and_causality():
    rng = np.random.default_rng(140)
    blocks = [rng.normal(0, 0.03, 20480).astype("f") for _ in range(12)]

    def embedding(head, x):
        assert len(x) == 10240
        assert np.isfinite(x).all()
        return np.array([1.0, 0.0, 0.0]) if head else np.array([0.0, 1.0, 0.0])

    x = v.make_centers(1, blocks, embedding)
    assert x.shape == (5, 3)
    assert np.allclose(x[:, 0], 1.0)
    with pytest.raises(ValueError):
        v.make_centers(1, [], embedding)


def test_identity_binding_and_corrupt_addon_are_rejected():
    base = np.eye(5, dtype="f")
    ids = [base[0], base[1]]
    pack = {
        f"{kind}{i}": base.copy() for i in range(2) for kind in ("positive", "contrast")
    }
    for i in range(2):
        pack[f"read{i}"] = ids[i].copy()
    assert len(v.restore(pack, ids)) == 2
    for field, value in [
        ("positive0", base * 0),
        ("contrast1", base[:2]),
        ("read1", base[2]),
        ("positive1", base * np.nan),
    ]:
        with pytest.raises(ValueError):
            v.restore(dict(pack, **{field: value}), ids)


def test_reset_bounds_and_confidence():
    import lamtools_voice.hearing_tracker as tracker

    t = tracker.Tracker.__new__(tracker.Tracker)
    t.range_banks = None
    t.reset()
    assert not t.range_observations and not t.range_changes
    t.range_observations.extend(rows())
    t.range_changes.add(160)
    t.reset()
    assert not t.range_observations and not t.range_changes


def test_range_assignment_is_weak_evidence():
    spans = [
        {"start_ms": 320, "role": "user", "confidence": "supported", "text": "开窗"},
        {"start_ms": 1200, "role": "other", "confidence": "supported", "text": "来了"},
        {"start_ms": 2200, "role": "user", "confidence": "supported", "text": "坐下"},
    ]
    meta = {"spans": spans, "end_ms": 3200}
    out = v.mark_uncertain(meta, {320, 480, 1600})
    assert [s["confidence"] for s in out["spans"]] == ["low", "supported", "supported"]
    assert spans[0]["confidence"] == "supported"
    assert v.mark_uncertain(meta, set()) is meta


def test_two_heads_must_match_the_same_pitch_step():
    changes = [(t, i, p[2:] + p[:2] if i else p) for t, i, p in rows()]
    assert v.adjust([(320, "other")], changes) == [(320, "other")]
    assert v.adjust(
        [(320, "unknown")], [(t, i, p[2:] + p[:2]) for t, i, p in rows()]
    ) == [(320, "user")]


def test_shifted_label_cannot_gain_supported_status_via_phrase_vote():
    from types import SimpleNamespace

    from lamtools_voice.hearing import describe

    n = SimpleNamespace(
        text="今天我去购物，回去",
        tokens=list("今天我去购物，回去"),
        start_time=0,
        timestamps=[0.4, 0.6, 0.8, 1, 1.2, 1.4, 1.44, 1.52, 1.72],
    )
    line = [
        (t, "user" if t <= 800 or t == 1120 else "other")
        for t in (400, 480, 560, *range(640, 2080, 160))
    ]
    old = describe(n, n.text, line, 0, 2600, False)
    new = describe(
        n,
        n.text,
        [(t, "user" if t == 1440 else who) for t, who in line],
        0,
        2600,
        False,
    )
    out = v.mark_uncertain(new, {1440}, old)

    def labels(m):
        return [(s["role"], s["confidence"]) for s in m["spans"] for c in s["text"]]

    assert any(who == "other" for who, conf in labels(old))
    assert all(
        a[0] == "user" or b != ("user", "supported")
        for a, b in zip(labels(old), labels(out), strict=True)
    )


def test_strong_opposition_requires_four_consecutive_votes():
    assert v.adjust([(320, "other")], rows()[:3]) == [(320, "other")]
    assert v.adjust([(320, "unknown")], rows()[1:4]) == [(320, "user")]
    assert v.adjust([(320, "other")], rows()[:4]) == [(320, "user")]


def test_change_of_speaker_cannot_borrow_all_votes_from_one_side():
    for role in ("unknown", "other"):
        point = [(320, role)]
        assert v.adjust(point, rows()[2:]) == point
        assert v.adjust(point, rows()[:3]) == point
        assert v.adjust(point, rows()[:2] + rows()[3:]) == point


def test_alternate_pitch_does_not_override_stronger_unshifted_background():
    # user:“朋友插话时，它知道那是朋友”+(背景原声也必须与每个变调候选竞争)
    def centers(first):
        return np.array([[x, np.sqrt(1 - x * x)] for x in first], dtype="f")

    x = np.array([1, 0], dtype="f")
    owner = centers([0.26, 0.15, 0.54, 0.22, 0.28])
    for strongest in (0, 1, 3, 4):
        scores = [0.2] * 5
        scores[strongest] = 0.61
        evidence = v.measure(owner, centers(scores), x)
        assert evidence[1][2] < 0
        obs = [(t, head, evidence) for t, head, _ in rows()]
        line = [(320, "other"), (480, "unknown")]
        assert v.adjust(line, obs) == line
    separated = v.measure(owner, centers([0.2] * 5), x)
    assert v.adjust(
        [(320, "other")], [(t, head, separated) for t, head, _ in rows()]
    ) == [(320, "user")]
