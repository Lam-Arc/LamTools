"""Unsolicited snapshot pushes must not serialize a whole long thread.

user:“也不是完全发不出去 反正卡住了好久”+(64.5MB 的 thread/snapshot 通知会把发送
通道占住几十秒；超过阈值时只推最近 10 个回合的一页，并带上 history_page 供客户端
按页往前翻。)
"""

from __future__ import annotations

import asyncio
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreThreadSnapshot, CoreThreadSnapshotItem
from lamtools_core.app.thread_history import _character_page_snapshot, _page_item_byte_budget
from lamtools_core.app.live_router import (
    CoreLiveConnection,
    SNAPSHOT_NOTIFICATION_MAX_ITEMS,
    _snapshot_for_notification,
)


def _snapshot(item_count: int) -> dict:
    items: dict[str, dict] = {}
    order: list[str] = []
    turns: dict[str, dict] = {}
    for index in range(item_count):
        turn_id = f"turn-{index // 10}"
        item_id = f"item-{index}"
        items[item_id] = {
            "item_id": item_id,
            "turn_id": turn_id,
            "seq": index + 1,
            "type": "message",
            "content": [{"type": "text", "text": "x" * 80}],
        }
        order.append(item_id)
        turn = turns.setdefault(
            turn_id, {"turn_id": turn_id, "status": "completed", "items": []}
        )
        turn["items"].append(item_id)
    return {
        "thread_id": "thread-page",
        "snapshot_seq": item_count,
        "revision": 3,
        "items": {},
        "item_order": [],
        "turns": {},
        "core": {
            "thread_id": "thread-page",
            "snapshot_seq": item_count,
            "revision": 3,
            "items": items,
            "item_order": order,
            "turns": turns,
        },
    }


def test_small_snapshot_notification_is_not_paged() -> None:
    snapshot = _snapshot(20)
    assert _snapshot_for_notification(snapshot) is snapshot


def test_large_snapshot_notification_is_paged_by_turns() -> None:
    snapshot = _snapshot(SNAPSHOT_NOTIFICATION_MAX_ITEMS + 120)
    paged = _snapshot_for_notification(snapshot)

    assert paged is not snapshot
    page = paged.get("history_page")
    assert isinstance(page, dict)
    assert page.get("has_more") is True
    assert len(paged["core"]["item_order"]) < len(snapshot["core"]["item_order"])
    assert len(paged["core"]["item_order"]) <= 10 * 10
    # The newest items survive; older ones are reachable through the page cursor.
    assert paged["core"]["item_order"][-1] == snapshot["core"]["item_order"][-1]


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True])
async def test_boundary_snapshot_loads_only_recent_rows(tmp_path, monkeypatch, native):
    if not native:
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "live-notification.db")
    try:
        store = db.snapshot_store
        if native and not (store._rust_db and store._rust_db.is_active):
            pytest.skip("matching native database library unavailable")
        async with db.session_factory() as session:
            for name, count in (("large", 420), ("cjk", 420), ("small", 12)):
                state = _snapshot(count)
                state["thread_id"] = state["core"]["thread_id"] = name
                # Current user guide and queue state must remain available after
                # a boundary notification, even if older message bodies are omitted.
                state["queue"] = [{"queue_item_id": "q", "status": "queued", "text": "next"}]
                for iid, item in state["core"]["items"].items():
                    body = "字" * 10920 if name == "cjk" else "x" * (32760 if name == "large" else 80)
                    item["content"] = [{"type": "text", "text": body + iid}]
                    session.add(CoreThreadSnapshotItem(
                        thread_id=name, item_id=iid, seq=item["seq"],
                        item_type="message", item_json=item,
                    ))
                state["core"]["items"] = {}
                session.add(CoreThreadSnapshot(
                    thread_id=name, snapshot_seq=count, revision=3, snapshot_json=state,
                ))
            await session.commit()

        async def notify(name):
            connection = CoreLiveConnection(SimpleNamespace(), context=SimpleNamespace(
                session_factory=db.session_factory, snapshot_store=store))
            await connection.send_snapshot(name)
            outgoing = await asyncio.wait_for(connection._next_outbound(), 2)
            assert outgoing["method"] == "thread/snapshot"
            return outgoing["params"]

        # Compare the same public notification path, with the new index probe
        # disabled to reproduce the former full-load implementation.
        probe = store.has_more_item_rows
        baseline, measured = [], []
        baseline_small, measured_small = [], []
        for _ in range(6):
            for name, old_times, new_times in (("large", baseline, measured),
                                                ("small", baseline_small, measured_small)):
                monkeypatch.setattr(store, "has_more_item_rows", None)
                start = perf_counter()
                expected = await notify(name)
                old_times.append((perf_counter() - start) * 1000)
                monkeypatch.setattr(store, "has_more_item_rows", probe)
                start = perf_counter()
                observed = await notify(name)
                new_times.append((perf_counter() - start) * 1000)
                assert observed == expected, name
        print(
            f"boundary push native={native}: large {median(baseline[1:]):.3f} -> "
            f"{median(measured[1:]):.3f} ms; small {median(baseline_small[1:]):.3f} -> "
            f"{median(measured_small[1:]):.3f} ms"
        )
        load_spy = AsyncMock(wraps=store.load)
        monkeypatch.setattr(store, "load", load_spy)
        for name in ("large", "cjk"):
            observed = await notify(name)
            page = observed["history_page"]
            assert page["total_items"] == 420 and page["has_more"]
            assert page["page_max_seq"] == 420
            assert observed["queue"][0]["queue_item_id"] == "q"
            assert page["byte_count"] <= page["byte_limit"]
            # CJK JSON on disk may use escapes; a bounded read can produce a
            # shorter first page, but every omitted row remains reachable.
            order = observed["core"]["item_order"]
            assert order == [f"item-{i}" for i in range(page["page_min_seq"] - 1, 420)]
            assert page["next_before_item_id"] == order[0]
            assert not any(k.startswith("_page_") for k in observed["core"])
            all_ids = list(order)
            while page["has_more"]:
                async with db.session_factory() as session:
                    previous = await store.load_page(
                        session, name, before_item_id=page["next_before_item_id"],
                        before_seq=page["next_before_seq"],
                        item_byte_budget=_page_item_byte_budget(page["byte_limit"]),
                    )
                previous = _character_page_snapshot(
                    previous, before_item_id=page["next_before_item_id"],
                    before_seq=page["next_before_seq"], char_limit=10_000_000,
                    turn_limit=page["turn_limit"], byte_limit=page["byte_limit"],
                )
                page = previous["history_page"]
                all_ids = previous["core"]["item_order"] + all_ids
            assert all_ids == [f"item-{i}" for i in range(420)]
        load_spy.assert_not_awaited()
        await notify("small")
        load_spy.assert_awaited_once()
    finally:
        await db.close()
