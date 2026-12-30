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
from lamtools_voice.conversation_speech import NATIVE_PUNCTUATION_SOURCE, valid_aligned_breaks, valid_short_pause
from lamtools_voice.dictation_journal import BackgroundTranscript
from lamtools_voice.qa_input_capture import InputCapture

from . import dictation_assets as assets
from .speech_download import USER_CANCEL_SPEECH_DOWNLOAD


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


def _session_key(request: dict) -> str:
    key = request.get("id")
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{32}", key):
        raise ValueError("invalid")
    return key


class Dictation:
    def __init__(self, root: Path, *, transcript_root: Path | None = None):
        self.root = root
        self.transcript_root = transcript_root if transcript_root is not None else root.parent / "speech-transcripts"
        self.journal: BackgroundTranscript | None = None
        self._qa_input_capture = None
        self._journal_tasks: set[asyncio.Task[str | None]] = set()
        self._retired_journal: tuple[str, asyncio.Task[str | None]] | None = None
        self.lock = asyncio.Lock()
        self.installing: asyncio.Task | None = None
        self.phase = self.install_pack = self.issue = self.failed_phase = ""
        self.progress = 0
        self.download_received = self.download_total = 0
        self._assets_status = {"ready": [], "downloads": {}}
        self.session = self.pack = ""
        self.seq = self.rate = 0
        self.pipe = self.process = None
        self.loaded = ""
        self.turns = self.native_boundaries = False

    def _status(self):
        busy = bool(self.installing and not self.installing.done())
        turns_ready = assets.turn_ready(self.root, quick=True)
        if not busy:
            self._assets_status = {
                "ready": [pack for pack in assets.PACKS
                          if all(assets.verified_installed(folder, item) for item, folder in assets.components(self.root, pack))],
                "downloads": {pack: assets.remaining_bytes(self.root, assets.components(self.root, pack))
                              for pack in assets.PACKS},
            }
        return {
            "busy": busy,
            "phase": self.phase, "failedPhase": self.failed_phase, "pack": self.install_pack,
            "progress": self.progress, "supported": supported(),
            "issue": self.issue,
            "downloadReceivedBytes": self.download_received,
            "downloadTotalBytes": self.download_total,
            "turns_ready": turns_ready,
            "realtimeBoundarySource": NATIVE_PUNCTUATION_SOURCE,
            "turns_download": 0 if turns_ready else sum(item.size for item, _ in assets.turn_components(self.root)),
            **self._assets_status,
        }

    async def _install(self, pack: str):
        def report(phase, progress):
            self.phase, self.progress = phase, progress

        def transfer(count, total):
            self.download_received, self.download_total = count, total

        try:
            await assets.install(self.root, pack, report, transfer=transfer)
        except ValueError as error:
            self.issue = str(error) if str(error) in {"network", "space", "integrity"} else "network"
        except httpx.HTTPError:
            self.issue = "network"
        except OSError:
            self.issue = "disk"
        except Exception:
            self.issue = "integrity"
        finally:
            self.failed_phase = self.phase if self.issue else ""
            self.phase = ""

    def _close_journal(self) -> asyncio.Task[str | None] | None:
        if self._qa_input_capture is not None:
            self._qa_input_capture.close()
            self._qa_input_capture = None
        if self.journal is not None:
            journal, self.journal = self.journal, None
            task = journal.finish()
            self._retired_journal = (journal.session, task)
            self._journal_tasks.add(task)
            task.add_done_callback(self._journal_tasks.discard)
            return task
        return None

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
        identity = (pack, self.turns, self.native_boundaries)
        if not self.process or not self.process.is_alive() or identity != self.loaded:
            self._stop_worker()
            if packet != worker.BEGIN:
                raise ValueError("engine")
            ctx = mp.get_context("spawn")
            self.pipe, child = ctx.Pipe()
            proc = ctx.Process(target=worker.run, args=(child, self.root, *identity),
                               kwargs={"warm_idle_seconds": worker.finished_idle_seconds()}, daemon=True)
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

    @staticmethod
    async def _worker_io(function, *args):
        # Cancelling asyncio.to_thread does not stop its native IPC thread.
        # Keep the recognition lock until that exchange/close actually exits;
        # otherwise a retry or abort can read the wrong reply or close its pipe.
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue  # Repeated request cancellation cannot release the lock early.
                except Exception:
                    break
            if not task.cancelled():
                task.exception()  # Observe any worker failure before abandoning the result.
            raise

    async def _cancel_download(self, *, requested=False):
        if self.installing and not self.installing.done():
            self.installing.cancel(USER_CANCEL_SPEECH_DOWNLOAD if requested else None)
            await asyncio.gather(self.installing, return_exceptions=True)
        self.phase = self.issue = self.failed_phase = ""

    async def close(self):
        async with self.lock:
            await self._cancel_download()
            self.session = ""
            self._close_journal()
            await self._worker_io(self._stop_worker)
        if self._journal_tasks:
            await asyncio.gather(*(asyncio.shield(task) for task in self._journal_tasks))

    async def action(self, request: dict) -> dict:
        if not isinstance(request, dict):
            raise ValueError("invalid")
        kind = request.get("kind")
        pack = request.get("pack")
        if kind == "status":
            return await asyncio.to_thread(self._status)
        if kind == "abort":
            key = _session_key(request)
            final_write = None
            async with self.lock:
                if key == self.session:
                    self.session = ""
                    final_write = self._close_journal()
                    await self._worker_io(self._stop_worker)
                elif self._retired_journal and key == self._retired_journal[0]:
                    final_write = self._retired_journal[1]
            # The UI does not wait for this receipt to exit live mode. Keep
            # the recognition lock free while the retired log is finishing.
            warning = await asyncio.shield(final_write) if final_write else None
            return {"busy": False, **({"transcript_issue": warning} if warning else {})}
        if kind in ("install", "begin") and (not isinstance(pack, str) or pack not in assets.PACKS):
            raise ValueError("invalid")
        async with self.lock:
            batch: list[bytes] | None = None
            if kind == "cancel_install":
                await self._cancel_download(requested=True)
                return await asyncio.to_thread(self._status)
            if kind in ("install", "install_turns"):
                if self.session and self.process and not self.process.is_alive():
                    self.session = ""
                    self._close_journal()
                expected = {"kind", "pack"} if kind == "install" else {"kind"}
                if set(request) != expected:
                    raise ValueError("invalid")
                install_pack = "turns" if kind == "install_turns" else pack
                if self.installing and not self.installing.done():
                    if self.install_pack == install_pack:
                        return await asyncio.to_thread(self._status)  # Reopen the existing background job.
                    raise ValueError("busy")
                if self.session:
                    raise ValueError("busy")
                if not supported():
                    return {"busy": False, "issue": "unsupported"}
                await self._worker_io(self._stop_worker)
                self.install_pack, self.phase, self.progress = install_pack, "download", 0
                self.issue = self.failed_phase = ""
                self.download_received = self.download_total = 0
                self.installing = asyncio.create_task(self._install(install_pack))
                return await asyncio.to_thread(self._status)

            key = _session_key(request)
            if kind == "begin":
                if self.installing and not self.installing.done():
                    raise ValueError("busy")
                # user:“假设要接入语音实时交互，这条消息什么时候 done 发出？”+
                # (仅用户显式选连续语音才打开独立判定，不把识别器的内部句段当作消息)。
                turns = request.get("turns", False)
                boundary_source = request.get("boundarySource")
                if (type(turns) is not bool or not set(request) <= {"kind", "id", "pack", "turns", "boundarySource"}
                        or (boundary_source is not None and (not turns or boundary_source != NATIVE_PUNCTUATION_SOURCE))):
                    raise ValueError("invalid")
                realtime = boundary_source == NATIVE_PUNCTUATION_SOURCE
                if not assets.ready(self.root, pack, quick=True):
                    if realtime:
                        return {"busy": False, "issue": "missing"}
                    raise ValueError("missing")
                if turns and not assets.turn_ready(self.root, quick=True):
                    if realtime:
                        return {"busy": False, "issue": "turns_missing"}
                    raise ValueError("missing")
                self._close_journal()
                self.session, self.pack, self.seq, self.rate, self.turns = key, pack, 0, 0, turns
                self.native_boundaries = boundary_source == NATIVE_PUNCTUATION_SOURCE
                if realtime:
                    self._qa_input_capture = InputCapture.armed(key)
                # user:“做好 stt 的实时落盘，与落盘信号”+(只有显式连续语音记稳定文字；不保存音频与草稿。)
                if turns:
                    self.journal = BackgroundTranscript(self.transcript_root, key)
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
                    header = worker.AUDIO + struct.pack("<I", rate)
                    chunks = request.get("chunks")
                    if chunks is not None:
                        if (not isinstance(chunks, list) or not chunks or
                                any(type(n) is not int or n < 1 for n in chunks)
                                or sum(chunks) * 2 != len(raw)):
                            raise ValueError("invalid")
                        # A batch saves transport round trips. The worker still
                        # receives the original packet boundaries and sample clock.
                        batch, position = [], 0
                        for count in chunks:
                            end = position + count * 2
                            batch.append(header + raw[position:end])
                            position = end
                    else:
                        packet = header + raw
                    if self._qa_input_capture is not None:
                        self._qa_input_capture.feed(raw, rate, self.seq, chunks)
                    self.seq += 1
                    self.rate = rate
            else:
                raise ValueError("stale")
            replies: list[dict] = []
            issue = None
            try:
                try:
                    for part in batch if batch is not None else (packet,):
                        reply = await self._worker_io(self._exchange, self.pack, part)
                        replies.append({"busy": False, **reply} if isinstance(reply, dict)
                                       else {"busy": False, "text": reply})
                except (ValueError, OSError, RuntimeError, EOFError) as error:
                    issue = str(error) if str(error) in {"timeout", "integrity"} else "engine"

                journal = self.journal
                warning = journal.issue if journal else None
                if journal is not None:
                    for reply in replies:
                        if "speech_events" in reply:
                            reply["speech_events"] = journal.publish(reply["speech_events"])
                if issue:
                    self.session = ""
                    self._close_journal()
                    await self._worker_io(self._stop_worker)
                    replies.append({"busy": False, "issue": issue})
                result = {"busy": False, "replies": replies} if batch is not None else replies[0]
                if kind == "begin" and self.native_boundaries and not issue:
                    result["boundarySource"] = NATIVE_PUNCTUATION_SOURCE
                if warning:
                    result["transcript_issue"] = warning
                return result
            except asyncio.CancelledError:
                # The client no longer has the matching sequence/result. Do
                # not replay audio or keep an ambiguous live worker session.
                self.session = ""
                self._close_journal()
                await self._worker_io(self._stop_worker)
                raise
            finally:
                if kind == "finish":
                    self._close_journal()
