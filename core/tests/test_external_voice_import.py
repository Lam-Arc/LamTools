"""External native adapters enter the same reading catalog without importing a Base."""
from __future__ import annotations

import asyncio
import json
import struct

import pytest

from lamtools_core.local_models.runtime import DesktopModels
from lamtools_core.local_models.voice_workshop import VoiceWorkshop, _digest, shared


def _package(root, *, shape=(2048, 1024), manifest=True):
    root.mkdir()
    a, s = root / shared.ADAPTER, root / shared.SPEAKER
    nx, ny = shape
    shared.write(a, [(0, 1, nx, ny, 1, .125, struct.pack("<f", .01) * nx, struct.pack("<f", .02) * ny)])
    s.write_bytes(struct.pack("<f", .01) * 2048)
    if manifest:
        (root / "manifest.json").write_text(json.dumps({
            "version": 2, "label": "Imported fixture", "base_sha256": shared.BASE_SHA256,
            "sha256": {path.name: _digest(path) for path in (a, s)},
        }), encoding="utf-8")
    return a, s


def test_real_reading_dispatch_imports_reopens_and_reuses_shared_base(tmp_path, monkeypatch):
    source = tmp_path / "standalone"
    a, s = _package(source)
    root = tmp_path / "configured-models"
    playback = {"binary": tmp_path / "qwen-tts.exe", "model": tmp_path / "shared-base.gguf",
                "codec": tmp_path / "codec.gguf", "device": "CUDA0", "free_mib": 8000}

    def no_playback():
        pytest.fail("Import tried to load or prepare an inference model")

    async def run():
        first = DesktopModels(root)
        monkeypatch.setattr(first.reader.workshop, "_shared_playback", no_playback)

        async def rpc(service, kind, **fields):
            return await service.action({"action": "read_aloud", "request": {"kind": kind, **fields}})

        result = await rpc(first, "workshop_import_voice", paths=[str(source / "manifest.json")])
        assert result["busy"] is False
        identity = result["importedVoice"]
        record = first.reader.workshop.voices / identity
        assert result["voices"] == [{"id": identity, "label": "Imported fixture"}]
        assert "previewVoice" not in result and not first.reader.workshop._preview_voice
        assert {p.name for p in record.iterdir()} == {a.name, s.name, "manifest.json"}
        assert (record / a.name).read_bytes() == a.read_bytes()
        assert (record / s.name).read_bytes() == s.read_bytes()
        assert (await rpc(first, "workshop_import_voice", paths=[str(s), str(a)]))["existing"]
        a.unlink()
        s.unlink()
        second = DesktopModels(root)
        monkeypatch.setattr(second.reader.workshop, "_shared_playback", lambda: dict(playback))
        monkeypatch.setattr(second.reader.workshop, "_setup_status", lambda: {})
        assert (await rpc(second, "workshop_voices"))["voices"] == result["voices"]
        assert not (await rpc(second, "workshop_apply", voice=identity))["issue"]
        config = second.reader.workshop.voice_config(identity)
        assert config["backend"] == "shared-base-v1" and config["model"] == playback["model"]
        assert config["adapter"] == record / a.name and config["speaker"] == record / s.name
        assert list(first.reader.workshop.voices.iterdir()) == [record]
        await first.close()
        await second.close()

    asyncio.run(run())


@pytest.mark.parametrize("case, expected", [
    ("only_adapter", "import_files"),
    ("pickle", "import_format"),
    ("wrong_base", "import_base"),
    ("speaker_nan", "import_speaker"),
    ("foreign_shape", "import_format"),
    ("wrong_checksum", "import_integrity"),
    ("legacy_full_model", "import_format"),
])
def test_invalid_selection_never_creates_a_catalog_entry(tmp_path, case, expected):
    desk = tmp_path / "voice"
    a, s = _package(desk, shape=(32, 1) if case == "foreign_shape" else (2048, 1024))
    manifest = desk / "manifest.json"
    selected = [str(manifest)]
    if case == "only_adapter":
        selected = [str(a)]
    elif case == "pickle":
        a.write_bytes(b"\x80\x04X" + b"Never execute on import.")
    elif case == "wrong_base":
        data = bytearray(a.read_bytes())
        data[8:40] = b"\x01" * 32
        a.write_bytes(data)
    elif case == "speaker_nan":
        s.write_bytes(struct.pack("<f", float("nan")) * 2048)
    elif case == "wrong_checksum":
        s.write_bytes(struct.pack("<f", .03) * 2048)
    elif case == "legacy_full_model":
        manifest.write_text('{"version":1}', encoding="utf-8")
    service = VoiceWorkshop(tmp_path / "models")
    assert asyncio.run(service.action({"kind": "workshop_import_voice", "paths": selected})) == {"busy": False, "issue": expected}
    assert not service._catalog()
    if service.voices.exists():
        assert not list(service.voices.iterdir())
