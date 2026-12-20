"""Keep native shared-Base discovery and playback on one pinned read."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import os
from pathlib import Path
from threading import Barrier
import time

import pytest

from lamtools_core.local_models import studio_assets, voice_training_assets
from lamtools_core.local_models import voice_workshop
from lamtools_voice import shared_base_adapter as shared


def test_cold_native_playback_reads_each_pinned_model_only_once(tmp_path, monkeypatch):
    workshop = voice_workshop.VoiceWorkshop(tmp_path / "models")
    assets = voice_training_assets
    base_bytes, codec_bytes = b"fixture-reusable-talker", b"fixture-reusable-codec"
    base = replace(assets.BASE, digest=hashlib.sha256(base_bytes).hexdigest(), size=len(base_bytes))
    codec = replace(studio_assets.CODEC, digest=hashlib.sha256(codec_bytes).hexdigest(), size=len(codec_bytes))
    monkeypatch.setattr(assets, "BASE", base)
    monkeypatch.setattr(studio_assets, "CODEC", codec)
    monkeypatch.setattr(shared, "BASE_SHA256", base.digest)
    monkeypatch.setattr(voice_workshop.trained_assets, "compatible_release", lambda: (object(), {"vramFreeMiB": 8000}))
    binary = tmp_path / "pinned-native-worker.exe"
    monkeypatch.setattr(voice_workshop.trained_assets, "ready_binary", lambda *_: binary)
    data = {}
    for model, content in ((base, base_bytes), (codec, codec_bytes)):
        p = studio_assets.Pack(workshop.assets).path(model)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content)
        data[model.filename] = p.resolve()
    reads = Counter()
    file_digest = hashlib.file_digest

    def read_once(file, algorithm):
        reads[Path(file.name).name] += 1
        return file_digest(file, algorithm)

    monkeypatch.setattr(hashlib, "file_digest", read_once)
    first = workshop._shared_playback()
    assert first["model"] == data[base.filename] and first["codec"] == data[codec.filename]
    assert workshop._shared_playback() == first
    assert reads == Counter({base.filename: 1, codec.filename: 1}), "discovery and playback rehashed the same pinned file"


def test_change_while_hashing_never_reuses_old_verified_identity(tmp_path, monkeypatch):
    p = tmp_path / "pinned.gguf"
    p.write_bytes(b"original-data")
    digest = hashlib.sha256(p.read_bytes()).hexdigest()
    original = hashlib.file_digest
    stamp = p.stat()

    def change_after_digest(file, algorithm):
        value = original(file, algorithm)
        p.write_bytes(b"new-file-data")  # same size, different content
        os.utime(p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        return value

    monkeypatch.setattr(hashlib, "file_digest", change_after_digest)
    with pytest.raises((OSError, ValueError), match="integrity"):
        shared.verified(p, digest, len(b"original-data"))

def test_simultaneous_voice_lookup_and_playback_share_the_same_cold_read(tmp_path, monkeypatch):
    p = tmp_path / "pinned.gguf"
    content = b"fixture base with a pinned digest"
    p.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    barrier = Barrier(2)
    cold_reads = []
    original = hashlib.file_digest

    def count(file, algorithm):
        cold_reads.append(Path(file.name))
        time.sleep(0.06)
        return original(file, algorithm)

    monkeypatch.setattr(hashlib, "file_digest", count)

    def discover():
        barrier.wait(timeout=2)
        return voice_training_assets._pinned_local(p, digest, len(content))

    def play():
        barrier.wait(timeout=2)
        return shared.verified(p, digest, len(content))

    with ThreadPoolExecutor(max_workers=2) as pool:
        discovered = pool.submit(discover)
        playback = pool.submit(play)
        assert discovered.result(timeout=2) is True
        assert playback.result(timeout=2) == p.resolve()
    assert cold_reads == [p.resolve()]
