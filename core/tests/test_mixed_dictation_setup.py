"""The single Mixed setup keeps any already verified shared CPU dependencies."""
import asyncio
import hashlib

from lamtools_core.local_models import dictation_assets as setup
from lamtools_voice.dictation_files import Archive, Member


def test_explicit_mixed_setup_fetches_only_missing_component(tmp_path, monkeypatch):
    runtime, old_zh, mixed = (tmp_path / name for name in ("runtime", "zh", "mixed"))
    runtime.mkdir()
    old_zh.mkdir()
    (old_zh / "old-model.onnx").write_bytes(b"previous model")
    (runtime / "sherpa.dll").write_bytes(b"already installed")

    def fixture(name, data):
        h = hashlib.sha256(data).hexdigest()
        return Archive("https://github.com/example/fixtures/" + name + ".onnx", len(data), h,
                       (Member(name, len(data), h),))

    runtime_spec = fixture("sherpa.dll", b"already installed")
    mixed_spec = fixture("mixed-model.onnx", b"new mixed")
    packs = []
    requests = []

    def components(root, pack):
        packs.append(pack)
        return ((runtime_spec, runtime), (mixed_spec, mixed))

    async def fetch(item, path, report):
        assert item is mixed_spec, "the already installed Sherpa dependency must not download"
        requests.append(item)
        path.write_bytes(b"new mixed")
        report(item.size)

    monkeypatch.setattr(setup, "components", components)
    monkeypatch.setattr(setup, "_fetch", fetch)
    asyncio.run(setup.install(tmp_path, "mixed", lambda *_: None))
    assert requests == [mixed_spec]
    asyncio.run(setup.install(tmp_path, "mixed", lambda *_: None))
    assert requests == [mixed_spec]
    assert packs == ["mixed", "mixed"]
    assert (old_zh / "old-model.onnx").read_bytes() == b"previous model"
