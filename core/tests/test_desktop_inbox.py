"""(自选目录收件仍能安全入库，不开放任意路径)。"""
import hashlib
import json
from pathlib import Path

import pytest

from lamtools_core.file_library.http import ReceiveImport, _publish, _receipt_identity, _source


def receipt(base: Path, source: Path) -> ReceiveImport:
    data = {"id": "t_1", "peer": "phone", "path": str(source), "name": source.name,
            "size": source.stat().st_size, "mtime_ns": source.stat().st_mtime_ns}
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    key = hashlib.sha256(payload).hexdigest()
    ledger = base / "Sunday" / "p2p" / "inbox-imports-v1"
    ledger.mkdir(parents=True, exist_ok=True)
    (ledger / key).write_bytes(payload)
    return ReceiveImport(receipt_id=data["id"], from_peer=data["peer"], name=data["name"],
                         size=data["size"], desktop_key=key)


def test_custom_and_legacy_receipts_never_mix(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "Sunday"))
    data = tmp_path / "data"
    project = tmp_path / "project"
    day = "2026-12-14"
    current = tmp_path / "新收件" / day / "讲义.txt"
    legacy = tmp_path / "Sunday" / "received" / day / "讲义.txt"
    for p in (data, project, current.parent, legacy.parent):
        p.mkdir(parents=True)
    current.write_bytes(b"new")
    legacy.write_bytes(b"old")
    item = receipt(tmp_path, current)
    identity = _receipt_identity(item)
    assert identity["source_ref"] == item.desktop_key
    assert str(tmp_path) not in str(identity)
    rel, rev = _publish(project, data, item, "a" * 64, identity)
    assert (project / rel).read_bytes() == current.read_bytes() == b"new"
    assert rev == "sha256:" + hashlib.sha256(b"new").hexdigest()
    old = item.model_copy(update={"desktop_key": None, "relative": f"{day}/{current.name}"})
    assert _source(data, old).read_bytes() == legacy.read_bytes() == b"old"
    current.rename(current.with_suffix(".moved"))
    assert _publish(project, data, item, "a" * 64, identity) == (rel, rev)


def test_custom_receipt_rejects_forgery_and_changed_files(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    src = tmp_path / "文件.txt"
    src.write_bytes(b"one")
    item = receipt(tmp_path, src)
    for change in ({"from_peer": "other"}, {"receipt_id": "other"}, {"name": "other"}, {"size": 1}):
        with pytest.raises(ValueError):
            _source(tmp_path, item.model_copy(update=change))
    for change in ({"desktop_key": "../" * 21 + "x"}, {"relative": "2026-12-14/a.txt"},
                   {"staging_key": "a" * 64}):
        with pytest.raises(ValueError):
            _receipt_identity(item.model_copy(update=change))
    src.write_bytes(b"updated")
    with pytest.raises(ValueError):
        _source(tmp_path, item)
    marker = tmp_path / "Sunday" / "p2p" / "inbox-imports-v1" / item.desktop_key
    marker.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        _source(tmp_path, item)
