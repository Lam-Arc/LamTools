import asyncio
import hashlib
import shutil
import zipfile
from dataclasses import replace
from types import SimpleNamespace

import pytest

from lamtools_core.local_models import reading, studio_assets, voice_training_assets as assets, trained_voice_assets as native
from lamtools_core.local_models.voice_workshop import VoiceWorkshop
from lamtools_voice import sunday_trained_voice as voice
from lamtools_voice.reading_files import Archive, Member
from lamtools_core.local_models.device import parse_cuda_playback_device


def test_shipped_voice_pins_and_clean_state_do_not_imply_installed_runtime(tmp_path, monkeypatch):
    adapter, speaker = voice.artifacts()
    assert adapter.stat().st_size == 4_588_524 and speaker.stat().st_size == 8192
    monkeypatch.setattr(voice, "sys", SimpleNamespace(platform="win32", maxsize=2**63-1))
    monkeypatch.setattr(voice.platform, "machine", lambda: "AMD64")
    release = voice.release()
    assert voice.DEFAULT_APPROVED is True
    assert release.tag == "v0.4.2"
    assert release.capabilities == (75, 80, 86, 89, 90, 120)
    assert release.archive.size == 698_497_205
    assert release.archive.digest == "118068eec857f705e9ed18212b5cfa1483783e1c51262e8ec6f91980771a3acd"
    assert len(release.archive.members) == 25
    workshop = VoiceWorkshop(tmp_path)
    monkeypatch.setattr(native, "cuda_playback_device", lambda: {})
    assert workshop.trained_status() == {"available": False, "ready": False, "default": False, "bytes": 0,
                                         "runtimeBytes": 0, "modelBytes": 0, "runtimeReady": False}
    assert workshop.trained_voice_config() is None
    monkeypatch.setattr(native, "cuda_playback_device",
                        lambda: {"capability": 89, "driver": (621, 47, 0), "vramMiB": 12_000, "vramFreeMiB": 10_496})
    assert workshop.trained_status() == {"available": True, "ready": False, "default": False,
                                         "bytes": 3_069_096_085, "runtimeBytes": 698_497_205,
                                         "modelBytes": 2_370_598_880, "runtimeReady": False}
    assert workshop.trained_voice_config() is None
    assert not list(tmp_path.rglob("*"))


def test_reading_install_never_installs_training_runtime_when_only_codec_missing(tmp_path, monkeypatch):
    base, codec = assets.BASE, studio_assets.CODEC
    ready = {base}
    calls = []
    monkeypatch.setattr(assets, "_checked_model", lambda root, model: root if model in ready else None)
    monkeypatch.setattr(native, "compatible_release", lambda: (object(), {}))
    async def runtime_installed(*args):
        return tmp_path / "packaged.exe"
    monkeypatch.setattr(native, "install", runtime_installed)
    monkeypatch.setattr(native, "runtime_status", lambda *_: (True, 0))

    async def fake_weight(temp, item, report, cancel):
        calls.append(item)
        result = temp / "test.weight"
        result.write_bytes(b"test")
        ready.add(item)
        report(50, 100)
        return result

    async def forbidden(*args, **kwargs):
        pytest.fail("reading must not prepare the training runtime")

    monkeypatch.setattr(assets, "_weight", fake_weight)
    monkeypatch.setattr(assets, "prepare", forbidden)

    async def run():
        workshop = VoiceWorkshop(tmp_path)
        await workshop.install_trained(lambda *_: None)
        await workshop.install_trained(lambda *_: None)
    asyncio.run(run())
    assert calls == [codec]


def test_public_id_routes_to_new_playback_and_legacy_star_is_separate(tmp_path, monkeypatch):
    reader = reading.Reader(tmp_path)
    calls = []
    config = {"backend": "shared-base-v1", "device": "CUDA0"}
    monkeypatch.setattr(reader.workshop, "trained_voice_config", lambda voice_id: (calls.append(voice_id), config)[1])
    monkeypatch.setattr(studio_assets, "ready", lambda *args, **kwargs: True)

    async def run():
        args = {"kind": "start", "id": "1" * 32, "style": "auto", "rate": 1, "text": "A simple sentence.", "offset": 0}
        for voice_id in (voice.HE_YIN_ID, voice.QING_LING_ID, voice.HE_YIN_ID, voice.VOICE_ID):
            assert (await reader.action({**args, "voice": voice_id}))["total"] == 1
            assert reader.session.voice == voice_id
            assert reader.session.voice_config is config
        assert (await reader.action({**args, "voice": "star"}))["total"] == 1
        assert reader.session.voice_config is None
        await reader.close()
    asyncio.run(run())
    assert calls == [voice.HE_YIN_ID, voice.QING_LING_ID, voice.HE_YIN_ID, voice.VOICE_ID]


def test_device_readiness_gates_future_automatic_default(tmp_path, monkeypatch):
    workshop = VoiceWorkshop(tmp_path)
    monkeypatch.setattr(voice, "DEFAULT_APPROVED", True)
    monkeypatch.setattr(workshop, "_trained_models", lambda: (tmp_path / "base", tmp_path / "codec"))
    monkeypatch.setattr(native, "runtime_status", lambda *_: (True, 0))
    snapshot = {}
    monkeypatch.setattr(native, "compatible_release", lambda: (object() if snapshot else None, snapshot))
    assert not workshop.trained_status()["available"]
    snapshot.update(vramFreeMiB=2_000)
    assert workshop.trained_status() == {"available": True, "ready": True, "default": False, "bytes": 0,
                                         "runtimeBytes": 0, "modelBytes": 0, "runtimeReady": True}
    snapshot["vramFreeMiB"] = 5_000
    assert workshop.trained_status()["default"]
    monkeypatch.setattr(native, "runtime_status", lambda *_: (False, 42))
    pending = workshop.trained_status()
    assert pending["available"] and not pending["ready"] and not pending["default"]
    assert (pending["runtimeBytes"], pending["modelBytes"]) == (42, 0)


def _bundle(tmp_path, tag="v0.4.2", content_id="fixed"):
    names = voice._REQUIRED | {"ggml-cpu-test.dll", "LICENSE-test.txt"}
    payload = tmp_path / "fixture.zip"
    contents = tuple((name, (content_id + ":" + name).encode()) for name in sorted(names))
    with zipfile.ZipFile(payload, "w") as stream:
        for name, data in contents:
            stream.writestr(name, data)
    arch = "windows-x64"
    abi = "sunday-worker-v1"
    archive = Archive(f"{voice._DOMAIN}/{tag}/Sunday-TTS-Shared-CUDA-12.8-v1-{arch}.zip",
                      payload.stat().st_size, hashlib.sha256(payload.read_bytes()).hexdigest(),
                      tuple(Member(name, len(data), hashlib.sha256(data).hexdigest()) for name, data in contents))
    return payload, voice.CudaPlaybackRelease(tag, (75, 80, 86, 89, 90, 120), archive, (572, 61, 0))


def test_release_manifest_is_fixed_and_capability_driver_are_required(tmp_path, monkeypatch):
    _, spec = _bundle(tmp_path)
    monkeypatch.setattr(voice, "sys", SimpleNamespace(platform="linux", maxsize=2**63-1))
    assert voice.release() is None
    monkeypatch.setattr(voice, "sys", SimpleNamespace(platform="win32", maxsize=2**63-1))
    monkeypatch.setattr(voice, "CUDA_RELEASE", spec)
    monkeypatch.setattr(voice.platform, "machine", lambda: "AMD64")
    assert voice.release() == spec
    monkeypatch.setattr(voice.platform, "machine", lambda: "ARM64")
    assert voice.release() is None
    monkeypatch.setattr(voice.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(voice, "CUDA_RELEASE", replace(spec, archive=replace(spec.archive, url="https://example.com/mirror.zip")))
    with pytest.raises(ValueError, match="integrity"):
        voice.release()
    monkeypatch.setattr(voice, "CUDA_RELEASE", replace(spec, archive=replace(spec.archive, members=(
        Member("../qwen-tts.exe", 1, "a" * 64), *spec.archive.members))))
    with pytest.raises(ValueError, match="integrity"):
        voice.release()
    monkeypatch.setattr(voice, "CUDA_RELEASE", spec)
    device = {"capability": 89, "driver": (572, 60, 0), "vramMiB": 12000}
    monkeypatch.setattr(native, "cuda_playback_device", lambda: device)
    assert native.compatible_release()[0] is None
    device["driver"] = (572, 61, 0)
    assert native.compatible_release()[0] == spec
    for unsupported in (74, 87, 121):
        device["capability"] = unsupported
        assert native.compatible_release()[0] is None


def test_gpu_zero_matches_pci_order_not_nvidia_smi_output_order():
    output = "00000000:42:00.0, 12.0, 621.47, 16000, 15400\n00000000:01:00.0, 8.9, 621.47, 12282, 8000"
    assert parse_cuda_playback_device(output) == {"capability": 89, "driver": (621, 47, 0),
                                                  "vramMiB": 12282, "vramFreeMiB": 8000}
    assert parse_cuda_playback_device(output.splitlines()[0].replace("12.0", "[Not Supported]")) == {}


def test_verified_cache_is_local_and_same_version_upgrades_transfer_zero(tmp_path, monkeypatch):
    payload, spec = _bundle(tmp_path)
    root = tmp_path / "store"
    cache = voice.cache_archive(root, spec)
    cache.parent.mkdir(parents=True)
    shutil.copyfile(payload, cache)
    calls = []
    async def forbid(*args):
        calls.append(args)
        pytest.fail("the exact locally verified archive or already installed runtime must not download")

    monkeypatch.setattr(native.speech_assets, "retrieve", forbid)
    assert native.runtime_status(root, spec) == (False, 0)
    assert not voice.runtime_dir(root, spec).exists()  # Status is read-only.
    binary = asyncio.run(native.install(root, spec, lambda *_: None))
    assert native.runtime_status(root, spec) == (True, 0)
    cache.unlink()  # Only this synthetic fixture.
    assert asyncio.run(native.install(root, spec, lambda *_: None)) == binary
    assert not calls

    # Republishing identical bytes does not change the installed identity.
    reissued = replace(spec, tag="v0.4.3")
    assert native.runtime_status(root, reissued) == (True, 0)
    assert asyncio.run(native.install(root, reissued, lambda *_: None)) == binary

    # A changed runtime has its own identity; release never deletes older files.
    _, next_spec = _bundle(tmp_path, tag="v0.4.3", content_id="next")
    assert voice.runtime_dir(root, spec) != voice.runtime_dir(root, next_spec)
    assert native.runtime_status(root, next_spec) == (False, next_spec.archive.size)
    assert binary.is_file()


def test_only_explicit_install_fetches_and_integrity_is_fail_closed(tmp_path, monkeypatch):
    payload, spec = _bundle(tmp_path)
    root = tmp_path / "store"
    calls = []
    async def retrieve(place, archive, scratch, report, verify):
        calls.append((place, archive))
        verify()
        native.speech_assets.unpack(payload, scratch, archive)

    monkeypatch.setattr(native.speech_assets, "retrieve", retrieve)
    assert native.runtime_status(root, spec) == (False, spec.archive.size)
    assert not calls and not root.exists()
    binary = asyncio.run(native.install(root, spec, lambda *_: None))
    assert calls == [(root, spec.archive)]
    clean = binary.read_bytes()
    binary.write_bytes(b"x" * len(clean))
    assert native.ready_binary(root, spec) is None
    with pytest.raises(ValueError, match="integrity"):
        voice.native_files(binary.parent, spec)
    binary.write_bytes(clean)
    (binary.parent / "stray.dll").write_bytes(b"not in inventory")
    assert native.ready_binary(root, spec) is None


def test_chosen_female_presets_have_independent_pins_and_share_assets(tmp_path, monkeypatch):
    from lamtools_core.local_models.studio_speech import _shared_command, _shared_key
    from lamtools_voice import shared_base_adapter as shared
    presets = [voice.artifacts(identity) for identity in voice.VOICE_IDS]
    assert all([item.stat().st_size for item in preset] == [4_588_524, 8192] for preset in presets)
    assert len({hashlib.sha256(item.read_bytes()).hexdigest() for item, _ in presets}) == 3

    # Exercise the real product configuration builder against the published
    # voice artifacts with synthetic verified asset paths; no inference mocked
    # result is presented as native audio.
    binary, base, codec = (tmp_path / x for x in ("qwen-tts.exe", "base.gguf", "codec.gguf"))
    files = shared.verified
    monkeypatch.setattr(shared, "verified", lambda path, digest, size: path if path in (base, codec) else files(path, digest, size))
    configurations = [voice.voice_config(binary, base, codec, studio_assets.CODEC, assets.BASE.size, v)
                      for v in voice.VOICE_IDS]
    assert len({_shared_key(config) for config in configurations}) == 1
    assert len({tuple(config["config_key"]) for config in configurations}) == 3
    assert len({_shared_command(config, "Good morning.") for config in configurations}) == 3
    assert all(config["device"] == "CUDA0" for config in configurations)


def test_one_corrupt_voice_does_not_change_default_or_sibling_status(tmp_path, monkeypatch):
    workshop = VoiceWorkshop(tmp_path)
    actual = voice.artifacts
    def corrupt_only_a(voice_id):
        if voice_id == voice.HE_YIN_ID:
            raise ValueError("integrity")
        return actual(voice_id)
    monkeypatch.setattr(voice, "artifacts", corrupt_only_a)
    monkeypatch.setattr(native, "compatible_release", lambda: (object(), {"vramFreeMiB": 9999}))
    monkeypatch.setattr(native, "runtime_status", lambda *_: (True, 0))
    monkeypatch.setattr(workshop, "_trained_models", lambda: (tmp_path / "base", tmp_path / "codec"))
    monkeypatch.setattr(voice, "DEFAULT_APPROVED", True)
    catalog = workshop.trained_catalog()
    assert not catalog[voice.HE_YIN_ID]["available"]
    assert catalog[voice.QING_LING_ID]["ready"] and not catalog[voice.QING_LING_ID]["default"]
    assert catalog[voice.VOICE_ID]["ready"] and catalog[voice.VOICE_ID]["default"]
