"""The recognizer runs in a short-lived child, never in the agent's Python process."""
# user:“本地轻量语音识别功能”+(保留本句识别状态，不落盘录音，不占用推理显卡，空闲后完整释放内存)。
from __future__ import annotations

import array
import importlib.util
import json
from multiprocessing.connection import Connection
import os
from pathlib import Path
import re
import struct
import sys
from threading import Lock

from . import dictation_files as assets
from .conversation_speech import ConversationSpeech


IDLE_SECONDS = 30
CONSTRAINED_WARM_SECONDS = 5
_GIB = 1 << 30
MAX_FRAME = 65_536
BEGIN = b"B"
END = b"E"
AUDIO = b"A"


def _physical_memory() -> tuple[int, int] | None:
    """Windows' physical capacity and currently available RAM, in bytes."""
    if sys.platform != "win32":
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        # MEMORYSTATUSEX: two DWORDs followed by seven DWORDLONGs.
        _fields_ = [
            ("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
            ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
            ("total_page_file", ctypes.c_uint64), ("available_page_file", ctypes.c_uint64),
            ("total_virtual", ctypes.c_uint64), ("available_virtual", ctypes.c_uint64),
            ("extended_virtual", ctypes.c_uint64),
        ]

    try:
        read = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        read.argtypes = [ctypes.POINTER(MemoryStatus)]
        read.restype = ctypes.c_int
        status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
        if read(ctypes.byref(status)) and status.total > 0:
            return status.total, status.available
    except (AttributeError, OSError):
        pass
    return None


def finished_idle_seconds() -> int:
    memory = _physical_memory()
    if memory is not None and (memory[0] <= 8 * _GIB or memory[1] < _GIB):
        return CONSTRAINED_WARM_SECONDS
    return IDLE_SECONDS


def clean(text: str) -> str:
    text = re.sub(r"(?:<unk>|^unk>)", " ", text).strip()
    return re.sub(r"(?<=[，。！？；：、]) +(?=[\u3400-\u9fff])", "", text)


def join_segments(first: str, second: str) -> str:
    if not first or not second:
        return first or second
    if second[0] in "，。？！、；：,.?!;:":
        separator = ""
    elif first[-1] in "，。？！、；：":
        separator = ""
    elif first[-1].isascii() or second[0].isascii():
        separator = " "
    else:
        separator = "，"
    return first + separator + second


# user:“需要它时随时接得上”+(在进程内保留同一个原生模块，避免类型被回收或重复注册)
_runtime_api = None
_runtime_lock = Lock()


# user:“准确识别目标对象语音”+(离线注册与实时听写共用经过校验的本地运行库)
def verified_runtime(root: Path, pack: str):
    if not assets.ready(root, pack):
        raise ValueError("integrity")
    # All model packs pin the same native binaries. Check the requested
    # assets on every call, but initialize their type registry only once.
    global _runtime_api
    with _runtime_lock:
        if _runtime_api is None:
            _runtime_api = _load_native_api(root, pack)
        return _runtime_api


def _load_native_api(root: Path, pack: str):
    runtime, lib = assets.components(root, pack)[1]
    # Load only the pinned .pyd and its bundled ONNX runtime. Never add a
    # download directory to sys.path or import a downloaded Python package.
    extension = lib / runtime.members[0].filename
    with os.add_dll_directory(str(lib.resolve())):
        spec = importlib.util.spec_from_file_location("_sherpa_onnx", extension)
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
    return api


def recognizer(root: Path, pack: str, *, turns: bool = False, endpoint: bool = False):
    turn_model = assets.turn_model(root) if turns else None
    if turns and turn_model is None:
        raise ValueError("integrity")
    api = verified_runtime(root, pack)
    model = root / pack
    if pack == "zh":
        network = {"zipformer2_ctc": api.OnlineZipformer2CtcModelConfig(model=str(model / "model.int8.onnx"))}
    else:
        network = {"transducer": api.OnlineTransducerModelConfig(
            encoder=str(model / "encoder.int8.onnx"), decoder=str(model / "decoder.onnx"),
            joiner=str(model / "joiner.int8.onnx"))}
    config = api.OnlineRecognizerConfig(
        feat_config=api.FeatureExtractorConfig(),
        # This exact transducer is Zipformer2. Letting sherpa auto-detect it
        # would construct the full encoder once to inspect it and again to run.
        model_config=api.OnlineModelConfig(
            tokens=str(model / "tokens.txt"), num_threads=2,
            model_type="zipformer2" if pack == "mixed" else "",
            provider_config=api.ProviderConfig(provider="cpu"), **network,
        ),
        endpoint_config=api.EndpointConfig(rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=.48 if endpoint else 1.0,
                                           rule3_min_utterance_length=float("inf") if endpoint else 45),
        # A continuous speaker may talk through the 45 s decoder cap. In
        # conversational mode only sustained silence may finish a turn.
        enable_endpoint=endpoint or not turns, decoding_method="greedy_search",
    )
    engine = api.OnlineRecognizer(config)
    if not turns:
        return engine
    acoustic = api.VadModelConfig(silero_vad=api.SileroVadModelConfig(
        model=str(turn_model),
        threshold=0.5, min_speech_duration=0.032, min_silence_duration=0.064,
        window_size=512, max_speech_duration=300,
    ), num_threads=1, provider="cpu")
    vad = api.VadModel.create(acoustic)
    if endpoint:
        # user:“准确识别目标对象语音”+(个人参数与程序分离，不可用时仍能听写且不冒认身份)
        tracker = None
        if os.environ.get("LOCALAPPDATA"):
            profile = Path(os.environ["LOCALAPPDATA"]) / "Sunday" / "hearing-profile-v1"
            if profile.is_dir():
                try:
                    from .hearing_tracker import Tracker
                    tracker = Tracker(api, profile)
                except (ImportError, OSError, RuntimeError, ValueError, KeyError):
                    tracker = None
        # user:“不需要选择环境”+(仅在本地已准备模型且有声纹时自动补听，普通听写不变)
        if tracker is not None and pack == "mixed":
            from .hearing_review import load
            tracker.review_decoder = load(api, root)
        return engine, vad, tracker
    return engine, vad


def run(pipe: Connection, root: Path, pack: str, turns: bool = False, native_boundaries: bool | str = False,
        *, warm_idle_seconds: int = IDLE_SECONDS):
    """A single active stream. The IPC protocol is raw bytes, not unpickled audio."""
    try:
        from .hearing import SOURCE
        native = recognizer(root, pack, turns=turns, endpoint=native_boundaries == SOURCE)
        if turns:
            _run_turns(pipe, native, native_boundaries=native_boundaries, warm_idle_seconds=warm_idle_seconds)
            return
        engine = native
        timeout = IDLE_SECONDS
        while pipe.poll(timeout):
            packet = pipe.recv_bytes(MAX_FRAME + 5)
            if packet == BEGIN:
                timeout = IDLE_SECONDS
                stream = engine.create_stream()
                committed = ""
                rate = 16000
                pipe.send_bytes(b"+")
                continue
            if packet == END:
                stream.accept_waveform(rate, [0.0] * rate)  # flush trailing syllables
                stream.input_finished()
            elif packet.startswith(AUDIO):
                rate = struct.unpack_from("<I", packet, 1)[0]
                samples = array.array("h", packet[5:])
                stream.accept_waveform(rate, [v / 32768 for v in samples])
                del samples, packet
                packet = AUDIO
            else:
                return
            while engine.is_ready(stream):
                engine.decode_stream(stream)
            preview = join_segments(committed, clean(engine.get_result(stream).text))
            if packet == END:
                stream = None
                committed = ""
                timeout = warm_idle_seconds
            elif engine.is_endpoint(stream):
                committed = preview
                engine.reset(stream)
            pipe.send_bytes(b"+" + preview.encode("utf-8"))
            del preview
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        try:
            pipe.send_bytes(b"!integrity" if str(exc) == "integrity" else b"!engine")
        except OSError:
            pass
    finally:
        pipe.close()


def _run_turns(pipe: Connection, native, *, native_boundaries: bool | str = False,
               warm_idle_seconds: int = IDLE_SECONDS):
    from .hearing import Hearing, SOURCE
    engine, vad, *personal = native
    session = None
    timeout = IDLE_SECONDS
    while pipe.poll(timeout):
        packet = pipe.recv_bytes(MAX_FRAME + 5)
        if packet == BEGIN:
            timeout = IDLE_SECONDS
            vad.reset()
            if native_boundaries == SOURCE:
                session = Hearing(engine, vad, personal[0])
            else:
                session = ConversationSpeech(engine, vad, clean, native_boundaries=native_boundaries)
            result = {"text": "", "turn_done": "", "speaking": False, "speech_events": []}
        elif session is not None and packet == END:
            result = session.finish_session()
            session = None
            timeout = warm_idle_seconds
        elif session is not None and packet.startswith(AUDIO):
            rate = struct.unpack_from("<I", packet, 1)[0]
            samples = array.array("h", packet[5:])
            result = session.feed([v / 32768 for v in samples], rate)
        else:
            return
        pipe.send_bytes(b"J" + json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
