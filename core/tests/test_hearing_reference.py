"""Synthetic reference timing, gain, dropout and double-talk tests."""

# user:“需考虑‘实时’模式的延迟”+(有同步参考时降回声，保留同一包里的近端语音)
import numpy as np
import pytest
from lamtools_voice.hearing import PlaybackReference


def paired(seed, rate=16000):
    rng = np.random.default_rng(seed)
    size = round(rate * 0.16)
    ref = rng.normal(0, 0.12, size * 24).astype("f")
    voice = rng.normal(0, 0.055, len(ref)).astype("f")
    return ref, voice


def run(samples, ref, rate=16000):
    n = round(rate * 0.16)
    state = PlaybackReference(rate)
    return np.concatenate(
        [
            state.process(samples[i : i + n], ref[i : i + n])
            for i in range(0, len(ref), n)
        ]
    )


@pytest.mark.parametrize("rate", [16000, 48000])
def test_double_talk_does_not_overfit_each_packet(rate):
    ref, voice = paired(407, rate)
    lag = round(0.22 * rate)
    echo = 0.58 * np.r_[np.zeros(lag, "f"), ref[:-lag]]
    output = run(echo + voice, ref, rate)
    # Known delay and stable gain. Measure distortion after acquisition.
    residual = output[rate:] - voice[rate:]
    assert np.std(residual) < 0.00065


def test_reference_disappears_while_near_end_continues():
    ref, voice = paired(172)
    echo = 0.65 * np.r_[np.zeros(1600, "f"), ref[:-1600]]
    echo[12 * 2560 :] = 0
    y = run(echo + voice, ref)
    assert np.array_equal(y[12 * 2560 :], voice[12 * 2560 :])


def test_switching_delay_and_polarity_reacquires_in_same_packet():
    ref, voice = paired(45)
    echo = 0.5 * np.r_[np.zeros(200, "f"), ref[:-200]]
    echo[25600:] = -0.6 * ref[25600 - 1600 : -1600]
    y = run(voice + echo, ref)
    assert np.std((y - voice)[25600:28160]) < 0.004


def test_reset_on_mismatched_block_and_unrelated_input():
    ref, voice = paired(103)
    c = PlaybackReference()
    c.process(ref[:2560], ref[:2560])
    assert np.array_equal(c.process(voice[:2560], ref[:2000]), voice[:2560])
    assert np.array_equal(
        c.process(voice[2560:5120], np.zeros(2560, "f")), voice[2560:5120]
    )
    assert np.array_equal(run(voice, ref), voice)


def test_clean_gain_ramp_can_change_each_packet():
    ref, _ = paired(222)
    gain = np.repeat(np.linspace(0.3, 0.7, 24, dtype="f"), 2560)
    y = run(ref * gain, ref)
    assert np.max(np.abs(y)) < 1.0e-4


@pytest.mark.parametrize("rate", [16000, 48000])
def test_multipath_requires_repeatable_evidence_and_resets(rate):
    # user:“游戏开着外放”+(多条稳定的同步回声可以单独抵消，干净输入应当原样保留)
    ref, voice = paired(9013, rate)
    n = round(rate * 0.16)

    def delayed(seconds):
        lag = round(seconds * rate)
        return np.r_[np.zeros(lag, "f"), ref[:-lag]]

    x = voice + 0.61 * delayed(0.13) - 0.33 * delayed(0.156) + 0.19 * delayed(0.179)
    old = run(x, ref, rate)
    m = PlaybackReference(rate, multipath=True)
    blocks = [m.process(x[i : i + n], ref[i : i + n]) for i in range(0, len(ref), n)]
    y = np.concatenate(blocks)
    assert np.array_equal(y[: 2 * n], old[: 2 * n])
    assert np.std((y - voice)[6 * n :]) < np.std((old - voice)[6 * n :]) * 0.25
    assert np.array_equal(m.process(voice[:n], ref[: n - 2]), voice[:n])
    assert np.array_equal(m.process(x[:n], ref[:n]), old[:n])


@pytest.mark.parametrize("rate", [16000, 48000])
def test_multipath_has_a_bit_exact_fallback_for_one_path_or_unrelated_speech(rate):
    ref, voice = paired(9006, rate)
    n = round(rate * 0.16)
    for x in (voice, voice + 0.62 * ref):
        old = run(x, ref, rate)
        m = PlaybackReference(rate, multipath=True)
        new = np.concatenate(
            [m.process(x[i : i + n], ref[i : i + n]) for i in range(0, len(ref), n)]
        )
        assert np.array_equal(new, old)
