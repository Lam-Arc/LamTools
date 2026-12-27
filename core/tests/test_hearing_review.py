"""Native response revision tests. No microphone, network, or model package required."""

import math
from types import SimpleNamespace as NS

import numpy as np
import pytest
from lamtools_voice import hearing_review as hr


def phrase(text="我正在整理资料", role="user", confidence="supported"):
    last = 2600
    n = NS(
        tokens=[" " + t for t in text],
        timestamps=[0.36 + 0.2 * i for i in range(len(text))],
        start_time=0.0,
        text=text,
        ys_probs=[-2.0] * len(text),
    )
    m = {
        "start_ms": 0,
        "end_ms": last,
        "boundary": "native_endpoint",
        "spans": [
            {"role": role, "confidence": confidence, "text": text, "start_ms": 360}
        ],
    }
    return n, m


def rerun(model, text="我正在整理资料", **kwargs):
    n, m = phrase(text, **kwargs)
    q = hr.Review(model)
    q.accept(np.zeros(41600, dtype="f"))
    return q.finalize(n, m, [])


def test_only_weak_supported_han_in_registered_speech():
    assert rerun(lambda x: "我正在梳理资料")["spans"][0]["text"] == "我正在梳理资料"
    for role, confidence in [
        ("unknown", "unknown"),
        ("other", "supported"),
        ("user", "low"),
    ]:

        def no_call(audio):
            pytest.fail("unqualified segment sent to second decoder")

        assert (
            rerun(no_call, role=role, confidence=confidence)["spans"][0]["text"]
            == "我正在整理资料"
        )
    for alt in [
        "我正在整理资料。",
        "我正在整理资料别走",
        "我去另一边去了",
        "",
        "我正在A理资料",
    ]:
        assert rerun(lambda x, value=alt: value)["spans"][0]["text"] == "我正在整理资料"


def test_no_mixed_speaker_or_manual_tail_or_long_turn_or_missing_scores():
    def fail(_):
        pytest.fail("unexpected second pass")

    q = hr.Review(fail)
    q.accept([0.0] * 160000)
    assert len(q.audio) <= 16000 * 7
    q = hr.Review(fail)
    q.accept([0.0] * 41600)
    n, m = phrase()
    mixed = dict(
        m,
        spans=[
            dict(m["spans"][0], text="我正在"),
            dict(m["spans"][0], role="other", text="整理资料", start_ms=900),
        ],
    )
    for v in [mixed, dict(m, boundary="stop"), dict(m, end_ms=7600)]:
        assert q.finalize(n, v, []) == v
    for scores in [[], [-0.1] * 7, [math.nan] * 7, [-0.01] * 4 + [-0.9] * 3, None]:
        n.ys_probs = scores
        assert q.finalize(n, m, []) == m
    n, m = phrase()
    assert hr.Review(fail).finalize(n, m, []) == m


def test_recheck_fault_is_latched_and_order_preserved():
    calls = []

    def bad(x):
        calls.append(len(x))
        raise RuntimeError("decoder unavailable")

    q = hr.Review(bad)
    n, m = phrase()
    q.accept([0.0] * (2600 * 16))
    assert q.finalize(n, m, []) == m
    assert q.finalize(n, m, []) == m
    assert calls == [2600 * 16]
    assert not q.enabled


def test_keep_alignment_and_word_boundary():
    n, m = phrase()
    n.ys_probs = [-0.1, -0.1, -2, -2, -2, -0.1, -0.1]
    q = hr.Review(lambda x: "他正在梳理资料")
    q.accept([0.0] * 41600)
    got = q.finalize(n, m, [])
    assert got["spans"][0]["text"] == "我正在梳理资料"
    assert got["spans"][0]["start_ms"] == 360 and m["spans"][0]["text"] == n.text
    assert got["end_ms"] == 2600


def test_unresolved_final_token_keeps_low_confidence_and_never_joins_a_reply():
    n, m = phrase("我们回家坐车")
    n.ys_probs = []
    m["spans"] = [
        dict(m["spans"][0], text="我们回家坐"),
        {"role": "unknown", "confidence": "unknown", "text": "车", "start_ms": 1360},
    ]
    line = [(t, "user" if t <= 960 else "unknown") for t in range(0, 1920, 160)]
    assert hr.Review(None).finalize(n, m, line) == m
    q = hr.Review(lambda _: "")
    q.accept([0.0] * 41600)
    final = q.finalize(n, m, line)
    assert final["spans"][1] == dict(m["spans"][1], role="user", confidence="low")
    assert q.finalize(n, m, []) == m
    assert q.finalize(n, m, line[:6] + [(960, "other")] + line[7:]) == m
    for t in "嗯好停":
        n.tokens[-1] = " " + t
        m["spans"][-1]["text"] = t
        assert q.finalize(n, m, line) == m


def test_missing_or_corrupt_assets_do_not_initialize_model(tmp_path):
    assert hr.load(None, tmp_path) is None
    store = tmp_path / hr.DIRECTORY
    store.mkdir()
    (store / "model.int8.onnx").write_bytes(b"bad")
    (store / "tokens.txt").write_text("wrong")
    assert hr.load(None, tmp_path) is None


def test_do_not_change_spoken_numbers_or_punctuation():
    assert (
        rerun(lambda _: "请修改到九十点", "请修改到二十点")["spans"][0]["text"]
        == "请修改到二十点"
    )
    assert (
        rerun(lambda _: "走过河对面", "走到，桥对面")["spans"][0]["text"]
        == "走到，桥对面"
    )


def test_confidence_triplet_does_not_cross_punctuation():
    native, _ = phrase("读完，回家")
    assert not hr._weak(native, native.text)


def test_weak_mark_does_not_give_permission_to_an_unrelated_speaker():
    spans = [
        {"text": "我在前面", "role": "user", "confidence": "supported"},
        {"text": "赶快走", "role": "other", "confidence": "supported"},
    ]
    assert hr._patch(spans, {3, 4, 5}, "我在前面慢点走") == spans


def test_do_not_override_confident_neighbors_in_same_edit():
    n, m = phrase()
    n.ys_probs = [-2] * 3 + [-0.01] * 4
    q = hr.Review(lambda x: "我正要归档资料")
    q.accept([0.05] * 41600)
    assert q.finalize(n, m, []) == m


def test_possible_voice_handoff_at_final_syllable_keeps_unknown():
    n, m = phrase("我们回家坐车")
    n.ys_probs = []
    m["spans"] = [
        dict(m["spans"][0], text="我们回家坐"),
        {"role": "unknown", "text": "车", "start_ms": 1360, "confidence": "unknown"},
    ]
    line = [
        (i, "user" if i <= 960 else "unknown" if i <= 1120 else "other")
        for i in range(0, 2320, 160)
    ]
    q = hr.Review(lambda x: "")
    q.accept([0.1] * 41600)
    assert q.finalize(n, m, line) == m


def test_partial_detector_block_is_included_exactly_once():
    q = hr.Review(
        lambda x: "我正在梳理资料" if len(x) == 41600 and x[-1] == 0.5 else ""
    )
    q.accept([0.25] * 41472)
    n, m = phrase()
    got = q.finalize(n, m, [], [0.5] * 128)
    assert got["spans"][0]["text"] == "我正在梳理资料"
    assert q.received == 41472
    q.accept([0.5] * 512)
    assert q.received == 41984


def test_slow_decoder_returns_the_original_without_queueing_more_work():
    import threading
    from concurrent.futures import ThreadPoolExecutor

    blocked = threading.Event()
    calls = []

    def decode(x):
        calls.append(len(x))
        blocked.wait(3)
        return "我正在梳理资料"

    with ThreadPoolExecutor(max_workers=1) as pool:
        q = hr.Review(hr.DeadlineDecoder(decode, pool, seconds=0.04))
        n, m = phrase()
        q.accept([0.0] * 41600)
        try:
            assert q.finalize(n, m, []) == m
            assert not q.enabled
            assert q.finalize(n, m, []) == m
            assert len(calls) == 1
        finally:
            blocked.set()


def test_one_uncertain_word_never_changes_a_high_score_neighbor():
    n, m = phrase("请不要开门")
    n.ys_probs = [-0.01, -0.01, -5, -0.01, -0.01]
    q = hr.Review(lambda x: "请不要关门")
    q.accept([0.01] * 41600)
    assert q.finalize(n, m, []) == m


@pytest.mark.parametrize(
    "initial,reheard",
    [
        ("请停止操作", "请提示操作"),
        ("请提示操作", "请停止操作"),
        ("现在取消任务", "现在确定任务"),
        ("请不要关灯", "请一定关灯"),
    ],
)
def test_recheck_does_not_create_or_erase_stop_or_negation(initial, reheard):
    assert rerun(lambda _: reheard, initial)["spans"][0]["text"] == initial


def test_question_does_not_lend_voice_to_the_next_answer():
    n, m = phrase("我们走吗走")
    n.ys_probs = []
    m["spans"] = [
        dict(m["spans"][0], text="我们走吗"),
        {"role": "unknown", "text": "走", "start_ms": 1160, "confidence": "unknown"},
    ]
    line = [(i, "user" if i <= 800 else "unknown") for i in range(0, 2320, 160)]
    q = hr.Review(lambda x: "")
    q.accept([0.1] * 41600)
    assert q.finalize(n, m, line) == m
