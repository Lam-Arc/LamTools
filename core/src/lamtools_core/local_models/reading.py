"""Pull one clause of speech at a time. Audio lives in memory, never in chat history."""
# user:“做一个最好的 TTS，最有情感，最快，性能最好”+(冷启动只在点击时发生，连续播放复用进程，停止后晚到的音频不能串到下一条回复)。
from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
import json
import math
import multiprocessing
from pathlib import Path
import re
import threading
import time

import httpx

from lamtools_voice import reading_engine as engine, sunday_trained_voice as trained

from .reading_text import Clause, STYLES, passages, plan
from ..config.root import atomic_write_text
from . import studio_assets
from .studio_speech import Studio
from .speech_download import USER_CANCEL_SPEECH_DOWNLOAD
from .voice_workshop import VoiceWorkshop

# Warm starts return their result immediately. A cold verify instead stays
# attached to the ordinary audio pull; the desktop IPC itself has a 15 s bound.
_PREPARE_ACK_SECONDS = .12
_PREPARE_PULL_SECONDS = 4
_SHARED_PLAYBACK_PACK = "shared-base"


@dataclass(slots=True)
class _Session:
    key: str
    clauses: list[Clause]
    voice: str
    rate: float
    cursor: int
    expires: float
    line: int = 0
    pending: asyncio.Task | None = None
    preparation: asyncio.Task | None = None
    release_pending: asyncio.Task | None = None
    cancelled: bool = False
    # user:“TTS 现在先不用继续推进情感，做流式 TTS”+(正文未结束时允许继续追加；音色和合成参数不变)。
    streaming: bool = False
    source_open: bool = False
    style: str = "auto"
    append_seq: int = 0
    input_size: int = 0
    voice_config: dict | None = None
    clause_base: int = 0
    speech_cues: dict[int, tuple[str, bool]] = field(default_factory=dict)
    realtime_queue: bool = False
    exporting: bool = False

    @property
    def total(self):
        return self.clause_base + len(self.clauses)

    @property
    def use_studio(self):
        return (self.voice == "star" or self.voice in trained.VOICE_IDS
                or self.voice.startswith("user_") or self.voice_config is not None)

    @property
    def use_private_s2(self):
        return bool(self.voice_config and self.voice_config.get("backend") == "private-s2")


def _error(code: str):
    return {"busy": False, "issue": code}


class Reader:
    def __init__(self, root: Path, *, prepare_private_voice: Callable[[], Awaitable[bool]] | None = None):
        self.root = root.resolve()
        self._prepare_private_voice = prepare_private_voice
        self.studio = Studio(self.root)
        self.workshop = VoiceWorkshop(self.root)
        self._workshop_starting = False
        self._install_voice = 'star'
        self.session: _Session | None = None
        self._job: asyncio.Task | None = None
        self._install_gate = asyncio.Lock()
        self._issue = self._failed_phase = ""
        self._phase, self._progress = "", 0
        self._download_received = self._download_total = 0
        self._asset_probe: asyncio.Task | None = None
        self._asset_catalog = {"studio": {"ready": False, "bytes": 0}, "trained": {}, "trainedVoices": {},
                               "sharedPlayback": {"available": False, "ready": False, "voiceIds": []}}
        self._child = self._pipe = None
        self._serial = threading.Lock()
        self._closed = False
        self._expire: asyncio.TimerHandle | None = None

    def _preferences(self, req: dict) -> dict:
        # Canonical user defaults, shared by the API and the real desktop Reader.
        # A legacy renderer can initialize this once without overwriting an API write.
        path = self.root / "reading-preferences.json"
        defaults = {"voice": None, "style": "auto", "rate": 1}
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            stored = None
        if stored is not None and not isinstance(stored, dict):
            raise ValueError("Invalid stored reading preferences")
        if req.get("kind") == "preferences_get":
            if set(req) != {"kind"}:
                raise ValueError("Unexpected reading preference arguments")
            return {"busy": False, "configured": stored is not None, "preferences": stored or defaults}
        if set(req) - {"kind", "preferences", "if_empty"} or type(req.get("if_empty", False)) is not bool:
            raise ValueError("Unexpected reading preference arguments")
        patch = req.get("preferences")
        if not isinstance(patch, dict) or not patch or set(patch) - set(defaults):
            raise ValueError("Reading preferences must contain voice, style or rate")
        if req.get("if_empty") and stored is not None:
            return {"busy": False, "configured": True, "preferences": stored}
        merged = {**defaults, **(stored or {}), **patch}
        voice, style, rate = merged["voice"], merged["style"], merged["rate"]
        # Preserve a retired choice during migration, as the existing UI does.
        if voice is not None and (not isinstance(voice, str) or not (
            voice == "star" or voice in trained.VOICE_IDS or voice in engine.VOICES
            or re.fullmatch(r"user_[0-9a-f]{32}", voice)
        )):
            raise ValueError("Unknown reading voice")
        if style not in ("auto", *STYLES) or type(rate) not in (float, int) or rate not in (.75, .9, 1, 1.1, 1.25, 1.5):
            raise ValueError("Unsupported reading style or rate")
        if voice is None or voice not in engine.VOICES:
            merged["rate"] = max(.9, min(1.1, rate))
        atomic_write_text(path, json.dumps(merged, ensure_ascii=False))
        return {"busy": False, "configured": True, "preferences": merged}

    def _progress_report(self, phase: str, percent: int):
        self._phase, self._progress = phase, percent

    def _transfer_report(self, count: int, total: int):
        self._download_received, self._download_total = count, total

    def _busy(self):
        return self._job is not None and not self._job.done()

    async def _read_asset_catalog(self):
        studio = await asyncio.to_thread(self.studio.status)
        if self._issue == "integrity" and self._install_voice == "star":
            studio["ready"] = False
        playback = await asyncio.to_thread(self.workshop.shared_playback_status)
        trained_catalog = await asyncio.to_thread(self.workshop.trained_catalog, playback=playback)
        return {"studio": studio, "trained": trained_catalog[trained.VOICE_ID],
                "trainedVoices": trained_catalog, "sharedPlayback": playback}

    async def _status(self):
        busy = self._busy()
        preparing_shared = self.workshop.preparing()
        checking = False
        if not busy and not preparing_shared:
            probe = self._asset_probe
            if probe is None:
                probe = self._asset_probe = asyncio.create_task(self._read_asset_catalog())
            done, _ = await asyncio.wait([probe], timeout=_PREPARE_ACK_SECONDS)
            if done:
                if self._asset_probe is probe:
                    self._asset_probe = None
                    if not probe.cancelled():
                        self._asset_catalog = probe.result()
            else:
                checking = True
        studio = self._asset_catalog["studio"]
        return {**self._asset_catalog, "pack": self._install_voice, "busy": busy, "phase": self._phase, "progress": self._progress,
                "downloadReceivedBytes": self._download_received, "downloadTotalBytes": self._download_total,
                "issue": self._issue, "failedPhase": self._failed_phase, "ready": studio["ready"], "bytes": studio["bytes"],
                "waitingForWorkshop": preparing_shared and not busy, **({"checking": True} if checking else {})}

    async def _install(self):
        try:
            if self._install_voice == "star":
                await studio_assets.install(self.studio.pack, self._progress_report)
            elif self._install_voice == _SHARED_PLAYBACK_PACK:
                await self.workshop.install_shared_playback(self._progress_report, transfer=self._transfer_report)
            elif self._install_voice in trained.VOICE_IDS:
                await self.workshop.install_trained(self._progress_report, self._install_voice,
                                                    transfer=self._transfer_report)
        except (httpx.HTTPError, TimeoutError):
            self._issue = "network"
        except ValueError as exc:
            self._issue = str(exc) if str(exc) in ("integrity", "space", "network", "unsupported") else "install"
        except Exception:
            self._issue = "install"
        finally:
            self._failed_phase = self._phase if self._issue else ""
            self._progress_report("", 0)
            # An earlier inventory cannot publish stale readiness after an install.
            probe, self._asset_probe = self._asset_probe, None
            if probe is not None and not probe.done():
                probe.cancel()

    async def _cancel(self, *, requested=False):
        if self._busy():
            self._job.cancel(USER_CANCEL_SPEECH_DOWNLOAD if requested else None)
            await asyncio.gather(self._job, return_exceptions=True)
            self._failed_phase = ""
            self._issue = "cancelled"
            self._progress_report("", 0)

    def _drop(self):
        if self.session:
            session = self.session
            session.cancelled = True
            if session.pending:
                session.pending.cancel()
            if session.preparation:
                session.preparation.cancel()
            if session.release_pending:
                session.release_pending.cancel()
            if session.use_private_s2 or (session.use_studio and session.line < session.total):
                asyncio.get_running_loop().run_in_executor(None, self.studio.cancel, session)
        self.session = None
        if self._expire is not None:
            self._expire.cancel()
            self._expire = None

    def _touch(self, session: _Session):
        # A closed webview may never send stop. Do not retain the transcript.
        session.expires = time.monotonic() + 900
        if self._expire is not None:
            self._expire.cancel()
        self._expire = asyncio.get_running_loop().call_later(900, self._drop)

    def _shutdown(self):
        if self._pipe is not None:
            self._pipe.close()
            self._pipe = None
        if self._child is not None:
            self._child.join(.35)
            if self._child.is_alive():
                self._child.terminate()
                self._child.join(1)
            self._child.close()
            self._child = None

    def _launch(self):
        self._shutdown()
        ctx = multiprocessing.get_context("spawn")
        local, remote = ctx.Pipe()
        child = ctx.Process(target=engine.run, args=(remote, self.root), daemon=True)
        try:
            child.start()
            self._child, self._pipe = child, local
        except BaseException:
            local.close()
            raise
        finally:
            remote.close()

    def _render(self, session: _Session, clause: Clause):
        # The thread lock also covers an HTTP client disconnecting mid-render.
        # Never unpickle data from the native worker; use bounded byte frames.
        with self._serial:
            if self._closed or self.session is not session:
                raise ValueError("stale")
            packet = json.dumps([clause.text, session.voice, clause.style, session.rate, clause.pause_ms],
                                ensure_ascii=False).encode()
            for attempt in range(2):
                if self._child is None or not self._child.is_alive():
                    self._launch()
                try:
                    self._pipe.send_bytes(packet)
                    if not self._pipe.poll(50):
                        self._shutdown()
                        raise ValueError("timeout")
                    reply = self._pipe.recv_bytes(engine.MAX_AUDIO + 1)
                except (OSError, EOFError):
                    self._shutdown()
                    if not attempt:  # A request can race the idle timeout.
                        continue
                    raise ValueError("engine") from None
                if reply.startswith(b"+") and len(reply) > 2 and len(reply) % 2 == 1:
                    return reply[1:]
                self._shutdown()
                raise ValueError("integrity" if reply == b"!integrity" else "engine")

    async def _prepare_voice(self, session: _Session, custom: bool) -> tuple[dict | None, str | None]:
        voice = session.voice
        try:
            if voice in trained.VOICE_IDS:
                config = await asyncio.to_thread(self.workshop.trained_voice_config, voice)
            elif custom:
                config = await asyncio.to_thread(self.workshop.voice_config, voice)
            else:
                config = None
            if self._closed or self.session is not session:
                return None, "stale"
            if self._workshop_starting or self.workshop.training_busy() or self._busy():
                return None, "busy"
            if custom and config is None:
                if voice not in trained.VOICE_IDS:
                    issue = await asyncio.to_thread(self.workshop.voice_playback_issue, voice)
                    return None, issue if self.session is session else "stale"
                return None, "missing"
            if not custom and not await asyncio.to_thread(studio_assets.ready, self.studio.pack, quick=True):
                return None, "missing"
            # The private S2 path and a managed, resident Tide use the same GPU.
            # Keep its original lossless handoff ahead of any audio render.
            if config and config.get("backend") == "private-s2" and self._prepare_private_voice:
                if not await self._prepare_private_voice():
                    return None, "memory"
                if self._workshop_starting or self.workshop.training_busy():
                    return None, "busy"
            return config, None
        except (OSError, ValueError, RuntimeError) as exc:
            return None, "integrity" if str(exc) == "integrity" else "engine"

    async def _poll_preparation(self, session: _Session, timeout: float) -> tuple[bool, str | None]:
        task = session.preparation
        if task is None:
            return True, None
        done, _ = await asyncio.wait([task], timeout=timeout)
        if self._closed or self.session is not session:
            return True, "stale"
        if not done:
            return False, None
        # Start and next can briefly overlap. Only the still-current session
        # may publish the prepared state; the result is immutable once ready.
        session.preparation = None
        if task.cancelled():
            return True, "stale"
        config, issue = task.result()
        if issue is None:
            session.voice_config = config
        return True, issue

    async def _start(self, req: dict, *, streaming: bool = False, exporting: bool = False):
        keys = {"kind", "id", "voice", "style", "rate"}
        required = keys if streaming else keys | {"text", "offset"}
        optional = {"paragraph_pause_ms"} if exporting else set()
        if not required <= set(req) <= required | optional:
            return _error("invalid")
        paragraph_pause_ms = req.get("paragraph_pause_ms", 1000) if exporting else None
        if exporting and (type(paragraph_pause_ms) is not int or not 0 <= paragraph_pause_ms <= 3000):
            return _error("invalid")
        voice, style, rate = req["voice"], req["style"], req["rate"]
        text, offset = req.get("text", ""), req.get("offset", 0)
        custom = isinstance(voice, str) and (voice in trained.VOICE_IDS or re.fullmatch(r"user_[0-9a-f]{32}", voice) is not None)
        if isinstance(voice, str) and voice in engine.VOICES:
            return _error("voice_retired")
        if (not isinstance(voice, str) or (not custom and voice != "star") or style not in ("auto", *STYLES)
                or type(rate) not in (float, int) or not .7 <= rate <= 1.5 or not math.isfinite(rate)
                or type(offset) is not int or offset < 0 or not self._valid_text(text)):
            return _error("invalid")
        if self._workshop_starting or self.workshop.training_busy():
            return _error("busy")
        if self._busy():
            return _error("busy")
        clauses: list[Clause] = []
        if not streaming:
            try:
                clauses = passages(text, style, paragraph_pause_ms=paragraph_pause_ms)
            except ValueError as exc:
                return _error(str(exc))
            if offset >= len(clauses):
                return _error("invalid")
        # Export does not interrupt active playback, and playback does not
        # discard an in-progress export. Stop remains scoped to its session ID.
        if self.session is not None and (exporting or self.session.exporting):
            return _error("busy")
        self._drop()
        session = _Session(req["id"], clauses, voice, rate, offset, 0., offset,
                           streaming=streaming, source_open=streaming, style=style, exporting=exporting)
        self.session = session
        self._touch(session)
        session.preparation = asyncio.create_task(self._prepare_voice(session, custom))
        _, issue = await self._poll_preparation(session, _PREPARE_ACK_SECONDS)
        if issue:
            if self.session is session:
                self._drop()
            return _error(issue)
        # Open the audio stream, not a second start or a second verification.
        # Until verification finishes, next returns its existing busy packet.
        return {"busy": False, "total": len(clauses)}

    @staticmethod
    def _valid_text(text):
        return isinstance(text, str) and len(text) <= 32768 and not re.search("[\ud800-\udfff]", text)

    def _stream_input(self, req: dict, *, finish: bool):
        stream = self.session
        if (stream is None or stream.key != req["id"] or not stream.source_open
                or stream.expires < time.monotonic()):
            return _error("stale")
        if finish:
            if set(req) != {"kind", "id"}:
                return _error("invalid")
            stream.source_open = False
        else:
            plain_keys = {"kind", "id", "seq", "text"}
            cue, final = req.get("playbackId"), req.get("replyEnded")
            tagged = set(req) == plain_keys | {"playbackId", "replyEnded"}
            if ((set(req) != plain_keys and not tagged) or type(req["seq"]) is not int
                    or not self._valid_text(req["text"])
                    or (tagged and (not isinstance(cue, str) or not cue.startswith("realtime-")
                                    or len(cue) != 41 or type(final) is not bool))):
                return _error("invalid")
            if stream.append_seq and tagged != stream.realtime_queue:
                return _error("invalid")
            if stream.append_seq != req["seq"]:
                return _error("stale")
            if not tagged and stream.input_size + len(req["text"]) > 32768:
                return _error("long")
            try:
                clauses = (passages if stream.use_studio else plan)(req["text"], stream.style)
            except ValueError as exc:
                if str(exc) != "empty":
                    return _error(str(exc))
                clauses = []
            if tagged:
                stream.realtime_queue = True
                # Keep the same native pull and absolute indices while
                # retiring clauses that have already been rendered.
                rendered = stream.line - stream.clause_base
                if rendered:
                    del stream.clauses[:rendered]
                    stream.clause_base = stream.line
                for i in range(len(clauses)):
                    stream.speech_cues[stream.total + i] = (cue, final and i == len(clauses) - 1)
                if not clauses and final:
                    last = stream.speech_cues.get(stream.total - 1)
                    if last and last[0] == cue:
                        stream.speech_cues[stream.total - 1] = (cue, True)
                    else:
                        return _error("empty")
            elif stream.total + len(clauses) > 2048:
                return _error("long")
            if clauses:
                # Preserve a natural gap at confirmed boundaries even though
                # the previous batch has not seen the following paragraph yet.
                last = clauses[-1]
                punctuation = last.text[-1]
                pause = 230 if punctuation in ".。！？!?" else 145 if punctuation in "；;" else 65
                clauses[-1] = replace(last, pause_ms=max(last.pause_ms, pause))
                stream.clauses.extend(clauses)
            if not tagged:
                stream.input_size += len(req["text"])
            stream.append_seq += 1
        self._touch(stream)
        return {"busy": False, "total": stream.total}

    async def _finish_private(self, session: _Session) -> bool:
        if not session.use_private_s2:
            return True
        if session.release_pending is None:
            session.release_pending = asyncio.create_task(asyncio.to_thread(self.studio.release_finished_private, session))
        task = session.release_pending
        # The same bounded pull protocol used for cold rendering also covers
        # worker shutdown; disconnects cannot cancel or duplicate the job.
        completed, _ = await asyncio.wait([task], timeout=4)
        if not completed:
            return False
        if task.cancelled():
            raise ValueError("stale")
        task.result()
        return True

    def _retry_pull(self, session: _Session, seq: int):
        if self.session is not session:
            return _error("stale")
        session.cursor = seq
        self._touch(session)
        return {"busy": True}

    async def _next(self, req: dict):
        session = self.session
        if (session is None or session.key != req["id"] or session.cursor != req["seq"]
                or session.expires < time.monotonic()):
            return _error("stale")
        if session.line == session.total and session.source_open:
            return {"busy": False, "waiting": True}
        seq = session.cursor
        session.cursor = -1  # A repeated request cannot queue another render.
        try:
            if session.line == session.total:
                if not await self._finish_private(session):
                    return self._retry_pull(session, seq)
                if self.session is not session:
                    return _error("stale")
                self._drop()
                return {"busy": False, "finished": True}
            prepared, issue = await self._poll_preparation(session, _PREPARE_PULL_SECONDS)
            if issue:
                if self.session is session:
                    self._drop()
                return _error(issue)
            if not prepared:
                session.cursor = seq
                self._touch(session)
                return {"busy": True}
            clause = session.clauses[session.line - session.clause_base]
            # A cold verification on a slow drive can outlive the private
            # desktop HTTP timeout. Poll the SAME job, never resubmit it.
            if session.pending is None:
                render = self.studio.render if session.use_studio else self._render
                session.pending = asyncio.create_task(asyncio.to_thread(render, session, clause))
            completed, _ = await asyncio.wait([session.pending], timeout=6)
            if self.session is not session:
                return _error("stale")
            if not completed:
                session.cursor = seq
                return {"busy": True}
            task = session.pending
            if session.use_studio:
                pcm, done = task.result()
                if done and clause.pause_ms:
                    pcm += bytes(2 * round(engine.RATE * clause.pause_ms / 1000 / session.rate))
            else:
                pcm, done = task.result(), True
            # Keep the completed render and its sequence reserved until the
            # private GPU handoff finishes. A cancelled HTTP pull can retry
            # the exact same final PCM instead of receiving stale/finished.
            if done and session.line + 1 == session.total and not session.source_open:
                if not await self._finish_private(session):
                    return self._retry_pull(session, seq)
            session.pending = None
        except asyncio.CancelledError:
            # The HTTP caller may disconnect while preparation or rendering
            # continues. Release this pull's cursor reservation, not the job.
            # A same-sequence retry consumes the existing pending result.
            if self.session is session and session.cursor == -1:
                session.cursor = seq
                self._touch(session)
            raise
        except (ValueError, OSError, RuntimeError) as exc:
            if self.session is not session:
                return _error("stale")
            self._drop()
            if str(exc) == "integrity" and session.voice_config is None:
                self._issue = "integrity"
                self._install_voice = session.voice if session.voice in trained.VOICE_IDS else "star"
            return _error(str(exc) if str(exc) in ("integrity", "timeout", "stale", "memory") else "engine")
        if self.session is not session:
            return _error("stale")
        session.cursor = seq + 1
        ordinal = session.line
        cue = session.speech_cues.get(ordinal)
        if done:
            session.line += 1
            session.speech_cues.pop(ordinal, None)
        finished = session.line == session.total and not session.source_open
        if finished:
            self._drop()
        else:
            self._touch(session)
        result = {"busy": False, "continues": not done, "sampleRate": engine.RATE,
                  "pcm": base64.b64encode(pcm).decode("ascii")}
        if session.streaming or session.exporting:
            result["finished"] = finished
        if cue:
            result["speechCue"] = {"playbackId": cue[0], "clause": ordinal,
                                   "text": clause.text, "replyEnded": cue[1] and done}
        return result

    async def action(self, req):
        if self._closed or not isinstance(req, dict):
            return _error("invalid")
        kind = req.get("kind")
        if kind in ("preferences_get", "preferences_set"):
            return self._preferences(req)
        if isinstance(kind, str) and kind.startswith("workshop_"):
            if kind in {"workshop_prepare", "workshop_download_prepare", "workshop_import_assets"}:
                async with self._install_gate:
                    if self._busy():
                        return _error("busy")
                    return await self.workshop.action(req)
            if kind == "workshop_download_status" and set(req) == {"kind"} and self._busy():
                return {"setup": {"state": "waiting_for_playback"}, "busy": False}
            if kind != "workshop_start":
                result = await self.workshop.action(req)
                if kind == "workshop_apply" and not result.get("issue") and req.get("voice"):
                    # A preference write does not finish the in-flight workshop job.
                    result = {**self._preferences({"kind": "preferences_set", "preferences": {"voice": req["voice"]}}), **result}
                return result
            if self._workshop_starting or self.workshop.busy() or (self.session and self.session.use_studio):
                return _error("busy")
            self._workshop_starting = True
            try:
                if not await asyncio.to_thread(self.studio.release_idle):
                    return _error("busy")
                if self._closed:
                    return _error("stale")
                return await self.workshop.action(req)
            finally:
                self._workshop_starting = False
        if kind == "install" and req.get("pack") == "light":
            return _error("voice_retired")
        if (kind in ("status", "cancel_install") and len(req) == 1
                or kind == "install" and set(req) <= {"kind", "pack"}
                 and req.get("pack", "star") in ("star", _SHARED_PLAYBACK_PACK, *trained.VOICE_IDS)):
            if kind != "status":
                # Popup and Settings can request the same resources together.
                # Hold the admission lock across slow hardware/status checks.
                async with self._install_gate:
                    if kind == "cancel_install":
                        await self._cancel(requested=True)
                    elif not self._busy():
                        pack = req.get("pack", "star")
                        if pack != "star" and self.workshop.preparing():
                            return _error("busy")
                        if pack == "star" and not self.studio.available:
                            return _error("unsupported")
                        if pack == _SHARED_PLAYBACK_PACK:
                            playback = await asyncio.to_thread(self.workshop.shared_playback_status)
                            if not playback["available"]:
                                return _error(playback.get("issue", "unsupported"))
                        if pack in trained.VOICE_IDS and not (await asyncio.to_thread(self.workshop.trained_status, pack))["available"]:
                            return _error("unsupported")
                        if self._closed:
                            return _error("stale")
                        self._install_voice = pack
                        self._issue = self._failed_phase = ""
                        self._progress_report("verify", 0)
                        self._transfer_report(0, 0)
                        self._job = asyncio.create_task(self._install())
            return await self._status()
        if not isinstance(req.get("id"), str) or not re.fullmatch("[0-9a-f]{32}", req["id"]):
            return _error("invalid")
        if kind in ("start", "stream_start", "export_start"):
            return await self._start(req, streaming=(kind == "stream_start"), exporting=(kind == "export_start"))
        if kind in ("stream_append", "stream_finish"):
            return self._stream_input(req, finish=(kind == "stream_finish"))
        if kind == "next" and len(req) == 3 and type(req.get("seq")) is int and req["seq"] >= 0:
            return await self._next(req)
        if kind == "stop" and len(req) == 2:
            if self.session is not None and self.session.key == req["id"]:
                self._drop()
            return {"busy": False}
        return _error("invalid")

    async def close(self):
        self._closed = True
        probe, self._asset_probe = self._asset_probe, None
        if probe is not None:
            probe.cancel()
            await asyncio.gather(probe, return_exceptions=True)
        self._drop()
        await self._cancel()
        await self.workshop.close()
        await asyncio.to_thread(self.studio.close)
        if self._child is not None:
            await asyncio.to_thread(self._close_child)

    def _close_child(self):
        with self._serial:
            self._shutdown()
