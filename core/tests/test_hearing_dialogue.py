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
