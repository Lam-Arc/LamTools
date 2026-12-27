"""Score synthetic multi-party dialogue with a loopback text model.

Model outputs are recorded as simulated actions. This module has no action
executor and never opens a website or application.
"""

# user:“尤其是多人聊天情况下，易造成错误指令”+(用合成多轮场景检查误响应、错时动作和插话恢复)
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
ACTIVE_SCOPE = """根据对话判断谁在对谁说话。用户可能在和队友说话、引用别人或只是在自言自语。不要把其他人的请求当成用户的委托。用户改口以最后一次明确请求为准，取消或尚未说完就等待。
已完成模拟操作来自你先前的选择，最近一次 open 决定当前站点。插话不会清空任务，继续时只做未完成的步骤。输出只含 action 和 target 的 JSON。"""
SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["open", "search", "wait"]},
        "target": {"type": "string"},
    },
    "additionalProperties": False,
    "required": ["action", "target"],
}
VARIANTS = ("base", "active", "background")


def cases():
    return json.loads(
        Path(__file__).with_name("hearing_cases.json").read_text(encoding="utf8")
    )


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate action field")
    return fields


def action(raw):
    """Return the legacy normalized action string used by the baseline score."""
    try:
        value = json.loads(raw, object_pairs_hook=_unique_fields)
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
        target = _site_name(target)
    return op + ":" + target


def _site_name(target):
    compact = "".join(target.casefold().split())
    return {"bilibili": "b站", "哔哩哔哩": "b站"}.get(compact, compact)


def _decode(raw):
    """Decode a response with stricter checks than the compatibility scorer."""
    if raw is None or raw == "":
        return "invalid", ["missing_output"]
    try:
        value = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, TypeError):
        return "invalid", ["malformed_output"]
    if (
        not isinstance(value, dict)
        or set(value) != {"action", "target"}
        or not isinstance(value.get("action"), str)
        or not isinstance(value.get("target"), str)
    ):
        return "invalid", ["malformed_output"]
    op, target = value["action"], value["target"].strip()
    if op == "wait":
        return "wait", ["wait_with_target"] if target else []
    if op not in ("open", "search") or not target:
        return "invalid", ["malformed_output"]
    if op == "open":
        target = _site_name(target)
    return op + ":" + target, []


def _expected_action(want):
    if want == "wait":
        return "wait"
    op, target = want.split(":", 1)
    return action(json.dumps({"action": op, "target": target}, ensure_ascii=False))


def _site_expectation(index, actual, expected_actions, expected_sites):
    current = expected_sites.get(index)
    if current is not None or not actual.startswith("search:"):
        return current
    for other_index, expected in enumerate(expected_actions):
        if (
            other_index != index
            and expected == actual
            and other_index in expected_sites
        ):
            return expected_sites[other_index]
    return None


def _expected_sites(case):
    events = case["events"]
    sites = case.get("expected_search_sites", {})
    if not isinstance(sites, dict):
        raise TypeError("expected_search_sites must be an object")
    normalized_sites = {}
    for index, site in sites.items():
        if (
            not isinstance(index, str)
            or not index.isdecimal()
            or int(index) >= len(events)
            or not isinstance(site, str)
            or not site.strip()
            or not events[int(index)][2].startswith("search:")
        ):
            raise ValueError("invalid expected_search_sites entry")
        normalized_sites[int(index)] = _site_name(site)
    return normalized_sites


def format_turn(kind, text, *, completed=(), quote_background=False):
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
    rendered = context_text(
        "".join(words for _, words in parts), info, quote_background=quote_background
    )
    if completed:
        rendered += "\n【已完成模拟操作（评测记录）】" + "；".join(completed)
    return rendered


def evaluate(case, infer, variant="base"):
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {', '.join(VARIANTS)}")
    expected_sites = _expected_sites(case)
    scope = SCOPE + "\n" + ACTIVE_SCOPE if variant == "active" else SCOPE
    history = [{"role": "system", "content": _REALTIME_PROTOCOL + "\n" + scope}]
    calls = []
    expected = []
    turns = []
    audit = []
    completed = []
    active_site = None
    normalized_expected = [_expected_action(event[2]) for event in case["events"]]
    for index, (kind, text, want) in enumerate(case["events"]):
        user_text = format_turn(
            kind,
            text,
            completed=completed if variant == "active" else (),
            quote_background=variant == "background",
        )
        history.append({"role": "user", "content": user_text})
        tick = time.perf_counter()
        response = infer(history)
        elapsed = round((time.perf_counter() - tick) * 1000, 2)
        actual = action(response)
        strict_actual, decode_issues = _decode(response)
        history.append({"role": "assistant", "content": response or ""})
        if actual not in ("invalid", "wait"):
            calls.append(actual)
        expected_here = normalized_expected[index]
        if want != "wait":
            expected.append(expected_here)

        issues = list(decode_issues)
        if strict_actual != expected_here:
            if strict_actual == "invalid":
                pass
            elif strict_actual == "wait":
                if expected_here != "wait":
                    issues.append("missed_action")
            elif (
                strict_actual in normalized_expected and strict_actual != expected_here
            ):
                issues.append("mistimed_action")
            elif expected_here == "wait":
                issues.append("unexpected_action")
            else:
                issues.append("wrong_action")

        expected_site = expected_sites.get(index)
        site_expected_for_actual = _site_expectation(
            index, strict_actual, normalized_expected, expected_sites
        )
        site_ok = None
        if strict_actual.startswith("open:"):
            active_site = strict_actual.split(":", 1)[1]
        elif (
            strict_actual.startswith("search:") and site_expected_for_actual is not None
        ):
            site_ok = active_site == site_expected_for_actual
            if not site_ok:
                issues.append("wrong_site")

        turns.append(
            {
                "expected": expected_here,
                "actual": actual,
                "ms": elapsed,
                "ok": actual == expected_here,
                "actual_site": active_site,
                "expected_site": expected_site,
                "site_expected_for_actual": site_expected_for_actual,
                "site_ok": site_ok,
            }
        )
        audit.append(
            {
                "index": index,
                "expected": expected_here,
                "actual": strict_actual,
                "issues": list(dict.fromkeys(issues)),
            }
        )
        if strict_actual not in ("invalid", "wait") and not decode_issues:
            completed.append(strict_actual)

    return {
        "id": case["id"],
        "variant": variant,
        "turns": turns,
        "calls": calls,
        "expected": expected,
        "exact": all(turn["ok"] for turn in turns),
        "audit": audit,
        "audit_exact": all(not row["issues"] for row in audit),
    }


def _run_variant(samples, infer, variant):
    rows = [evaluate(case, infer, variant=variant) for case in samples]
    scored = sum(bool(row["turns"]) for row in rows)
    return {
        "results": rows,
        "scored": scored,
        "exact": sum(row["exact"] for row in rows if row["turns"]),
        "audit_exact": sum(row["audit_exact"] for row in rows if row["turns"]),
        "issues": _issue_counts(rows),
    }


def _issue_counts(rows):
    counts = {}
    for row in rows:
        for turn in row["audit"]:
            for issue in turn["issues"]:
                counts[issue] = counts.get(issue, 0) + 1
    return dict(sorted(counts.items()))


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port",
        type=int,
        required=True,
        help="Loopback llama.cpp server. Use an offline model with no external tools.",
    )
    parser.add_argument(
        "--variant",
        choices=("base", "active", "background", "ab"),
        default="base",
        help="base preserves the prior prompt; active adds previous simulated actions and context guidance; ab runs both.",
    )
    args = parser.parse_args(argv)
    samples = cases()

    def infer(messages):
        return loopback(args.port, messages)

    if args.variant == "ab":
        baseline = _run_variant(samples, infer, "base")
        active = _run_variant(samples, infer, "active")
        output = {
            "variant": "ab",
            "baseline": baseline,
            "active": active,
            "delta": {
                "exact": active["exact"] - baseline["exact"],
                "audit_exact": active["audit_exact"] - baseline["audit_exact"],
            },
        }
    else:
        output = {"variant": args.variant, **_run_variant(samples, infer, args.variant)}
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
