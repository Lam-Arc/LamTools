"""Exercise local dictation, a disconnected queue and the durable journal.

Use --real for paced replay and --metrics for an exclusive JSON report.
No device, agent tools, or network actions are invoked.
"""

import argparse
import asyncio
import base64
import itertools
import json
import math
import multiprocessing as mp
import os
import sys
import tempfile
import time
import uuid
import wave
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from unittest.mock import patch


def distribution(values):
    """Linear interpolation between adjacent observations; milliseconds unless stated."""
    if not values:
        return None
    xs = sorted(values)

    def percentile(p):
        pos = (len(xs) - 1) * p
        lo = math.floor(pos)
        hi = math.ceil(pos)
        return round(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo), 3)

    return {"p50": percentile(0.5), "p95": percentile(0.95), "max": round(xs[-1], 3)}


def validate_wave(src):
    rate, frames = src.getframerate(), src.getnframes()
    if (
        rate not in (16000, 48000)
        or frames <= 0
        or src.getnchannels() != 1
        or src.getsampwidth() != 2
        or src.getcomptype() != "NONE"
    ):
        raise ValueError("Expected nonempty mono 16-bit PCM at 16 or 48 kHz")
    return rate, frames


def write_report(path, report):
    # Only aggregate counters and timings are exported.
    with open(path, "x", encoding="utf-8") as out:
        json.dump(report, out, ensure_ascii=True, allow_nan=False, indent=2)
        out.write("\n")


@dataclass
class Packet:
    start: int
    end: int
    sent: float
    deadline: float
    duration: float
    response_at: float | None = None
    native_at: float | None = None


class Metrics:
    """Audio clock uses samples; wall clock must be monotonic."""

    def __init__(self, rate, real, clock=time.perf_counter, interval_seconds=60):
        if rate <= 0 or interval_seconds <= 0:
            raise ValueError("Invalid timing configuration")
        self.rate, self.real, self.clock = rate, real, clock
        self.interval_seconds = interval_seconds
        self.origin = None
        self.samples = self.segment_start = 0
        self.preview_seen = False
        self.costs, self.audio_response, self.preview_audio, self.preview_wall = (
            [],
            [],
            [],
            [],
        )
        self.receipt_costs, self.send_receipt, self.native_receipt = [], [], []
        self.send_lags, self.completion_lags, self.recoveries = [], [], []
        self.resources, self.buckets = [], {}
        self.attempts = self.over = self.timeouts = self.failures = 0
        self.backlog_since = None

    def start(self):
        if self.origin is not None:
            raise ValueError("Already started")
        self.origin = self.clock()

    def next_deadline(self, samples):
        if self.origin is None or samples <= 0:
            raise ValueError("Invalid packet")
        return self.origin + (self.samples + samples) / self.rate

    def packet_start(self, samples):
        deadline = self.next_deadline(samples)
        start = self.samples
        self.samples += samples
        sent = self.clock()
        p = Packet(start, self.samples, sent, deadline, samples / self.rate)
        self.attempts += 1
        if self.real:
            lag = max(0.0, (sent - deadline) * 1000)
            self.send_lags.append(lag)
            # A full packet late starts an episode. Allow ordinary timer jitter on recovery.
            if lag > 160 and self.backlog_since is None:
                self.backlog_since = sent
            elif lag < 30 and self.backlog_since is not None:
                self.recoveries.append((sent - self.backlog_since) * 1000)
                self.backlog_since = None
        return p

    def _bucket(self, end):
        index = max(0, math.ceil(end / self.rate / self.interval_seconds) - 1)
        return self.buckets.setdefault(
            index,
            {
                "costs": [],
                "lags": [],
                "completion_lags": [],
                "over": 0,
                "packets": 0,
            },
        )

    def response(self, packet, *, preview, committed, native_at=None):
        if packet.response_at is not None:
            raise ValueError("Duplicate response")
        t = self.clock()
        if native_at is not None and not packet.sent <= native_at <= t:
            raise ValueError("Invalid endpoint clock")
        packet.native_at = native_at
        packet.response_at = t
        cost = (t - packet.sent) * 1000
        if cost < 0:
            raise ValueError("Clock moved backwards")
        self.costs.append(cost)
        b = self._bucket(packet.end)
        b["costs"].append(cost)
        b["packets"] += 1
        # packet duration is supplied at start; it never changes packet boundaries.
        budget = packet.duration * 1000
        if cost > budget:
            self.over += 1
            b["over"] += 1
        if self.real:
            self.audio_response.append(
                max(0.0, (t - self.origin - packet.start / self.rate) * 1000)
            )
            lag = max(0.0, (t - packet.deadline) * 1000)
            self.completion_lags.append(lag)
            b["completion_lags"].append(lag)
            b["lags"].append(max(0.0, (packet.sent - packet.deadline) * 1000))
        if preview and not self.preview_seen:
            self.preview_seen = True
            self.preview_audio.append(
                (packet.end - self.segment_start) * 1000 / self.rate
            )
            if self.real:
                self.preview_wall.append(
                    max(0.0, (t - self.origin - self.segment_start / self.rate) * 1000)
                )
        if committed or packet.native_at is not None:
            self.segment_start = packet.end
            self.preview_seen = False

    def receipt(self, packet):
        if packet.response_at is None:
            raise ValueError("Receipt before response")
        t = self.clock()
        if packet.native_at is not None:
            self.native_receipt.append((t - packet.native_at) * 1000)
        self.receipt_costs.append((t - packet.response_at) * 1000)
        self.send_receipt.append((t - packet.sent) * 1000)

    def failure(self, *, timeout=False):
        self.failures += 1
        self.timeouts += int(timeout)

    def resource(self, parent, child):
        # Each sample is (cumulative CPU seconds, RSS bytes, OS peak RSS bytes).
        self.resources.append((self.samples / self.rate, parent, child, self.clock()))

    def summary(self):
        def resource_summary(rows):
            result = {}
            for name, index in (("parent", 1), ("worker", 2)):
                samples = [r[index] for r in rows if r[index] is not None]
                if not samples:
                    result[name] = None
                    continue
                cpus = [v[0] for v in samples]
                rss = [v[1] for v in samples]
                peaks = [v[2] for v in samples if v[2] is not None]
                timed = [(r[3], r[index][0]) for r in rows if r[index] is not None]
                rates = [
                    (b[1] - a[1]) / (b[0] - a[0])
                    for a, b in itertools.pairwise(timed)
                    if b[0] > a[0] and b[1] >= a[1]
                ]
                elapsed = timed[-1][0] - timed[0][0]
                result[name] = {
                    "cpu_seconds_delta": round(max(cpus) - min(cpus), 3),
                    "sampled_cpu_peak_cores": round(max(rates), 3) if rates else None,
                    "sampled_cpu_mean_cores": round((cpus[-1] - cpus[0]) / elapsed, 3)
                    if elapsed > 0 and cpus[-1] >= cpus[0]
                    else None,
                    "sampled_rss_peak_bytes": max(rss),
                    "os_peak_rss_bytes": max(peaks) if peaks else None,
                    "samples": len(samples),
                }
            return result

        intervals = []
        for index, b in sorted(self.buckets.items()):
            lo = index * self.interval_seconds
            hi = (index + 1) * self.interval_seconds
            rows = [
                r
                for r in self.resources
                if lo <= r[0] < hi or (r[0] == hi and index == max(self.buckets))
            ]
            intervals.append(
                {
                    "audio_start_seconds": lo,
                    "audio_end_seconds": min(hi, self.samples / self.rate),
                    "packets": b["packets"],
                    "over_budget": b["over"],
                    "packet_send_to_response_ms": distribution(b["costs"]),
                    "send_lag_ms": distribution(b["lags"]) if self.real else None,
                    "completion_lag_ms": distribution(b["completion_lags"])
                    if self.real
                    else None,
                    "resources": resource_summary(rows),
                }
            )
        return {
            "schema": 1,
            "paced": self.real,
            "sample_rate_hz": self.rate,
            "audio_seconds": round(self.samples / self.rate, 3),
            "packets": self.attempts,
            "first_preview_audio_ms": distribution(self.preview_audio),
            "first_preview_wall_ms": distribution(self.preview_wall)
            if self.real
            else None,
            "packet_audio_start_to_response_ms": distribution(self.audio_response)
            if self.real
            else None,
            "packet_send_to_response_ms": distribution(self.costs),
            "response_to_receipt_ms": distribution(self.receipt_costs),
            "packet_send_to_receipt_ms": distribution(self.send_receipt),
            "native_endpoint_to_receipt_ms": distribution(self.native_receipt),
            "native_endpoint_boundary": "is_endpoint() true to first queue receipt",
            "over_budget": {"count": self.over, "denominator": len(self.costs)},
            "feed_failures": {"count": self.failures, "denominator": self.attempts},
            "feed_timeouts": {"count": self.timeouts, "denominator": self.attempts},
            "send_lag_ms": distribution(self.send_lags) if self.real else None,
            "completion_lag_ms": distribution(self.completion_lags)
            if self.real
            else None,
            "backlog_recoveries": len(self.recoveries) if self.real else None,
            "backlog_recovery_ms": distribution(self.recoveries) if self.real else None,
            "backlog_unrecovered": self.backlog_since is not None
            if self.real
            else None,
            "resources": resource_summary(self.resources),
            "intervals": intervals,
        }


def process_usage(pid):
    """Return cumulative CPU seconds, current RSS and OS peak RSS, if available."""
    if pid is None:
        return None
    try:
        if sys.platform == "win32":
            import ctypes as c
            from ctypes import wintypes as w

            class Counters(c.Structure):
                _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [
                    (name, c.c_size_t)
                    for name in (
                        "peak_ws",
                        "ws",
                        "peak_paged",
                        "paged",
                        "peak_nonpaged",
                        "nonpaged",
                        "pagefile",
                        "peak_pagefile",
                        "private",
                    )
                ]

            kernel = c.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
            kernel.OpenProcess.restype = w.HANDLE
            kernel.CloseHandle.argtypes = [w.HANDLE]
            kernel.GetProcessTimes.argtypes = [w.HANDLE] + [c.POINTER(w.FILETIME)] * 4
            kernel.K32GetProcessMemoryInfo.argtypes = [
                w.HANDLE,
                c.POINTER(Counters),
                w.DWORD,
            ]
            handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
            if not handle:
                return None
            try:
                times = [w.FILETIME() for _ in range(4)]
                mem = Counters()
                mem.cb = c.sizeof(mem)
                if not kernel.GetProcessTimes(handle, *(c.byref(v) for v in times)):
                    return None
                if not kernel.K32GetProcessMemoryInfo(handle, c.byref(mem), mem.cb):
                    return None
                ticks = sum(
                    (v.dwHighDateTime << 32) | v.dwLowDateTime for v in times[2:]
                )
                return ticks / 10_000_000, mem.ws, mem.peak_ws
            finally:
                kernel.CloseHandle(handle)
        if sys.platform.startswith("linux"):
            # Read procfs only; process names and paths are never recorded.
            root = Path("/proc") / str(pid)
            fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
            cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
            status = (root / "status").read_text().splitlines()
            peak = next(
                (
                    int(line.split()[1]) * 1024
                    for line in status
                    if line.startswith("VmHWM:")
                ),
                None,
            )
            return cpu, rss, peak
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    return None


# user:“原生停顿是指 STT 发出的停顿信号”+(仅给独立测试进程加时间戳，不改变引擎输出)
def timed_worker(*args, marker, **kwargs):
    from lamtools_voice import dictation_worker, hearing

    class Engine:
        def __init__(self, engine):
            self.engine = engine

        def __getattr__(self, key):
            return getattr(self.engine, key)

        def is_endpoint(self, stream):
            value = self.engine.is_endpoint(stream)
            if value:
                marker.value = time.perf_counter_ns()
            return value

    class TimedHearing(hearing.Hearing):
        def __init__(self, engine, *args, **kwargs):
            super().__init__(Engine(engine), *args, **kwargs)

    with patch.object(hearing, "Hearing", TimedHearing):
        dictation_worker.run(*args, **kwargs)


def queue(key):
    from types import SimpleNamespace

    from lamtools_core.local_models.realtime import Conversation, Realtime
    from lamtools_core.local_models.realtime_agent import RealtimeMainAgent

    service = Realtime.__new__(Realtime)
    agent = RealtimeMainAgent.__new__(RealtimeMainAgent)
    service.session = agent.session = Conversation(
        id=key, endpoint=None, main_agent=agent, screen=object()
    )
    service.speech_stopped = lambda: False
    agent.pending = {}
    agent.run_id = ""
    agent.tools = SimpleNamespace(stop_input=lambda *_: None)
    return service, agent


async def verify_event(service, agent, key, response, turn, on_receipt=None):
    from lamtools_voice.hearing import context_text

    text = response["turn_done"]
    expected = context_text(text, response["hearing"])
    events = response["speech_events"]
    assert [e["kind"] for e in events] == ["stt_commit", "stt_turn_end"]
    assert [e["seq"] for e in events] == [turn * 2, turn * 2 + 1]
    assert all(e["turn"] == turn for e in events)
    assert events[0]["text"] == text and events[1]["reason"] == "pause"
    node = {
        "turn": turn,
        "offset": len(text),
        "reason": "turn_end",
        "hearing": response["hearing"],
    }
    body = {
        "id": key,
        "action": "input",
        "seq": turn + 1,
        "text": text,
        "speaking": False,
        "speechNode": node,
    }
    for attempt in range(2):
        ack = await service.dispatch(body)
        if attempt == 0 and on_receipt:
            on_receipt()
        assert ack["speechReceipt"] == {"turn": turn, "offset": len(text)}
    assert len(agent.pending) == turn + 1
    assert list(agent.pending.values())[-1].text == expected


async def run(opt):
    from lamtools_core.local_models.dictation import Dictation
    from lamtools_voice import dictation_worker as worker

    if not __debug__:
        raise RuntimeError("Smoke checks require Python assertions")
    if opt.metrics and opt.metrics.exists():
        raise FileExistsError("Metrics output already exists")
    key = uuid.uuid4().hex
    service, agent = queue(key)
    old_profile = os.environ.get("LOCALAPPDATA")
    if opt.profile_root:
        os.environ["LOCALAPPDATA"] = str(opt.profile_root.resolve())
    try:
        with wave.open(str(opt.wav), "rb") as src:
            rate, total = validate_wave(src)
            metrics = Metrics(rate, opt.real)
            report_extra = {
                "status": "failed",
                "startup_ms": None,
                "finish_ms": None,
                "native_commits": 0,
                "journal_events": 0,
                "tail_present": False,
            }
            with tempfile.TemporaryDirectory() as tmp:
                d = Dictation(opt.assets.resolve(), transcript_root=Path(tmp))
                expected = []
                try:
                    started = time.perf_counter()
                    marker = (
                        mp.get_context("spawn").RawValue("q", 0)
                        if opt.metrics
                        else None
                    )
                    start_request = {
                        "id": key,
                        "kind": "begin",
                        "pack": "mixed",
                        "turns": True,
                        "boundarySource": "stt_native_endpoint",
                    }
                    if marker is not None:
                        with patch.object(
                            worker, "run", partial(timed_worker, marker=marker)
                        ):
                            reply = await d.action(start_request)
                    else:
                        reply = await d.action(start_request)
                    report_extra["startup_ms"] = round(
                        (time.perf_counter() - started) * 1000, 3
                    )
                    assert (
                        not reply.get("issue")
                        and reply["boundarySource"] == "stt_native_endpoint"
                    )
                    metrics.start()
                    next_sample = 0

                    def sample_resources():
                        if opt.metrics:
                            metrics.resource(
                                process_usage(os.getpid()),
                                process_usage(d.process.pid if d.process else None),
                            )

                    sample_resources()
                    seq = received = 0
                    while received < total:
                        count = min(round(0.16 * rate), total - received)
                        raw = src.readframes(count)
                        if len(raw) != count * 2:
                            raise ValueError("Truncated PCM")
                        request = {
                            "id": key,
                            "kind": "feed",
                            "seq": seq,
                            "rate": rate,
                            "pcm": base64.b64encode(raw).decode("ascii"),
                        }
                        if opt.real:
                            await asyncio.sleep(
                                max(
                                    0.0,
                                    metrics.next_deadline(count) - time.perf_counter(),
                                )
                            )
                        if marker is not None:
                            marker.value = 0
                        packet = metrics.packet_start(count)
                        try:
                            reply = await d.action(request)
                        except Exception as error:
                            metrics.failure(
                                timeout=isinstance(error, ValueError)
                                and str(error) == "timeout"
                            )
                            raise
                        native_at = (
                            marker.value / 1e9
                            if marker is not None and marker.value
                            else None
                        )
                        metrics.response(
                            packet,
                            preview=bool(reply.get("text")),
                            committed=bool(reply.get("turn_done")),
                            native_at=native_at,
                        )
                        if (
                            marker is not None
                            and reply.get("turn_done")
                            and native_at is None
                        ):
                            raise ValueError("Missing native endpoint timestamp")
                        if reply.get("issue") or reply.get("transcript_issue"):
                            metrics.failure(timeout=reply.get("issue") == "timeout")
                            raise RuntimeError("Feed failed")
                        received += count
                        if reply["turn_done"]:
                            assert reply["hearing"]["end_ms"] == round(
                                received * 1000 / rate
                            )
                            await verify_event(
                                service,
                                agent,
                                key,
                                reply,
                                len(agent.pending),
                                partial(metrics.receipt, packet),
                            )
                            expected.extend(reply["speech_events"])
                            report_extra["native_commits"] = len(agent.pending)
                        else:
                            assert not reply["speech_events"]
                        seq += 1
                        # Sample by audio time, including fast runs; no per-packet OS queries.
                        if received >= next_sample:
                            sample_resources()
                            next_sample = (received // (rate * 5) + 1) * rate * 5
                    sample_resources()
                    started = time.perf_counter()
                    tail = await d.action({"id": key, "kind": "finish", "seq": seq})
                    report_extra["finish_ms"] = round(
                        (time.perf_counter() - started) * 1000, 3
                    )
                    assert (
                        not tail.get("issue")
                        and not tail["speech_events"]
                        and not tail["turn_done"]
                    )
                    assert (
                        "hearing" not in tail or tail["hearing"]["boundary"] == "stop"
                    )
                    report_extra["tail_present"] = bool(tail["text"])
                finally:
                    await d.close()
                journal = Path(tmp) / (key + ".jsonl")
                records = (
                    journal.read_text(encoding="utf8").splitlines()
                    if journal.exists()
                    else []
                )
                assert [json.loads(line) for line in records] == expected
                report_extra.update(
                    status="passed",
                    native_commits=len(agent.pending),
                    journal_events=len(records),
                )
                print(
                    f"packets={seq} native_commits={len(agent.pending)} "
                    f"journal_events={len(records)} tail={report_extra['tail_present']}"
                )
    finally:
        if opt.profile_root:
            if old_profile is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = old_profile
        # No report is created for an invalid header or before the stream starts.
        if opt.metrics and "metrics" in locals() and metrics.origin is not None:
            write_report(opt.metrics, {**metrics.summary(), **report_extra})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--profile-root", type=Path)
    parser.add_argument(
        "--real", action="store_true", help="pace packets to the audio clock"
    )
    parser.add_argument("--metrics", type=Path, help="create a new local JSON report")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
