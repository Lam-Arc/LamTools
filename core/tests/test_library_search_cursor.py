from __future__ import annotations

import pytest
from test_library_fs_assets import store

from lamtools_core.library.everything import FileHit, SearchPage
from lamtools_core.library.service import LibraryFileService


class SyntheticIndex:
    def __init__(self, size, *, count=True):
        self.size = size
        self.count = count
        self.calls = []
        self.provided = 0

    def search(self, spec):
        self.calls.append((spec.offset, spec.limit))
        items = [
            FileHit(f"/work/shot{i}.png", f"shot{i}.png", "/work", "png", 1, "", "", "", False)
            for i in range(spec.offset, min(spec.offset + spec.limit, self.size))
        ]
        self.provided += len(items)
        return SearchPage(items, self.size if self.count else None, spec.offset, spec.limit, 0, spec.query)


class Metadata:
    def __init__(self, IDs):
        self.IDs = set(IDs)
        self.checked = 0

    async def has_matching_search_metadata(self, tags, rating, favorite):
        return True

    async def assets_for_paths(self, paths):
        self.checked += len(paths)
        return {
            path: {"asset_id": str(i), "tags": ["候选"], "rating": 5, "favorite": True}
            for path in paths if (i := int(path.rsplit("/shot", 1)[1][:-4])) in self.IDs
        }


@pytest.mark.asyncio
@pytest.mark.parametrize("known_count", [True, False])
async def test_sparse_composition_is_bounded_ordered_and_resumable(known_count):
    index = SyntheticIndex(18_000, count=known_count)
    metadata = Metadata([3, 4501, 4502, 17_999])
    service = LibraryFileService(metadata, index)
    request = {"query": "shot", "tags": ["候选"], "favorite_only": True, "rating_min": 5,
               "sort": "date_modified", "descending": True, "resumable": True}
    cursor = None
    found = []
    biggest_call = 0
    for _ in range(30):
        calls_at_entry = len(index.calls)
        result = await service.search({**request, "offset": len(found), "limit": 2, "cursor": cursor})
        calls = len(index.calls) - calls_at_entry
        biggest_call = max(biggest_call, calls)
        assert calls <= 2
        if cursor is None:
            assert result["scan_pending"] and result["total"] is None and result["has_more"]
            assert [row["name"] for row in result["items"]] == ["shot3.png"]
        found.extend(row["name"] for row in result["items"])
        cursor = result.get("cursor")
        if not cursor:
            break

    assert found == ["shot3.png", "shot4501.png", "shot4502.png", "shot17999.png"]
    assert result["total"] == len(found) and result["total_exact"] and not result["has_more"]
    offsets = [offset for offset, _ in index.calls]
    assert offsets == sorted(set(offsets)), "A resumed query must not restart from zero or repeat an earlier offset"
    assert index.provided <= index.size + 500, "only the final remainder of one page may be fetched again"
    assert biggest_call == 2


@pytest.mark.asyncio
async def test_cursor_cannot_be_reused_with_a_different_query_or_logical_offset():
    index = SyntheticIndex(10_000)
    service = LibraryFileService(Metadata([1, 9_999]), index)
    q = {"query": "shot", "tags": ["候选"], "resumable": True, "limit": 2}
    a = await service.search(q)
    assert a["cursor"]
    checked = list(index.calls)
    for invalid in ({**q, "tags": ["其他"], "offset": 1}, {**q, "offset": 0}):
        result = await service.search({**invalid, "cursor": a["cursor"]})
        assert result["error"]["code"] == "invalid_search_cursor"
        assert index.calls == checked




@pytest.mark.asyncio
async def test_smart_collection_rpc_resumes_on_the_same_exact_filter(store, monkeypatch):
    from lamtools_core.app.operation_catalog import OperationCatalog
    from lamtools_core.library.operations import register_library_operations

    collection = await store.create_collection("照片", kind="smart", query={
        "query": "shot", "tags": ["候选"], "favorite_only": True, "rating_min": 5,
    })
    index = SyntheticIndex(1_100)
    matches = Metadata([5, 1_012])
    monkeypatch.setattr(store, "has_matching_search_metadata", matches.has_matching_search_metadata)
    monkeypatch.setattr(store, "assets_for_paths", matches.assets_for_paths)
    catalog = OperationCatalog()
    register_library_operations(catalog, service=LibraryFileService(store, index))
    q = {"collection_id": collection["collection_id"], "resumable": True, "limit": 2}
    result = (await catalog.execute("libraryfs.collection.items", q)).payload
    assert result["collection_id"] == collection["collection_id"]
    assert [item["name"] for item in result["items"]] == ["shot5.png"]
    assert result["scan_pending"] and result["cursor"]
    resumed = (await catalog.execute("libraryfs.collection.items", {
        **q, "offset": 1, "cursor": result["cursor"],
    })).payload
    assert [item["name"] for item in resumed["items"]] == ["shot1012.png"]
    assert resumed["total"] == 2 and resumed["total_exact"]
    assert index.calls == [(0, 500), (500, 500), (1000, 500)]


@pytest.mark.asyncio
async def test_metadata_association_uses_file_identity_after_external_rename(store, tmp_path):
    original = tmp_path / "original.png"
    original.write_bytes(b"fixture")
    asset = await store.update_path(str(original), tags=["候选"], rating=5, favorite=True)
    renamed = tmp_path / "new-name.png"
    original.rename(renamed)

    class RenamedPath(SyntheticIndex):
        def search(self, spec):
            hit = FileHit(str(renamed), renamed.name, str(tmp_path), "png", 7, "", "", "", False)
            return SearchPage([hit], 1, 0, spec.limit, 0, spec.query)

    page = await LibraryFileService(store, RenamedPath(1)).search({
        "query": "new", "tags": ["候选"], "favorite_only": True, "resumable": True,
    })
    assert len(page["items"]) == 1
    assert page["items"][0]["path"] == str(renamed)
    assert page["items"][0]["asset"]["asset_id"] == asset["asset_id"]
