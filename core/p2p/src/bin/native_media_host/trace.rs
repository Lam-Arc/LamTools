use super::time_anchor::{capture_instant, HostAnchor};
use serde::Serialize;
use std::{
    fs::{self, OpenOptions},
    io::{self, Write},
    path::{Path, PathBuf},
    sync::{
        atomic::{AtomicU64, Ordering},
        mpsc::{self, SyncSender},
        OnceLock,
    },
    time::{Instant, SystemTime, UNIX_EPOCH},
};
use sunday_p2p::{
    iroh::endpoint::Connection,
    native_media_wire::{
        media_trace_flow_tag, media_transport_telemetry, MediaId, MediaTransportTelemetry,
    },
};

const LIMIT: u64 = 1024 * 1024;
const DEPTH: usize = 128;
const SCHEMA: u8 = 1;
const MAX_BATCH_FRAMES: usize = 16;
const ACTIVE: &str = "p2p.jsonl";
const PRIOR: &str = "p2p.previous.jsonl";
const VERSION: &str = env!("CARGO_PKG_VERSION");
const BUILD: Option<&str> = option_env!("SUNDAY_BUILD_REVISION");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct Correlation {
    run: [u8; 8],
    stream: u32,
}

impl Correlation {
    pub(super) fn read(headers: &reqwest::header::HeaderMap) -> Option<Self> {
        Self::parse(
            headers.get("X-Sunday-Media-Diagnostic-Id")?.as_bytes(),
            headers.get("X-Sunday-Media-Diagnostic-Ordinal")?.as_bytes(),
        )
    }

    fn parse(run: &[u8], stream: &[u8]) -> Option<Self> {
        let run: [u8; 8] = run.try_into().ok()?;
        if !run
            .iter()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(b))
            || stream.is_empty()
            || stream.len() > 10
            || stream[0] == b'0'
            || !stream.iter().all(u8::is_ascii_digit)
        {
            return None;
        }
        Some(Self {
            run,
            stream: std::str::from_utf8(stream).ok()?.parse().ok()?,
        })
    }

    fn run(&self) -> &str {
        std::str::from_utf8(&self.run).expect("validated ASCII")
    }
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
enum Stage {
    Admitted,
    Open,
    FirstFrame,
    FirstReadyAck,
    FirstSupersededAck,
    Close,
}

#[derive(Clone, Copy, Default, Serialize)]
#[serde(rename_all = "camelCase")]
struct Counts {
    frames: u64,
    framed_bytes: u64,
    ready_acks: u64,
    superseded_acks: u64,
}
struct Event {
    at_ms: u64,
    elapsed_ms: u64,
    host_anchor: Option<HostAnchor>,
    local: u64,
    stage: Stage,
    core: Option<Correlation>,
    flow_tag: Option<String>,
    reason: Option<&'static str>,
    counts: Counts,
}

impl Event {
    fn line(&self, dropped: u64) -> io::Result<Vec<u8>> {
        // Only a deliberately exposed 8-hex diagnostic tag, compile-time revision
        // and local counters are serialized. In particular no MediaId/PaintReceipt,
        // endpoint, path, error object, raw socket details, or media bytes.
        let build = BUILD
            .filter(|s| (7..=64).contains(&s.len()) && s.bytes().all(|b| b.is_ascii_hexdigit()));
        let mut value = serde_json::json!({
            "schema": SCHEMA, "source": "p2p", "event": self.stage,
            "utcMs": self.at_ms, "elapsedMs": self.elapsed_ms,
            "streamOriginHostUs": self.host_anchor.map(|a| a.origin_us),
            "streamOriginHostBracketUs": self.host_anchor.map(|a| a.bracket_us),
            "hostClock": self.host_anchor.map(|_| HostAnchor::CLOCK),
            "transport": "iroh_quic", "wire": "scv2", "packageVersion": VERSION,
            "localStream": self.local, "coreDiagnosticsHeaders": self.core.is_some(),
            "dropCount": dropped, "counts": self.counts,
        });
        if let Some(build) = build {
            value["build"] = build.into();
        }
        if let Some(core) = self.core {
            value["run"] = core.run().into();
            value["stream"] = core.stream.into();
        }
        if let Some(flow) = &self.flow_tag {
            value["flowTag"] = flow.clone().into();
        }
        if let Some(reason) = self.reason {
            value["reason"] = reason.into();
        }
        let mut bytes = serde_json::to_vec(&value)?;
        bytes.push(b'\n');
        Ok(bytes)
    }
}

enum Entry {
    Lifecycle(Event),
    Frames(FrameBatch),
}

impl Entry {
    fn frame_count(&self) -> u64 {
        match self {
            Self::Lifecycle(_) => 0,
            Self::Frames(batch) => batch.frames.len() as u64,
        }
    }

    fn line(&self, dropped: u64, dropped_frames: u64) -> io::Result<Vec<u8>> {
        match self {
            Self::Lifecycle(event) => event.line(dropped),
            Self::Frames(batch) => batch.line(dropped, dropped_frames),
        }
    }
}

struct Sink {
    queue: SyncSender<Entry>,
    serial: AtomicU64,
    drops: std::sync::Arc<DropCounters>,
}
#[derive(Default)]
struct DropCounters {
    entries: AtomicU64,
    frames: AtomicU64,
}

impl DropCounters {
    fn note(&self, frames: u64) {
        self.entries.fetch_add(1, Ordering::Relaxed);
        self.frames.fetch_add(frames, Ordering::Relaxed);
    }
}

impl Sink {
    fn push(&self, event: Entry) {
        if let Err(mpsc::TrySendError::Full(entry) | mpsc::TrySendError::Disconnected(entry)) =
            self.queue.try_send(event)
        {
            self.drops.note(entry.frame_count());
        }
    }
}

static SINK: OnceLock<Option<Sink>> = OnceLock::new();

fn safe_root(raw: PathBuf) -> Option<PathBuf> {
    if !raw.is_absolute() {
        return None;
    }
    let path = fs::canonicalize(raw).ok()?;
    #[cfg(windows)]
    if !matches!(path.components().next(), Some(std::path::Component::Prefix(p))
        if matches!(p.kind(), std::path::Prefix::Disk(_) | std::path::Prefix::VerbatimDisk(_)))
    {
        return None;
    }
    path.is_dir().then_some(path)
}

fn sink() -> Option<&'static Sink> {
    SINK.get_or_init(|| {
        let root = safe_root(std::env::var_os("SUNDAY_REMOTE_TRACE_DIR")?.into())?;
        let (queue, recv) = mpsc::sync_channel::<Entry>(DEPTH);
        let drops = std::sync::Arc::new(DropCounters::default());
        let worker_drops = std::sync::Arc::clone(&drops);
        std::thread::Builder::new()
            .name("sunday-media-trace".into())
            .spawn(move || {
                while let Ok(event) = recv.recv() {
                    let result = event
                        .line(
                            worker_drops.entries.load(Ordering::Relaxed),
                            worker_drops.frames.load(Ordering::Relaxed),
                        )
                        .and_then(|line| write_line(&root, &line, LIMIT));
                    if result.is_err() {
                        worker_drops.note(event.frame_count());
                    }
                }
            })
            .ok()?;
        Some(Sink {
            queue,
            drops,
            serial: AtomicU64::new(1),
        })
    })
    .as_ref()
}

fn length(p: &Path) -> io::Result<Option<u64>> {
    match fs::symlink_metadata(p) {
        Ok(m) if m.file_type().is_file() => Ok(Some(m.len())),
        Ok(_) => Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "trace expects ordinary files",
        )),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(e),
    }
}

fn write_line(root: &Path, line: &[u8], max: u64) -> io::Result<()> {
    let line_len = line.len() as u64;
    if line_len > max {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "trace record too large",
        ));
    }
    let current = root.join(ACTIVE);
    let previous = root.join(PRIOR);
    let current_len = length(&current)?;
    let previous_len = length(&previous)?;
    if previous_len.is_some_and(|len| len > max) {
        fs::remove_file(&previous)?;
    }
    if let Some(n) = current_len.filter(|n| n.saturating_add(line_len) > max) {
        if n <= max {
            if length(&previous)?.is_some() {
                fs::remove_file(&previous)?;
            }
            fs::rename(&current, &previous)?;
        } else {
            fs::remove_file(&current)?;
        }
    }
    OpenOptions::new()
        .create(true)
        .append(true)
        .open(current)?
        .write_all(line)
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum LocalOutcome {
    AcceptedByLocalQuic,
    LocalWriteTimeout,
    LocalWriteFailed,
    CancelledDuringLocalWrite,
    NotAttempted,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct FrameTimings {
    frame_seq: u64,
    payload_bytes: usize,
    framed_bytes: usize,
    keyframe: bool,
    new_proof: bool,
    core_read_us: u64,
    core_buffered_after_read_bytes: usize,
    local_write_start_us: Option<u64>,
    local_write_end_us: Option<u64>,
    // Bytes owned by Rust at the call boundary. Not a QUIC queue length.
    presented_to_local_write_bytes: Option<usize>,
    outcome: LocalOutcome,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct LinkSnapshot {
    sample_us: u64,
    #[serde(flatten)]
    route: MediaTransportTelemetry,
    // noQ 1.4.0 public path statistics expose cumulative totals and cwnd, not
    // STREAM reassembly/wire-ACK accounting. Never subtract unrelated totals.
    quic_in_flight_bytes: Option<u64>,
    quic_pending_send_bytes: Option<u64>,
    selected_path_cwnd_bytes: Option<u64>,
    selected_path_bandwidth_estimate_bps: Option<u64>,
    selected_path_mtu_bytes: Option<u16>,
    connection_quic_tx_bytes_total: u64,
    connection_quic_tx_packets_total: u64,
    connection_quic_lost_bytes_total: u64,
    connection_quic_lost_packets_total: u64,
}

impl LinkSnapshot {
    fn observe(conn: &Connection, sample_us: u64) -> Self {
        let overall = conn.stats();
        let route = media_transport_telemetry(conn);
        let open_paths = conn.paths();
        let mut selected = open_paths.iter().filter(|path| path.is_selected());
        let current = selected.next();
        let only_path = if selected.next().is_none() && conn.close_reason().is_none() {
            current.map(|path| path.stats())
        } else {
            None
        };
        Self {
            sample_us,
            route,
            quic_in_flight_bytes: None,
            quic_pending_send_bytes: None,
            selected_path_cwnd_bytes: only_path.map(|p| p.cwnd),
            selected_path_bandwidth_estimate_bps: only_path.and_then(|p| p.bandwidth_estimate),
            selected_path_mtu_bytes: only_path.map(|p| p.current_mtu),
            connection_quic_tx_bytes_total: overall.sent_bytes,
            connection_quic_tx_packets_total: overall.sent_packets,
            connection_quic_lost_bytes_total: overall.lost_bytes,
            connection_quic_lost_packets_total: overall.lost_packets,
        }
    }
}

struct FrameBatch {
    core: Option<Correlation>,
    flow_tag: String,
    origin_utc_us: u64,
    host_anchor: Option<HostAnchor>,
    local: u64,
    ordinal: u64,
    frames: Vec<FrameTimings>,
    transport: LinkSnapshot,
}

impl FrameBatch {
    fn line(&self, dropped: u64, frames_dropped: u64) -> io::Result<Vec<u8>> {
        let mut value = serde_json::json!({
            "schema": SCHEMA, "source": "p2p", "event": "video_send_batch",
            "flowTag": self.flow_tag, "timeBase": "stream_monotonic_us",
            "streamOriginUtcUs": self.origin_utc_us,
            "streamOriginHostUs": self.host_anchor.map(|a| a.origin_us),
            "streamOriginHostBracketUs": self.host_anchor.map(|a| a.bracket_us),
            "hostClock": self.host_anchor.map(|_| HostAnchor::CLOCK),
            "localStream": self.local, "batchOrdinal": self.ordinal,
            "dropCount": dropped, "framesDroppedTotal": frames_dropped,
            "transport": self.transport, "frames": self.frames
        });
        if let Some(core) = self.core {
            value["run"] = core.run().into();
            value["stream"] = core.stream.into();
        }
        let mut bytes = serde_json::to_vec(&value)?;
        bytes.push(b'\n');
        Ok(bytes)
    }
}

pub(super) struct FrameObserver<'a> {
    trace: &'a StreamTrace,
    link: &'a Connection,
    pending: Option<FrameTimings>,
    batch: Vec<FrameTimings>,
    sequence: u64,
}

impl FrameObserver<'_> {
    pub(super) fn core_read(&mut self, packet: &[u8], buffered_after: usize) {
        if self.trace.sink.is_none() || packet.len() < 33 {
            return;
        }
        self.pending = Some(FrameTimings {
            frame_seq: u64::from_be_bytes(packet[8..16].try_into().expect("fixed SCV2 header")),
            payload_bytes: packet.len() - 33,
            framed_bytes: packet.len(),
            keyframe: packet[16] == 1,
            new_proof: packet[16] == 1 && packet[17..33].iter().any(|&b| b != 0),
            core_read_us: self.trace.elapsed_us(),
            core_buffered_after_read_bytes: buffered_after,
            local_write_start_us: None,
            local_write_end_us: None,
            presented_to_local_write_bytes: None,
            outcome: LocalOutcome::NotAttempted,
        });
    }

    pub(super) fn before_local_write(&mut self) {
        if let Some(frame) = self.pending.as_mut() {
            frame.local_write_start_us = Some(self.trace.elapsed_us());
            frame.presented_to_local_write_bytes = Some(frame.framed_bytes);
        }
    }

    pub(super) fn end_local_write(&mut self, outcome: LocalOutcome) {
        if let Some(mut frame) = self.pending.take() {
            frame.local_write_end_us = frame.local_write_start_us.map(|_| self.trace.elapsed_us());
            frame.outcome = if frame.local_write_start_us.is_some() {
                outcome
            } else {
                LocalOutcome::NotAttempted
            };
            self.batch.push(frame);
            if self.batch.len() == MAX_BATCH_FRAMES {
                self.flush();
            }
        }
    }

    fn flush(&mut self) {
        if self.batch.is_empty() {
            return;
        }
        let (Some(sink), Some(flow_tag)) = (self.trace.sink, &self.trace.flow_tag) else {
            return;
        };
        self.sequence = self.sequence.saturating_add(1);
        let frames = std::mem::replace(&mut self.batch, Vec::with_capacity(MAX_BATCH_FRAMES));
        sink.push(Entry::Frames(FrameBatch {
            core: self.trace.core,
            flow_tag: flow_tag.clone(),
            origin_utc_us: self.trace.origin_utc_us,
            host_anchor: self.trace.host_anchor,
            local: self.trace.local,
            ordinal: self.sequence,
            frames,
            transport: LinkSnapshot::observe(self.link, self.trace.elapsed_us()),
        }));
    }
}

impl Drop for FrameObserver<'_> {
    fn drop(&mut self) {
        self.end_local_write(LocalOutcome::CancelledDuringLocalWrite);
        self.flush();
    }
}

fn utc_us() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_micros()
        .try_into()
        .unwrap_or(u64::MAX)
}

pub(super) struct StreamTrace {
    sink: Option<&'static Sink>,
    started: Instant,
    origin_utc_us: u64,
    host_anchor: Option<HostAnchor>,
    flow_tag: Option<String>,
    local: u64,
    core: Option<Correlation>,
    frames: AtomicU64,
    bytes: AtomicU64,
    ready: AtomicU64,
    superseded: AtomicU64,
    closed: bool,
}

impl StreamTrace {
    pub(super) fn admit(core: Option<Correlation>, generation: &MediaId) -> Self {
        let writer = sink();
        let (started, host_anchor) = capture_instant(writer.is_some());
        let origin_utc_us = if writer.is_some() { utc_us() } else { 0 };
        let trace = Self {
            sink: writer,
            local: writer.map_or(0, |s| s.serial.fetch_add(1, Ordering::Relaxed)),
            core,
            origin_utc_us,
            host_anchor,
            flow_tag: writer.map(|_| media_trace_flow_tag(generation)),
            frames: AtomicU64::new(0),
            bytes: AtomicU64::new(0),
            ready: AtomicU64::new(0),
            superseded: AtomicU64::new(0),
            started,
            closed: false,
        };
        trace.event(Stage::Admitted, None);
        trace
    }

    fn event(&self, stage: Stage, reason: Option<&'static str>) {
        if let Some(sink) = self.sink {
            let at_ms = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_millis() as u64;
            sink.push(Entry::Lifecycle(Event {
                at_ms,
                elapsed_ms: self.started.elapsed().as_millis() as u64,
                host_anchor: self.host_anchor,
                local: self.local,
                stage,
                core: self.core,
                flow_tag: self.flow_tag.clone(),
                reason,
                counts: Counts {
                    frames: self.frames.load(Ordering::Relaxed),
                    framed_bytes: self.bytes.load(Ordering::Relaxed),
                    ready_acks: self.ready.load(Ordering::Relaxed),
                    superseded_acks: self.superseded.load(Ordering::Relaxed),
                },
            }));
        }
    }

    fn elapsed_us(&self) -> u64 {
        self.started
            .elapsed()
            .as_micros()
            .try_into()
            .unwrap_or(u64::MAX)
    }

    pub(super) fn observe_frames<'a>(&'a self, link: &'a Connection) -> FrameObserver<'a> {
        FrameObserver {
            trace: self,
            link,
            pending: None,
            batch: Vec::new(),
            sequence: 0,
        }
    }

    pub(super) fn transport_open(&self) {
        self.event(Stage::Open, None);
    }

    pub(super) fn frame(&self, bytes: usize) {
        if self.sink.is_none() {
            return;
        }
        self.bytes.fetch_add(bytes as u64, Ordering::Relaxed);
        if self.frames.fetch_add(1, Ordering::Relaxed) == 0 {
            self.event(Stage::FirstFrame, None);
        }
    }

    pub(super) fn ack(&self, superseded: bool) {
        if self.sink.is_none() {
            return;
        }
        let (n, event) = if superseded {
            (&self.superseded, Stage::FirstSupersededAck)
        } else {
            (&self.ready, Stage::FirstReadyAck)
        };
        if n.fetch_add(1, Ordering::Relaxed) == 0 {
            self.event(event, None);
        }
    }

    pub(super) fn close(&mut self, reason: &'static str) {
        if self.closed {
            return;
        }
        self.closed = true;
        self.event(Stage::Close, Some(reason));
    }
}

impl Drop for StreamTrace {
    fn drop(&mut self) {
        self.close("broker_task_cancelled");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn correlation_accepts_only_diagnostic_shape() {
        let got = Correlation::parse(b"1a2b3c4d", b"4294967295").unwrap();
        assert_eq!(got.run(), "1a2b3c4d");
        assert_eq!(got.stream, u32::MAX);
        for (run, stream) in [
            (&b"xyz01234"[..], &b"1"[..]),
            (b"1A2b3c4d", b"1"),
            (b"1234567", b"1"),
            (b"abcdef01", b"0"),
            (b"abcdef01", b"01"),
            (b"abcdef01", b"4294967296"),
            (b"abcdef01", b"1\nxxx"),
            (b"abcdef01", b"+1"),
        ] {
            assert!(Correlation::parse(run, stream).is_none());
        }
    }

    #[test]
    fn records_keep_static_schema_and_drop_counts() -> io::Result<()> {
        let event = Event {
            at_ms: 20,
            elapsed_ms: 10,
            host_anchor: None,
            local: 3,
            stage: Stage::Close,
            core: Correlation::parse(b"deadbeef", b"2"),
            flow_tag: Some("12".repeat(12)),
            reason: Some("link_reset"),
            counts: Counts {
                frames: 42,
                framed_bytes: 9999,
                ready_acks: 2,
                superseded_acks: 1,
            },
        };
        let bytes = event.line(7)?;
        assert_eq!(bytes.last(), Some(&b'\n'));
        let p: serde_json::Value = serde_json::from_slice(&bytes)?;
        assert_eq!(p["event"], "close");
        assert_eq!(p["run"], "deadbeef");
        assert_eq!(p["stream"], 2);
        assert_eq!(p["reason"], "link_reset");
        assert_eq!(p["dropCount"], 7);
        assert_eq!(p["counts"]["readyAcks"], 2);
        assert_eq!(p["counts"]["supersededAcks"], 1);
        assert_eq!(p["counts"]["frames"], 42);
        assert_eq!(p["counts"]["framedBytes"], 9999);
        for k in [
            "peer",
            "session",
            "generation",
            "receipt",
            "address",
            "error",
            "body",
            "path",
        ] {
            assert!(p.get(k).is_none());
        }
        Ok(())
    }

    #[test]
    fn batch_has_only_bounded_scalar_timings_and_null_unavailable_quic_fields() -> io::Result<()> {
        let snap = LinkSnapshot {
            sample_us: 18,
            route: MediaTransportTelemetry::default(),
            quic_in_flight_bytes: None,
            quic_pending_send_bytes: None,
            selected_path_cwnd_bytes: None,
            selected_path_bandwidth_estimate_bps: None,
            selected_path_mtu_bytes: None,
            connection_quic_tx_bytes_total: 0,
            connection_quic_tx_packets_total: 0,
            connection_quic_lost_bytes_total: 0,
            connection_quic_lost_packets_total: 0,
        };
        let batch = FrameBatch {
            core: Correlation::parse(b"deadbeef", b"7"),
            ordinal: 2,
            local: 3,
            origin_utc_us: 11,
            host_anchor: Some(HostAnchor {
                origin_us: 801,
                bracket_us: [800, 803],
            }),
            flow_tag: "01".repeat(12),
            transport: snap,
            frames: vec![FrameTimings {
                frame_seq: 12,
                payload_bytes: 10,
                framed_bytes: 43,
                keyframe: true,
                new_proof: true,
                core_read_us: 14,
                core_buffered_after_read_bytes: 3,
                local_write_start_us: Some(15),
                local_write_end_us: Some(16),
                presented_to_local_write_bytes: Some(43),
                outcome: LocalOutcome::AcceptedByLocalQuic,
            }],
        };
        let (sender, _blocked_receiver) = mpsc::sync_channel(0);
        let sink = Sink {
            queue: sender,
            drops: Default::default(),
            serial: AtomicU64::new(1),
        };
        let data: serde_json::Value = serde_json::from_slice(&batch.line(7, 11)?)?;
        sink.push(Entry::Frames(batch));
        assert_eq!(sink.drops.entries.load(Ordering::Relaxed), 1);
        assert_eq!(sink.drops.frames.load(Ordering::Relaxed), 1);
        assert_eq!(data["event"], "video_send_batch");
        assert_eq!(data["flowTag"], "01".repeat(12));
        assert_eq!(data["run"], "deadbeef");
        assert_eq!(data["stream"], 7);
        assert_eq!(data["batchOrdinal"], 2);
        assert_eq!(data["streamOriginHostUs"], 801);
        assert_eq!(
            data["streamOriginHostBracketUs"],
            serde_json::json!([800, 803])
        );
        assert_eq!(data["hostClock"], "windows_qpc");
        assert_eq!(data["framesDroppedTotal"], 11);
        let first = &data["frames"][0];
        assert_eq!(first["frameSeq"], 12);
        assert_eq!(first["outcome"], "accepted_by_local_quic");
        assert_eq!(first["coreReadUs"], 14);
        assert_eq!(first["localWriteStartUs"], 15);
        assert_eq!(first["localWriteEndUs"], 16);
        assert_eq!(first["presentedToLocalWriteBytes"], 43);
        for name in ["quicInFlightBytes", "quicPendingSendBytes", "rttUs"] {
            assert!(data["transport"]
                .get(name)
                .is_some_and(serde_json::Value::is_null));
        }
        assert_eq!(data["transport"]["route"], "unknown");
        for k in [
            "peer",
            "session",
            "generation",
            "receipt",
            "address",
            "data",
        ] {
            assert!(first.get(k).is_none());
            assert!(data.get(k).is_none());
        }
        Ok(())
    }

    #[test]
    fn rotates_bounded_files_without_broken_records() -> io::Result<()> {
        let root = std::env::temp_dir().join(format!(
            "sunday-media-trace-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap_or_default()
                .as_nanos()
        ));
        fs::create_dir(&root)?;
        struct Guard(PathBuf);
        impl Drop for Guard {
            fn drop(&mut self) {
                let _ = fs::remove_file(self.0.join(ACTIVE));
                let _ = fs::remove_file(self.0.join(PRIOR));
                let _ = fs::remove_dir(&self.0);
            }
        }
        let _guard = Guard(root.clone());
        for x in [0, 1, 2, 3, 4] {
            write_line(&root, format!("{{\"i\":{x}}}\n").as_bytes(), 16)?;
        }
        assert_eq!(fs::read_to_string(root.join(ACTIVE))?, "{\"i\":4}\n");
        assert_eq!(
            fs::read_to_string(root.join(PRIOR))?,
            "{\"i\":2}\n{\"i\":3}\n"
        );
        assert!(write_line(&root, b"overly long trace record", 16).is_err());
        assert!(
            fs::metadata(root.join(ACTIVE))?.len() + fs::metadata(root.join(PRIOR))?.len() <= 32
        );
        Ok(())
    }
}
