
"""Natural turn completion is independent of the recognizer's internal segment reset."""
import pytest

from lamtools_voice.dictation_turns import TurnCompletion, is_continued, StreamVAD


def emit_at(pattern, preview=lambda t: "帮我把会议改到三点"):
    g = TurnCompletion()
    output = []
    now = 0
    for frames, flag in pattern:
        for _ in range(frames):
            now += 32
            g.note(flag)
            if g.ready(preview(now)):
                output.append(now)
                g.advance()
    return output


@pytest.mark.parametrize("pause", (0, 13, 22, 38))
def test_short_and_medium_pauses_are_part_of_one_request(pause):
    # “改到三点……不，三点半。” Never publish the earlier time.
    cases = emit_at([(70,True), (pause,False), (41, True), (80,False)],
                    lambda t: "改到三点" if t <= (70+38)*32 else "呃，不，改到三点半")
    assert len(cases) == 1
    assert cases[0] >= (70+pause+41)*32 + 1280


def test_90_second_monologue_is_not_broken_at_internal_decoder_cap():
    assert emit_at([(3000,True), (70,False)]) == [3000*32+1344]


def test_two_natural_turns_emitted_once_each():
    pattern = [(85,True),(72,False),(100,True),(87,False)]
    assert emit_at(pattern) == [85*32+1344, (85+72+100)*32+1344]


def test_no_false_done_for_sound_without_transcribed_words():
    assert emit_at([(34,True), (100,False)], lambda t:"") == []
    # Ghost text while the detector has not heard any speech should not
    # send either (the actual implementation ignores empty turns).
    assert emit_at([(200,False)], lambda t:"今天") == []


@pytest.mark.parametrize("sample", ["我想查一下，然后", "看看有没有可以，",
  "我想知道，如果", "请帮我", "是 Michael Jo-", "然后，呃……",
  "it was a project for", "在我们看来，这意味着"])
def test_incomplete_clauses_get_longer_lookahead_not_early_done(sample):
    assert is_continued(sample)
    q=emit_at([(80,True),(50,False)],lambda t:sample)
    assert q==[]


@pytest.mark.parametrize("sample", ["明天下午三点半提醒我。","我去看看。","That's it.",
                                 "我想了解中国文化","对","嗯","连上网络了吗？"])
def test_ordinary_request_or_short_reply_is_not_treated_as_filler(sample):
    assert not is_continued(sample)


def test_vad_resampling_is_continuous_and_bounded_across_packets():
    class MockModel:
        def __init__(self):self.frames=[]
        def is_speech(self,a):
            assert len(a)==512
            self.frames.append(a)
            return bool(a[73] > 0)
        def reset(self):self.frames.clear()
    for rate in [8000,16000,44100,48000,96000]:
        v=MockModel()
        s=StreamVAD(v)
        # Source packets of intentionally odd lengths expose a reset at a chunk boundary.
        cursor=0
        for count in [97,2337,3456,4444,243,57,833,777,rate]:
           frame=[((z%301)/300)-.5 for z in range(cursor,cursor+count)]
           s.push(frame,rate)
           cursor+=count
        # A 16 kHz internal clock is stable and does not drop frames between WebViews.
        assert abs(512*len(v.frames)+s.buffered_size - (cursor*16000//rate)) <= 1
        assert 0<=s.buffered_size<512
        s.reset()
        assert len(v.frames)==0 and s.buffered_size==0


def test_resuming_sound_reserves_time_for_the_neural_detector():
    gate=TurnCompletion()
    for _ in range(50):gate.note(True, .010)
    for _ in range(37):gate.note(False, .0000001)  # 1.184 s, plus onset below
    for _ in range(7):
        gate.note(False, .0004)
        assert not gate.ready("会议改到三点")
    for _ in range(10):gate.note(True, .008)
    for _ in range(55):gate.note(False, .0000001)
    assert gate.ready("会议改到三点，不，三点半")


def test_non_speech_peaks_cannot_delay_completion_forever():
    gate=TurnCompletion()
    for _ in range(15):gate.note(True,.012)
    for _ in range(32):gate.note(False,.00002)
    for i in range(44):gate.note(False,.005 if i%4<2 else .0001)
    assert gate.ready("安静的地方")


def test_quiet_voice_does_not_become_ambient_after_more_than_half_a_second():
    gate=TurnCompletion()
    for _ in range(50):gate.note(True, .012)
    for _ in range(24):gate.note(False, .0000001)  # silence first
    # A long, softly spoken "um" has not yet latched the phonation detector.
    for _ in range(28):
        gate.note(False, .00040)
        assert not gate.ready("我有一个建议")
    for _ in range(15):gate.note(True,.04)
    for _ in range(43):gate.note(False,.0000001)
    assert gate.ready("我有一个建议，嗯，现在不做")
