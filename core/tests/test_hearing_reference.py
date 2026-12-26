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
