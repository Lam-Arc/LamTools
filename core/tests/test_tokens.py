"""Local compaction estimates carry the agreed 2.5x safety factor."""

from __future__ import annotations

from lamtools_core.context_compaction_budget import (
    LOCAL_ESTIMATE_SCALE,
    calibrated_tokens,
)


def test_local_estimate_scale_is_2_5() -> None:
    assert LOCAL_ESTIMATE_SCALE == 2.5


def test_calibration_multiplies_once_and_rounds_up() -> None:
    assert calibrated_tokens(0) == 0
    assert calibrated_tokens(1) == 3
    assert calibrated_tokens(10) == 25


def test_exact_estimator_preserves_ascii_controls_and_unicode_boundaries():
    from math import ceil
    from lamtools_core.tokens import estimate_text_tokens

    def previous(text):
        ascii_chars = cjk_chars = emoji_chars = other_chars = 0
        for ch in text:
            cp = ord(ch)
            if 0x3400 <= cp <= 0x4DBF or 0x4E00 <= cp <= 0x9FFF or 0x3000 <= cp <= 0x303F:
                cjk_chars += 1
            elif cp > 0x1F000:
                emoji_chars += 1
            elif cp < 128:
                ascii_chars += 1
            else:
                other_chars += 1
        return ceil(ascii_chars / 3.5 + cjk_chars / 1.5 + emoji_chars * 2 + other_chars / 2)

    # Every ASCII code point incl NUL, controls, whitespace and DEL, lengths
    # around ceil boundaries, and both sides of each Unicode category range.
    texts = ["", "".join(chr(i) for i in range(128))]
    texts.extend("a" * n for n in range(1, 129))
    texts.extend(chr(i) * 17 for i in range(128))
    for cp in (0x7F, 0x80, 0x2FFF, 0x3000, 0x303F, 0x3040, 0x33FF, 0x3400,
               0x4DBF, 0x4DC0, 0x4DFF, 0x4E00, 0x9FFF, 0xA000,
               0x1EFFF, 0x1F000, 0x1F001, 0x1F600, 0x10FFFF):
        texts.extend((chr(cp), "ASCII\t" + chr(cp) + "a", chr(cp) * 7))
    texts.extend(("a" * 1000000, "你好，世界！", "ASCII代码🙂́"))
    for text in texts:
        assert estimate_text_tokens(text) == previous(text)
        assert estimate_text_tokens(text, fast=True) == ceil(len(text) / 3.2)
