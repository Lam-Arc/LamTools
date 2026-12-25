"""External native adapters enter the same reading catalog without importing a Base."""
from __future__ import annotations

import asyncio
import json
import struct
import zipfile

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
        assert result["voices"] == [{"id": identity, "label": "Imported fixture", "sharedPlayback": True}]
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


@pytest.mark.asyncio
async def test_cold_import_reports_playback_requirements_not_a_missing_voice(tmp_path, monkeypatch):
    from lamtools_core.local_models import trained_voice_assets

    source = tmp_path / "import"
    _package(source)
    service = DesktopModels(tmp_path / "models")
    monkeypatch.setattr(trained_voice_assets, "cuda_playback_device", lambda: {
        "capability": 89, "driver": (621, 47, 0), "vramMiB": 12_000, "vramFreeMiB": 8_000,
    })
    request = lambda kind, **fields: service.action(
        {"action": "read_aloud", "request": {"kind": kind, **fields}})
    try:
        voice_id = (await request("workshop_import_voice", paths=[str(source / "manifest.json")]))["importedVoice"]
        options = dict(voice=voice_id, style="auto", rate=1, id="a" * 32)
        audition = await request("start", **options, text="你好，这是试听。", offset=0)
        assert audition == {"busy": False, "issue": "playback_setup_required"}
        assert (await request("stream_start", **options))["issue"] == "playback_setup_required"
        assert not (service.reader.workshop.assets).exists()
        for _ in range(50):
            shot = await request("status")
            if not shot.get("checking"):
                break
            await asyncio.sleep(.01)
        status = shot["sharedPlayback"]
        assert status["available"] and not status["ready"]
        assert status["missing"] == ["runtime", "base", "codec"]
        assert status["voiceIds"] == [voice_id]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_import_prepare_retry_and_render_use_only_shared_playback(tmp_path, monkeypatch):
    import base64
    from dataclasses import replace
    from hashlib import sha256
    import io
    from pathlib import Path
    from types import SimpleNamespace
    import zipfile

    import httpx
    from lamtools_core.local_models import hf_download, speech_assets, studio_assets, trained_voice_assets
    from lamtools_core.local_models import voice_training_assets as assets
    from lamtools_voice import sunday_trained_voice as trained
    from lamtools_voice.reading_files import Member

    base_bytes, codec_bytes, binary = b"isolated-talker", b"isolated-codec", b"isolated-verified-runtime"
    digest = lambda b: sha256(b).hexdigest()
    monkeypatch.setattr(assets, "BASE", replace(assets.BASE, size=len(base_bytes), digest=digest(base_bytes)))
    verify = shared.verified
    def verify_fixture(path, checksum, size):
        if Path(path).name == assets.BASE.filename and checksum == shared.BASE_SHA256:
            checksum = assets.BASE.digest  # The fixture supplies a tiny pinned stand-in, not a 2 GB model.
        return verify(path, checksum, size)
    monkeypatch.setattr(shared, "verified", verify_fixture)
    monkeypatch.setattr(studio_assets, "CODEC",
                        replace(studio_assets.CODEC, size=len(codec_bytes), digest=digest(codec_bytes)))
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as stream:
        stream.writestr("qwen-tts.exe", binary)
    packed = zip_buffer.getvalue()
    archive = replace(trained.CUDA_RELEASE.archive, size=len(packed), digest=digest(packed),
                      members=(Member("qwen-tts.exe", len(binary), digest(binary)),))
    release = replace(trained.CUDA_RELEASE, archive=archive)
    gpu = {"vramFreeMiB": 8200}
    compatible = True
    monkeypatch.setattr(trained_voice_assets, "compatible_release", lambda: (release if compatible else None, gpu))

    incoming = tmp_path / "disk-import"
    _package(incoming)
    store = tmp_path / "models"
    service = DesktopModels(store)
    request = lambda kind, **fields: service.action(
        {"action": "read_aloud", "request": {"kind": kind, **fields}})
    assets_seen, rendered = [], []
    fail_network = True
    disk_free = 10**10
    waiting = asyncio.Event()
    release_response = asyncio.Event()
    mapping = {Path(archive.url).name: packed, assets.BASE.filename: base_bytes, studio_assets.CODEC.filename: codec_bytes}

    async def offline_request(req):
        name = req.url.path.rsplit("/", 1)[-1]
        assert name in mapping and req.method == "GET"
        assets_seen.append(name)
        if fail_network:
            waiting.set()
            await release_response.wait()
            return httpx.Response(503)
        return httpx.Response(200, content=mapping[name])

    async def metadata(*_):
        return "online"

    def client(**_):
        return httpx.AsyncClient(transport=httpx.MockTransport(offline_request), trust_env=False)

    async def no_training(*args, **kw):
        pytest.fail("Imported LoRA playback never installs or trains a voice")

    pcm = bytes([1, 16, 2, 8]) * 240
    def local_renderer(session, clause):
        assert session.voice == identity and session.voice_config["backend"] == "shared-base-v1"
        assert session.voice_config["model"].read_bytes() == base_bytes
        assert session.voice_config["codec"].read_bytes() == codec_bytes
        assert session.voice_config["binary"].read_bytes() == binary
        assert session.voice_config["adapter"].is_relative_to(service.reader.workshop.voices)
        rendered.append((session.streaming, clause.text))
        return pcm, True

    monkeypatch.setattr(hf_download, "probe", metadata)
    monkeypatch.setattr(hf_download, "asset_client", client)
    monkeypatch.setattr(speech_assets, "asset_client", client)
    monkeypatch.setattr(trained_voice_assets.shutil, "disk_usage", lambda _: SimpleNamespace(free=disk_free))
    monkeypatch.setattr(assets, "prepare", no_training)
    monkeypatch.setattr(service.reader.workshop, "_worker", no_training)
    monkeypatch.setattr(service.reader.studio, "render", local_renderer)

    async def status():
        for _ in range(250):
            reply = await request("status")
            if not reply.get("checking"):
                return reply
            await asyncio.sleep(.004)
        pytest.fail("Asset inventory did not resolve")

    async def idle():
        for _ in range(250):
            reply = await status()
            if not reply["busy"]:
                return reply
            await asyncio.sleep(.004)
        pytest.fail("Playback installer did not settle")

    try:
        imported = await request("workshop_import_voice", paths=[str(incoming / "manifest.json")])
        identity = imported["importedVoice"]
        options = dict(voice=identity, style="auto", rate=1, id="a" * 32)
        start = dict(**options, text="这是隔离试听。", offset=0)
        assert not assets_seen and not (store / "voice-workshop" / "assets").exists()
        cold = await status()
        assert cold["sharedPlayback"]["missing"] == ["runtime", "base", "codec"]
        assert cold["sharedPlayback"]["bytes"] == len(packed) + len(base_bytes) + len(codec_bytes)

        compatible = False
        assert (await request("start", **start))["issue"] == "unsupported"
        assert (await request("install", pack="shared-base"))["issue"] == "unsupported"
        assert not assets_seen
        compatible = True

        disk_free = 42
        assert (await request("install", pack="shared-base"))["busy"]
        assert (await idle())["issue"] == "space"
        assert not assets_seen
        disk_free = 10**10

        assert (await request("install", pack="shared-base"))["pack"] == "shared-base"
        await asyncio.wait_for(waiting.wait(), 2)
        assert (await request("start", **start))["issue"] == "busy"
        assert (await request("install", pack="shared-base"))["busy"]
        assert len(assets_seen) == 1  # A second click did not start another request.
        release_response.set()
        failed = await idle()
        assert failed["issue"] == "network" and not failed["sharedPlayback"]["ready"]

        fail_network = False
        assets_seen.clear()
        assert (await request("install", pack="shared-base"))["busy"]
        ready = (await idle())["sharedPlayback"]
        assert ready["ready"] and ready["missing"] == [] and ready["bytes"] == 0
        assert sorted(assets_seen) == sorted(mapping)
        assert not any((store / "voice-workshop" / "assets" / name).exists()
                       for name in ("python-3.14", "native", "audio-tools"))

        await request("install", pack="shared-base")
        assert (await idle())["sharedPlayback"]["ready"]
        assert sorted(assets_seen) == sorted(mapping)  # All three valid assets were reused.

        assert "issue" not in await request("start", **start)
        assert base64.b64decode((await request("next", id=options["id"], seq=0))["pcm"]).startswith(pcm)
        assert "issue" not in await request("stream_start", **options)
        appended = await request("stream_append", id=options["id"], seq=0, text="实时试听。",
                                 playbackId="realtime-" + "b" * 32, replyEnded=True)
        assert appended["total"] == 1
        packet = await request("next", id=options["id"], seq=0)
        assert base64.b64decode(packet["pcm"]).startswith(pcm) and packet["speechCue"]["replyEnded"]
        assert [flag for flag, _ in rendered] == [False, True]

        gpu["vramFreeMiB"] = 128
        # A warm GPU worker may already own memory; setup readiness stays
        # true. If a new native worker cannot start, its own error propagates.
        assert (await status())["sharedPlayback"]["ready"]
        assert "issue" not in await request("start", **start)
        def no_room(*_):
            raise ValueError("memory")
        monkeypatch.setattr(service.reader.studio, "render", no_room)
        assert (await request("next", id=options["id"], seq=0))["issue"] == "memory"
        gpu["vramFreeMiB"] = 8200
        speaker = service.reader.workshop.voices / identity / shared.SPEAKER
        speaker.write_bytes(b"corrupt")
        assert (await request("start", **start))["issue"] == "integrity"
        speaker.unlink()
        assert (await request("start", **start))["issue"] == "missing"
    finally:
        release_response.set()
        await service.close()


def _voice_zip(path, folders):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for outer, source in folders:
            for name in ("manifest.json", shared.ADAPTER, shared.SPEAKER):
                archive.write(source / name, "/".join(filter(None, (outer, name))))
        archive.writestr("README.txt", "A synthetic local QA package.")


@pytest.mark.asyncio
async def test_folder_zip_and_individual_files_share_one_validated_import(tmp_path):
    source = tmp_path / "导入示例"
    a, s = _package(source)
    archive = tmp_path / "voice-at-root.zip"
    wrapped = tmp_path / "voice-wrapped.ZIP"
    _voice_zip(archive, [("", source)])
    _voice_zip(wrapped, [("一个音色包", source)])
    service = DesktopModels(tmp_path / "models")

    async def choose(*paths):
        return await service.action({"action": "read_aloud", "request": {
            "kind": "workshop_import_voice", "paths": [str(path) for path in paths],
        }})

    try:
        imported = await choose(source)
        identity = imported["importedVoice"]
        assert not imported["existing"]
        assert imported["importedLabel"] == "Imported fixture"
        for selection in ((archive,), (wrapped,), (a, s), (source / "manifest.json",)):
            result = await choose(*selection)
            assert result["existing"] and result["importedVoice"] == identity
        folder = service.reader.workshop.voices / identity
        assert set(p.name for p in folder.iterdir()) == {"manifest.json", shared.ADAPTER, shared.SPEAKER}
        assert (folder / shared.ADAPTER).read_bytes() == a.read_bytes()
        assert (folder / shared.SPEAKER).read_bytes() == s.read_bytes()
        assert list(folder.parent.iterdir()) == [folder]
        assert not service.reader.workshop.assets.exists()
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case, issue", [
    ("invalid_zip", "import_archive"),
    ("multiple_voices", "import_archive"),
    ("incomplete_zip", "import_archive"),
    ("wrong_checksum", "import_integrity"),
    ("incomplete_folder", "import_files"),
    ("oversized", "import_size"),
])
async def test_package_must_contain_exactly_one_complete_verified_voice(tmp_path, monkeypatch, case, issue):
    from lamtools_core.local_models import voice_workshop

    source = tmp_path / "voice"
    _, speaker = _package(source)
    archive = tmp_path / "bundle.zip"
    if case == "invalid_zip":
        archive.write_bytes(b"not a voice package")
    elif case == "multiple_voices":
        second = tmp_path / "second"
        _package(second)
        _voice_zip(archive, [("Voice One", source), ("Voice Two", second)])
    elif case == "incomplete_zip":
        with zipfile.ZipFile(archive, "w") as zip:
            zip.write(source / shared.ADAPTER, shared.ADAPTER)
    elif case == "incomplete_folder":
        speaker.unlink()
    elif case == "wrong_checksum":
        speaker.write_bytes(struct.pack("<f", .03) * 2048)
        _voice_zip(archive, [("", source)])
    else:
        _voice_zip(archive, [("", source)])
        monkeypatch.setattr(voice_workshop, "_MAX_VOICE_ARCHIVE", 12, raising=False)

    service = VoiceWorkshop(tmp_path / "models")
    picked = source if case == "incomplete_folder" else archive
    response = await service.action({"kind": "workshop_import_voice", "paths": [str(picked)]})
    assert response == {"busy": False, "issue": issue}
    assert not service._catalog()
    assert not service.voices.exists() or not list(service.voices.iterdir())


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


@pytest.mark.asyncio
@pytest.mark.parametrize("historical_issue", ["cancelled", "network", "preview"])
async def test_apply_saved_voice_after_failed_training(tmp_path, monkeypatch, historical_issue):
    source = tmp_path / "import"
    _package(source)
    service = DesktopModels(tmp_path / "models")
    workshop = service.reader.workshop
    playback = {"binary": tmp_path / "fixture.exe", "model": tmp_path / "base.gguf",
                "codec": tmp_path / "codec.gguf", "device": "CUDA0", "free_mib": 8000}
    monkeypatch.setattr(workshop, "_shared_playback", lambda: playback.copy())
    monkeypatch.setattr(workshop, "_setup_status", lambda: {"state": "ready"})

    async def rpc(kind, **fields):
        return await service.action({"action": "read_aloud", "request": {"kind": kind, **fields}})

    try:
        voice = (await rpc("workshop_import_voice", paths=[str(source / "manifest.json")]))["importedVoice"]
        workshop._issue = historical_issue
        assert (await rpc("workshop_status"))["issue"] == historical_issue
        selected = await rpc("workshop_apply", voice=voice)
        assert selected["busy"] is False and not selected["issue"]
        assert selected["preferences"]["voice"] == voice
        assert (await rpc("preferences_get"))["preferences"]["voice"] == voice
        # Selecting an existing voice does not discard the failed training diagnosis.
        assert (await rpc("workshop_status"))["issue"] == historical_issue
        assert (await rpc("workshop_apply", voice="user_" + "f" * 32))["issue"] == "missing"
        assert (await rpc("preferences_get"))["preferences"]["voice"] == voice
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_apply_saved_voice_preserves_in_flight_setup_status(tmp_path, monkeypatch):
    source = tmp_path / "import"
    _package(source)
    service = DesktopModels(tmp_path / "models")
    workshop = service.reader.workshop
    playback = {"binary": tmp_path / "fixture.exe", "model": tmp_path / "base.gguf",
                "codec": tmp_path / "codec.gguf", "device": "CUDA0", "free_mib": 8000}
    monkeypatch.setattr(workshop, "_shared_playback", lambda: playback.copy())
    finish = asyncio.Event()

    async def rpc(kind, **fields):
        return await service.action({"action": "read_aloud", "request": {"kind": kind, **fields}})

    try:
        voice = (await rpc("workshop_import_voice", paths=[str(source / "manifest.json")]))["importedVoice"]
        workshop._setup_task = True
        workshop._setup_phase = "download"
        workshop._setup_done, workshop._setup_total = 12, 100
        workshop._job = asyncio.create_task(finish.wait())
        before = await rpc("workshop_status")
        assert before["busy"] is True and before["setup"]["currentBytes"] == 12
        selected = await rpc("workshop_apply", voice=voice)
        assert selected["busy"] is True and selected["setup"] == before["setup"]
        assert selected["preferences"]["voice"] == voice
        assert (await rpc("workshop_status"))["busy"] is True
    finally:
        finish.set()
        if workshop._job is not None:
            await workshop._job
        await service.close()
