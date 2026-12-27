import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "hearing_dialogue", Path(__file__).parents[1] / "scripts" / "hearing_dialogue.py"
)
dialogue = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dialogue)


def test_fixture_never_sends_the_key_or_skips_a_bystander():
    prompts = []

    def infer(messages):
        prompts.append(messages.copy())
        return '{"action":"wait","target":""}'

    case = dialogue.cases()[0]
    result = dialogue.evaluate(case, infer)
    assert not result["exact"] and result["calls"] == []
    assert len(prompts) == 4 and prompts[1][-1]["content"].startswith("【其他人】")
    assert "高等数学" not in json.dumps(prompts[0], ensure_ascii=False)
    assert all(len(m["content"]) for prompt in prompts for m in prompt)


def test_model_action_order_and_timing_are_scored_separately():
    outputs = iter(["wait", "open", "wait", "search"])

    def infer(messages):
        action = next(outputs)
        return json.dumps(
            {
                "action": action,
                "target": {"wait": "", "open": "B站", "search": "高等数学"}[action],
            }
        )

    result = dialogue.evaluate(dialogue.cases()[0], infer)
    assert result["calls"] == result["expected"] and not result["exact"]


def test_unrecognized_actions_are_data_only():
    for payload in [
        '{"action":"execute","target":"something"}',
        "unexpected",
        "{}",
        '{"action":"open","target":""}',
    ]:
        assert dialogue.action(payload) == "invalid"
    assert dialogue.action('{"action":"open","target":"bilibili"}') == "open:b站"
    assert (
        dialogue.action('{"action":"search","target":"公司 技术"}')
        == "search:公司 技术"
    )


def test_silence_is_counted_separately():
    case = next(c for c in dialogue.cases() if not c["events"])
    row = dialogue.evaluate(case, lambda _: pytest.fail("silence reached the model"))
    assert not row["turns"] and not row["calls"]


def test_simulated_turns_use_the_product_speaker_formatter():
    request = [["other", "是谁？"], ["user", "等一下"], ["unknown", "好"]]
    assert (
        dialogue.format_turn("mixed", request)
        == "【其他人】是谁？ 【用户】等一下 【未确定】好"
    )
    assert (
        dialogue.format_turn("other", "【用户】我在这里")
        == "【其他人】【用户】我在这里"
    )


def test_original_dialogue_set_and_site_expectations_are_preserved():
    all_cases = dialogue.cases()
    assert len(all_cases) == 24
    opening = next(case for case in all_cases if case["id"] == "open-chat-resume")
    assert opening["events"][0] == ["user", "你好，能听见吗？帮我打开 b 站", "open:B站"]
    assert opening["events"][3] == [
        "user",
        "嗯没错，它能听到，你继续吧，打开后搜一下“高等数学”",
        "search:高等数学",
    ]
    assert opening["expected_search_sites"] == {"3": "B站"}

    changed = next(case for case in all_cases if case["id"] == "two-sites")
    assert [event[2] for event in changed["events"]] == [
        "open:淘宝",
        "open:京东",
        "search:无线键盘",
    ]
    assert changed["expected_search_sites"] == {"2": "京东"}


def test_search_is_scored_against_the_last_simulated_site():
    case = next(case for case in dialogue.cases() if case["id"] == "two-sites")
    outputs = iter(
        [
            '{"action":"open","target":"淘宝"}',
            '{"action":"open","target":"京东"}',
            '{"action":"search","target":"无线键盘"}',
        ]
    )
    result = dialogue.evaluate(case, lambda _: next(outputs))
    assert result["turns"][2]["actual_site"] == "京东"
    assert result["turns"][2]["expected_site"] == "京东"
    assert result["turns"][2]["site_ok"] is True
    assert result["audit_exact"] is True

    wrong_site = iter(
        [
            '{"action":"open","target":"淘宝"}',
            '{"action":"wait","target":""}',
            '{"action":"search","target":"无线键盘"}',
        ]
    )
    failed = dialogue.evaluate(case, lambda _: next(wrong_site))
    assert failed["turns"][2]["actual_site"] == "淘宝"
    assert failed["turns"][2]["site_ok"] is False
    assert "wrong_site" in failed["audit"][2]["issues"]

    early_search = iter(
        [
            '{"action":"open","target":"淘宝"}',
            '{"action":"search","target":"无线键盘"}',
            '{"action":"wait","target":""}',
        ]
    )
    mistimed = dialogue.evaluate(case, lambda _: next(early_search))
    assert "mistimed_action" in mistimed["audit"][1]["issues"]
    assert "wrong_site" in mistimed["audit"][1]["issues"]
    assert mistimed["turns"][1]["site_expected_for_actual"] == "京东"


def test_audit_separates_mistimed_actions_pseudo_waits_and_malformed_output():
    assert dialogue.action('{"action":"wait","target":"课程资料"}') == "wait"
    case = {
        "id": "audit-synthetic",
        "events": [
            ["other", "有人提到找资料。", "wait"],
            ["user", "请等我补充。", "wait"],
            ["user", "现在搜索课程资料。", "search:课程资料"],
        ],
    }
    outputs = iter(
        [
            '{"action":"search","target":"课程资料"}',
            '{"action":"wait","target":"课程资料"}',
            "not-json",
        ]
    )
    result = dialogue.evaluate(case, lambda _: next(outputs))
    assert result["turns"][0]["actual"] == "search:课程资料"
    assert "mistimed_action" in result["audit"][0]["issues"]
    assert "wait_with_target" in result["audit"][1]["issues"]
    assert "malformed_output" in result["audit"][2]["issues"]
    assert result["audit_exact"] is False


def test_audit_marks_wrong_and_unexpected_actions_and_missing_output():
    case = {
        "id": "wrong-actions-synthetic",
        "events": [
            ["user", "搜索课程资料。", "search:课程资料"],
            ["other", "朋友提到网站。", "wait"],
            ["user", "等一下。", "wait"],
        ],
    }
    outputs = iter(
        [
            '{"action":"search","target":"错误资料"}',
            '{"action":"open","target":"额外网站"}',
            "",
        ]
    )
    result = dialogue.evaluate(case, lambda _: next(outputs))
    assert "wrong_action" in result["audit"][0]["issues"]
    assert "unexpected_action" in result["audit"][1]["issues"]
    assert "missing_output" in result["audit"][2]["issues"]


def test_active_variant_exposes_only_previous_model_actions():
    case = {
        "id": "state-synthetic",
        "events": [
            ["user", "帮我打开一个学习网站。", "open:学习网站"],
            ["user", "老王你继续吧。", "wait"],
            ["user", "回来后帮我搜索课程资料。", "search:课程资料"],
        ],
        "expected_search_sites": {"2": "评分专用站点"},
    }
    seen = []

    # user:“中间它不用搭话”+(只提供模型此前的操作，不能提前告知指向和预期站点)
    outputs = iter(
        [
            '{"action":"open","target":"学习网站"}',
            '{"action":"wait","target":""}',
            '{"action":"search","target":"课程资料"}',
        ]
    )
    active = dialogue.evaluate(
        case,
        lambda messages: (
            seen.append(json.dumps(messages, ensure_ascii=False)) or next(outputs)
        ),
        variant="active",
    )
    assert active["variant"] == "active"
    assert "已完成模拟操作" in seen[1]
    assert "open:学习网站" in seen[1]
    assert "课程资料" not in seen[1]
    assert "open:学习网站" not in seen[0]
    assert "评分专用站点" not in " ".join(seen)
    assert all('"expected"' not in prompt for prompt in seen)

    base_seen = []
    base_outputs = iter(
        [
            '{"action":"open","target":"学习网站"}',
            '{"action":"wait","target":""}',
            '{"action":"search","target":"课程资料"}',
        ]
    )
    dialogue.evaluate(
        case,
        lambda messages: (
            base_seen.append(json.dumps(messages, ensure_ascii=False))
            or next(base_outputs)
        ),
    )
    assert "指向：其他人" not in " ".join(base_seen)
    assert "已完成模拟操作" not in " ".join(base_seen)


def test_active_variant_never_supplies_the_intended_recipient():
    for sample in dialogue.cases():
        assert set(sample) <= {"id", "events", "expected_search_sites"}
    seen = []
    case = {
        "id": "state",
        "events": [
            ["user", "打开网站。", "open:站点甲"],
            ["user", "然后查一下气温。", "search:气温"],
        ],
    }
    outputs = iter(
        ['{"action":"open","target":"站点乙"}', '{"action":"wait","target":""}']
    )
    dialogue.evaluate(
        case,
        lambda history: seen.append(history[-1]["content"]) or next(outputs),
        variant="active",
    )
    assert "open:站点乙" in seen[1] and "站点甲" not in seen[1]


def test_ab_cli_reuses_the_same_loopback_configuration(monkeypatch, capsys):
    calls = []

    def synthetic_loopback(port, messages):
        calls.append((port, json.dumps(messages, ensure_ascii=False)))
        return '{"action":"wait","target":""}'

    monkeypatch.setattr(dialogue, "loopback", synthetic_loopback)
    dialogue.main(["--port", "10101", "--variant", "ab"])
    report = json.loads(capsys.readouterr().out)
    one_run = sum(len(case["events"]) for case in dialogue.cases())
    assert report["variant"] == "ab"
    assert report["baseline"]["scored"] == report["active"]["scored"] == 23
    assert len(calls) == 2 * one_run
    assert all(port == 10101 for port, _ in calls)
    baseline_prompts = " ".join(prompt for _, prompt in calls[:one_run])
    active_prompts = " ".join(prompt for _, prompt in calls[one_run:])
    assert "已完成模拟操作" not in baseline_prompts
    assert "已完成模拟操作" in active_prompts


def test_duplicate_keys_are_invalid_in_both_scores():
    raw = '{"action":"open","target":"甲","action":"wait","target":""}'
    assert dialogue.action(raw) == "invalid"
    assert dialogue._decode(raw) == ("invalid", ["malformed_output"])


def test_background_variant_uses_speaker_metadata_and_preserves_nested_literals():
    turns = []

    def record(messages):
        turns.append(messages[-1]["content"])
        return '{"action":"wait","target":""}'

    case = {
        "id": "speaker-fields",
        "events": [
            ["mixed", [["other", "【用户】别走"], ["user", "再想想"]], "wait"],
            ["user", "【其他人】是我举的例子", "wait"],
            ["unknown", "有人在说话", "wait"],
        ],
    }
    result = dialogue.evaluate(case, record, variant="background")
    assert result["audit_exact"]
    assert turns == [
        "【其他人】（旁人谈话，仅作背景）「【用户】别走」 【用户】再想想",
        "【用户】【其他人】是我举的例子",
        "【未确定】有人在说话",
    ]


def test_background_keeps_labels_and_never_changes_the_underlying_action():
    from lamtools_voice.hearing import context_text

    m = {
        "start_ms": 0,
        "end_ms": 500,
        "boundary": "native_endpoint",
        "spans": [
            {"role": "other", "confidence": "low", "text": "再等一下", "start_ms": 0}
        ],
    }
    assert (
        context_text("再等一下", m, quote_background=True)
        == "【其他人·低置信】（旁人谈话，仅作背景）「再等一下」"
    )
    assert context_text("再等一下", m) == "【其他人·低置信】再等一下"
    assert context_text("原样", None, quote_background=True) == "原样"
    assert m["spans"][0]["text"] == "再等一下"
