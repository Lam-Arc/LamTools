"""user:“做一个最好的 TTS，最有情感，最快，性能最好”+(验收的是点一下听真实答复，而不是把正文交给远程接口)。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import threading
import zipfile

from fastapi import FastAPI
import httpx
import pytest

from lamtools_core.local_models import speech_assets as assets, reading_text, studio_assets
from lamtools_voice import reading_engine
from lamtools_core.local_models.reading import Reader
from lamtools_core.local_models.router import create_router
from lamtools_core.local_models.runtime import DesktopModels


FIRST = "0123456789abcdeffedcba9876543210"
SECOND = FIRST[::-1].replace("0", "1")


def begin(sid=FIRST, **changes):
    return {"kind": "start", "id": sid, "voice": "star", "style": "auto", "rate": 1.0,
            "text": "别着急，我在呢。太好了！我们成功了！", "offset": 0, **changes}


def test_plan_uses_meaning_and_preserves_numbers():
    plan = reading_text.plan("别着急，我在呢。太好了！ 我们成功了！\n今天是2026年12月17日，进度为58.7%。")
    assert plan[0].style == "soft"
    assert any(p.style == "bright" for p in plan)
    assert any("58.7" in p.text and "百分之" in p.text for p in plan)
    assert any("2026年12月17日" in p.text for p in plan)
    assert all(p.text.strip() and 0 <= p.pause_ms <= 650 for p in plan)
    assert reading_text.plan("这是真的吗？")[0].style == "curious"
    assert reading_text.plan("这是真的吗？", "soft")[0].style == "soft"


def test_no_missing_characters_or_unbounded_inference():
    s = "有一天" * 600 + "。" + "把每一行都读给我听！" * 45
    parts = reading_text.plan(s)
    assert "".join(p.text for p in parts) == s
    assert len(parts[0].text) <= 16
    assert max(len(p.text) for p in parts) <= 40
    english = reading_text.plan("Welcome to Sunday! " + "Very helpful indeed. " * 12)
    assert all(len(p.text) < 110 for p in english)
    assert any("Sunday" in p.text for p in english)
    with pytest.raises(ValueError, match="empty"):
        reading_text.plan("🌿 … ！ -- ")


def test_emotion_is_not_just_playback_speed():
    assert len(set(reading_engine.profile("luna", s)[0] for s in reading_text.STYLES)) == len(reading_text.STYLES)
    assert reading_engine.profile("luna", "soft")[1] < reading_engine.profile("luna", "bright")[1]
    # Leave the decoder/timbre conditioning untouched; steer only the predictor.
    import array
    bank = array.array("f", [0.25] * 256 + [0.75] * 256)
    mixed = reading_engine.blend(bank, 0, 1, .5, frames=1)
    assert list(mixed[:128]) == [0.25] * 128
    assert list(mixed[128:]) == [0.5] * 128


def test_trim_silence_preserves_consonants_and_bounds_samples():
    import array
    samples = [.0001] * 5000 + [.015] * 100 + [.24, -.28] * 9000 + [0.] * 8000
    pcm = array.array("h", reading_engine.encode(samples, 100))
    assert 20_400 <= len(pcm) <= 23_800
    assert max(pcm) < 32767 and min(pcm) > -32768
    assert max(pcm) > 3500
    assert list(pcm[-2300:]) == [0] * 2300
    with pytest.raises(ValueError):
        reading_engine.encode([0.] * 2400, 120)


def test_verified_extraction_never_trusts_foreign_archive_entries(tmp_path):
    # Simulate a signed distribution containing many other files. Only selected
    # members go into our private directory; a wrong hash must never replace one.
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as a:
        a.writestr("voice/needed", b"good")
        a.writestr("voice/not_needed", b"ignore")
        a.writestr("../unsafe", b"bad")
    filename = tmp_path / "d.whl"
    filename.write_bytes(z.getvalue())
    folder = tmp_path / "out"

    def spec(digest: str):
        return assets.Archive("https://files.pythonhosted.org/f.whl", len(z.getvalue()),
                              hashlib.sha256(z.getvalue()).hexdigest(),
                              (assets.Member("voice/needed", 4, digest),))

    with pytest.raises(ValueError):
        assets.unpack(filename, folder, spec("0" * 64))
    assert not (folder / "needed").exists()
    assets.unpack(filename, folder, spec(hashlib.sha256(b"good").hexdigest()))
    assert [p.name for p in folder.iterdir()] == ["needed"]
    assert not (tmp_path / "unsafe").exists()


@pytest.mark.asyncio
async def test_private_desktop_status_is_lazy(tmp_path):
    state = DesktopModels(tmp_path)
    state.enabled = True
    app = FastAPI()
    app.include_router(create_router(state, "local"))
    for host, token, status in [("127.0.0.1", "", 403), ("192.168.2.1", "local", 403),
                                ("127.0.0.1", "local", 200)]:
        transport = httpx.ASGITransport(app=app, client=(host, 8233))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as c:
            reply = await c.post("/local-models", headers={"X-Sunday-Models": token},
                                 json={"action": "read_aloud", "request": {"kind": "status"}})
            assert reply.status_code == status
            if status == 200:
                assert reply.json()["ready"] is False
                assert not reply.json()["busy"]
    assert not list(tmp_path.iterdir())
    await state.close()


@pytest.mark.asyncio
async def test_untrusted_requests_cannot_create_files_or_trigger_downloads(tmp_path):
    r = Reader(tmp_path)
    for bad in [None, {}, {"kind": "install", "url": "https://example.com"}, begin(rate=True),
                begin(voice="../bob"), begin(id="bogus"), begin(offset=-1), begin(rate=1e10),
                begin(style="unknown"), begin(text="a" * 33000), begin(file="leak")]:
        assert (await r.action(bad))["issue"] == "invalid"
    assert (await r.action(begin()))["issue"] == "missing"
    for voice in ("luna", "iris", "kai", "river"):
        assert (await r.action(begin(voice=voice)))["issue"] == "voice_retired"
    assert (await r.action({"kind": "install", "pack": "light"}))["issue"] == "voice_retired"
    assert not list(tmp_path.iterdir())
    await r.close()


@pytest.mark.asyncio
async def test_stop_and_replace_drop_late_audio_without_interleaving(tmp_path, monkeypatch):
    r = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *a, **k: True)
    started, finish = threading.Event(), threading.Event()

    def slow_render(*args):
        started.set()
        assert finish.wait(4)
        return b"\x01\x02" * 1800, True

    monkeypatch.setattr(r.studio, "render", slow_render)
    first = await r.action(begin())
    assert first["total"] >= 1
    pending = asyncio.create_task(r.action({"kind": "next", "id": FIRST, "seq": 0}))
    assert await asyncio.to_thread(started.wait, 2)
    await r.action({"kind": "stop", "id": FIRST})
    await r.action(begin(SECOND))
    await r.action({"kind": "stop", "id": FIRST})
    finish.set()
    assert (await pending)["issue"] == "stale"
    next_one = {"kind": "next", "id": SECOND, "seq": 0}
    out = await r.action(next_one)
    assert out["sampleRate"] == 24_000
    assert base64.b64decode(out["pcm"]) == b"\x01\x02" * 1800
    assert (await r.action(next_one))["issue"] == "stale"
    assert not list(tmp_path.iterdir())
    await r.close()


@pytest.mark.asyncio
async def test_loading_and_cancel_never_start_audio(tmp_path, monkeypatch):
    r = Reader(tmp_path)
    started = asyncio.Event()

    async def install(root, progress):
        progress("download", 25)
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(studio_assets, "install", install)
    r.studio.available = True
    result = await r.action({"kind": "install"})
    assert result["busy"]
    await asyncio.wait_for(started.wait(), 1)
    assert (await r.action({"kind": "status"}))["progress"] == 25
    await r.action({"kind": "cancel_install"})
    assert not (await r.action({"kind": "status"}))["busy"]
    assert r.session is None
    await r.close()


@pytest.mark.asyncio
async def test_wav_export_complete_and_exclusive(tmp_path, monkeypatch):
    r = Reader(tmp_path)
    monkeypatch.setattr(studio_assets, "ready", lambda *a, **k: True)
    monkeypatch.setattr(r.studio, "render", lambda *_: (bytes(3600), True))
    assert (await r.action(begin(kind="export_start", text="   ")))["issue"] in {"empty", "invalid"}
    assert (await r.action(begin()))["total"] >= 1
    assert (await r.action(begin(SECOND, kind="export_start")))["issue"] == "busy"
    await r.action({"kind":"stop","id":FIRST})
    start = await r.action(begin(SECOND, kind="export_start"))
    assert start["total"] >= 1
    assert (await r.action(begin()))["issue"] == "busy"
    await r.action({"kind":"stop","id":FIRST})
    for seq in range(start["total"]):
        req = {"kind":"next","id":SECOND,"seq":seq}
        while (reply := await r.action(req)).get("busy"):
            await asyncio.sleep(.01)
        assert reply["sampleRate"] == 24000
        assert base64.b64decode(reply["pcm"]).startswith(bytes(3600))
        assert reply["finished"] == (seq == start["total"] - 1)
    assert (await r.action(begin()))["total"] >= 1
    await r.close()
