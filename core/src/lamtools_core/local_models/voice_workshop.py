"""Private desktop voice workshop: transcripts, training lifecycle and local voices."""
# user:“我提供音频与对应的台词，直接训练出来，用户不需要懂怎么操作”
from __future__ import annotations

import asyncio
from collections import OrderedDict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from uuid import uuid4
import wave

import httpx

from . import dictation_assets, studio_assets, voice_training_assets as assets
from .device import device_snapshot
from .private_s2 import Registry as PrivateS2Registry
from lamtools_voice import dictation_files
from lamtools_voice.training_transcript import transcribe_audio


_ID = re.compile(r"user_[0-9a-f]{32}\Z")
_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".webm"}
_MAX_SAMPLE = 120_000_000
_STT_ERRORS = {"missing", "integrity", "format", "too_long", "no_speech", "invalid", "unsupported", "engine", "timeout"}
_JOB_ERRORS = {"unsupported", "memory", "space", "runtime", "network", "integrity", "cancelled",
               "few_samples", "gpu", "audio", "codec", "base", "train", "speaker", "quality", "timeout", "format",
               "preview", "engine"}
_PHASES = {"prepare_assets", "prepare", "encode", "train", "export", "verify"}
_PHASE_ALIASES = {"preparing": "prepare_assets", "checking": "prepare", "encoding": "encode",
                  "training": "train", "validating": "verify", "exporting": "export", "packaging": "export"}


def _problem(code):
    return {"busy": False, "issue": code}


def _valid_name(untrusted):
    if not isinstance(untrusted, str):
        raise ValueError("invalid")
    label = unicodedata.normalize("NFC", untrusted.strip())
    if not 1 <= len(label) <= 48 or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in label):
        raise ValueError("invalid")
    return label


def _file(value):
    if not isinstance(value, str) or len(value) > 4096 or "\0" in value:
        raise ValueError("invalid")
    path = Path(value)
    if (not path.is_absolute() or path.drive.startswith("\\\\") or ":" in str(path)[len(path.drive):]
            or path.suffix.lower() not in _EXTENSIONS):
        raise ValueError("invalid")
    try:
        if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
            raise ValueError("invalid")
        if not path.is_file() or not 0 < path.stat().st_size <= _MAX_SAMPLE:
            raise ValueError("invalid")
        return path.resolve(strict=True)
    except OSError:
        raise ValueError("invalid") from None


def _examples(rows):
    if not isinstance(rows, list) or len(rows) > 200:
        raise ValueError("invalid")
    if len(rows) < 10:
        raise ValueError("few_samples")
    total = 0
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "text"}:
            raise ValueError("invalid")
        addr = _file(row["path"])
        raw = row["text"]
        if not isinstance(raw, str) or len(raw) > 2000:
            raise ValueError("invalid")
        text = unicodedata.normalize("NFC", " ".join(raw.split()))
        if len(text) < 2 or any(unicodedata.category(c) in {"Cc", "Cs"} for c in text):
            raise ValueError("invalid")
        if addr in seen:
            raise ValueError("invalid")
        seen.add(addr)
        total += addr.stat().st_size
        if total > 2_000_000_000:
            raise ValueError("space")
        result.append({"path": str(addr), "text": text})
    return result


def _safe_dir(path):
    if any(node.is_symlink() or node.is_junction() for node in (path, *path.parents)):
        raise ValueError("integrity")
    return path


def _digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _result(model_dir, label):
    outputs = {"talker.gguf": model_dir / "talker.gguf", "speaker.spk": model_dir / "speaker.spk"}
    with outputs["talker.gguf"].open("rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError("quality")
    if outputs["speaker.spk"].stat().st_size != 8192:
        raise ValueError("quality")
    scores = json.loads((model_dir / "training.json").read_bytes())
    for key in ("baseline_holdout_loss", "selected_holdout_loss"):
        if type(scores.get(key)) not in (float, int) or not math.isfinite(scores[key]):
            raise ValueError("quality")
    result = {"version": 1, "label": label, "sha256": {k: _digest(v) for k, v in outputs.items()}}
    (model_dir / "manifest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")


def _manifest(directory):
    try:
        raw = directory / "manifest.json"
        if raw.is_symlink() or raw.stat().st_size > 2048 or directory.is_symlink() or directory.is_junction():
            return None
        data = json.loads(raw.read_bytes())
        if data.get("version") != 1 or _valid_name(data["label"]) != data["label"]:
            return None
        if set(data["sha256"]) != {"talker.gguf", "speaker.spk"} or any(
            not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for v in data["sha256"].values()
        ):
            return None
        if any(not (directory / k).is_file() or (directory / k).is_symlink() for k in data["sha256"]):
            return None
        return data
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        return None


def _subprocess_env(*, cuda=False):
    accepted = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA",
                "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PATH"}
    values = {k: v for k, v in os.environ.items() if k.upper() in accepted}
    if cuda:
        values["GGML_BACKEND"] = "CUDA0"
    # PyInstaller appends to a subprocess's DLL search through the environment.
    # The portable worker and codec bring their own dependencies instead.
    values["OMP_NUM_THREADS"] = "2"
    return values


def _pcm_nonempty(file):
    import array
    with wave.open(str(file), "rb") as stream:
        if (stream.getframerate(), stream.getsampwidth(), stream.getnchannels()) != (24000, 2, 1):
            return False
        pcm = stream.readframes(min(24000 * 20, stream.getnframes()))
    samples = array.array("h", pcm)
    return len(samples) >= 12000 and sum(abs(x) >= 128 for x in samples) > 1200


class VoiceWorkshop:
    def __init__(self, models_root: Path):
        self.root = models_root / "voice-workshop"
        self.models_root = models_root
        self.assets = self.root / "assets"
        self.voices = self.root / "voices"
        self._job: asyncio.Task | None = None
        self._job_dir: Path | None = None
        self._cancel = False
        self._preview_voice = ""
        self._phase, self._progress, self._issue = "", 0, ""
        self._asr_lock = asyncio.Lock()
        self._asr_jobs: dict[str, tuple[asyncio.Task, float]] = {}
        self._runtime = None
        self._private_s2 = PrivateS2Registry(self.root, _valid_name)
        self._pins: OrderedDict[Path, tuple] = OrderedDict()

    def busy(self):
        return self._job is not None and not self._job.done()

    def _catalog(self):
        _safe_dir(self.voices)
        rows = {}
        if self.voices.is_dir():
            for item in self.voices.iterdir():
                if not _ID.fullmatch(item.name) or not (row := _manifest(item)):
                    continue
                rows[item.name] = {"id": item.name, "label": row["label"]}
        if private := self._private_s2.entry():
            rows[private["id"]] = private
        return sorted(rows.values(), key=lambda x: (x["label"].casefold(), x["id"]))

    def _status(self):
        packet = {"busy": self.busy(), "phase": self._phase, "progress": self._progress,
                  "issue": self._issue, "voices": self._catalog()}
        if self._preview_voice:
            packet["previewVoice"] = self._preview_voice
        return packet

    def _report(self, phase, progress):
        self._phase = _PHASE_ALIASES.get(phase, phase)
        if self._phase not in _PHASES:
            self._phase = "prepare"
        self._progress = max(self._progress, min(99, progress))

    async def _training(self, label, examples):
        self._phase, self._progress = "prepare_assets", 0
        try:
            _safe_dir(self.assets)
            _safe_dir(self.voices)
            self.voices.mkdir(parents=True, exist_ok=True)
            gpu = await asyncio.to_thread(device_snapshot)
            if sys.platform != "win32" or not gpu.get("gpu") or gpu.get("vramMiB", 0) < 9500:
                raise ValueError("unsupported")
            if gpu.get("vramFreeMiB", 0) < 8600:
                raise ValueError("memory")
            # Includes one atomic output of the quantized model, scratch and normalized samples.
            if shutil.disk_usage(self.root).free < 3_700_000_000:
                raise ValueError("space")
            with tempfile.TemporaryDirectory(prefix="training-", dir=self.root) as work:
                self._job_dir = job_dir = Path(work)
                runtime = await assets.prepare(self.assets, self._report, lambda: self._cancel)
                if self._cancel:
                    raise InterruptedError
                self._runtime = runtime
                manifest = job_dir / "request.json"
                manifest.write_text(json.dumps({**runtime, "examples": examples}, ensure_ascii=False), encoding="utf8")
                await self._worker(runtime, manifest)
                if self._cancel:
                    raise InterruptedError
                model_dir = job_dir / "trained"
                self._report("verify", 96)
                await self._preview(runtime, model_dir, job_dir)
                await asyncio.to_thread(_result, model_dir, label)
                if self._cancel:
                    raise InterruptedError
                # Preserve each independently trained voice; never overwrite one.
                key = "user_" + uuid4().hex
                model_dir.rename(self.voices / key)
                self._preview_voice = key
                self._phase, self._progress = "", 100
        except (InterruptedError, asyncio.CancelledError):
            self._issue = "cancelled"
        except httpx.HTTPError:
            self._issue = "cancelled" if self._cancel else "network"
        except TimeoutError:
            self._issue = "cancelled" if self._cancel else "timeout"
        except ValueError as exc:
            code = str(exc)
            self._issue = "cancelled" if self._cancel else (
                code if code in _JOB_ERRORS or re.fullmatch(r"sample_\d{1,3}_(audio|audio_duration|text_match)", code)
                else "engine")
        except Exception:
            self._issue = "cancelled" if self._cancel else "engine"
        finally:
            self._job_dir = None
            if self._issue:
                self._phase, self._progress = "", 0

    async def _worker(self, runtime, manifest):
        src = (Path(sys._MEIPASS) / "voice_training_source" if getattr(sys, "frozen", False)
               else Path(__file__).resolve().parents[2])
        path = [str(src), *runtime["site"].split(os.pathsep)]
        code = ("import runpy,sys;sys.path[:0]=" + repr(path)
                + ";sys.argv=sys.argv[1:];runpy.run_module('lamtools_voice.voice_training_job',run_name='__main__')")
        # -I prevents the users' Python profile and packages from shadowing the app runtime.
        child = await asyncio.create_subprocess_exec(
            runtime["python"], "-I", "-u", "-c", code, "voice_training_job", str(manifest),
            cwd=str(manifest.parent), env=_subprocess_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, limit=4096,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        code = ""
        try:
            async with asyncio.timeout(45 * 60):
                while line := await child.stdout.readline():
                    try:
                        decoded = json.loads(line)
                        if isinstance(decoded.get("issue"), str):
                            code = decoded["issue"]
                        if isinstance(decoded.get("phase"), str) and type(decoded.get("progress")) is int:
                            self._report(decoded["phase"], decoded["progress"])
                    except (UnicodeError, ValueError, AttributeError):
                        continue
                if await child.wait() != 0:
                    if self._cancel:
                        raise InterruptedError
                    raise ValueError(code or "engine")
        finally:
            if child.returncode is None:
                (manifest.parent / "cancel").touch()
                try:
                    await asyncio.wait_for(child.wait(), 3)
                except TimeoutError:
                    child.kill()
                    await child.wait()

    async def _preview(self, runtime, model_dir, job_dir):
        output = job_dir / "preview.wav"
        binary = Path(runtime["qwen_tts"])
        cmd = [str(binary), "--model", str(model_dir / "talker.gguf"), "--codec", runtime["codec"],
               "--ref-spk", str(model_dir / "speaker.spk"), "--lang", "chinese", "--seed", "42",
               "--max-new", "180", "-o", str(output)]
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(binary.parent),
            env=_subprocess_env(cuda=True), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            await asyncio.wait_for(proc.communicate("你好，这是一段语音试听。".encode()), 90)
            if proc.returncode or not await asyncio.to_thread(_pcm_nonempty, output):
                raise ValueError("preview")
        except (OSError, wave.Error, TimeoutError):
            raise ValueError("preview") from None
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    def voice_config(self, voice):
        """Only a local registry can bind a web-facing ID to native assets."""
        if not isinstance(voice, str) or not _ID.fullmatch(voice):
            return None
        if (private := self._private_s2.entry()) and private["id"] == voice:
            # A broken private entry must not silently fall back to preset speech.
            return self._private_s2.select(voice)
        try:
            folder = _safe_dir(self.voices / voice)
        except ValueError:
            return None
        if not (record := _manifest(folder)):
            return None
        runtime = self._runtime
        if runtime is None:
            try:
                runtime = assets._dev()
                if runtime is None:
                    native = _safe_dir(self.assets / "native")
                    codec = _safe_dir(studio_assets.Pack(self.assets).path(studio_assets.CODEC))
                    if not studio_assets.trusted_runtime(native, assets.TRAIN_CLI, quick=True) or not codec.is_file():
                        return None
                    runtime = {"qwen_tts": str(native / "qwen-tts.exe"), "codec": str(codec)}
                self._runtime = runtime
            except (OSError, ValueError):
                return None
        model, speaker = folder / "talker.gguf", folder / "speaker.spk"
        try:
            for node in (model, speaker):
                stat = node.stat()
                pin = (stat.st_size, stat.st_mtime_ns, record["sha256"][node.name])
                if self._pins.get(node) != pin:
                    if _digest(node) != pin[2]:
                        return None
                    self._pins[node] = pin
                    if len(self._pins) > 64:
                        self._pins.popitem(last=False)
        except OSError:
            return None
        return {"model": model, "speaker": speaker, "codec": Path(runtime["codec"]),
                "binary": Path(runtime["qwen_tts"])}

    async def _transcribe(self, path):
        # user:“导入音频，自动生成台词稿，供核对，可修改”
        try:
            path = await asyncio.to_thread(_file, path)
            async with self._asr_lock:
                _safe_dir(self.root).mkdir(parents=True, exist_ok=True)
                # Pre-existing app-managed STT packs are reused. If absent, get only the
                # fixed multilingual dictation pack, keeping the imported recording local.
                if not await asyncio.to_thread(dictation_files.ready, self.models_root / "dictation", "mixed", quick=True):
                    await dictation_assets.install(self.models_root / "dictation", "mixed", lambda *_: None)
                if path.suffix.lower() == ".wav":
                    try:
                        return await self._recognize(path)
                    except ValueError as exc:
                        if str(exc) != "format":
                            raise
                ffmpeg = await assets.get_ffmpeg(self.assets, lambda *_: None, lambda: False)
                with tempfile.TemporaryDirectory(prefix="transcript-", dir=self.root) as work:
                    audio = Path(work) / "audio.wav"
                    from lamtools_voice.voice_training_audio import pcm_wave
                    await asyncio.to_thread(pcm_wave, path, audio, ffmpeg, lambda: False, cap=50)
                    with wave.open(str(audio), "rb") as src:
                        if src.getnframes() > 50 * src.getframerate():
                            raise ValueError("too_long")
                    return await self._recognize(audio)
        except (httpx.HTTPError, TimeoutError):
            return _problem("network")
        except ValueError as exc:
            code = str(exc)
            return _problem(code if code in _STT_ERRORS | {"network", "runtime", "space"} else "format")
        except (OSError, RuntimeError, wave.Error):
            return _problem("engine")

    async def _recognize(self, path):
        found = await asyncio.to_thread(transcribe_audio, path, self.models_root)
        return {"busy": False, "transcript": found["text"], "segments": found["clips"]}

    def _asr_status(self, key):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key) or key not in self._asr_jobs:
            return _problem("invalid")
        task, _ = self._asr_jobs[key]
        if not task.done():
            return {"busy": True, "transcriptJob": key}
        return task.result()

    def _asr_submit(self, path):
        for key, (task, mark) in list(self._asr_jobs.items()):
            if task.done() and time.monotonic() - mark > 900:
                del self._asr_jobs[key]
        if len(self._asr_jobs) >= 12:
            for key, (task, _) in list(self._asr_jobs.items()):
                if task.done():
                    del self._asr_jobs[key]
                    break
            else:
                return _problem("busy")
        key = uuid4().hex
        self._asr_jobs[key] = (asyncio.create_task(self._transcribe(path)), time.monotonic())
        return {"busy": True, "transcriptJob": key}

    async def action(self, req):
        kind = req.get("kind")
        fields = set(req)
        try:
            if kind in ("workshop_status", "workshop_voices") and fields == {"kind"}:
                return await asyncio.to_thread(self._status)
            if kind == "workshop_transcribe" and fields == {"kind", "path"}:
                if not isinstance(req["path"], str) or len(req["path"]) > 4096:
                    return _problem("invalid")
                return self._asr_submit(req["path"])
            if kind == "workshop_transcript" and fields == {"kind", "transcriptJob"}:
                return self._asr_status(req["transcriptJob"])
            if kind == "workshop_start" and fields == {"kind", "name", "examples"}:
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                label = _valid_name(req["name"])
                examples = await asyncio.to_thread(_examples, req["examples"])
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                self._cancel, self._issue, self._preview_voice = False, "", ""
                self._phase, self._progress = "prepare_assets", 0
                self._job = asyncio.create_task(self._training(label, examples))
                return self._status()
            if kind == "workshop_cancel" and fields == {"kind"}:
                if self.busy():
                    self._cancel = True
                    if self._job_dir is not None:
                        (self._job_dir / "cancel").touch()
                return self._status()
            if kind == "workshop_apply" and fields == {"kind", "voice"}:
                if not await asyncio.to_thread(self.voice_config, req["voice"]):
                    return _problem("missing")
                return self._status()
        except ValueError as exc:
            code = str(exc)
            return _problem(code if code in {"invalid", "few_samples", "space", "integrity"} else "invalid")
        except OSError:
            return _problem("engine")
        return _problem("invalid")

    async def close(self):
        asr = [task for task, _ in self._asr_jobs.values() if not task.done()]
        if asr:
            for task in asr:
                task.cancel()
            await asyncio.gather(*asr, return_exceptions=True)
        self._asr_jobs.clear()
        if self.busy():
            self._cancel = True
            if self._job_dir is not None:
                (self._job_dir / "cancel").touch()
            try:
                await asyncio.wait_for(asyncio.shield(self._job), 5)
            except TimeoutError:
                self._job.cancel()
                await asyncio.gather(self._job, return_exceptions=True)
