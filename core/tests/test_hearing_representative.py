"""A separate enrollment experiment. No microphones or external actions."""

import sys
from pathlib import Path

import numpy as np
import pytest
from lamtools_voice import hearing_profile as profile


def vectors():
    rng = np.random.default_rng(501)
    positive = rng.normal(scale=0.09, size=(16, 12))
    positive[:11, 0] += 1
    positive[11:, 2] += 1
    negative = rng.normal(scale=0.17, size=(9, 12))
    negative[:, 1] += 1

    def normalize(x):
        return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype("f")

    return normalize(positive), normalize(negative)


# user:“我希望它能认出自然状态下的我”+(校验候选登记独立生效，保持原始输入和默认档案不变)
def test_representative_matches_weighted_fit_and_preserves_default():
    p, n = vectors()
    original = p.copy(), n.copy()
    baseline = profile.fit(p, n)
    candidate = profile.fit(p, n, representative=True)
    default = profile.fit(p, n, representative=False)
    assert all(np.array_equal(default[key], baseline[key]) for key in default)
    assert np.array_equal(original[0], p) and np.array_equal(original[1], n)
    # Compute expected votes independently, using the ordinary solver.
    centrality = [np.median([np.dot(a, b) for b in p]) for a in p]
    indices = sorted(range(len(p)), key=lambda i: -centrality[i])[:5]
    weighted = np.repeat(p[indices], (4, 3, 2, 1, 1), axis=0)
    expected = profile.fit(weighted, n)
    for key in ("owner", "axis", "bias"):
        np.testing.assert_allclose(candidate[key], expected[key], atol=2e-6)
    assert candidate["owner"][0] > baseline["owner"][0]
    assert abs(np.linalg.norm(candidate["axis"]) - 1) < 1e-6


def test_representative_never_bypasses_the_input_minimum():
    p, n = vectors()
    for first, second in [(p[:4], n), (p, n[:4]), (p * np.nan, n)]:
        with pytest.raises(ValueError):
            profile.fit(first, second, representative=True)
    with pytest.raises(ValueError):
        profile.fit(np.zeros_like(p), n, representative=True)
    with pytest.raises(ValueError):
        profile.fit(p, np.ones((6, 5), "f"), representative=True)
    # A tie must give reproducible results without access to evaluation audio.
    tied = np.eye(12, dtype="f")
    expected = profile.fit(np.repeat(tied[:5], (4, 3, 2, 1, 1), axis=0), n)
    actual = profile.fit(tied, n, representative=True)
    np.testing.assert_allclose(actual["axis"], expected["axis"], atol=2e-6)


def test_representative_checks_cosine_on_unit_vectors():
    p, n = vectors()
    baseline = profile.fit(p, n, representative=True)
    scaled = profile.fit(p * np.arange(1, 17)[:, None], n, representative=True)
    for key in baseline:
        np.testing.assert_allclose(baseline[key], scaled[key], atol=2e-6)


@pytest.mark.parametrize("enabled", [False, True])
def test_cli_opt_in_does_not_toggle_pitch_or_replace_an_existing_profile(
    monkeypatch, tmp_path, enabled
):
    seen = []
    real_create = profile.create

    def capture(*args, **kwargs):
        seen.append((args, kwargs))

    monkeypatch.setattr(profile, "create", capture)
    options = [
        "enroll",
        "--assets",
        "assets",
        "--models",
        "voices",
        "--output",
        str(tmp_path / "new"),
        "--target",
        "x.wav",
        "y.wav",
        "z.wav",
        "--background",
        "negative.wav",
    ]
    if enabled:
        options.append("--representative")
    monkeypatch.setattr(sys, "argv", options)
    profile.main()
    assert len(seen) == 1
    args, kwargs = seen[0]
    assert args[0] == tmp_path / "new" and args[-1] == [Path("negative.wav")]
    assert kwargs == {"voice_range": False, "representative": enabled}
    existing = tmp_path / "old"
    existing.mkdir()
    (existing / "trial0.dat").write_bytes(b"saved")
    with pytest.raises(FileExistsError):
        real_create(existing, tmp_path, tmp_path, [], [], representative=enabled)
    assert (existing / "trial0.dat").read_bytes() == b"saved"
