from __future__ import annotations

from pathlib import Path

import pytest

from lamtools_core.app import rust_db


def test_development_library_fingerprint_is_line_ending_independent(tmp_path):
    crate = tmp_path / "crates" / "sunday-core-db"
    src = crate / "src"
    src.mkdir(parents=True)
    (tmp_path / "Cargo.lock").write_bytes(b"version = 1\n")
    (crate / "Cargo.toml").write_bytes(b"[package]\n")
    (crate / "build.rs").write_bytes(b"fn main() {}\n")
    body = src / "lib.rs"
    body.write_bytes(b"first\nsecond\n")
    known = rust_db._source_fingerprint(tmp_path)
    body.write_bytes(b"first\r\nsecond\r\n")
    assert rust_db._source_fingerprint(tmp_path) == known
    body.write_bytes(b"changed\nsecond\n")
    assert rust_db._source_fingerprint(tmp_path) != known


def test_native_backend_ignores_a_different_build_before_opening_a_database(tmp_path, monkeypatch):
    older, matching = tmp_path / "older.dll", tmp_path / "matching.dll"
    for file in (older, matching):
        file.touch()

    class NativeFunction:
        def __init__(self, value=0):
            self.value = value

        def __call__(self, *args):
            return self.value

    class Native:
        def __init__(self, fingerprint):
            self.sunday_core_db_source_fingerprint = NativeFunction(fingerprint)
            self.sunday_core_db_ffi_version = NativeFunction(rust_db.CORE_DB_FFI_VERSION)
            self.sunday_core_db_open = NativeFunction(1)
            self.sunday_core_db_call = NativeFunction()
            self.sunday_core_db_close = NativeFunction()
            self.sunday_core_db_free = NativeFunction()

    monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    monkeypatch.setattr(rust_db, "_candidate_library_paths", lambda: [older, matching])
    monkeypatch.setattr(rust_db, "_development_build_id", lambda: 22)
    libs = {str(older): Native(11), str(matching): Native(22)}
    monkeypatch.setattr(rust_db.ctypes, "CDLL", lambda path: libs[path])
    assert rust_db._load_native_library() is libs[str(matching)]
    # An installed Python/native mismatch fails closed instead of attempting an open.
    libs[str(matching)].sunday_core_db_ffi_version = NativeFunction(99)
    assert rust_db._load_native_library() is None
