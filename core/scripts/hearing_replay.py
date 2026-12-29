"""Run the Windows native hearing path without a desktop, network or agent."""

# user:“原生停顿是指 STT 发出的停顿信号”+(回放只显示引擎停顿，尾句不产生提交)
import argparse
import os
import signal
import sys
import time
import wave
from contextlib import ExitStack, contextmanager
from pathlib import Path

import numpy as np
from lamtools_voice.dictation_worker import recognizer
from lamtools_voice.hearing import Hearing, context_text, valid_hearing
from lamtools_voice.hearing_console import DraftLine


@contextmanager
def stop_on_interrupt():
    """Finish the in-flight packet before flushing one non-publishing tail."""
    requested = False

    def request_stop(*_):
        nonlocal requested
        requested = True

    previous = signal.signal(signal.SIGINT, request_stop)
    try:
        yield lambda: requested
    finally:
        signal.signal(signal.SIGINT, previous)


def wave_blocks(stream):
    rate = stream.getframerate()
    if (stream.getnchannels(), stream.getsampwidth(), rate) not in (
        (1, 2, 16000),
        (1, 2, 48000),
    ):
        raise ValueError("Expected mono 16-bit PCM at 16 or 48 kHz")
    while raw := stream.readframes(round(0.16 * rate)):
        yield np.frombuffer(raw, "<i2").astype("f") / 32768


def noise_filter(rate):
    # user:“消耗开销也不大”+(逐包处理稳定背景声，不等后续音频，不补齐尾包)
    if rate != 16000:
        raise ValueError("Steady noise trials require 16 kHz WAV input")
    from hearing_noise import PACKET, Frontend

    frontend = Frontend()
    return lambda block: frontend.process(block) if len(block) == PACKET else block


def display(reply):
    info = reply.get("hearing")
    events = reply["speech_events"]
    if not info:
        if events or reply["turn_done"]:
            raise ValueError("Missing metadata")
        return None
    text = reply["turn_done"] or reply["text"]
    if not valid_hearing(info, text):
        raise ValueError("Mismatched speaker spans")
    if info["boundary"] == "stop":
        if events or reply["turn_done"]:
            raise ValueError("Unexpected commit on stop")
        return (
            " ".join(
                "【"
                + {"user": "用户", "other": "其他人", "unknown": "未确定"}[s["role"]]
                + ("·低置信" if s["confidence"] == "low" else "")
                + "】"
                + s["text"]
                for s in info["spans"]
            )
            + " [结束，未提交]"
        )
    if (
        not reply["turn_done"]
        or [e["kind"] for e in events] != ["stt_commit", "stt_turn_end"]
        or events[0]["text"] != text
        or events[0]["turn"] != events[1]["turn"]
        or events[1]["reason"] != "pause"
    ):
        raise ValueError("Invalid native event pair")
    return context_text(text, info) + " ||"


class EnhancementAudit:
    # user:“核心识别效果没有任何变化”+(区分增强未加载、已加载但未调用和运行中降级)
    def __init__(self, session):
        self.calls = 0
        if session.review is not None:
            decode = session.review.decode

            def counted(samples):
                self.calls += 1
                return decode(samples)

            session.review.decode = counted

    @staticmethod
    def state(session):
        return (
            bool(getattr(session.tracker, "range_banks", None)),
            bool(session.review and session.review.enabled),
        )

    def ready(self, session):
        return all(self.state(session))

    def summary(self, session):
        bank, review = self.state(session)
        return (
            f"voice_range={'on' if bank else 'off'} "
            f"review={'on' if review else 'off'} review_calls={self.calls}"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--assets",
        type=Path,
        required=True,
        help="Sunday dictation model root containing mixed/ and runtime-2.0.4/",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--wav", type=Path)
    source.add_argument(
        "--mic",
        action="store_true",
        help="Explicitly enable live input (requires sounddevice)",
    )
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument(
        "--profile-root",
        type=Path,
        help="Process-local root containing Sunday/hearing-profile-v1/",
    )
    profiles.add_argument("--no-profile", action="store_true")
    parser.add_argument(
        "--reference",
        type=Path,
        help="Time-aligned mono PCM WAV at the same sample rate",
    )
    parser.add_argument(
        "--real", action="store_true", help="Pace file playback at wall-clock speed"
    )
    parser.add_argument(
        "--metrics-only", action="store_true", help="Suppress transcripts"
    )
    parser.add_argument(
        "--multipath",
        action="store_true",
        help="Try sparse room reflection cancellation with a synchronized WAV reference",
    )
    parser.add_argument(
        "--steady-noise",
        action="store_true",
        help="Test causal steady-background attenuation on a 16 kHz WAV without reference audio",
    )
    parser.add_argument(
        "--require-enhancements",
        action="store_true",
        help="For WAV comparisons, require both optional features and count review attempts",
    )
    # user:“在我的真实录音中，核心识别效果没有任何变化”+(显式核验对照回放的档案及完整性)
    parser.add_argument(
        "--require-profile",
        action="store_true",
        help="For WAV comparisons, require an explicit working profile throughout playback",
    )
    args = parser.parse_args()
    if args.require_profile and (not args.wav or not args.profile_root):
        parser.error("--require-profile requires --wav and --profile-root")
    if args.require_enhancements and not args.wav:
        parser.error("--require-enhancements requires --wav")
    if args.steady_noise and (not args.wav or args.reference):
        parser.error("--steady-noise requires --wav without --reference")
    if args.multipath and not args.reference:
        parser.error("--multipath requires --reference")
    if args.mic and (args.reference or args.real):
        parser.error("Reference and pacing require --wav")
    if args.no_profile:
        os.environ.pop("LOCALAPPDATA", None)
    elif args.profile_root:
        os.environ["LOCALAPPDATA"] = str(args.profile_root.resolve())
    engine, vad, tracker = recognizer(
        args.assets.resolve(), "mixed", turns=True, endpoint=True
    )
    if tracker is None:
        if args.require_profile:
            parser.error("No usable enrollment for profile comparison")
        print("No usable enrollment. All speakers are unknown.", file=sys.stderr)
    session = Hearing(engine, vad, tracker, multipath=args.multipath)
    audit = EnhancementAudit(session) if args.require_enhancements else None
    if audit and not audit.ready(session):
        parser.error("Required enhancements unavailable: " + audit.summary(session))
    costs = []
    commits = 0
    received = 0
    with ExitStack() as stack:
        stopped = stack.enter_context(stop_on_interrupt())
        reference = None
        attenuate = None
        if args.wav:
            src = stack.enter_context(wave.open(str(args.wav), "rb"))
            expected_frames = src.getnframes()
            rate = src.getframerate()
            blocks = wave_blocks(src)
            if args.steady_noise:
                if rate != 16000:
                    parser.error("--steady-noise requires 16 kHz WAV input")
                attenuate = noise_filter(rate)
            if args.reference:
                ref = stack.enter_context(wave.open(str(args.reference), "rb"))
                if ref.getframerate() != rate or ref.getnframes() != src.getnframes():
                    parser.error("Reference length and rate must match WAV input")
                reference = wave_blocks(ref)
        else:
            import sounddevice as sd

            rate = 16000
            try:
                sd.check_input_settings(channels=1, samplerate=rate, dtype="int16")
            except sd.PortAudioError:
                rate = 48000
            size = round(0.16 * rate)
            stream = stack.enter_context(
                sd.RawInputStream(
                    channels=1, samplerate=rate, blocksize=size, dtype="int16"
                )
            )

            def live():
                while not stopped():
                    raw, lost = stream.read(size)
                    if lost:
                        raise RuntimeError(
                            "Audio overflow. Restart to begin a new session."
                        )
                    yield np.frombuffer(raw, "<i2").astype("f") / 32768

            blocks = live()
        draft = stack.enter_context(
            DraftLine(
                sys.stdout, enabled=(args.real or args.mic) and not args.metrics_only
            )
        )
        start = time.perf_counter()
        for block in blocks:
            received += len(block)
            if args.real:
                time.sleep(max(0, start + received / rate - time.perf_counter()))
            if stopped():
                break
            tick = time.perf_counter()
            if attenuate is not None:
                block = attenuate(block)
            reply = session.feed(
                block.tolist(), rate, next(reference) if reference is not None else None
            )
            if args.require_profile and session.tracker is not tracker:
                parser.error("Lost enrollment during profile comparison")
            line = display(reply)
            draft.update("" if line else reply["text"])
            if line:
                commits += 1
                if not args.metrics_only:
                    print(line, flush=True)
            if args.wav:
                costs.append((time.perf_counter() - tick) * 1000)
            if stopped():
                break
        tail = display(session.finish_session())
        if args.require_profile:
            if session.tracker is not tracker:
                parser.error("Lost enrollment during profile comparison")
            if not received or received != expected_frames or stopped():
                parser.error("Incomplete profile comparison")
    if audit:
        if not audit.ready(session):
            parser.error("Enhancement lost during replay: " + audit.summary(session))
        print(audit.summary(session), file=sys.stderr)
    if tail and not args.metrics_only:
        print(tail)
    if costs:
        print(
            f"commits={commits} tail={bool(tail)} packets={len(costs)} "
            f"packet_ms_p50_p95_max={np.percentile(costs, [50, 95, 100]).round(2).tolist()} "
            f"over_160ms={sum(x > 160 for x in costs)}",
            file=sys.stderr,
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
