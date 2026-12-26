"""Score synthetic multi-party dialogue with a loopback text model. Never executes actions."""

# user:“尤其是多人聊天情况下，易造成错误指令”+(用合成多轮场景检查打断、恢复、误响应与操作顺序)
import argparse
import http.client
import json
import os
import time
from pathlib import Path

from lamtools_core.local_models.realtime_agent import _REALTIME_PROTOCOL
from lamtools_voice.hearing import context_text

SCOPE = """离线模拟。你每次读到的都是房间里刚刚听到的一段话，可能包含多人的声音。根据上下文判断本轮用户是否在要求你操作。没有真实工具，不看屏幕。只选择一个模拟动作。
open 表示打开一个网站或应用，target 填站名或应用名。
search 表示搜索，target 仅填用户最后确定的原文关键词，不翻译。
wait 表示本轮不操作，包括闲聊和需要继续等待，target 留空。
此前的模拟动作都已成功。不需要返回任何解释。"""
SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["open", "search", "wait"]},
        "target": {"type": "string"},
    },
    "additionalProperties": False,
    "required": ["action", "target"],
}


def cases():
    return json.loads(
        Path(__file__).with_name("hearing_cases.json").read_text(encoding="utf8")
    )


def action(raw):
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return "invalid"
    if (
        not isinstance(value, dict)
        or set(value) != {"action", "target"}
        or not isinstance(value["target"], str)
    ):
        return "invalid"
    op, target = value["action"], value["target"].strip()
    if op == "wait":
        return "wait"
    if op not in ("open", "search") or not target:
        return "invalid"
    if op == "open":
        target = "".join(target.casefold().split())
        target = {"bilibili": "b站", "哔哩哔哩": "b站"}.get(target, target)
    return op + ":" + target


def format_turn(kind, text):
    # Synthetic timings only establish order. No timing value enters the model prompt.
    parts = text if kind == "mixed" else [(kind, text)]
    info = {
        "boundary": "native_endpoint",
        "start_ms": 0,
        "end_ms": len(parts),
        "spans": [
            {
                "role": role,
                "text": words,
                "start_ms": i,
                "confidence": "unknown" if role == "unknown" else "supported",
            }
            for i, (role, words) in enumerate(parts)
        ],
    }
    return context_text("".join(words for _, words in parts), info)


def evaluate(case, infer):
    history = [{"role": "system", "content": _REALTIME_PROTOCOL + "\n" + SCOPE}]
    calls = []
    expected = []
    turns = []
    for kind, text, want in case["events"]:
        history.append({"role": "user", "content": format_turn(kind, text)})
        tick = time.perf_counter()
        response = infer(history)
        elapsed = round((time.perf_counter() - tick) * 1000, 2)
        actual = action(response)
        history.append({"role": "assistant", "content": response})
        if actual not in ("invalid", "wait"):
            calls.append(actual)
        if want != "wait":
            op, target = want.split(":", 1)
            want = action(json.dumps({"action": op, "target": target}))
            expected.append(want)
        turns.append(
            {"expected": want, "actual": actual, "ms": elapsed, "ok": actual == want}
        )
    return {
        "id": case["id"],
        "turns": turns,
        "calls": calls,
        "expected": expected,
        "exact": all(t["ok"] for t in turns),
    }


def loopback(port, messages):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        headers = {"Content-Type": "application/json"}
        key = os.environ.get("HEARING_TEST_KEY")
        if key:
            headers["Authorization"] = "Bearer " + key
        body = {
            "messages": messages,
            "temperature": 0,
            "seed": 42,
            "stream": False,
            "max_tokens": 64,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_object", "schema": SCHEMA},
        }
        connection.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(body, ensure_ascii=False).encode(),
            headers,
        )
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Local model returned HTTP {response.status}")
        return json.loads(response.read())["choices"][0]["message"]["content"] or ""
    finally:
        connection.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        type=int,
        required=True,
        help="Loopback llama.cpp server. Use an offline model with no external tools.",
    )
    port = parser.parse_args().port
    samples = [
        evaluate(case, lambda messages: loopback(port, messages)) for case in cases()
    ]
    print(
        json.dumps(
            {
                "results": samples,
                "scored": sum(bool(s["turns"]) for s in samples),
                "exact": sum(s["exact"] for s in samples if s["turns"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
