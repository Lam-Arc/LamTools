from __future__ import annotations

import pytest

from lamtools_core.library.service import LibraryFileService
from test_library_fs_assets import FakeProvider, store


@pytest.mark.asyncio
async def test_empty_metadata_match_shortcuts_everything_without_changing_total(store, tmp_path):
    asset = tmp_path / "fixture.png"
    asset.write_bytes(b"local fixture")
    await store.update_path(str(asset), tags=["海报"], rating=4, favorite=True)

    class MustNotSearch(FakeProvider):
        def search(self, spec):
            pytest.fail("No asset can satisfy the complete metadata filter")

    service = LibraryFileService(store, MustNotSearch())
    page = await service.search({"query": "fixture", "tags": ["海报", "未登记"], "rating_min": 4, "favorite_only": True})
    assert page["items"] == []
    assert page["total"] == 0 and page["total_exact"] and not page["has_more"]
    assert await store.has_matching_search_metadata(["海报"], 4, True)
    assert not await store.has_matching_search_metadata(["海报"], 5, True)
    assert await store.has_matching_search_metadata(["海报", "海报"], 4, True)
