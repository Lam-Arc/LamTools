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
import threading
import time
import unicodedata
from uuid import uuid4
from stat import S_ISREG, S_IFMT
import wave
from zipfile import ZipFile

import httpx

from . import studio_assets, voice_training_assets as assets
from . import trained_voice_assets as trained_assets
from .speech_download import USER_CANCEL_SPEECH_DOWNLOAD
from .private_s2 import Registry as PrivateS2Registry
from lamtools_voice import dictation_files, shared_base_adapter as shared, sunday_trained_voice as trained
from lamtools_voice.training_transcript import transcribe_audio


_ID = re.compile(r"user_[0-9a-f]{32}\Z")
_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".webm"}
_MAX_SAMPLE = 120_000_000
_VOICE_PART_LIMITS = {"manifest.json": 2048, shared.ADAPTER: shared.MAX_BYTES, shared.SPEAKER: 8192}
# Allow ordinary ZIP metadata and ancillary documents without accepting an
# arbitrarily large container for a three-file adapter.
_MAX_VOICE_ARCHIVE = sum(_VOICE_PART_LIMITS.values()) + 4 * 1024**2
_STT_ERRORS = {"missing", "integrity", "format", "too_long", "no_speech", "invalid", "unsupported", "engine", "timeout"}
_JOB_ERRORS = {"unsupported", "memory", "space", "runtime", "network", "integrity", "cancelled",
               "few_samples", "gpu", "audio", "codec", "base", "train", "speaker", "quality", "timeout", "format",
               "preview", "engine", "setup_required"}
_PHASES = {"prepare_assets", "prepare", "encode", "train", "export", "verify", "preview"}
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


def _result(model_dir, label, *, compact=False):
    file = shared.ADAPTER if compact else "talker.gguf"
    outputs = {name: model_dir / name for name in (file, shared.SPEAKER)}
    if compact:
        # A compact job must not publish even an accidental second full model.
        # This directory is still a private temporary workspace at this point.
        expected = {shared.ADAPTER, shared.SPEAKER, "training.json"}
        entries = list(model_dir.iterdir())
        if ({path.name for path in entries} != expected
                or any(not path.is_file() or path.is_symlink() or path.is_junction() for path in entries)):
            raise ValueError("quality")
        shared.read(outputs[file])
        shared.validate_speaker(outputs[shared.SPEAKER])
    else:
        with outputs[file].open("rb") as f:
            if f.read(4) != b"GGUF":
                raise ValueError("quality")
    if outputs["speaker.spk"].stat().st_size != 8192:
        raise ValueError("quality")
    scores = json.loads((model_dir / "training.json").read_bytes())
    for key in ("baseline_holdout_loss", "selected_holdout_loss"):
        if type(scores.get(key)) not in (float, int) or not math.isfinite(scores[key]):
            raise ValueError("quality")
    result = {"version": 2 if compact else 1, "label": label,
              "sha256": {k: _digest(v) for k, v in outputs.items()}}
    if compact:
        result["base_sha256"] = shared.BASE_SHA256
    (model_dir / "manifest.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")


def _manifest(directory, *, strict=False):
    try:
        raw = directory / "manifest.json"
        if raw.is_symlink() or raw.stat().st_size > 2048 or directory.is_symlink() or directory.is_junction():
            raise ValueError("integrity")
        data = json.loads(raw.read_bytes())
        version = data.get("version")
        if type(version) is not int or version not in (1, 2) or _valid_name(data["label"]) != data["label"]:
            raise ValueError("integrity")
        if version == 2 and data.get("base_sha256") != shared.BASE_SHA256:
            raise ValueError("integrity")
        file = shared.ADAPTER if version == 2 else "talker.gguf"
        if set(data["sha256"]) != {file, shared.SPEAKER} or any(
            not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v) for v in data["sha256"].values()
        ):
            raise ValueError("integrity")
        for name in data["sha256"]:
            asset = directory / name
            if asset.is_symlink():
                raise ValueError("integrity")
            asset.stat()  # Missing files have a different remedy from corrupt metadata.
            if not asset.is_file():
                raise ValueError("integrity")
        return data
    except FileNotFoundError:
        return None
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        if strict:
            raise ValueError("integrity") from None
        return None


def _read_external(path, limit, issue):
    try:
        path = _safe_dir(path)
        if not path.is_file():
            raise ValueError("import_files")
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
    except (ValueError, OSError) as exc:
        if str(exc) in {"import_files", "integrity"} or isinstance(exc, OSError):
            raise ValueError("import_files") from None
        raise
    if not data or len(data) > limit:
        raise ValueError(issue)
    return data


def _selected_voice_paths(selected):
    if not isinstance(selected, list) or not 1 <= len(selected) <= 3:
        raise ValueError("import_files")
    result = []
    for value in selected:
        if not isinstance(value, str) or not 0 < len(value) <= 4096 or "\0" in value:
            raise ValueError("import_files")
        path = Path(value)
        if not path.is_absolute() or path.drive.startswith("\\\\") or ":" in str(path)[len(path.drive):]:
            raise ValueError("import_files")
        try:
            result.append(_safe_dir(path))
        except ValueError:
            raise ValueError("import_files") from None
    return result


def _external_voice_manifest(raw):
    try:
        document = json.loads(raw)
        if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 2:
            raise ValueError("import_format")
        if document.get("base_sha256") != shared.BASE_SHA256:
            raise ValueError("import_base")
        digests = document.get("sha256")
        if (not isinstance(digests, dict) or set(digests) != {shared.ADAPTER, shared.SPEAKER}
                or any(not isinstance(v, str) or len(v) != 64
                       or any(c not in "0123456789abcdef" for c in v) for v in digests.values())):
            raise ValueError("import_format")
        return document, _valid_name(document.get("label"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError(str(exc) if str(exc) == "import_base" else "import_format") from None


def _zip_voice_parts(path):
    if not path.is_file():
        raise ValueError("import_files")
    try:
        with path.open("rb") as source:
            if os.fstat(source.fileno()).st_size > _MAX_VOICE_ARCHIVE:
                raise ValueError("import_size")
            with ZipFile(source) as archive:
                groups = {}
                for entry in archive.infolist():
                    if entry.is_dir():
                        continue
                    parts = entry.filename.split("/")
                    name = parts[-1].casefold()
                    if name not in _VOICE_PART_LIMITS:
                        continue
                    if (len(parts) > 2 or any(part in ("", ".", "..") or "\\" in part or ":" in part
                                              for part in parts)):
                        raise ValueError("import_archive")
                    group = groups.setdefault(tuple(parts[:-1]), {})
                    if name in group:
                        raise ValueError("import_archive")
                    group[name] = entry
                matches = [group for group in groups.values() if _VOICE_PART_LIMITS.keys() <= group.keys()]
                if len(matches) != 1:
                    raise ValueError("import_archive")
                result = {}
                # ZIP paths are never used as filesystem destinations. Read
                # only the expected files and bound decompression of each.
                for name, entry in matches[0].items():
                    limit = _VOICE_PART_LIMITS[name]
                    if entry.file_size > limit:
                        raise ValueError("import_size")
                    mode = entry.external_attr >> 16
                    if (not entry.file_size or entry.flag_bits & 1
                            or (S_IFMT(mode) and not S_ISREG(mode))):
                        raise ValueError("import_archive")
                    with archive.open(entry) as member:
                        raw = member.read(limit + 1)
                    if len(raw) != entry.file_size:
                        raise ValueError("import_archive")
                    result[name] = raw
                return result
    except ValueError as exc:
        if str(exc) in {"import_size", "import_archive"}:
            raise
        raise ValueError("import_archive") from None
    except Exception:
        # The ZIP decoder may reject corrupt members with a format-specific
        # exception (CRC, decompressor, unsupported compression, or I/O).
        raise ValueError("import_archive") from None


def _external_voice_files(selected):
    selected = _selected_voice_paths(selected)
    if len(selected) == 1:
        origin, = selected
        if origin.is_dir():
            selected = [origin / "manifest.json"]
        elif origin.suffix.casefold() == ".zip":
            data = _zip_voice_parts(origin)
            document, label = _external_voice_manifest(data.pop("manifest.json"))
            return data, document, label

    paths = {}
    for path in selected:
        suffix = path.suffix.lower()
        name = ("manifest.json" if path.name.lower() == "manifest.json" else
                shared.ADAPTER if suffix == ".lora" else shared.SPEAKER if suffix == ".spk" else "")
        if not name:
            raise ValueError("import_format")
        if name in paths:
            raise ValueError("import_files")
        paths[name] = path
    manifest = paths.pop("manifest.json", None)
    required = {shared.ADAPTER, shared.SPEAKER}
    document = None
    if manifest is not None:
        document, label = _external_voice_manifest(_read_external(manifest, _VOICE_PART_LIMITS["manifest.json"], "import_format"))
        if not paths:
            paths = {name: manifest.parent / name for name in required}
    else:
        adapter = paths.get(shared.ADAPTER)
        label = (adapter.parent.name if adapter and adapter.name.lower() == shared.ADAPTER else
                 (adapter.stem if adapter else ""))[:48]
        try:
            label = _valid_name(label)
        except ValueError:
            label = "导入音色"
    if set(paths) != required:
        raise ValueError("import_files")
    files = {name: _read_external(path, _VOICE_PART_LIMITS[name],
                                  "import_speaker" if name == shared.SPEAKER else "import_format")
             for name, path in paths.items()}
    return files, document, label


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
        self._voice_import_lock = threading.Lock()
        self._asr_lock = asyncio.Lock()
        self._ffmpeg_lock = asyncio.Lock()
        self._setup_task = False
        self._setup_probe: asyncio.Task | None = None
        self._setup_phase = ""
        self._setup_done = 0
        self._setup_total = 0
        self._setup_issue = ""
        self._setup_verified = False
        self._asr_jobs: dict[str, tuple[asyncio.Task, float]] = {}
        self._runtime = None
        self._private_s2 = PrivateS2Registry(self.root, _valid_name)
        self._pins: OrderedDict[Path, tuple] = OrderedDict()

    def busy(self):
        return self._job is not None and not self._job.done()

    def preparing(self):
        return self._setup_task and self.busy()

    def training_busy(self):
        return self.busy() and not self._setup_task

    def _catalog(self):
        _safe_dir(self.voices)
        rows = {}
        if self.voices.is_dir():
            for item in self.voices.iterdir():
                if not _ID.fullmatch(item.name) or not (row := _manifest(item)):
                    continue
                rows[item.name] = {"id": item.name, "label": row["label"],
                                   **({"sharedPlayback": True} if row["version"] == 2 else {})}
        if private := self._private_s2.entry():
            rows[private["id"]] = private
        return sorted(rows.values(), key=lambda x: (x["label"].casefold(), x["id"]))

    def _voice_status(self):
        packet = {"busy": self.busy(), "phase": self._phase, "progress": self._progress,
                  "issue": self._issue, "voices": self._catalog()}
        if self._preview_voice:
            packet["previewVoice"] = self._preview_voice
        return packet

    def _status(self):
        return {**self._voice_status(), "setup": self._setup_status()}

    async def _poll_setup(self):
        # Voice and download views can ask concurrently. Never restart a cold
        # asset scan just because the desktop is polling for its result.
        if self.preparing():
            return {"setup": self._setup_status()}
        probe = self._setup_probe
        if probe is None:
            probe = self._setup_probe = asyncio.create_task(asyncio.to_thread(self._setup_status))
        done, _ = await asyncio.wait([probe], timeout=.12)
        if self.preparing():
            return {"setup": self._setup_status()}
        if not done:
            return {"checking": True}
        if self._setup_probe is probe:
            self._setup_probe = None
        if probe.cancelled():
            return {"setup": {"state": "unknown", "knownBytes": 0, "additional": True}}
        return {"setup": probe.result()}

    def _setup_status(self):
        # Status must stay responsive while native libraries/model archives are
        # being verified or extracted. Do not re-hash them to paint a progress row.
        if self.preparing():
            return {"state": "preparing", "knownBytes": 0, "additional": True,
                    "phase": self._setup_phase, "currentBytes": self._setup_done,
                    "currentTotal": self._setup_total}
        try:
            spec = self._workshop_release()
            if spec is None:
                status = {"state": "failed", "knownBytes": 0, "additional": False,
                          "issue": "unsupported", "playbackReady": False, "playbackBytes": 0}
            else:
                status = assets.setup_status(_safe_dir(self.assets), dev_ready=self._setup_verified)
                ready, remaining = trained_assets.runtime_status(self._trained_store, spec)
                status.update(playbackReady=ready, playbackBytes=remaining)
                status["knownBytes"] += trained_assets.runtime_remaining(self._trained_store, spec, remaining)
                if not ready and status["state"] == "ready":
                    status["state"] = "missing"
        except (ValueError, OSError):
            status = {"state": "unknown", "knownBytes": 0, "additional": True}
        if self._setup_issue:
            status.update(state="failed", issue=self._setup_issue, failedPhase=self._setup_phase)
        return status

    def _workshop_release(self):
        spec, _device = trained_assets.compatible_release()
        return spec

    def _setup_report(self, phase, count, total):
        self._setup_phase = phase
        self._setup_done, self._setup_total = count, total

    async def _prepare_assets(self, paths=None, copy_temporary=False):
        try:
            root = _safe_dir(self.assets)
            if paths is not None:
                for path in paths:
                    job = asyncio.create_task(asyncio.to_thread(
                        assets.cache_import, root, path, self._setup_report, lambda: self._cancel,
                        copy_temporary=copy_temporary))
                    try:
                        await asyncio.shield(job)
                    except asyncio.CancelledError:
                        self._cancel = True
                        await asyncio.gather(job, return_exceptions=True)
                        raise
                return
            spec = await asyncio.to_thread(self._workshop_release)
            if spec is None:
                raise ValueError("unsupported")
            runtime = await assets.prepare(root, lambda *_: None,
                    lambda: self._cancel, transfer=self._setup_report,
                    ffmpeg_lock=self._ffmpeg_lock)
            # A source-build QA runtime can be outside the managed directory.
            self._setup_verified = not runtime.get("embedded", False)
            if self._cancel:
                raise InterruptedError
            self._setup_report("runtime", 0, 0)
            await trained_assets.install(
                self._trained_store, spec, lambda phase, _: self._setup_report(phase, 0, 0)
                if phase in {"verify", "extract"} else None,
                transfer=lambda count, total: self._setup_report("runtime", count, total),
            )
        except (InterruptedError, asyncio.CancelledError):
            self._setup_issue = "cancelled"
        except (httpx.HTTPError, TimeoutError):
            self._setup_issue = "network"
        except ValueError as exc:
            self._setup_issue = str(exc) if str(exc) in _JOB_ERRORS | {"invalid", "unrecognized_asset", "temporary_asset"} else "engine"
        except Exception:
            self._setup_issue = "engine"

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
            if await asyncio.to_thread(self._workshop_release) is None:
                raise ValueError("unsupported")
            # Free VRAM varies across the job. Let the CUDA worker try and
            # report a recoverable OOM; playback's floor is checked separately.
            # Conservatively budget training scratch and normalized input, not an output GGUF.
            if shutil.disk_usage(self.root).free < 3_700_000_000:
                raise ValueError("space")
            playback = await asyncio.to_thread(self._shared_playback)
            if playback is None:
                raise ValueError("setup_required")
            with tempfile.TemporaryDirectory(prefix="training-", dir=self.root) as work:
                self._job_dir = job_dir = Path(work)
                runtime = await assets.prepare(self.assets, self._report, lambda: self._cancel,
                                               ffmpeg_lock=self._ffmpeg_lock, download=False)
                if self._cancel:
                    raise InterruptedError
                self._runtime = runtime
                manifest = job_dir / "request.json"
                manifest.write_text(json.dumps({**runtime, "examples": examples, "shared_base": True},
                                               ensure_ascii=False), encoding="utf8")
                await self._worker(runtime, manifest)
                if self._cancel:
                    raise InterruptedError
                model_dir = job_dir / "trained"
                self._report("verify", 96)
                verification = asyncio.create_task(asyncio.to_thread(_result, model_dir, label, compact=True))
                try:
                    await asyncio.shield(verification)
                except asyncio.CancelledError:
                    # Close may interrupt while the thread is writing the manifest.
                    await asyncio.gather(verification, return_exceptions=True)
                    raise
                if self._cancel:
                    raise InterruptedError
                self._report("preview", 98)
                await self._preview(model_dir, job_dir)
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
                if self._issue in {"integrity", "setup_required"}:
                    self._setup_issue = self._issue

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

    def _trained_models(self):
        return assets.model_path(self.assets, assets.BASE), assets.model_path(self.assets, studio_assets.CODEC)

    @property
    def _trained_store(self):
        return self.models_root / "reading" / "sunday-cuda"

    def trained_status(self, voice_id=trained.VOICE_ID):
        return self.trained_catalog((voice_id,))[voice_id]

    def shared_playback_status(self):
        """The shared runtime/weights are independent of any preset or training kit."""
        status = {"available": False, "ready": False, "defaultEligible": False, "bytes": 0,
                  "runtimeBytes": 0, "modelBytes": 0, "runtimeReady": False, "baseReady": False,
                  "codecReady": False, "missing": []}
        try:
            status["voiceIds"] = [row["id"] for row in self._catalog() if row.get("sharedPlayback")]
        except (OSError, ValueError):
            status["voiceIds"] = []
        try:
            spec, info = trained_assets.compatible_release()
            if spec is None:
                return {**status, "issue": "unsupported"}
            native_ready, runtime_bytes = trained_assets.runtime_status(self._trained_store, spec)
            base, codec = self._trained_models()
            model_bytes = sum(assets.pinned_remaining(self.assets, item.digest, item.size)
                              for item, cached in ((assets.BASE, base), (studio_assets.CODEC, codec))
                              if cached is None)
            runtime_bytes = trained_assets.runtime_remaining(self._trained_store, spec, runtime_bytes)
        except (OSError, ValueError):
            return {**status, "issue": "integrity"}
        missing = [key for key, ready in (("runtime", native_ready), ("base", base), ("codec", codec)) if not ready]
        ready = not missing
        default_eligible = ready and info.get("vramFreeMiB", 0) >= trained.MIN_FREE_GPU_MIB
        return {**status, "available": True, "ready": ready, "defaultEligible": default_eligible,
                "bytes": runtime_bytes + model_bytes, "runtimeBytes": runtime_bytes, "modelBytes": model_bytes,
                "runtimeReady": native_ready, "baseReady": base is not None, "codecReady": codec is not None,
                "missing": missing}

    def trained_catalog(self, voice_ids=trained.VOICE_IDS, *, playback=None):
        unavailable = {"available": False, "ready": False, "default": False, "bytes": 0,
                       "runtimeBytes": 0, "modelBytes": 0, "runtimeReady": False}
        catalog = {voice_id: dict(unavailable) for voice_id in voice_ids}
        playback = self.shared_playback_status() if playback is None else playback
        if not playback["available"]:
            return catalog
        for voice_id in voice_ids:
            try:
                trained.artifacts(voice_id)
            except (OSError, ValueError):
                continue
            catalog[voice_id] = {**{key: playback[key] for key in unavailable if key != "default"},
                                 "default": voice_id == trained.VOICE_ID and trained.DEFAULT_APPROVED
                                 and playback["defaultEligible"]}
        return catalog

    async def install_trained(self, progress, voice_id=trained.VOICE_ID, *, transfer=None):
        await asyncio.to_thread(trained.artifacts, voice_id)
        await self.install_shared_playback(progress, transfer=transfer)

    async def install_shared_playback(self, progress, *, transfer=None):
        # The same playback-only installer serves presets and imported adapters.
        spec, _ = await asyncio.to_thread(trained_assets.compatible_release)
        if spec is None:
            raise ValueError("unsupported")
        target = _safe_dir(self.assets)
        target.mkdir(parents=True, exist_ok=True)
        _, runtime_bytes = await asyncio.to_thread(trained_assets.runtime_status, self._trained_store, spec)
        base, codec = await asyncio.to_thread(self._trained_models)
        model_bytes = (assets.BASE.size if base is None else 0) + (studio_assets.CODEC.size if codec is None else 0)
        # Keep one contiguous percentage when install has both native and model transfers.
        border = int(100 * runtime_bytes / max(1, runtime_bytes + model_bytes))
        if transfer:
            transfer(0, runtime_bytes + model_bytes)
        native_transfer = {"transfer": lambda n, _: transfer(n, runtime_bytes + model_bytes)} if transfer and runtime_bytes else {}
        await trained_assets.install(self._trained_store, spec, lambda phase, n: progress(phase, border * n // 100),
                                     **native_transfer)
        weight_transfer = {"transfer": lambda n, size: transfer(runtime_bytes + n, runtime_bytes + size)} if transfer else {}
        await assets.acquire_playback_weights(target, lambda phase, n: progress(phase, border + (100 - border) * n // 100),
                                              **weight_transfer)

    def trained_voice_config(self, voice_id=trained.VOICE_ID):
        try:
            spec, _ = trained_assets.compatible_release()
            if spec is None:
                return None
            binary = trained_assets.ready_binary(self._trained_store, spec)
            base, codec = self._trained_models()
            return trained.voice_config(binary, base, codec, studio_assets.CODEC, assets.BASE.size, voice_id)
        except (OSError, ValueError):
            return None

    def _shared_playback(self):
        """Resolve the same sealed GPU runtime as built-in trained voices."""
        spec, device = trained_assets.compatible_release()
        if spec is None:
            return None
        binary = trained_assets.ready_binary(self._trained_store, spec)
        if binary is None:
            return None
        base, codec = self._trained_models()
        if base is None or codec is None:
            return None
        return {
            "binary": binary,
            "model": shared.verified(base, shared.BASE_SHA256, assets.BASE.size),
            "codec": shared.verified(codec, studio_assets.CODEC.digest, studio_assets.CODEC.size),
            "device": "CUDA0",
            "free_mib": device.get("vramFreeMiB", 0),
        }

    async def _preview(self, model_dir, job_dir):
        # The training subprocess has exited before this fresh GPU admission.
        playback = await asyncio.to_thread(self._shared_playback)
        if playback is None:
            raise ValueError("setup_required")
        if playback["free_mib"] < trained.MIN_FREE_GPU_MIB:
            raise ValueError("memory")
        if self._cancel:
            raise InterruptedError
        output = job_dir / "preview.wav"
        binary, model, codec = (playback[k] for k in ("binary", "model", "codec"))
        env = _subprocess_env(cuda=True)
        env.pop("PATH", None)
        env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
        cmd = [str(binary), "--model", str(model), "--codec", str(codec),
               "--adapter", str(model_dir / shared.ADAPTER), "--ref-spk", str(model_dir / shared.SPEAKER),
               "--lang", "chinese", "--seed", "42", "--max-new", "180", "-o", str(output)]
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            *cmd, cwd=str(binary.parent), env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)))
        proc = None
        try:
            proc = await asyncio.shield(spawn)
            await asyncio.wait_for(proc.communicate("早上好！今天天气不错，一起出去走走吧。".encode()), 240)
            if self._cancel:
                raise InterruptedError
            if proc.returncode or not await asyncio.to_thread(_pcm_nonempty, output):
                raise ValueError("preview")
        except (OSError, wave.Error, TimeoutError):
            raise ValueError("preview") from None
        finally:
            if proc is None:
                # A cancel can land while Windows is creating the child.
                created, = await asyncio.gather(spawn, return_exceptions=True)
                if not isinstance(created, BaseException):
                    proc = created
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()

    def _shared_voice_files(self, folder, record):
        adapter, speaker = folder / shared.ADAPTER, folder / shared.SPEAKER
        key = tuple(record["sha256"][p.name] for p in (adapter, speaker))
        for path, digest in zip((adapter, speaker), key):
            file, stat = shared._metadata(path)
            shared.verified(file, digest, stat.st_size)
        shared.read(adapter)
        shared.validate_speaker(speaker)
        return adapter, speaker, key

    def voice_playback_issue(self, voice):
        """Explain a failed custom-voice resolution without fetching any assets."""
        if not isinstance(voice, str) or not _ID.fullmatch(voice):
            return "missing"
        if (private := self._private_s2.entry()) and private["id"] == voice:
            return "runtime"
        try:
            folder = _safe_dir(self.voices / voice)
            record = _manifest(folder, strict=True)
            if record is None:
                return "missing"
            if record["version"] != 2:
                return "runtime"
            self._shared_voice_files(folder, record)
            if trained_assets.compatible_release()[0] is None:
                return "unsupported"
            return "playback_setup_required"
        except FileNotFoundError:
            return "missing"
        except (OSError, ValueError):
            return "integrity"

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
        if record["version"] == 2:
            try:
                folder = _safe_dir(folder)
                adapter, speaker, key = self._shared_voice_files(folder, record)
                resolved = self._shared_playback()
                if resolved is None:
                    return None
                # Only the native talker can tell whether a cold GPU worker is
                # needed. A warm shared worker already owns its allocation.
                resolved.pop("free_mib")
                return {**resolved, "backend": "shared-base-v1", "adapter": adapter,
                        "speaker": speaker, "config_key": key}
            except (OSError, ValueError):
                return None
        runtime = self._runtime
        if runtime is None:
            try:
                runtime = assets._dev()
                if runtime is None:
                    native = _safe_dir(self.assets / "native")
                    codec = assets.model_path(self.assets, studio_assets.CODEC)
                    if not studio_assets.trusted_runtime(native, assets.TRAIN_CLI, quick=True) or codec is None:
                        return None
                    runtime = {"qwen_tts": str(native / "qwen-tts.exe"), "codec": str(codec)}
            except (OSError, ValueError):
                return None
        if runtime.get("embedded", False):
            # A registered codec can be moved or replaced after training.
            codec = assets.model_path(self.assets, studio_assets.CODEC)
            if codec is None:
                return None
            runtime = {**runtime, "codec": str(codec)}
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
                # Speech setup is explicit. Never download the recognition module
                # as a side effect of importing a workshop recording.
                if not await asyncio.to_thread(dictation_files.ready, self.models_root / "dictation", "mixed", quick=True):
                    return _problem("speech_setup_required")
                _safe_dir(self.root).mkdir(parents=True, exist_ok=True)
                if path.suffix.lower() == ".wav":
                    try:
                        return await self._recognize(path)
                    except ValueError as exc:
                        if str(exc) != "format":
                            raise
                async with self._ffmpeg_lock:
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

    def _import_external_voice(self, paths):
        """Publish only a verified, copied adapter pair into the normal catalog."""
        sources, external, label = _external_voice_files(paths)
        try:
            with self._voice_import_lock:
                _safe_dir(self.voices).mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix=".import-voice-", dir=self.voices) as temp:
                    staged = Path(temp) / "voice"
                    staged.mkdir()
                    for name, raw in sources.items():
                        (staged / name).write_bytes(raw)
                    with (staged / shared.ADAPTER).open("rb") as handle:
                        header = handle.read(shared.HEADER.size)
                    if len(header) != shared.HEADER.size or not header.startswith(shared.MAGIC):
                        raise ValueError("import_format")
                    if shared.HEADER.unpack(header)[1] != bytes.fromhex(shared.BASE_SHA256):
                        raise ValueError("import_base")
                    try:
                        shared.read(staged / shared.ADAPTER, require_native_shape=True)
                    except ValueError:
                        raise ValueError("import_format") from None
                    try:
                        shared.validate_speaker(staged / shared.SPEAKER)
                    except ValueError:
                        raise ValueError("import_speaker") from None
                    checksums = {name: _digest(staged / name) for name in sources}
                    if external is not None and external["sha256"] != checksums:
                        raise ValueError("import_integrity")
                    for item in self.voices.iterdir():
                        if not _ID.fullmatch(item.name):
                            continue
                        record = _manifest(item)
                        if record and record["version"] == 2 and record["sha256"] == checksums:
                            # Do not reuse a record whose bytes no longer match its manifest.
                            try:
                                if all(_digest(_safe_dir(item / name)) == digest for name, digest in checksums.items()):
                                    return item.name, record["label"], True
                            except (ValueError, OSError):
                                continue
                    data = {"version": 2, "label": label, "base_sha256": shared.BASE_SHA256, "sha256": checksums}
                    (staged / "manifest.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    voice_id = f"user_{uuid4().hex}"
                    staged.rename(self.voices / voice_id)
                    return voice_id, label, False
        except ValueError as exc:
            if str(exc) == "integrity":
                raise ValueError("import_storage") from None
            raise

    async def action(self, req):
        kind = req.get("kind")
        fields = set(req)
        try:
            if kind == "workshop_import_voice" and fields == {"kind", "paths"}:
                try:
                    voice_id, label, existing = await asyncio.to_thread(self._import_external_voice, req["paths"])
                except ValueError as exc:
                    return {"busy": self.busy(), "issue": str(exc)}
                except OSError:
                    return {"busy": self.busy(), "issue": "import_storage"}
                return {"busy": self.busy(), "importedVoice": voice_id, "importedLabel": label, "existing": existing,
                        "voices": await asyncio.to_thread(self._catalog)}
            if kind == "workshop_download_status" and fields == {"kind"}:
                status = await self._poll_setup()
                return {**status, "busy": self.busy()}
            if kind == "workshop_voices" and fields == {"kind"}:
                return await asyncio.to_thread(self._voice_status)
            if kind == "workshop_status" and fields == {"kind"}:
                catalog, status = await asyncio.gather(
                    asyncio.to_thread(self._voice_status), self._poll_setup())
                return {**catalog, **status}
            if kind == "workshop_transcribe" and fields == {"kind", "path"}:
                if not isinstance(req["path"], str) or len(req["path"]) > 4096:
                    return _problem("invalid")
                return self._asr_submit(req["path"])
            if kind == "workshop_transcript" and fields == {"kind", "transcriptJob"}:
                return self._asr_status(req["transcriptJob"])
            if (kind in {"workshop_prepare", "workshop_download_prepare"} and fields == {"kind"}
                    or kind == "workshop_import_assets" and fields == {"kind", "paths", "copyTemporary"}):
                paths = req.get("paths")
                copy_temporary = req.get("copyTemporary", False)
                if kind == "workshop_import_assets" and (
                    type(copy_temporary) is not bool or not isinstance(paths, list) or not 1 <= len(paths) <= 4
                    or any(not isinstance(p, str) or not 0 < len(p) <= 4096 or "\0" in p for p in paths)
                ):
                    return _problem("invalid")
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                if sys.platform != "win32":
                    return _problem("unsupported")
                self._cancel, self._setup_issue = False, ""
                self._setup_phase, self._setup_done, self._setup_total = "", 0, 0
                self._setup_task = True
                self._phase, self._progress, self._issue = "", 0, ""
                self._job = asyncio.create_task(self._prepare_assets(paths, copy_temporary))
                if kind == "workshop_download_prepare":
                    setup = await asyncio.to_thread(self._setup_status)
                    return {"setup": setup, "busy": self.busy()}
                return await asyncio.to_thread(self._status)
            if kind == "workshop_start" and fields == {"kind", "name", "examples"}:
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                label = _valid_name(req["name"])
                examples = await asyncio.to_thread(_examples, req["examples"])
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                status = await asyncio.to_thread(self._setup_status)
                if self.busy():
                    return {"busy": True, "issue": "busy"}
                if status["state"] != "ready":
                    return _problem("unsupported" if status.get("issue") == "unsupported" else "setup_required")
                self._setup_task = False
                self._cancel, self._issue, self._preview_voice = False, "", ""
                self._phase, self._progress = "prepare_assets", 0
                self._job = asyncio.create_task(self._training(label, examples))
                return await asyncio.to_thread(self._status)
            if kind in {"workshop_cancel", "workshop_cancel_prepare"} and fields == {"kind"}:
                if self.busy() and (kind == "workshop_cancel" or self.preparing()):
                    self._cancel = True
                    if self._setup_task and self._setup_phase == "runtime":
                        self._job.cancel(USER_CANCEL_SPEECH_DOWNLOAD)
                    elif self._phase == "preview":
                        self._job.cancel()
                    elif self._job_dir is not None:
                        (self._job_dir / "cancel").touch()
                if kind == "workshop_cancel_prepare":
                    setup = await asyncio.to_thread(self._setup_status)
                    return {"setup": setup, "busy": self.busy()}
                return await asyncio.to_thread(self._status)
            if kind == "workshop_apply" and fields == {"kind", "voice"}:
                if not await asyncio.to_thread(self.voice_config, req["voice"]):
                    return _problem("missing")
                # This action succeeded even if an unrelated earlier training failed.
                # Keep that failure in workshop_status, not in the apply receipt.
                return {**await asyncio.to_thread(self._status), "issue": ""}
        except ValueError as exc:
            code = str(exc)
            return _problem(code if code in {"invalid", "few_samples", "space", "integrity"} else "invalid")
        except OSError:
            return _problem("engine")
        return _problem("invalid")

    async def close(self):
        probe, self._setup_probe = self._setup_probe, None
        if probe is not None:
            probe.cancel()
            await asyncio.gather(probe, return_exceptions=True)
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
