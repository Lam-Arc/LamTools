from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from lamtools_core.library.service import LibraryFileService


def row(index, *, name=None, mtime=None, tags=("sample",), seconds=None):
    date = datetime(2026, 1, 1) + timedelta(seconds=index if seconds is None else seconds)
    filename = name if name is not None else f"file-{index:02}.txt"
    return SimpleNamespace(
        asset_id=f"id-{index:02}", identity_key=f"fixture-{index}", identity_kind="fileid",
        path=f"synthetic/{index}/{filename}", name=filename, display_name="", extension="txt",
        size=index, mtime_ns=index + 1 if mtime is None else mtime, is_dir=False,
        favorite=index > 0, rating=5 if index > 0 else 0, tags_json=list(tags), note="",
        missing=False, missing_since=None, created_at=date, updated_at=date, last_seen_at=date,
    )


class MemoryAssets:
    def __init__(self, rows):
        self.rows = rows

    async def list_all(self):
        # Different equal-key DB result orders must not change page boundaries.
        self.rows = list(reversed(self.rows))
        return self.rows


@pytest.mark.asyncio
async def test_all_assets_keeps_name_ties_and_filters_ordered_beyond_60():
    rows = [row(i, name="equal name.txt") for i in range(67)]
    rows[0] = row(0, name="equal name.txt", tags=("excluded",))
    service = LibraryFileService(MemoryAssets(rows), None)
    spec = {"ordered_asset_page": True, "sort": "name", "tags": ["sample"], "query": "equal",
            "kinds": ["document"], "favorite_only": True, "rating_min": 4, "limit": 60}
    first = await service.asset_list(spec)
    following = await service.asset_list({**spec, "offset": 60})
    assert first["total"] == 66
    assert first["has_more"] is True and following["has_more"] is False
    assert [x["asset_id"] for x in first["assets"] + following["assets"]] == [
        f"id-{i:02}" for i in range(1, 67)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("descending,wanted", [(True, [2, 1, 3, 0]), (False, [1, 3, 2, 0])])
async def test_all_assets_modified_honors_direction_and_keeps_missing_last(descending, wanted):
    service = LibraryFileService(MemoryAssets([
        row(0, mtime=0), row(1, mtime=100), row(2, mtime=200), row(3, mtime=100),
    ]), None)
    result = await service.asset_list({
        "ordered_asset_page": True, "sort": "date_modified", "descending": descending,
    })
    assert [x["asset_id"] for x in result["assets"]] == [f"id-{i:02}" for i in wanted]


@pytest.mark.asyncio
async def test_unsupported_current_asset_creation_is_explicit_while_pinned_recent_keeps_default():
    service = LibraryFileService(MemoryAssets([row(1), row(2), row(3)]), None)
    result = await service.asset_list({"ordered_asset_page": True, "sort": "date_created"})
    assert result["error"]["code"] == "unsupported_asset_sort"
    assert not result["assets"]
    pinned = await service.asset_list({"favorite_only": True, "sort": "recent"})
    assert [x["asset_id"] for x in pinned["assets"]] == ["id-03", "id-02", "id-01"]
