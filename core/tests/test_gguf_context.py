"""Context contract through the real Desktop Models settings action, no network or GPU."""
import json
from pathlib import Path
import struct

import httpx
import pytest

from lamtools_core.local_models import gguf_context, hub, runtime


def _gguf(path: Path, context=None, *, arch="qwen3", embedded=False, words=False):
    fields = {"general.architecture": arch, f"{arch}.block_count": 36,
              f"{arch}.attention.head_count": 32, f"{arch}.attention.head_count_kv": 8,
              f"{arch}.attention.key_length": 128, f"{arch}.attention.value_length": 128}
    if context is not None:
        fields[f"{arch}.context_length"] = context
    if embedded:
        fields.update({f"{arch}.rope.scaling.original_context_length": 32768,
                       f"{arch}.rope.scaling.type": "yarn", f"{arch}.rope.scaling.factor": 4.0})

    def string(s):
        b = s.encode()
        return struct.pack("<Q", len(b)) + b

    def field(k, v):
        if isinstance(v, str):
            return string(k) + struct.pack("<I", 8) + string(v)
        if isinstance(v, float):
            return string(k) + struct.pack("<If", 6, v)
        if isinstance(v, list):
            return string(k) + struct.pack("<IIQ", 9, 8, len(v)) + b"".join(map(string,v))
        return string(k) + struct.pack("<II", 4, v)

    if words:
        fields = {"tokenizer.ggml.tokens": ["synthetic-token"] * 10_000, **fields}
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(fields))
                     + b"".join(field(*x) for x in fields.items()) + bytes(256))
    return path


def test_model_identity_and_extensions_are_not_inferred_from_filename(tmp_path):
    model = _gguf(tmp_path / "any-qwen3-8b-abliterated-Q4_K_M.gguf", 32768, words=True)
    cap = gguf_context.read_context(model)
    assert (cap.native, cap.maximum, cap.kv_bytes) == (32768, 32768, 147456)
    assert cap.args(32768) == ["--ctx-size", "32768"]
    with pytest.raises(ValueError, match="32,768"):
        cap.selected(65536)
    # A GGUF with its own published RoPE settings is not overwritten.
    cap = gguf_context.read_context(_gguf(model, 32768, embedded=True))
    assert (cap.native, cap.maximum) == (32768, 131072)
    assert cap.args(65536) == ["--ctx-size", "65536"]
    assert hub.MODELS["q3-8"].capability.args(65536) == [
        "--ctx-size", "65536", "--rope-scaling", "yarn", "--rope-scale", "2", "--yarn-orig-ctx", "32768",
    ]
    assert hub.MODELS["q3-8"].capability.args(32768) == ["--ctx-size", "32768"]
    assert hub.MODELS["q3-8"].capability.args(131072)[-3:] == ["4", "--yarn-orig-ctx", "32768"]
    assert hub.MODELS["coder7"].capability.maximum == 32768


def test_custom_model_not_limited_to_recommendation_tiers_and_unknown_is_not_8k(tmp_path):
    model = _gguf(tmp_path / "arbitrary.gguf", 524288, arch="generic")
    cap = gguf_context.read_context(model)
    assert cap.selected(262111) == 262111
    assert cap.options()[0] == 524288
    cap = gguf_context.read_context(_gguf(model, None, arch="generic"))
    assert cap.maximum == 0 and cap.selected(0) == 0 and cap.args(0) == ["--ctx-size", "0"]
    assert cap.selected(91000) == 91000


class _Job:
    def __init__(self, argv, *_):
        self.args, self.process = argv, self
        self.owned_port = int(argv[argv.index("--port")+1])

    def poll(self):
        return None

    def owns(self, port):
        return port == self.owned_port

    def owner_status(self, port):
        from lamtools_core.local_models.job import OwnerStatus
        return OwnerStatus("owned", "job_member") if self.owns(port) else OwnerStatus("not_listening", "tcp_listener_absent")

    def close(self):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize(("native", "provided", "expected_arg", "actual"),
                         [(32768, None, "32768", 32768),
                          (262144, 131072, "131072", 131072),
                          (None, None, "0", 24576),
                          (262144, 65521, "65521", 65536)])
async def test_import_deploy_stop_and_saved_context(tmp_path, monkeypatch, native, provided, expected_arg, actual):
    model = _gguf(tmp_path / "installed-in-fixture.gguf", native, arch="generic")
    manager = runtime.DesktopModels(tmp_path / "runtime")
    manager.enabled = True
    # Only change the hardware/engine transport, not the actions, metadata
    # parsing, argument creation, scope, registration or shutdown.
    monkeypatch.setattr(runtime, "device_snapshot", lambda: dict(ramFreeMiB=32768, commitFreeMiB=32768))
    monkeypatch.setattr(runtime, "ModelJob", _Job)
    monkeypatch.setattr(runtime, "_space", lambda _: 30 << 30)

    async def engine(*_, **__):
        return tmp_path

    monkeypatch.setattr(manager, "_engine", engine)
    original_client = httpx.AsyncClient
    seen = []

    def handler(req):
        seen.append(req.url.path)
        assert req.url.host == "127.0.0.1"
        assert req.headers["authorization"].startswith("Bearer ")
        if req.url.path == "/props":
            result = {"total_slots": 1, "default_generation_settings": {"n_ctx": actual}}
        else:
            argv = manager.job.args
            result = {"data": [{"id": argv[argv.index("--alias") + 1]}]}
        return httpx.Response(200, json=result)

    monkeypatch.setattr(runtime.httpx, "AsyncClient", lambda **_: original_client(transport=httpx.MockTransport(handler)))
    plan = (await manager.action({"action": "import", "path": str(model), "backend": "cpu"}))["plan"]
    assert plan["contextNative"] == native
    assert plan["context"] == (native or 0)
    # Legacy registry's old allocation isn't considered a user preference.
    manager.file.write_text(json.dumps({manager.spec["ref"]: {
        "path": str(model), "engine": "llama", "backend": "cpu", "context": 8192}}))
    plan = (await manager.action({"action": "prepare", "ref": manager.spec["ref"]}))["plan"]
    assert plan["context"] == (native or 0)
    await manager.action({"action": "deploy", "ticket": plan["ticket"],
                          **({"context": provided} if provided else {})})
    await manager.worker
    assert manager.error == ""
    assert seen == ["/v1/models", "/props"]
    argv = manager.job.args
    assert argv[argv.index("--ctx-size") + 1] == expected_arg
    active = (await manager.action({"action": "status"}))["active"]
    assert active["context"] == actual and active["maxOutputTokens"] == actual // 8
    from lamtools_core.local_models.binding import managed_model_limits
    extra = {"local_runtime": "llama", "local_ref": active["ref"]}
    assert managed_model_limits("http://127.0.0.1:18741/v1", extra, active["ref"]) == (actual, actual // 8)
    assert managed_model_limits("http://127.0.0.1:18741/v1", extra, "other-model") is None
    saved = json.loads(manager.file.read_text("utf-8"))[active["ref"]]
    assert saved["context"] == actual and saved["requestedContext"] == (provided or 0)
    await manager.action({"action": "stop"})
    assert managed_model_limits("http://127.0.0.1:18741/v1", extra, active["ref"]) is None
    repeat = (await manager.action({"action": "prepare", "ref": active["ref"]}))["plan"]
    assert repeat["requestedContext"] == (provided or 0)
    await manager.close()


def test_hardware_is_advisory_and_chooses_agent_length_first(tmp_path):
    device = dict(gpu="fixture", vulkan=True, ramFreeMiB=48_000, commitFreeMiB=48_000,
                  vramFreeMiB=11_000, vramMiB=12_000)
    regular = {"weights": tmp_path / "weights", "packages": tmp_path / "parts", "space": lambda _: 128 << 30}
    rows = hub.catalog(device, **regular)
    assert rows[0]["context"] == 131072
    assert next(x for x in rows if x["id"] == "smol17")["context"] == 8192
    low = hub.catalog({}, **regular, selection=("q3-8", 131072))
    picked = next(x for x in low if x["id"] == "q3-8")
    assert picked["context"] == 131072 and picked["available"] and picked["memoryWarning"] == "unknown"


def test_old_agent_turn_and_resume_use_active_owned_gguf_window(monkeypatch):
    from types import SimpleNamespace
    from lamtools_core.app import default_agent
    from lamtools_core.cli_commands import config
    from lamtools_core.local_models.binding import LiveEndpoint, publish, revoke

    endpoint = LiveEndpoint("llama", "hf-q3-8", "http://127.0.0.1:22140/v1", "hf-q3-8", "fixture",
                            lambda: True, context_window=65536, output_budget=8192)
    legacy = SimpleNamespace(base_url="http://127.0.0.1:22139/v1",
                             model_id="hf-q3-8",
                             provider_extra={"local_runtime": "llama", "local_ref": "hf-q3-8"})
    unrelated = SimpleNamespace(base_url="https://example.invalid/v1", model_id="other", provider_extra={})
    monkeypatch.setattr(config, "load_llm_config", lambda *, model_ref, **_: legacy if model_ref == "saved" else unrelated)
    monkeypatch.setattr(default_agent, "resolve_model_capability", lambda *_, **__: "text")
    spec = SimpleNamespace(default_model="", metadata={})
    request = SimpleNamespace(payload={"model_id": "saved", "context_window_tokens": 8192}, metadata={})
    state = SimpleNamespace(metadata={"runtime_snapshot": {"model_id": "saved", "context_window_tokens": 8192}})
    publish(endpoint)
    try:
        assert default_agent._runtime_options_from_request(spec, request).context_window_tokens == 65536
        assert default_agent._runtime_options_from_state(spec, state).context_window_tokens == 65536
        request.payload["model_id"] = "other"
        assert default_agent._runtime_options_from_request(spec, request).context_window_tokens == 8192
    finally:
        revoke(endpoint)
    request.payload["model_id"] = "saved"
    assert default_agent._runtime_options_from_request(spec, request).context_window_tokens == 8192
