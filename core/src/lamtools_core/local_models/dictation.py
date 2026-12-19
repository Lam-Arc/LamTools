"""Desktop dictation. Access is restricted to the existing token-protected local-model bridge."""
# user:“本地轻量语音识别功能”+(按需下载、按会话隔离流式语音，不交给模型或网络服务)。
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import multiprocessing as mp
from pathlib import Path
import re
import struct
import sys
import sysconfig

import httpx

from lamtools_voice import dictation_worker as worker
from lamtools_voice.conversation_speech import valid_aligned_breaks, valid_short_pause
from lamtools_voice.dictation_journal import TranscriptJournal

from . import dictation_assets as assets


def supported():
    return (sys.platform == "win32" and sys.version_info[:2] == (3, 14)
            and sysconfig.get_platform() == "win-amd64" and not sysconfig.get_config_var("Py_GIL_DISABLED"))


def _valid_speech_event(event):
    if not isinstance(event, dict) or any(type(event.get(k)) is not int or event[k] < 0
                                          for k in ("turn", "audio_ms")):
        return False
    base = {"kind", "turn", "audio_ms"}
    if event.get("kind") == "stt_commit":
        return set(event) == base | {"text"} and isinstance(event["text"], str) and bool(event["text"])
    return (event.get("kind") == "stt_turn_end" and set(event) == base | {"reason"}
            and event["reason"] in ("pause", "stop"))


class Dictation:
    def __init__(self, root: Path, *, transcript_root: Path | None = None):
        self.root = root
        self.transcript_root = transcript_root if transcript_root is not None else root.parent / "speech-transcripts"
        self.journal: TranscriptJournal | None = None
        self.lock = asyncio.Lock()
        self.installing: asyncio.Task | None = None
        self.phase = self.install_pack = self.issue = ""
        self.progress = 0
        self.session = self.pack = ""
        self.seq = self.rate = 0
        self.pipe = self.process = None
        self.loaded = ""
        self.turns = False

    def _status(self):
        return {
            "busy": bool(self.installing and not self.installing.done()),
            "phase": self.phase, "pack": self.install_pack, "progress": self.progress,
            "issue": self.issue,
            "turns_ready": assets.turn_ready(self.root, quick=True),
            "turns_download": sum(item.size for item, dst in assets.turn_components(self.root)
                                  if not assets.valid(dst, item, quick=True)),
            "ready": [pack for pack in assets.PACKS if assets.ready(self.root, pack, quick=True)],
            "downloads": {
                pack: sum(item.size for item, dst in assets.components(self.root, pack)
                          if not assets.valid(dst, item, quick=True))
                for pack in assets.PACKS
            },
        }

    async def _install(self, pack: str):
        def report(phase, progress):
            self.phase, self.progress = phase, progress

        try:
            await assets.install(self.root, pack, report)
        except ValueError as error:
            self.issue = str(error) if str(error) in {"network", "space", "integrity"} else "network"
        except httpx.HTTPError:
            self.issue = "network"
        except OSError:
            self.issue = "disk"
        except Exception:
            self.issue = "integrity"
        finally:
            self.phase = ""

    def _close_journal(self):
        if self.journal is not None:
            journal, self.journal = self.journal, None
            journal.close()

    async def _confirmed_events(self, events: list[dict]) -> list[dict]:
        if not events:
            return []
        if self.journal is None:
            raise OSError("missing transcript journal")
        # A canceled response must not let the next HTTP request close this
        # file while its fsync still holds the descriptor.
        write = asyncio.create_task(asyncio.to_thread(self.journal.append, events))
        try:
            return await asyncio.shield(write)
        except asyncio.CancelledError:
            try:
                await write
            finally:
                raise

    def _stop_worker(self):
        if self.pipe:
            self.pipe.close()
            self.pipe = None
        if self.process:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(2)
            self.process.close()
            self.process = None
        self.loaded = ""

    def _exchange(self, pack: str, packet: bytes) -> str | dict:
        # A new sentence may arrive just as the warm child expires. Retrying
        # BEGIN is safe; audio/finish are deliberately never replayed.
        try:
            return self._transact(pack, packet)
        except (BrokenPipeError, EOFError):
            if packet != worker.BEGIN:
                raise
            self._stop_worker()
            return self._transact(pack, packet)

    def _transact(self, pack: str, packet: bytes) -> str | dict:
        identity = (pack, self.turns)
        if not self.process or not self.process.is_alive() or identity != self.loaded:
            self._stop_worker()
            if packet != worker.BEGIN:
                raise ValueError("engine")
            ctx = mp.get_context("spawn")
            self.pipe, child = ctx.Pipe()
            proc = ctx.Process(target=worker.run, args=(child, self.root, pack, self.turns), daemon=True)
            try:
                proc.start()
                self.process, self.loaded = proc, identity
            finally:
                child.close()
        self.pipe.send_bytes(packet)
        # Opening native libraries and hashing the model can be slower
        # than normal decoding, especially on the first run after install.
        if not self.pipe.poll(30 if packet == worker.BEGIN else 12):
            raise ValueError("timeout")
        result = self.pipe.recv_bytes(128 * 1024)
        if self.turns and result.startswith(b"J"):
            data = json.loads(result[1:])
            # user:“正常传指令遇到双空格也可以传，不必非要等标点”+
            # (稳定字照常落盘并即时回传；短停顿是兼容旧回复的可选元数据。)
            required = {"text", "turn_done", "speaking", "speech_events"}
            if not (isinstance(data, dict) and required <= set(data) <= required | {"short_pause", "display_breaks", "aligned_breaks", "native_breaks"}
                    and ("short_pause" not in data or valid_short_pause(data["short_pause"]))
                    and isinstance(data["text"], str) and isinstance(data["turn_done"], str)
                    and ("aligned_breaks" not in data or valid_aligned_breaks(data["aligned_breaks"], data["text"]))
                    and ("native_breaks" not in data or valid_aligned_breaks(data["native_breaks"], data["text"], native=True))
                    and ("display_breaks" not in data or (
                        isinstance(data["display_breaks"], list) and len(data["display_breaks"]) <= 32
                        and all(type(v) is int and 0 < v < len(data["text"])
                                for v in data["display_breaks"])))
                    and type(data["speaking"]) is bool and isinstance(data["speech_events"], list)
                    and len(data["speech_events"]) <= 2
                    and all(map(_valid_speech_event, data["speech_events"]))):
                raise ValueError("engine")
            return data
        if not result.startswith(b"+"):
            raise ValueError("integrity" if result == b"!integrity" else "engine")
        return result[1:].decode("utf-8")

    async def _cancel_download(self):
        if self.installing and not self.installing.done():
            self.installing.cancel()
            await asyncio.gather(self.installing, return_exceptions=True)
        self.phase = self.issue = ""

    async def close(self):
        async with self.lock:
            await self._cancel_download()
            self.session = ""
            self._close_journal()
            await asyncio.to_thread(self._stop_worker)

    async def action(self, request: dict) -> dict:
        if not isinstance(request, dict):
            raise ValueError("invalid")
        kind = request.get("kind")
        pack = request.get("pack")
        if kind == "status":
            return self._status()
        if kind in ("install", "begin") and (not isinstance(pack, str) or pack not in assets.PACKS):
            raise ValueError("invalid")
        async with self.lock:
            if kind == "cancel_install":
                await self._cancel_download()
                return self._status()
            if kind in ("install", "install_turns"):
                if self.session and self.process and not self.process.is_alive():
                    self.session = ""
                    self._close_journal()
                expected = {"kind", "pack"} if kind == "install" else {"kind"}
                if set(request) != expected:
                    raise ValueError("invalid")
                if self.session or self._status()["busy"]:
                    raise ValueError("busy")
                if not supported():
                    return {"busy": False, "issue": "unsupported"}
                await asyncio.to_thread(self._stop_worker)
                install_pack = "turns" if kind == "install_turns" else pack
                self.install_pack, self.phase, self.progress, self.issue = install_pack, "download", 0, ""
                self.installing = asyncio.create_task(self._install(install_pack))
                return self._status()

            key = request.get("id")
            if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
                raise ValueError("invalid")
            if kind == "abort":
                if key == self.session:
                    self.session = ""
                    self._close_journal()
                    await asyncio.to_thread(self._stop_worker)
                return {"busy": False}
            if kind == "begin":
                if self.installing and not self.installing.done():
                    raise ValueError("busy")
                # user:“假设要接入语音实时交互，这条消息什么时候 done 发出？”+
                # (仅用户显式选连续语音才打开独立判定，不把识别器的内部句段当作消息)。
                turns = request.get("turns", False)
                if type(turns) is not bool or not set(request) <= {"kind", "id", "pack", "turns"}:
                    raise ValueError("invalid")
                if not assets.ready(self.root, pack, quick=True) or (turns and not assets.turn_ready(self.root, quick=True)):
                    raise ValueError("missing")
                self._close_journal()
                self.session, self.pack, self.seq, self.rate, self.turns = key, pack, 0, 0, turns
                # user:“做好 stt 的实时落盘，与落盘信号”+(只有显式连续语音记稳定文字；不保存音频与草稿。)
                if turns:
                    self.journal = TranscriptJournal(self.transcript_root, key)
                packet = worker.BEGIN
            elif (kind in ("feed", "finish") and self.session == key
                  and type(request.get("seq")) is int and request["seq"] == self.seq):
                if kind == "finish":
                    packet = worker.END
                    self.session = ""
                else:
                    rate, pcm = request.get("rate"), request.get("pcm")
                    if (type(rate) is not int or not 8000 <= rate <= 96000 or self.rate not in (0, rate)
                            or not isinstance(pcm, str) or not 0 < len(pcm) <= 87384):
                        raise ValueError("invalid")
                    try:
                        raw = base64.b64decode(pcm, validate=True)
                    except (binascii.Error, ValueError):
                        raise ValueError("invalid") from None
                    if not raw or len(raw) % 2 or len(raw) > worker.MAX_FRAME:
                        raise ValueError("invalid")
                    packet = worker.AUDIO + struct.pack("<I", rate) + raw
                    self.seq += 1
                    self.rate = rate
            else:
                raise ValueError("stale")
            try:
                reply = await asyncio.to_thread(self._exchange, self.pack, packet)
                if isinstance(reply, dict):
                    try:
                        reply["speech_events"] = await self._confirmed_events(reply["speech_events"])
                    except OSError:
                        self.session = ""
                        self._close_journal()
                        await asyncio.to_thread(self._stop_worker)
                        return {"busy": False, "issue": "transcript_disk"}
                    return {"busy": False, **reply}
                return {"busy": False, "text": reply}
            except (ValueError, OSError, RuntimeError, EOFError) as error:
                self.session = ""
                self._close_journal()
                await asyncio.to_thread(self._stop_worker)
                issue = str(error) if str(error) in {"timeout", "integrity"} else "engine"
                return {"busy": False, "issue": issue}
            finally:
                if kind == "finish":
                    self._close_journal()
