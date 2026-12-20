"""Native recognition markers are an input contract, not inferred text separators."""

from types import SimpleNamespace

from lamtools_voice.conversation_speech import _native_markers
from lamtools_voice.dictation_worker import clean


def result(text, tokens, times):
    return SimpleNamespace(text=text, tokens=tokens, timestamps=times)


def test_native_punctuation_follows_the_model_tokens_and_not_token_gaps():
    actual = result("借书，然后回家。", ["借", "书", "，", "然后", "回家", "。"],
                    [0.1, 0.2, 0.7, 1.2, 1.5, 2.0])
    assert _native_markers(actual, clean) == [(3, 700, "，", "借书，"),
                                             (8, 2000, "。", "借书，然后回家。")]

    words = result("借书 然后回家", ["借书", "然后", "回家"], [0.1, 2.4, 5.5])
    assert _native_markers(words, clean) == []


def test_a_rendered_comma_without_a_matching_native_token_is_not_a_boundary():
    preview = result("打开文件，读出标题", ["打开", "文件", "读出", "标题"], [0.1, 0.3, 1.2, 1.5])
    assert _native_markers(preview, clean) == []
