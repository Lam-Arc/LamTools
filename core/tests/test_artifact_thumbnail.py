"""资料库封面与占用统计的回归测试。

user:“桌面端出字卡卡的，甚至手机端早就出现了回复桌面端还在一个字一个字出现”
+(卡片墙不再整份搬运原图/原视频，服务端压成小封面；占用统计的逐条读盘挪出事件循环)。
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.artifact import store as store_module
from lamtools_core.artifact.thumbnails import build_thumbnail, clear_thumbnail_cache


def _write_noisy_png(path: Path, size: tuple[int, int] = (1600, 900)) -> int:
    from PIL import Image

    width, height = size
    payload = os.urandom(width * height * 3)
    Image.frombytes("RGB", (width, height), payload).save(path, format="PNG")
    return path.stat().st_size


@pytest.mark.asyncio
async def test_thumbnail_shrinks_a_large_image(tmp_path: Path) -> None:
    clear_thumbnail_cache()
    source = tmp_path / "shot.png"
    original_bytes = _write_noisy_png(source)

    rendered = await build_thumbnail(source, mime_type="image/png")

    assert rendered is not None
    media_type, payload = rendered
    assert media_type == "image/jpeg"
    # 封面必须明显小于原图，否则卡片墙等于又把原图搬了一遍。
    assert len(payload) < original_bytes / 10

    from PIL import Image
    import io

    with Image.open(io.BytesIO(payload)) as thumb:
        assert max(thumb.size) <= 320


@pytest.mark.asyncio
async def test_thumbnail_is_served_from_cache(tmp_path: Path) -> None:
    clear_thumbnail_cache()
    source = tmp_path / "shot.png"
    _write_noisy_png(source, (600, 400))

    first = await build_thumbnail(source, mime_type="image/png")
    second = await build_thumbnail(source, mime_type="image/png")

    assert first is not None and second is not None
    # 同一份字节对象说明第二次走的是缓存，没有再解一遍图。
    assert second is first


@pytest.mark.asyncio
async def test_thumbnail_declines_non_media(tmp_path: Path) -> None:
    clear_thumbnail_cache()
    source = tmp_path / "notes.txt"
    source.write_text("hello", encoding="utf-8")

    assert await build_thumbnail(source, mime_type="text/plain") is None
    assert await build_thumbnail(tmp_path / "missing.png", mime_type="image/png") is None


def test_sum_file_sizes_counts_existing_files(tmp_path: Path) -> None:
    first = tmp_path / "a.bin"
    first.write_bytes(b"x" * 10)
    second = tmp_path / "b.bin"
    second.write_bytes(b"y" * 25)

    assert store_module._sum_current_artifact_sizes([first, second, tmp_path / "gone.bin"]) == 35


@pytest.mark.asyncio
async def test_stats_reads_disk_without_blocking_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(tmp_path / "work")
    assert project is not None
    calls: list[int] = []

    def slow_sizes(paths: list[Path]) -> int:
        # 模拟机械盘上逐条 stat 的耗时；它必须发生在线程里。
        calls.append(len(paths))
        time.sleep(0.3)
        return 0

    monkeypatch.setattr(store_module, "_sum_current_artifact_sizes", slow_sizes)

    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    task = asyncio.create_task(ticker())
    try:
        stats = await db.artifact_store.stats_all()
    finally:
        task.cancel()

    assert stats == {"count": 0, "bytes": 0}
    assert calls == [0]
    # 事件循环在 0.3 秒的读盘期间仍有节拍，说明它没被卡住。
    assert ticks >= 5, ticks


@pytest.mark.asyncio
async def test_thumbnail_concurrent_requests_share_one_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lamtools_core.artifact import thumbnails

    clear_thumbnail_cache()
    source = tmp_path / "shot.png"
    _write_noisy_png(source, (600, 400))
    original = thumbnails._render
    calls = []

    def counted_render(path, mime, edge):
        calls.append(path)
        time.sleep(0.12)
        return original(path, mime, edge)

    monkeypatch.setattr(thumbnails, "_render", counted_render)
    results = await asyncio.gather(*(build_thumbnail(source, mime_type="image/png") for _ in range(8)))
    assert results[0] is not None
    assert all(result == results[0] for result in results)
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_thumbnail_cancelled_request_does_not_cancel_shared_render(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from threading import Event
    from lamtools_core.artifact import thumbnails

    clear_thumbnail_cache()
    source = tmp_path / "shot.png"
    _write_noisy_png(source, (600, 400))
    original = thumbnails._render
    started, release = Event(), Event()
    calls = []

    def counted_render(path, mime, edge):
        calls.append(path)
        started.set()
        assert release.wait(5)
        return original(path, mime, edge)

    monkeypatch.setattr(thumbnails, "_render", counted_render)
    first = asyncio.create_task(build_thumbnail(source, mime_type="image/png"))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        second = asyncio.create_task(build_thumbnail(source, mime_type="image/png"))
        await asyncio.sleep(0.05)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
    finally:
        release.set()
    result = await second
    assert result is not None
    assert len(calls) == 1
    assert await build_thumbnail(source, mime_type="image/png") is result


@pytest.mark.asyncio
async def test_thumbnail_retries_after_render_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lamtools_core.artifact import thumbnails

    clear_thumbnail_cache()
    source = tmp_path / "shot.png"
    _write_noisy_png(source, (600, 400))
    original = thumbnails._render
    monkeypatch.setattr(thumbnails, "_render", lambda *args: None)
    assert await build_thumbnail(source, mime_type="image/png") is None
    monkeypatch.setattr(thumbnails, "_render", original)
    assert await build_thumbnail(source, mime_type="image/png") is not None


def test_thumbnail_http_requests_share_decode_and_preserve_original(
    tmp_path: Path, isolated_config_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app
    from lamtools_core.artifact import thumbnails
    from test_core_http_agent_app import (
        _initialize_websocket, _receive_rpc_response, _write_jsonc_config,
    )

    clear_thumbnail_cache()
    source = tmp_path / "photo.png"
    _write_noisy_png(source, (800, 600))
    payload = source.read_bytes()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data", work_root=workspace,
    )
    original = thumbnails._render
    calls = []

    def counted_render(path, mime, edge):
        calls.append(path)
        time.sleep(0.25)
        return original(path, mime, edge)

    monkeypatch.setattr(thumbnails, "_render", counted_render)
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as ws:
            _initialize_websocket(ws)
            ws.send_json({
                "id": 10, "method": "project.create",
                "params": {"name": "Thumbnail QA", "work_root": str(workspace)},
            })
            project = _receive_rpc_response(ws, 10)["result"]["project"]["id"]
        uploaded = client.post(
            f"/api/core/projects/{project}/artifacts",
            files={"file": ("fixture.png", payload, "image/png")},
        )
        assert uploaded.status_code == 200, uploaded.text
        url = f"/api/core/projects/{project}/artifacts/{uploaded.json()['artifact_id']}/file"
        barrier = Barrier(8)

        def fetch():
            barrier.wait(timeout=5)
            return client.get(url, params={"thumb": "true"})

        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: fetch(), range(8)))
        assert all(response.status_code == 200 for response in responses)
        assert responses[0].headers["content-type"] == "image/jpeg"
        assert all(response.content == responses[0].content for response in responses)
        assert all(response.headers["etag"] == responses[0].headers["etag"] for response in responses)
        assert len(calls) == 1
        assert client.get(url).content == payload
        first = responses[0]
        assert "no-cache" in first.headers["cache-control"]
        cached = client.get(url, params={"thumb": "true"}, headers={"If-None-Match": first.headers["etag"]})
        assert cached.status_code == 304
        assert not cached.content
        assert len(calls) == 1
        target = workspace / uploaded.json()["path"].removeprefix("workspace://")
        from PIL import Image
        Image.new("RGB", (800, 600), "red").save(target)
        refreshed = client.get(url, params={"thumb": "true"}, headers={"If-None-Match": first.headers["etag"]})
        assert refreshed.status_code == 200
        assert refreshed.headers["etag"] != first.headers["etag"]
        assert refreshed.content != first.content
        assert len(calls) == 2
