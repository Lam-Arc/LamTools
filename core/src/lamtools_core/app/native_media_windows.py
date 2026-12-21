"""Windows Media Foundation producer behind the explicit native media candidate."""
from __future__ import annotations

import ctypes as C
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sys
import time

from .native_media_lease import DisplaySelection, EncodedPicture, MAX_FRAME_BYTES, NativeClipboard, NativeMediaHost, VIDEO_FPS_OPTIONS
from .native_media_stage_trace import HostFrameTrace, host_us
from .native_media_dxgi import DxgiTexture, SurfaceFramePending

_CODEC_NAME = "sunday_wmf_codec.dll"
_CALLBACK = C.CFUNCTYPE(None, C.POINTER(C.c_uint8), C.c_size_t, C.c_uint64, C.c_bool, C.c_void_p)
# Per-pixel target factors, not observations of network throughput. Independent
# of the Windows desktop mode; adjustable explicitly within the validated range.
_BITS_PER_PIXEL = {"data": 0.075, "balanced": 0.085, "detail": 0.10}
_FRAME_BOUNDS = {"data": (1280, 720), "balanced": (1920, 1080)}
_MAX_BITRATE = 16_000_000
_MAX_PIXELS = 3840 * 2160
_MAX_TRUST_BYTES = 1024 * 1024


def _dev_pair_stamp() -> str:
    # user:“先通了再说”+(开发启动器可为这次联调明确指定一个配对；打包版、其他后端和普通启动不适用)。
    stamp = os.environ.pop("SUNDAY_DEV_REMOTE_PAIR_STAMP", "")
    if (getattr(sys, "frozen", False) or not os.environ.get("LAMTOOLS_DEV_BACKEND_PORT")
            or os.environ.get("SUNDAY_REMOTE_BACKEND") != "crossdesk-original"):
        return ""
    return stamp


def _capability_reader(trust_file: Path, *, clipboard: bool = False, dev_pair_stamp: str = ""):
    """Read the existing Rust trust record; never emit/log/save its contents."""
    try:
        # A revoke followed by restoring the original bytes must not restore a DEV grant.
        generation = trust_file.stat().st_mtime_ns if dev_pair_stamp and not clipboard else None
    except OSError:
        generation = None

    def allowed(peer: str) -> bool:
        try:
            with trust_file.open("rb") as stream:
                raw = stream.read(_MAX_TRUST_BYTES + 1)
                same_launch = generation is not None and os.fstat(stream.fileno()).st_mtime_ns == generation
            if len(raw) > _MAX_TRUST_BYTES:
                return False
            state = json.loads(raw)
            devices, revoked = state["devices"], state["revoked"]
            if not isinstance(devices, list) or not isinstance(revoked, list):
                return False
            if any(not isinstance(row, dict) or not isinstance(row.get("id"), str)
                   for row in (*devices, *revoked)):
                return False
            matches = [row for row in devices if row["id"] == peer]
            if len(matches) != 1 or any(row["id"] == peer for row in revoked):
                return False
            if matches[0].get("remote_control") is True:
                return not clipboard or matches[0].get("remote_clipboard") is True
            # Local DEV consent binds the authenticated peer to this exact pairing file.
            # Never extend it to clipboard, other peers, a re-pair, or another launch.
            return (same_launch and matches[0].get("remote_control") is False
                    and hashlib.sha256(peer.encode("ascii") + b"\0" + raw).hexdigest() == dev_pair_stamp)
        except (OSError, ValueError, UnicodeError, KeyError, TypeError, RecursionError):
            return False
    return allowed


def _plan(width: int, height: int, selection: DisplaySelection) -> dict:
    if min(width, height) < 16:
        raise ValueError("屏幕尺寸太小，无法编码")
    out_w, out_h = width, height
    max_size = _FRAME_BOUNDS.get(selection.preset)
    if max_size is None:
        if max(width, height) > 3840 or width * height > _MAX_PIXELS or width % 2 or height % 2:
            raise ValueError("当前尺寸无法传原画，请选择清晰或流畅")
    else:
        max_w, max_h = max_size if width >= height else max_size[::-1]
        scale = min(1, max_w / width, max_h / height)
        out_w, out_h = int(width * scale) & ~1, int(height * scale) & ~1
        if min(out_w, out_h) < 16:
            raise ValueError("当前屏幕比例无法编码")
    rate = selection.target_bitrate_bps
    if rate is None:
        raw = out_w * out_h * selection.fps * _BITS_PER_PIXEL[selection.preset]
        rate = min(_MAX_BITRATE, max(1_000_000, round(raw / 250_000) * 250_000))
    return {"screenWidth": width, "screenHeight": height, "videoWidth": out_w, "videoHeight": out_h,
            "targetBitrateBps": rate}


def _prepare_nv12(image, width, height):
    from PIL import Image

    if image.size != (width, height):
        image = image.resize((width, height), Image.Resampling.BILINEAR)
    # user:“如果不需要，省去以优化性能”+(尺寸已匹配，跳过整帧裁剪复制，保留 NV12 转换)。
    y, u, v = image.convert("YCbCr").split()
    u = u.resize((width // 2, height // 2), Image.Resampling.BOX).tobytes()
    v = v.resize((width // 2, height // 2), Image.Resampling.BOX).tobytes()
    uv = bytearray(len(u) + len(v))
    uv[::2], uv[1::2] = u, v
    return y.tobytes() + uv


class _Encoder:
    def __init__(self, dll, width: int, height: int, bitrate: int, fps: int):
        self.dll = dll
        self.handle = dll.sunday_lab_encoder_new(width, height, fps, bitrate)
        if not self.handle:
            raise RuntimeError("Windows Media Foundation could not initialize")
        self.size = width * height * 3 // 2
        self.stage_trace: HostFrameTrace | None = None
        self.last_output_us: int | None = None

    def encode(self, picture: bytes, timestamp: int, request_key: bool, bounds):
        if not self.handle or len(picture) != self.size:
            raise RuntimeError("unexpected desktop image")
        storage = (C.c_uint8 * len(picture)).from_buffer_copy(picture)
        return self.encode_pointer(storage, len(picture), timestamp, request_key, bounds)

    def encode_pointer(self, storage, length, timestamp: int, request_key: bool, bounds):
        if not self.handle or not storage or length != self.size:
            raise RuntimeError("unexpected desktop image")
        out = []
        stage = self.stage_trace
        if stage is not None:
            self.last_output_us = None

        @_CALLBACK
        def sink(data, length, pts, key, _):
            if not out and data and 0 < length <= MAX_FRAME_BYTES:
                if stage is not None:
                    self.last_output_us = host_us()
                out.append(EncodedPicture(C.string_at(data, length), pts, key, bounds))

        if stage is not None:
            stage.native_submit(timestamp)
        if self.dll.sunday_lab_encoder_frame(self.handle, storage, length, timestamp, request_key, sink, None):
            raise RuntimeError("Windows Media Foundation could not encode the frame")
        return out[0] if out else None

    def close(self) -> None:
        if self.handle:
            self.dll.sunday_lab_encoder_free(self.handle)
            self.handle = None


class SurfaceEncoderUnavailable(RuntimeError):
    """A surface cannot safely produce the current H.264 stream."""


class _SurfaceEncoder(_Encoder):
    def __init__(self, dll, image: DxgiTexture, width: int, height: int, bitrate: int, fps: int):
        self.dll = dll
        self.stage_trace = None
        self.last_output_us = None
        self.handle = dll.sunday_lab_surface_encoder_new(image.pointer, width, height, fps, bitrate)
        if not self.handle:
            raise SurfaceEncoderUnavailable("Same-device hardware H.264 unavailable")

    def encode_surface(self, image: DxgiTexture, timestamp: int, request_key: bool, bounds):
        out = []
        prepared, submitted = C.c_uint64(), C.c_uint64()
        stage = self.stage_trace
        self.last_output_us = None

        @_CALLBACK
        def sink(data, size, output_pts, key, _):
            if not out and data and 0 < size <= MAX_FRAME_BYTES:
                # Keep the output timestamp from the actual transform. The
                # native branch also requires exact same-PTS and no B slice.
                if stage is not None:
                    self.last_output_us = host_us()
                out.append(EncodedPicture(C.string_at(data, size), output_pts, key, bounds))

        result = self.dll.sunday_lab_surface_encoder_frame(
            self.handle, image.pointer, timestamp, request_key, sink, None,
            C.byref(prepared) if stage is not None else None,
            C.byref(submitted) if stage is not None else None,
        )
        if stage is not None:
            stage.native_surface_edges(timestamp, prepared_us=prepared.value, submitted_us=submitted.value)
        if result or not out or out[0].time_us != timestamp or (request_key and not out[0].key):
            raise SurfaceEncoderUnavailable("Hardware H.264 surface output was not a current compatible frame")
        return out[0]

    def close(self):
        if self.handle:
            self.dll.sunday_lab_surface_encoder_free(self.handle)
            self.handle = None


def _load_encoder(path: Path):
    if os.name != "nt" or not path.is_absolute() or path.name != _CODEC_NAME:
        return None
    try:
        resolved = path.resolve(strict=True)
        # The candidate package supplies a local DLL, not a search path or redirect.
        if not resolved.is_file() or resolved != path:
            return None
        dll = C.CDLL(str(resolved), winmode=0x00000100 | 0x00000800)
        dll.sunday_lab_codec_version.argtypes = []
        dll.sunday_lab_codec_version.restype = C.c_int
        if dll.sunday_lab_codec_version() != 1:
            return None
        dll.sunday_lab_encoder_new.argtypes = [C.c_uint32] * 4
        dll.sunday_lab_encoder_new.restype = C.c_void_p
        dll.sunday_lab_encoder_frame.argtypes = [
            C.c_void_p, C.POINTER(C.c_uint8), C.c_size_t, C.c_uint64, C.c_bool, _CALLBACK, C.c_void_p,
        ]
        dll.sunday_lab_encoder_frame.restype = C.c_int
        dll.sunday_lab_encoder_free.argtypes = [C.c_void_p]
        dll.sunday_lab_encoder_free.restype = None
        # Probe the actual MF encoder without taking a screenshot or writing files.
        _Encoder(dll, 320, 240, 4_000_000, 30).close()
    except (AttributeError, OSError, ValueError, RuntimeError):
        return None
    def factory(width, height, bitrate, fps):
        return _Encoder(dll, width, height, bitrate, fps)
    try:
        dll.sunday_lab_surface_codec_abi.argtypes = []
        dll.sunday_lab_surface_codec_abi.restype = C.c_int
        if dll.sunday_lab_surface_codec_abi() == 1:
            dll.sunday_lab_surface_encoder_new.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32, C.c_uint32, C.c_uint32]
            dll.sunday_lab_surface_encoder_new.restype = C.c_void_p
            dll.sunday_lab_surface_encoder_frame.argtypes = [
                C.c_void_p, C.c_void_p, C.c_uint64, C.c_bool, _CALLBACK, C.c_void_p,
                C.POINTER(C.c_uint64), C.POINTER(C.c_uint64),
            ]
            dll.sunday_lab_surface_encoder_frame.restype = C.c_int
            dll.sunday_lab_surface_encoder_free.argtypes = [C.c_void_p]
            dll.sunday_lab_surface_encoder_free.restype = None
            factory.surface_encoder = lambda image, w, h, bitrate, fps: _SurfaceEncoder(dll, image, w, h, bitrate, fps)
    except (AttributeError, OSError, ValueError):
        pass  # DLL ABI v1 is the existing CPU path, not hardware capability.
    return factory


def _probe_fps(factory):
    # Initializing the transform alone is insufficient. Encode a safe constant
    # in memory, since driver/output buffer limits can fail at the first frame.
    width, height = 1920, 1080
    bounds = (0, 0, width, height)
    nv12 = bytes([16]) * (width * height) + bytes([128]) * (width * height // 2)
    usable = []
    for fps in VIDEO_FPS_OPTIONS:
        try:
            encoder = factory(width, height, 4_000_000, fps)
            try:
                picture = encoder.encode(nv12, 0, True, bounds)
                if picture is not None and picture.key:
                    usable.append(fps)
            finally:
                encoder.close()
        except (OSError, RuntimeError, ValueError):
            continue
    return tuple(usable)


class _SurfaceIdleCadence:
    """Only explicitly cached surfaces participate; never guess whether pixels changed."""
    def __init__(self):
        self.last = float("-inf")
        self.final_pending = False

    def admits(self, image: DxgiTexture, moment: float, *, urgent: bool) -> bool:
        if not image.cached:
            self.last = moment
            self.final_pending = True
            return True
        delay = .067 if self.final_pending else 1.0
        if urgent or moment - self.last >= delay:
            self.last = moment
            self.final_pending = False
            return True
        return False


def _producer(factory, capture, ensure_desktop, accelerator=None, *, qa_observe=None):
    def frames(selection, stop, live=None, stage: HostFrameTrace | None = None):
        monitor, _quality, fps, _bitrate = selection
        encoder = gpu = None
        surface = False
        idle_cadence = _SurfaceIdleCadence()
        bitrate = 0
        tick = 1 / fps
        began = due = time.monotonic()
        seen = None
        previous = -1
        count = 0
        epoch = 0
        key_since = None
        key_required = True
        try:
            while not stop.is_set():
                if stop.wait(max(0.0, due - time.monotonic())):
                    break
                desired, next_epoch = live.snapshot() if live is not None else (selection, epoch)
                if desired != selection:
                    if (desired.monitor, desired.preset) != (selection.monitor, selection.preset):
                        raise ValueError("geometry cannot change in-place")
                    selection = desired
                    fps = selection.fps
                    tick = 1 / fps
                    if encoder is not None:
                        encoder.close()
                        encoder = None
                        if stage is not None:
                            stage.retire_pending("encoder-reconfigured-before-output")
                    key_required = True
                    key_since = None
                if next_epoch != epoch:
                    epoch = next_epoch
                    key_required = True
                    key_since = None
                ensure_desktop()
                if live is not None and live.delivery_enabled and not live.admit_raw(time.monotonic(), urgent=key_required):
                    # Select before acquiring a desktop surface. There is no
                    # H.264 dependency to drop or PTS to invent for this slot.
                    if stage is not None:
                        stage.skipped_raw()
                    due = max(due + tick, time.monotonic())
                    continue
                if stage is not None:
                    stage.begin_capture()
                cap_start = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                try:
                    image, bounds = capture(monitor)
                except SurfaceFramePending:
                    if stage is not None:
                        stage.abandon_current("waiting-for-surface-present")
                    due = max(due + tick, time.monotonic())
                    continue
                if stage is not None:
                    stage.producer_capture_return(*image.size)
                cap_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                if seen is None:
                    seen = (image.size, bounds)
                    surface = isinstance(image, DxgiTexture)
                    plan = _plan(*image.size, selection)
                    width, height = plan["videoWidth"], plan["videoHeight"]
                    if accelerator is not None and not surface:
                        gpu = accelerator.open(*image.size, width, height)
                if surface != isinstance(image, DxgiTexture):
                    raise SurfaceEncoderUnavailable("Capture representation changed; replace its proof")
                if seen != (image.size, bounds):
                    raise RuntimeError("desktop geometry changed; refresh its generation")
                if surface and not idle_cadence.admits(image, time.monotonic(), urgent=key_required):
                    if stage is not None:
                        stage.abandon_current("unchanged-surface-idle")
                    due = max(due + tick, time.monotonic())
                    continue
                if encoder is None:
                    plan = _plan(*image.size, selection)
                    bitrate = plan["targetBitrateBps"]
                    setup_us = host_us() if stage is not None else 0
                    if surface:
                        surface_factory = getattr(factory, "surface_encoder", None)
                        if surface_factory is None:
                            raise SurfaceEncoderUnavailable("Native H.264 surface ABI unavailable")
                        encoder = surface_factory(image, width, height, bitrate, fps)
                    else:
                        encoder = factory(width, height, bitrate, fps)
                    if stage is not None:
                        real_wmf = isinstance(encoder, _Encoder)
                        if real_wmf:
                            encoder.stage_trace = stage
                        preprocess_choice = ("gpu-surface" if surface else "gpu-active" if gpu is not None else
                                             "gpu-retired" if getattr(accelerator, "retired", False) else
                                             "gpu-unsupported" if accelerator is not None else "cpu")
                        stage.plan(width, height, fps, bitrate, gpu=surface or gpu is not None,
                                   encoder=("wmf-hw-h264-d3d11" if surface else
                                            "wmf-ms-h264" if real_wmf else "external-test-encoder"),
                                   setup_us=setup_us, ready_us=host_us(), preprocess_choice=preprocess_choice)
                # Use source time, not intended frames-per-second or encoder time.
                def media_stamp():
                    return max(previous + 1, int((time.monotonic() - began) * 1_000_000))

                prep_start = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                force_key = key_required or count % fps == 0
                if stage is not None:
                    stage.begin_prepare(width, height, fps, bitrate, gpu=surface or gpu is not None)
                if surface:
                    if stop.is_set():
                        break
                    timestamp = media_stamp()
                    enc_start = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                    prep_end = enc_start  # legacy QA only; stage trace gets the actual native edges
                    if stage is not None:
                        stage.submit(timestamp, force_key)
                    packet = encoder.encode_surface(image, timestamp, force_key, bounds)
                    enc_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                elif gpu is None:
                    picture = _prepare_nv12(image.original_rgb() if accelerator is not None else image, width, height)
                    prep_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                    if stage is not None:
                        stage.finish_prepare()
                    timestamp = media_stamp()
                    enc_start = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                    if stage is not None:
                        stage.submit(timestamp, force_key)
                    packet = encoder.encode(picture, timestamp, force_key, bounds)
                    enc_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                else:
                    from .native_media_d3d11 import GpuMediaRetired
                    try:
                        with gpu.mapped(image) as (pointer, length):
                            prep_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                            if stage is not None:
                                stage.finish_prepare()
                            # A fence can span a stop or a change of the interactive desktop.
                            if stop.is_set():
                                break
                            ensure_desktop()
                            if stop.is_set():
                                break
                            timestamp = media_stamp()
                            enc_start = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                            if stage is not None:
                                stage.submit(timestamp, force_key)
                            packet = encoder.encode_pointer(pointer, length, timestamp, force_key, bounds)
                            enc_end = (time.monotonic_ns() // 1000) if qa_observe is not None else 0
                    except GpuMediaRetired:
                        # Existing Core generator ends this generation and its proof.
                        # A future authorized retry can now use the ordinary CPU code.
                        accelerator.retire()
                        if stage is not None:
                            stage.stage_failure("preprocess", "d3d11-retired")
                        raise
                if stage is not None and packet is not None:
                    native_done = getattr(encoder, "last_output_us", None)
                    stage.encoded(packet.time_us, native_done if native_done is not None else host_us(),
                                  len(packet.data), packet.key, epoch, native_callback=native_done is not None)
                ensure_desktop()
                if key_required:
                    if key_since is None:
                        key_since = timestamp
                    # Some transforms can return buffered output even on an IDR
                    # request. Do not stamp a pre-request picture with a new epoch.
                    if packet is None or not packet.key or packet.time_us < key_since:
                        if stage is not None and packet is not None:
                            stage.dropped(packet.time_us, "awaiting-fresh-key")
                        packet = None
                    else:
                        key_required = False
                if packet is not None and not stop.is_set():
                    if live is not None and live.delivery_enabled:
                        live.note_encoded(len(packet.data), packet.key, time.monotonic())
                    if epoch:
                        packet = replace(packet, recovery_epoch=epoch)
                    if qa_observe is not None:
                        # Test-only observer captured at factory construction; no endpoint or grant change.
                        try:
                            qa_observe(packet.time_us, fps, cap_start, cap_end, prep_start, prep_end,
                                       enc_start, enc_end, len(packet.data))
                        except Exception:
                            pass  # Diagnostics cannot retire or interrupt a production lease.
                    yield packet
                previous = timestamp
                count += 1
                # No catch-up burst after a blocked producer.
                due = max(due + tick, time.monotonic())
        finally:
            try:
                if gpu is not None:
                    gpu.close()
            finally:
                if encoder is not None:
                    encoder.close()
    return frames


def _configured_host_capabilities(location: str, *, dev_pair_stamp: str = ""):
    from .native_media_clipboard import read_windows_text, write_windows_text
    from .native_remote_desktop import _interactive_desktop

    trust_file = Path(location) / "p2p-trust.json"
    clipboard = NativeClipboard(_capability_reader(trust_file, clipboard=True), _interactive_desktop,
                                read_windows_text, write_windows_text)
    return _capability_reader(trust_file, dev_pair_stamp=dev_pair_stamp), clipboard, _interactive_desktop


def _unavailable_legacy_frames(*_args):
    raise RuntimeError("The MiniRTC profile does not provide a legacy video producer")


def configured_host(*, minirtc: bool = False) -> NativeMediaHost | None:
    """Compose the selected video backend without probing an unselected producer."""
    # The launcher controls this known current profile path. There is no extra store.
    location = os.environ.get("SUNDAY_NATIVE_MEDIA_TRUST_DIR", "")
    if not location or sys.platform != "win32" or not Path(location).is_absolute():
        return None
    if minirtc:
        allowed, clipboard, ensure_desktop = _configured_host_capabilities(location, dev_pair_stamp=_dev_pair_stamp())
        # These are allowed requests, not a measured encoder or network claim.
        # The Rust/MiniRTC host is the sole producer for this profile.
        return NativeMediaHost(allowed, _unavailable_legacy_frames, VIDEO_FPS_OPTIONS, _plan, clipboard,
                               ensure_desktop=ensure_desktop)
    # The same source-built component supports explicit development runs;
    # a frozen Core only uses its own bundled sibling. Neither path searches.
    if getattr(sys, "frozen", False):
        codec = Path(sys.executable).parent / _CODEC_NAME
    else:
        core = Path(__file__).resolve().parents[3]
        codec = core / "desktop" / "native-media" / "build" / _CODEC_NAME
    factory = _load_encoder(codec)
    if factory is None:
        return None
    fps_options = _probe_fps(factory)
    if not fps_options:
        return None
    from .native_remote_desktop import _interactive_desktop, _open_bgra_capture
    # user:“默认改为GPU”+(原生远控入口使用 D3D11 加载器的默认策略，失败时沿用 CPU)。
    try:
        from .native_media_d3d11 import GPU_PREPROCESS_ENGINE, RawBgra, candidate
        accelerator = candidate(codec.with_name(GPU_PREPROCESS_ENGINE))
    except ImportError:
        accelerator = None

    from lamtools_core.computer_use.capture import rgba_to_image
    from .native_media_dxgi import ENGINE as DXGI_ENGINE, candidate as dxgi_candidate

    reuse_bitmap = os.environ.get("SUNDAY_REMOTE_CAPTURE_REUSE_DIB") != "0"
    dxgi = dxgi_candidate(codec.with_name(DXGI_ENGINE))
    surface_enabled = bool(os.environ.get("SUNDAY_REMOTE_NATIVE_H264_SURFACE") == "1"
                           and dxgi is not None and (dxgi.surface or getattr(dxgi, "wgc", False))
                           and getattr(factory, "surface_encoder", None))
    surface_retired_monitors = set()

    # user:“想办法优化，可以参考crossdesk的设计方式”+(原生视频生成器持有自己的抓屏缓冲，关闭流即回收)。
    def captured_frames(selection, stop, live, stage, try_surface):
        with _open_bgra_capture(reuse=reuse_bitmap, dxgi=dxgi, prefer_surface=try_surface,
                                trace_path=stage.capture_path if stage is not None else None) as grab:
            def capture(monitor):
                try:
                    width, height, pixels, bounds, _ = grab(monitor)
                except SurfaceFramePending:
                    raise
                except (OSError, RuntimeError, ValueError):
                    if stage is not None:
                        stage.stage_failure("capture", "capture-unavailable")
                    raise
                if stage is not None:
                    stage.grabbed(width, height)
                image = (pixels if isinstance(pixels, DxgiTexture) else
                         RawBgra(width, height, pixels) if accelerator is not None else
                         rgba_to_image(width, height, pixels).convert("RGB"))
                if stage is not None:
                    stage.wrapped()
                return image, bounds

            yield from _producer(factory, capture, _interactive_desktop, accelerator)(selection, stop, live, stage)

    def frames(selection, stop, live=None, stage: HostFrameTrace | None = None):
        try_surface = surface_enabled and selection.monitor not in surface_retired_monitors
        emitted = False
        try:
            from contextlib import closing
            with closing(captured_frames(selection, stop, live, stage, try_surface)) as producing:
                for picture in producing:
                    emitted = True
                    yield picture
        except SurfaceEncoderUnavailable:
            surface_retired_monitors.add(selection.monitor)
            if stage is not None:
                stage.stage_failure("native-surface", "fall-back-to-cpu-input")
                stage.abandon_current("surface-not-submitted")
                stage.retire_pending("surface-no-compatible-output")
            if emitted or stop.is_set():
                # Never switch a previously proved PQ/color/capture stream in
                # place after a native failure. A new authorized first picture
                # may then use the legacy DXGI/GDI → CPU-input H.264 pipeline.
                raise
            # No packet or proof exists yet. Fall back within this one initial
            # authorized stream; no second capture is ever active.
            yield from captured_frames(selection, stop, live, stage, False)

    allowed, clipboard, _ = _configured_host_capabilities(location)
    return NativeMediaHost(allowed, frames, fps_options, _plan, clipboard,
                           ensure_desktop=_interactive_desktop, live_frames=frames, stage_frames=frames,
                           delivery_feedback=True)
