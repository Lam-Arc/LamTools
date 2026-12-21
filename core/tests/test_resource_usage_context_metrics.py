"""Context pressure must survive the resource-usage hydration.

user:“不应该有任何理由出现暂无上下文，以后遇到这个记得在日志内报错”
+(右侧资源卡读的是 turn.context_metrics。历史快照的 usage 回填只拷了
usage/usage_calls/child_context_metrics，漏掉 context_metrics，会话重新载入后
资源卡就退化成“暂无上下文”。这里钉住回填键与缺失时的错误日志。)
"""
from __future__ import annotations

import logging

from lamtools_core.app.snapshot_store import (
    RESOURCE_USAGE_TURN_KEYS,
    _merge_resource_usage_turns,
)

LOGGER_NAME = "lamtools_core.app.snapshot_store"


def test_merge_copies_context_metrics_onto_the_turn() -> None:
    core = {"turns": {"t1": {"turn_id": "t1", "usage": {"input_tokens": 1}}}}
    usage_turns = {
        "t1": {
            "usage": {"input_tokens": 1},
            "context_metrics": {
                "context_tokens": 1200,
                "context_window_tokens": 10000,
                "context_compaction_trigger_tokens": 8000,
            },
        }
    }

    _merge_resource_usage_turns(core, usage_turns, thread_id="thread-merge")

    turn = core["turns"]["t1"]
    assert turn["context_metrics"]["context_tokens"] == 1200
    assert turn["context_metrics"]["context_window_tokens"] == 10000
    assert "context_metrics" in RESOURCE_USAGE_TURN_KEYS


def test_usage_without_context_metrics_logs_an_error(caplog) -> None:
    core = {"turns": {}}
    usage_turns = {"turn-no-metrics": {"usage": {"input_tokens": 7, "model_id": "some-model"}}}

    with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
        _merge_resource_usage_turns(core, usage_turns, thread_id="thread-missing")

    messages = [record.getMessage() for record in caplog.records]
    assert any("context metrics missing" in message for message in messages), messages
    assert any("thread-missing" in message and "turn-no-metrics" in message for message in messages)


def test_a_turn_without_usage_does_not_report(caplog) -> None:
    core = {"turns": {"t2": {"turn_id": "t2"}}}
    usage_turns = {"t2": {"child_context_metrics": {}}}

    with caplog.at_level(logging.ERROR, logger=LOGGER_NAME):
        _merge_resource_usage_turns(core, usage_turns, thread_id="thread-quiet")

    assert not [record for record in caplog.records if "context metrics missing" in record.getMessage()]
