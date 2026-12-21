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

    assert store_module._sum_file_sizes([first, second, tmp_path / "gone.bin"]) == 35


@pytest.mark.asyncio
async def test_stats_reads_disk_without_blocking_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(tmp_path / "work")
    assert project is not None
    records = await db.artifact_store.list_all()

    calls: list[int] = []

    def slow_sizes(paths: list[Path]) -> int:
        # 模拟机械盘上逐条 stat 的耗时；它必须发生在线程里。
        calls.append(len(paths))
        time.sleep(0.3)
        return 0

    monkeypatch.setattr(store_module, "_sum_file_sizes", slow_sizes)

    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    task = asyncio.create_task(ticker())
    try:
        stats = await db.artifact_store._stats_for(records)
    finally:
        task.cancel()

    assert stats == {"count": 0, "bytes": 0}
    assert calls == [0]
    # 事件循环在 0.3 秒的读盘期间仍有节拍，说明它没被卡住。
    assert ticks >= 5, ticks
