"""Verify one-click training and import state without touching installed voices."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import voice_training_assets as assets
from lamtools_core.local_models import voice_workshop as workshop


def examples_at(tmp_path, count=10):
    data = []
    for index in range(count):
        p = tmp_path / f"sample-{index:02}.wav"
        p.write_bytes(bytes([index+1]) * 128)
        data.append({"path": str(p), "text": f"原始台词 {index+1}。"})
    return data


def test_examples_validation(tmp_path):
    rows = examples_at(tmp_path)
    assert len(workshop._examples(rows)) == 10
    with pytest.raises(ValueError, match="few_samples"):
        workshop._examples(rows[:9])
    with pytest.raises(ValueError, match="invalid"):
        workshop._examples([*rows[:-1], rows[0]])
    rows[-1]["path"] = str(Path(rows[-1]["path"]).relative_to(tmp_path))
    with pytest.raises(ValueError, match="invalid"):
        workshop._examples(rows)
    with pytest.raises(ValueError, match="invalid"):
        workshop._valid_name("坏\u0000名称")
    assert workshop._valid_name("  清楚的响声  ") == "清楚的响声"


def test_regular_win_python_and_abi3_wheels_only():
    assert assets._wheel_rank("hf_xet-1.4.2-cp37-abi3-win_amd64.whl") > 0
    assert assets._wheel_rank("numpy-2.4.4-cp314-cp314t-win_amd64.whl") == 0
    assert assets._wheel_rank("torch-2.9.1-cp314-cp314-win_amd64.whl") > 0
    assert assets._wheel_rank("numpy-2.4.4-cp314-cp314-manylinux_x86_64.whl") == 0


def _stage_fake_training(service, tmp_path, monkeypatch):
    """Real product service; small validated artifact, synthetic native boundaries."""
    monkeypatch.setattr(workshop, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(workshop.shutil, "disk_usage", lambda p: SimpleNamespace(free=30_000_000_000))
    monkeypatch.setattr(workshop.trained_assets, "compatible_release",
                        lambda: (object(), {"capability": 89, "vramMiB": 8192, "vramFreeMiB": 4700}))
    monkeypatch.setattr(workshop.trained_assets, "runtime_status", lambda *_: (True, 0))
    offline = {"state": "ready", "knownBytes": 0, "additional": False}
    monkeypatch.setattr(assets, "setup_status", lambda *a, **k: dict(offline))
    cfg = {"binary": tmp_path / "official-cuda.exe", "model": tmp_path / "shared-base.gguf",
           "codec": tmp_path / "shared-codec.gguf", "device": "CUDA0", "free_mib": 10240}
    monkeypatch.setattr(service, "_shared_playback", lambda: dict(cfg))

    async def prepared(root, status, cancel, **options):
        assert options["download"] is False
        return {"base": str(cfg["model"]), "codec": str(cfg["codec"]), "embedded": True}

    monkeypatch.setattr(assets, "prepare", prepared)

    async def train(runtime, manifest):
        import struct

        request = json.loads(manifest.read_bytes())
        assert request["base"] == str(cfg["model"]) and request["shared_base"] is True
        assert len(request["examples"]) == 10
        trained = manifest.parent / "trained"
        trained.mkdir()
        workshop.shared.write(trained / "adapter.lora",
                              [(0, 0, 32, 1, 1, 0.125, struct.pack("<32f", *([.01] * 32)),
                                struct.pack("<f", 0.5))])
        (trained / "speaker.spk").write_bytes(struct.pack("<2048f", *([.01] * 2048)))
        (trained / "training.json").write_text('{"baseline_holdout_loss": 3.0, "selected_holdout_loss": 1.8}')

    monkeypatch.setattr(service, "_worker", train)
    original = tmp_path / "originals"
    original.mkdir()
    return ({"kind": "workshop_start", "name": "Shared fixture", "examples": examples_at(original)}, cfg)


def test_voice_is_committed_only_after_preview(tmp_path, monkeypatch):
    service = workshop.VoiceWorkshop(tmp_path / "models")
    request, cfg = _stage_fake_training(service, tmp_path, monkeypatch)
    live, finish = asyncio.Event(), asyncio.Event()

    async def preview(trained, job):
        assert not service._catalog()
        assert json.loads((trained / "manifest.json").read_bytes())["version"] == 2
        assert not (trained / "talker.gguf").exists()
        live.set()
        await finish.wait()

    monkeypatch.setattr(service, "_preview", preview)

    async def run():
        assert (await service.action(request))["busy"]
        await asyncio.wait_for(live.wait(), 2)
        observed = await service.action({"kind": "workshop_status"})
        assert observed["phase"] == "preview" and "previewVoice" not in observed
        assert (await service.action(request))["issue"] == "busy"
        finish.set()
        await service._job
        status = await service.action({"kind": "workshop_status"})
        assert not status["busy"] and not status["issue"] and status["progress"] == 100
        identity = status["previewVoice"]
        folder = service.voices / identity
        assert {p.name for p in folder.iterdir()} == {"adapter.lora", "speaker.spk", "training.json", "manifest.json"}
        assert json.loads((folder / "manifest.json").read_bytes())["base_sha256"] == workshop.shared.BASE_SHA256
        assert (await service.action({"kind": "workshop_apply", "voice": identity}))["previewVoice"] == identity
        reloaded = workshop.VoiceWorkshop(service.models_root)
        monkeypatch.setattr(reloaded, "_shared_playback", lambda: dict(cfg))
        assert reloaded.voice_config(identity)["model"] == cfg["model"]
        (folder / "adapter.lora").write_bytes(b"tampered!")
        assert not reloaded.voice_config(identity)
        assert not list(service.root.glob("training-*"))
        await service.close()

    asyncio.run(run())


@pytest.mark.parametrize("cancel", [False, True])
def test_preview_failure_or_cancel_does_not_publish(tmp_path, monkeypatch, cancel):
    service = workshop.VoiceWorkshop(tmp_path / "models")
    request, _ = _stage_fake_training(service, tmp_path, monkeypatch)
    live, never = asyncio.Event(), asyncio.Event()
    async def preview(trained, job):
        live.set()
        if cancel:
            await never.wait()
        raise ValueError("preview")
    monkeypatch.setattr(service, "_preview", preview)

    async def run():
        await service.action(request)
        await asyncio.wait_for(live.wait(), 2)
        if cancel:
            answer = await service.action({"kind": "workshop_cancel"})
            assert "previewVoice" not in answer
        await asyncio.wait_for(asyncio.shield(service._job), 2)
        status = await service.action({"kind": "workshop_status"})
        assert status["issue"] == ("cancelled" if cancel else "preview")
        assert "previewVoice" not in status and not service._catalog()
        assert not list(service.root.glob("training-*"))
        await service.close()

    asyncio.run(run())


def test_formal_cuda_not_ready_blocks_training(tmp_path, monkeypatch):
    service = workshop.VoiceWorkshop(tmp_path / "models")
    request, _ = _stage_fake_training(service, tmp_path, monkeypatch)
    monkeypatch.setattr(workshop.trained_assets, "runtime_status", lambda *_: (False, 123))
    async def forbidden(*args):
        pytest.fail("missing CUDA runtime started training")
    monkeypatch.setattr(service, "_worker", forbidden)
    async def run():
        status = await service.action({"kind": "workshop_status"})
        assert status["setup"]["state"] == "missing" and status["setup"]["knownBytes"] == 123
        assert (await service.action(request))["issue"] == "setup_required"
        assert service._job is None
    asyncio.run(run())


def test_existing_full_gguf_voice_still_resolves_without_shared_runtime(tmp_path, monkeypatch):
    service = workshop.VoiceWorkshop(tmp_path / "models")
    key = "user_" + "a" * 32
    folder = service.voices / key
    folder.mkdir(parents=True)
    (folder / "talker.gguf").write_bytes(b"GGUF" + b"fixture")
    (folder / "speaker.spk").write_bytes(bytes(8192))
    (folder / "training.json").write_text('{"baseline_holdout_loss": 3.0, "selected_holdout_loss": 1.8}')
    workshop._result(folder, "Existing voice", compact=False)
    monkeypatch.setattr(service, "_shared_playback", lambda: pytest.fail("legacy voice used new runtime"))
    monkeypatch.setattr(assets, "_dev", lambda: None)
    monkeypatch.setattr(assets, "model_path", lambda *args: tmp_path / "codec.gguf")
    monkeypatch.setattr(workshop.studio_assets, "trusted_runtime", lambda *args, **kwargs: True)
    assert service.voice_config(key)["model"] == folder / "talker.gguf"
    assert json.loads((folder / "manifest.json").read_bytes())["version"] == 1


def test_async_asr_workflow_with_vetted_clip(tmp_path, monkeypatch):
    service=workshop.VoiceWorkshop(tmp_path)

    async def recognize(path):
        assert path == str(tmp_path/"recording.wav")
        await asyncio.sleep(.001)
        return {"busy":False,"transcript":"测试台词","segments":[{"start_ms":12,"end_ms":410,"text":"测试台词"}]}

    monkeypatch.setattr(service, "_transcribe", recognize)
    async def run():
        launch = await service.action({"kind":"workshop_transcribe", "path":str(tmp_path/"recording.wav")})
        key=launch["transcriptJob"]
        assert launch["busy"]
        assert (await service.action({"kind":"workshop_transcript","transcriptJob":key}))["busy"]
        assert (await service.action({"kind":"workshop_transcript","transcriptJob":"other"}))["issue"] == "invalid"
        await service._asr_jobs[key][0]
        result=await service.action({"kind":"workshop_transcript","transcriptJob":key})
        assert not result["busy"] and result["segments"][0]["text"] == result["transcript"]
        await service.close()
        assert not service._asr_jobs
    asyncio.run(run())


def test_setup_is_explicit_pollable_and_retryable(tmp_path, monkeypatch):
    from lamtools_core.local_models.reading import Reader

    service = Reader(tmp_path / "models")
    monkeypatch.setattr(workshop, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(service.workshop, "_workshop_release", lambda: object())
    monkeypatch.setattr(workshop.trained_assets, "runtime_status", lambda *_: (True, 0))
    playback_installs = []
    async def official_runtime(*args, **kwargs):
        playback_installs.append(True)
    monkeypatch.setattr(workshop.trained_assets, "install", official_runtime)
    args = []
    active = asyncio.Event()
    proceed = asyncio.Event()

    async def prepare(root, progress, cancel, *, transfer, ffmpeg_lock):
        args.append(root)
        transfer("torch", 20, 100)
        active.set()
        await proceed.wait()
        if len(args) == 1:
            raise ValueError("network")
        return {"embedded": False}

    async def forbidden(*_args, **_kwargs):
        pytest.fail("setup attempted to train")

    monkeypatch.setattr(assets, "prepare", prepare)
    monkeypatch.setattr(service.workshop, "_worker", forbidden)

    async def run():
        for _ in range(2):
            status = await service.action({"kind": "workshop_status"})
            assert status["setup"]["state"] == "missing"
            assert not args and not service.workshop.root.exists()
        originals = tmp_path / "originals"
        originals.mkdir()
        training = {"kind": "workshop_start", "name": "Test", "examples": examples_at(originals)}
        monkeypatch.setattr(service.studio, "release_idle", lambda: True)
        assert (await service.action(training))["issue"] == "setup_required"
        assert (await service.action({"kind": "workshop_prepare", "url": "invalid"}))["issue"] == "invalid"
        assert (await service.action({"kind": "workshop_prepare"}))["setup"]["state"] == "preparing"
        await asyncio.wait_for(active.wait(), 2)
        progress = (await service.action({"kind": "workshop_status"}))["setup"]
        assert (progress["phase"], progress["currentBytes"], progress["currentTotal"]) == ("torch", 20, 100)
        assert not service.workshop.training_busy()
        assert (await service.action({"kind": "workshop_prepare"}))["issue"] == "busy"
        assert (await service.action(training))["issue"] == "busy"
        proceed.set()
        await service.workshop._job
        failure = (await service.action({"kind": "workshop_status"}))["setup"]
        assert failure["state"] == "failed" and failure["issue"] == "network"
        assert (await service.action({"kind": "workshop_prepare"}))["busy"]
        await service.workshop._job
        assert (await service.action({"kind": "workshop_status"}))["setup"]["state"] == "ready"
        assert len(args) == 2 and playback_installs == [True]

    asyncio.run(run())


def test_setup_size_defers_unknown_and_accounts_for_reusable_assets(tmp_path, monkeypatch):
    from dataclasses import replace

    root = tmp_path / "models" / "voice-workshop" / "assets"
    monkeypatch.setattr(assets, "TORCH", ("https://download.pytorch.org/test", hashlib.sha256(b"complete").hexdigest(), 8))
    monkeypatch.setattr(assets, "BASE", replace(assets.BASE, size=5))
    monkeypatch.setattr(assets.studio_assets, "CODEC", replace(assets.studio_assets.CODEC, size=7, digest=hashlib.sha256(b"1234567").hexdigest()))
    monkeypatch.setattr(assets, "TRAIN_CLI", replace(assets.TRAIN_CLI, size=9))
    assert assets.setup_status(root) == {"state": "missing", "knownBytes": 29, "additional": True}
    part = root / "downloads" / "torch.whl.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"partial")
    shared = assets._shared_model(root, assets.studio_assets.CODEC)
    shared.parent.mkdir(parents=True)
    shared.write_bytes(b"1234567")
    assert assets.setup_status(root) == {"state": "missing", "knownBytes": 15, "additional": True}


def test_resume_small_pinned_archive_with_real_downloader(tmp_path, monkeypatch):
    import hashlib
    import httpx

    payload = b"workshop-test-payload"
    expected = hashlib.sha256(payload).hexdigest()
    target = tmp_path / "test.whl"
    target.with_suffix(".whl.part").write_bytes(payload[:6])
    requests = []

    def route(request):
        requests.append(request.headers.get("range"))
        if not request.headers.get("range"):
            return httpx.Response(200, content=payload)
        return httpx.Response(206, content=payload[6:], headers={
            "Content-Range": f"bytes 6-{len(payload)-1}/{len(payload)}"})

    api = httpx.AsyncClient
    monkeypatch.setattr(assets, "asset_client", lambda **kw: api(transport=httpx.MockTransport(route), **kw))
    async def run():
        for _ in range(2):
            await assets._download("https://download.pytorch.org/test", expected, len(payload), target,
                                   lambda *_: None, lambda: False, size=len(payload))
    asyncio.run(run())
    assert requests == ["bytes=6-"]
    assert target.read_bytes() == payload
    target.unlink()
    target.with_suffix(".whl.part").write_bytes(b"!" * len(payload))
    asyncio.run(run())
    assert requests == ["bytes=6-", None]
    assert target.read_bytes() == payload


def test_stable_import_registers_in_place_and_invalidates_changed_source(tmp_path, monkeypatch):
    from dataclasses import replace

    root = tmp_path / "models" / "voice-workshop" / "assets"
    payload = b"actual official test blob"
    pin = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(assets, "BASE", replace(assets.BASE, size=len(payload), digest=pin))
    monkeypatch.setattr(assets, "_temporary", lambda path: False)
    source = tmp_path / "old name.gguf"
    target = assets.studio_assets.Pack(root).path(assets.BASE)
    source.write_bytes(b"!" * len(payload))
    with pytest.raises(ValueError, match="unrecognized_asset"):
        assets.cache_import(root, str(source), lambda *_: None, lambda: False)
    assert assets.model_path(root, assets.BASE) is None
    source.write_bytes(payload)
    progress = []
    assets.cache_import(root, str(source), lambda *x: progress.append(x), lambda: False)
    assert progress[-1] == ("import", len(payload), len(payload))
    assert source.read_bytes() == payload and not target.exists()
    assert assets.model_path(root, assets.BASE) == source.resolve()
    stored = (root / "registered-assets-v1.json").stat().st_mtime_ns
    assets.cache_import(root, str(source), lambda *_: pytest.fail("registered twice"), lambda: False)
    assert (root / "registered-assets-v1.json").stat().st_mtime_ns == stored
    source.write_bytes(b"?" * len(payload))
    assert assets.model_path(root, assets.BASE) is None
    source.unlink()
    assert assets.model_path(root, assets.BASE) is None


def test_temporary_import_requires_explicit_retained_copy(tmp_path, monkeypatch):
    from dataclasses import replace

    root = tmp_path / "models" / "voice-workshop" / "assets"
    payload = b"official wheel surrogate"
    pin = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(assets, "TORCH", (assets.TORCH[0], pin, len(payload)))
    source = tmp_path / "old-temp.whl"
    source.write_bytes(payload)
    target = root / "downloads" / "torch.whl"
    with pytest.raises(ValueError, match="temporary_asset"):
        assets.cache_import(root, str(source), lambda *_: None, lambda: False)
    assert not target.exists()
    assets.cache_import(root, str(source), lambda *_: None, lambda: False, copy_temporary=True)
    assert source.read_bytes() == target.read_bytes() == payload
    assert not (root / "registered-assets-v1.json").exists()


def test_imported_archive_uses_same_verified_stream(tmp_path):
    import zipfile
    from lamtools_voice.reading_files import Archive, Member

    original = tmp_path / "native.zip"
    blob = b"official runtime surrogate"
    member = Member("test/runtime.dll", len(blob), hashlib.sha256(blob).hexdigest())
    with zipfile.ZipFile(original, "w") as z:
        z.writestr(member.name, blob)
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    spec = Archive("https://example.invalid/test.zip", original.stat().st_size, digest, (member,))
    output = tmp_path / "runtime"
    with assets._verified_archive(original, digest, spec.size, lambda: False) as archive:
        assets.speech_assets.unpack(tmp_path / "nonexistent.zip", output, spec, source=archive)
    assert (output / member.filename).read_bytes() == blob


def test_registered_base_reduces_missing_size_without_writing(tmp_path, monkeypatch):
    from dataclasses import replace

    root = tmp_path / "models" / "voice-workshop" / "assets"
    monkeypatch.setattr(assets, "BASE", replace(assets.BASE, size=5, digest=hashlib.sha256(b"12345").hexdigest()))
    path = assets._shared_model(root, assets.BASE)
    path.parent.mkdir(parents=True)
    before = assets.setup_status(root)["knownBytes"]
    path.write_bytes(b"abcde")
    assert assets.setup_status(root)["knownBytes"] == before
    path.write_bytes(b"12345")
    assert assets.setup_status(root)["knownBytes"] == before - 5
    assert not root.exists()


def test_import_entry_never_downloads_or_trains(tmp_path, monkeypatch):
    import hashlib
    from dataclasses import replace
    from lamtools_core.local_models.reading import Reader

    model = tmp_path / "sample.gguf"
    blob = b"known test weights"
    model.write_bytes(blob)
    monkeypatch.setattr(workshop, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(assets, "BASE", replace(assets.BASE, size=len(blob), digest=hashlib.sha256(blob).hexdigest()))
    service = Reader(tmp_path / "models")
    monkeypatch.setattr(service.workshop, "_workshop_release", lambda: object())
    monkeypatch.setattr(workshop.trained_assets, "runtime_status", lambda *_: (True, 0))
    monkeypatch.setattr(assets, "_temporary", lambda path: False)
    async def forbidden(*args, **kw):
        pytest.fail("import started a download or training")
    monkeypatch.setattr(assets, "prepare", forbidden)
    monkeypatch.setattr(service.workshop, "_worker", forbidden)

    async def run():
        before = (await service.action({"kind": "workshop_status"}))["setup"]["knownBytes"]
        assert (await service.action({"kind": "workshop_import_assets", "paths": [], "copyTemporary": False}))["issue"] == "invalid"
        start = await service.action({"kind": "workshop_import_assets", "paths": [str(model)], "copyTemporary": False})
        assert start["busy"]
        await service.workshop._job
        status = (await service.action({"kind": "workshop_status"}))["setup"]
        assert status["state"] == "missing" and status["knownBytes"] == before - len(blob)
        assert model.read_bytes() == blob

    asyncio.run(run())


def test_workshop_transcription_requires_explicit_mixed_setup(tmp_path, monkeypatch):
    source = tmp_path / "sample.wav"
    source.write_bytes(b"sample")
    service = workshop.VoiceWorkshop(tmp_path / "models")
    consulted = []
    ready = False

    def checked(root, pack, *, quick):
        consulted.append((root, pack, quick))
        return ready

    async def recognize(path):
        assert path == source
        return {"busy": False, "transcript": "local fixture"}

    monkeypatch.setattr(workshop.dictation_files, "ready", checked)
    monkeypatch.setattr(service, "_recognize", recognize)
    assert asyncio.run(service._transcribe(str(source))) == {"busy": False, "issue": "speech_setup_required"}
    assert not service.root.exists()  # No setup side effects, even on disk.
    ready = True
    assert asyncio.run(service._transcribe(str(source)))["transcript"] == "local fixture"
    assert consulted == [(service.models_root / "dictation", "mixed", True)] * 2

@pytest.mark.asyncio
async def test_fast_pinned_mirror_does_not_wait_for_slow_peer(tmp_path, monkeypatch):
    release_slow = asyncio.Event()
    cancelled_slow = asyncio.Event()
    async def probe(mirror, item):
        if not mirror:
            try:
                await release_slow.wait()
            finally:
                cancelled_slow.set()
        return "online"

    async def acquire(root, item, mirror, progress):
        assert mirror and not release_slow.is_set()
        return tmp_path / "verified"

    monkeypatch.setattr(assets.hf_download, "probe", probe)
    monkeypatch.setattr(assets.hf_download, "acquire_speech", acquire)
    result = await asyncio.wait_for(assets._weight(tmp_path, object(), lambda *_: None, lambda: False), 1)
    assert result == tmp_path / "verified" and cancelled_slow.is_set()


@pytest.mark.asyncio
async def test_cuda_training_failure_keeps_no_voice_and_can_retry(tmp_path, monkeypatch):
    service = workshop.VoiceWorkshop(tmp_path / "models")
    request, _ = _stage_fake_training(service, tmp_path, monkeypatch)
    original = service._worker
    async def limited(*args):
        raise ValueError("memory")
    async def preview(*args):
        pass
    monkeypatch.setattr(service, "_worker", limited)
    monkeypatch.setattr(service, "_preview", preview)
    await service.action(request)
    await service._job
    assert service._issue == "memory"
    assert list(service.voices.iterdir()) == []
    assert not list(service.root.glob("training-*"))
    monkeypatch.setattr(service, "_worker", original)
    await service.action(request)
    await service._job
    assert service._issue == "" and len(list(service.voices.iterdir())) == 1

@pytest.mark.asyncio
async def test_mirror_fallback_verifies_actual_bytes_over_loopback(tmp_path, monkeypatch):
    import concurrent.futures
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from types import SimpleNamespace
    import httpx

    # Both mirrors advertise the same pinned manifest; the first one lying
    # about its payload cannot publish or poison the verified final file.
    body = b"voice weights fixture"
    digest = hashlib.sha256(body).hexdigest()
    model = SimpleNamespace(repo="fixture/model", revision="1234", filename="model.gguf",
                            size=len(body), digest=digest)
    manifest = json.dumps({"id": model.repo, "sha": model.revision, "siblings": [
        {"rfilename": model.filename, "size": len(body), "lfs": {"sha256": digest}},
    ]}).encode()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path.startswith("/slow/api"):
                # Force the corrupt route to be tried first without depending
                # on the machine's wall clock or socket scheduling.
                assert self.server.bad_started.wait(2)
            if "/api/" in self.path:
                data = manifest
            else:
                bad = self.path.startswith("/fast/")
                requests.append(self.path)
                if bad:
                    self.server.bad_started.set()
                data = b"x" * len(body) if bad else body
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    import threading
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.bad_started = threading.Event()
        port = server.server_port
        monkeypatch.setattr(assets.hf_download, "_base",
                            lambda mirror: f"http://127.0.0.1:{port}/{'slow' if mirror else 'fast'}")
        monkeypatch.setattr(assets.hf_download, "_allowed",
                            lambda url, mirror: url.host == "127.0.0.1" and url.port == port)
        monkeypatch.setattr(assets.hf_download, "_client", lambda _url: httpx.AsyncClient(trust_env=False))
        monkeypatch.setattr(assets.hf_download, "asset_client", lambda **kw: httpx.AsyncClient(trust_env=False, **kw))
        monkeypatch.setattr(assets.hf_download, "destination", lambda root, _model: root / "model.gguf")
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            runner = pool.submit(server.serve_forever, 0.02)
            try:
                result = await asyncio.wait_for(
                    assets._weight(tmp_path, model, lambda *_: None, lambda: False), 4)
                assert result.read_bytes() == body
                assert [path.split("/")[1] for path in requests] == ["fast", "slow"]
            finally:
                server.shutdown()
                runner.result()
