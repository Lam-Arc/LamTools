from types import SimpleNamespace

from lamtools_voice.hearing import describe, valid_hearing
from lamtools_voice.hearing_tracker import bridge_gaps


def phrase(roles, step=160):
    return [
        (i * step, {"u": "user", "o": "other", "?": "unknown"}[c])
        for i, c in enumerate(roles)
    ]


def test_same_speaker_with_gap():
    assert bridge_gaps(phrase("uu??uu")) == phrase("uuuuuu")
    assert bridge_gaps(phrase("oo?oo")) == phrase("ooooo")


def test_never_bridge_turn_long_gap_or_missing_evidence():
    for sequence in ("uu??oo", "uo?uu", "oo???oo", "uuooouu", "?uuu", "uu?", "??"):
        assert bridge_gaps(phrase(sequence)) == phrase(sequence)
    assert bridge_gaps(phrase("uu?uu", step=500)) == phrase("uu?uu", step=500)


def test_only_new_list_is_mutated():
    original = phrase("uu?uu")
    out = bridge_gaps(original)
    assert original == phrase("uu?uu")
    assert out == phrase("uuuuu")


def test_punctuation_does_not_move_raw_unicode_text():
    n = SimpleNamespace(
        tokens=["你", "好", "，", "▁HELLO", "WORLD", "！"],
        timestamps=[0.4, 0.52, 0.6, 0.8, 0.95, 1.2],
        start_time=0,
        text="你好， HelloWORLD！",
    )
    result = describe(n, n.text, phrase("uuuooooo"), 0, 1450, False)
    assert valid_hearing(result, n.text)
    assert [s["role"] for s in result["spans"]] == ["user", "other"]


def test_no_rewrite_in_later_endpoint():
    begin = phrase("uu?")
    out = bridge_gaps(begin)
    assert bridge_gaps(phrase("uu?uu")) == phrase("uuuuu")
    assert out == phrase("uu?")
