import pytest


def test_compact_result_refuses_unexpected_full_weight(tmp_path):
    import shutil
    from lamtools_core.local_models.voice_workshop import _result
    from lamtools_voice.sunday_trained_voice import artifacts

    adapter, speaker = artifacts()
    shutil.copyfile(adapter, tmp_path / "adapter.lora")
    shutil.copyfile(speaker, tmp_path / "speaker.spk")
    (tmp_path / "training.json").write_text(
        '{"baseline_holdout_loss":1.0,"selected_holdout_loss":0.8}', encoding="utf-8",
    )
    (tmp_path / "talker.gguf").write_bytes(b"GGUF unintended")
    with pytest.raises(ValueError, match="quality"):
        _result(tmp_path, "unexpected output", compact=True)
    assert not (tmp_path / "manifest.json").exists()
    (tmp_path / "talker.gguf").unlink()
    _result(tmp_path, "normal compact output", compact=True)
    assert {file.name for file in tmp_path.iterdir()} == {
        "adapter.lora", "speaker.spk", "training.json", "manifest.json"
    }
