"""Bounded, ordered return of original-viewer diagnostics over the paired control route.

The stream is a fresh client audit label, not a lease or device ID. Its rows can
be retransmitted under a *new current* grant to the same Windows/paired peer.
Metrics and elapsed clocks stay in their source domains; no content fields.
Failed opens without a grant use the same ledger but a disjoint stream key
and a smaller, phase-only schema bound to the current paired control peer.
"""

from __future__ import annotations

from hashlib import sha256
import json
import logging
from pathlib import Path
import sqlite3
from threading import Lock
import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


VERSION = "crossDeskDiagnosticsVersion"
LEASE_TAG = "crossDeskDiagnosticLeaseTag"
ENVELOPE = "crossDeskDiagnostics"
ATTEMPT_ENVELOPE = "crossDeskAttemptDiagnostics"
ATTEMPT_VERSION = "crossDeskAttemptDiagnosticsVersion"
MAX_SEQ = (1 << 53) - 1
MAX_STREAMS = 2048
MAX_BATCHES = 32768
RETAIN_SECONDS = 7 * 24 * 3600
# Native prefixes are literal source-stage names, not untrusted Android log strings.
NativeStage = Literal[
    "native-java-trust-preparing",
    "native-java-certificate-ready",
    "native-java-device-trust-ready",
    "native-java-wss-dial",
    "native-java-wss-verified",
    "native-java-join-submitted",
    "native-java-sdk-connected",
    "native-java-host-ready-requested",
    "native-java-first-video-traffic-sample",
    "native-java-first-decoder-sample",
    "native-java-surface-submit-returned",
    "native-java-session-ended",
    "native-java-owner-closed",
    "native-java-timeout",
    "native-java-sdk-create-failed",
    "native-java-wss-prepare-failed",
    "native-java-setup-failed",
    "native-java-admission-failed",
    "native-java-connect-failed",
    "native-java-wss-tls-failed",
    "native-java-wss-login-failed",
    "native-java-password-rejected",
    "native-java-remote-unresponsive",
    "native-java-peer-disconnected",
    "native-java-peer-failed",
    "native-java-remote-closed",
    "native-java-peer-not-found",
    "native-java-peer-unavailable",
    "native-java-peer-ended",
    "native-java-identity-write-failed",
    "native-java-host-key-changed",
    "native-java-surface-attach-failed",
    "native-java-sdk-connecting",
    "native-java-ice-gathering",
    "native-java-wss-closed",
    "native-java-wss-reconnecting",
    "native-java-wss-server-closed",
    "native-java-input-admitted",
    "native-java-input-revoked",
]
StartupStage = Literal[
    "request-start", "request-response", "request-failed", "native-open-start", "native-open-return",
    "native-open-failed", "native-first-submit", "native-ended", "stop-wait-start", "stop-wait-replied",
    "stop-wait-deadline", "stop-wait-failed", "replacement-rejected-context",
    "replacement-rejected-native-close", "replacement-rejected-receipt", "first-frame-timeout",
    "state-rpc-failed", "state-rpc-recovered", "android-link", "android-signer", "android-enroll",
    "android-trust", "android-bind", "android-signal-tunnel", "android-view-owner", "android-open",
    "viewport-deferred",
]

def lease_tag(session_id: str) -> str:
    return sha256(b"sunday-viewer-lease:" + session_id.encode("ascii")).hexdigest()[:24]


def core_media_tag(generation: str) -> str:
    return sha256(b"sunday-original-core:" + generation.encode("ascii")).hexdigest()[:24]


LeaseTag = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$", min_length=24, max_length=24)]
Ms = Annotated[int, Field(ge=0, le=86_400_000)]
Duration = Annotated[float, Field(ge=0, le=86_400_000, allow_inf_nan=False)]
Rate = Annotated[int, Field(ge=0, le=MAX_SEQ)]
Pixels = Annotated[int, Field(ge=1, le=32768)]
Loss = Annotated[int, Field(ge=0, le=1_000_000)]


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ms: Ms
    # Annotation only: retained on resend under a different current grant.
    # Neither the client value nor the logged tag can grant or extend access.
    leaseTag: LeaseTag | None = None

    @field_validator("leaseTag", mode="before")
    @classmethod
    def reject_explicit_null_lease_tag(cls, value):
        if value is None:
            raise ValueError("Invalid diagnostic lease tag")
        return value


class Phase(Row):
    kind: Literal["phase"]
    stage: StartupStage | NativeStage | Literal["viewer-closed", "diagnostics-overflow"]


class Gap(Row):
    kind: Literal["gap"]
    count: int = Field(ge=1, le=2_147_483_647)


class Media(Row):
    kind: Literal["media"]
    fps: Annotated[int, Field(ge=0, le=1000)] | None
    width: Pixels | None
    height: Pixels | None
    videoBps: Rate | None
    totalBps: Rate | None
    lossPpm: Loss | None
    rttMs: Duration | None
    frameMs: Duration | None
    route: Literal["direct", "relay", "mixed", "unknown"]
    srtp: bool | None
    sampleKind: Literal["sdk-report", "periodic"] | None = None
    reportRttMs: Duration | None = None
    videoTxBps: Rate | None = None
    audioRxBps: Rate | None = None
    audioTxBps: Rate | None = None
    dataRxBps: Rate | None = None
    dataTxBps: Rate | None = None
    totalTxBps: Rate | None = None
    audioLossPpm: Loss | None = None
    dataLossPpm: Loss | None = None
    totalLossPpm: Loss | None = None


class AttemptPhase(BaseModel):
    # Deliberately not Row: a pre-grant report never contains a lease tag,
    # SDK metrics, media, arbitrary error messages, or any session identifier.
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["phase"]
    stage: Literal[
        "device-open-start", "device-link-unavailable", "device-link-timeout",
        "device-link-aborted", "native-bridge-unavailable", "request-start",
        "request-response", "request-failed", "native-open-start", "native-open-return",
        "native-open-failed", "first-frame-timeout", "native-ended", "viewer-closed",
    ]
    ms: Ms


class _OrderedBatch[T](BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=1)
    stream: str = Field(pattern=r"^[0-9a-f]{24}$", min_length=24, max_length=24)
    firstSeq: int = Field(ge=1, le=MAX_SEQ)
    rows: list[T] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def end_in_range(self):
        if self.firstSeq + len(self.rows) - 1 > MAX_SEQ:
            raise ValueError("Out of sequence range")
        return self


class Batch(_OrderedBatch[Annotated[Phase | Media | Gap, Field(discriminator="kind")]]):
    """Reports requiring an active or recently retired diagnostic grant."""


class AttemptBatch(_OrderedBatch[AttemptPhase]):
    """Bounded startup reports from an authorized control peer without a grant."""


class Refused(Exception):
    def __init__(self, status, reason):
        self.status, self.reason = status, reason


class ViewerLedger:
    """A successful ACK commits rows and sequence together; replay is idempotent.

    SUNDAY_REMOTE_TRACE_DIR gives a durable sqlite journal, resumable across
    Core restarts; otherwise rows go to the existing Core lifecycle log and
    ordering survives changes of lease but not a Core restart. Never store
    a peer or session identifier. Only this diagnostics lock protects SQLite;
    it is independent of every media/session/control lock.
    """

    def __init__(self, path: Path | None, log: logging.Logger):
        self.path, self.log = path, log
        self._db = None
        self._lock = Lock()

    def _open(self):
        if self._db is None:
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.path) if self.path else ":memory:", timeout=2.0, check_same_thread=False)
            try:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS streams(
                        stream TEXT PRIMARY KEY, owner_tag BLOB NOT NULL, ack INTEGER NOT NULL, updated INTEGER NOT NULL);
                    CREATE INDEX IF NOT EXISTS streams_updated ON streams(updated);
                    CREATE TABLE IF NOT EXISTS batches(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, stream TEXT NOT NULL,
                        first_seq INTEGER NOT NULL, last_seq INTEGER NOT NULL, rows_json TEXT NOT NULL);
                    CREATE INDEX IF NOT EXISTS batch_stream ON batches(stream, last_seq);
                """)
            except BaseException:
                conn.close()
                raise
            self._db = conn
        return self._db

    def receive(self, peer: str, batch: Batch | AttemptBatch) -> dict:
        attempt = isinstance(batch, AttemptBatch)
        # A grant-bound wire label is exactly 24 lowercase hex digits. This
        # prefix can never alias it, including in a pre-existing database.
        stream = "attempt:" + batch.stream if attempt else batch.stream
        if attempt and self.path is None:
            # A sender may discard its only copy after our ACK. The diagnostic
            # memory-only fallback is for the older, grant-bound reports only.
            raise Refused(503, "Durable diagnostic storage unavailable")
        # Different stream labels for the same device are unlinkable in storage.
        # This equality token is never returned or printed; it is not authorization.
        owner = sha256((stream + ":" + peer).encode("ascii")).digest()
        first = batch.firstSeq
        end = first + len(batch.rows) - 1
        rows = [row.model_dump(exclude_unset=True) for row in batch.rows]
        now = int(time.time())
        publish = None
        try:
            with self._lock:
                db = self._open()
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute("SELECT owner_tag, ack FROM streams WHERE stream=?", (stream,)).fetchone()
                    if row is not None and row[0] != owner:
                        raise Refused(403, "Unavailable diagnostic stream")
                    ack = row[1] if row else 0
                    if first > ack + 1:
                        raise Refused(409, "Diagnostic sequence gap")
                    if first <= ack:
                        for known_first, known_last, known_json in db.execute(
                            "SELECT first_seq,last_seq,rows_json FROM batches WHERE stream=? "
                            "AND last_seq>=? AND last_seq<=? ORDER BY last_seq", (stream, first, end + 31)
                        ):
                            lo, hi = max(first, known_first), min(end, known_last)
                            if lo <= hi and rows[lo-first:hi-first+1] != json.loads(known_json)[lo-known_first:hi-known_first+1]:
                                raise Refused(409, "Conflicting diagnostic replay")
                    if end > ack:
                        if row is None:
                            # Only a fresh authorized stream can trigger retirement of stale ledger entries.
                            db.execute("DELETE FROM batches WHERE stream IN (SELECT stream FROM streams WHERE updated<?)", (now - RETAIN_SECONDS,))
                            db.execute("DELETE FROM streams WHERE updated<?", (now - RETAIN_SECONDS,))
                            if db.execute("SELECT COUNT(*) FROM streams").fetchone()[0] >= MAX_STREAMS:
                                raise Refused(429, "Diagnostic stream capacity")
                        tail = rows[ack + 1 - first:]
                        payload = json.dumps(tail, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
                        db.execute("INSERT INTO streams VALUES(?,?,?,?) ON CONFLICT(stream) DO UPDATE SET "
                                   "ack=excluded.ack, updated=excluded.updated", (stream, owner, end, now))
                        cursor = db.execute("INSERT INTO batches(stream,first_seq,last_seq,rows_json) VALUES(?,?,?,?)",
                                            (stream, ack + 1, end, payload))
                        # Bound retained rows without a table scan. Older committed ACKs remain valid.
                        db.execute("DELETE FROM batches WHERE id<=?", (cursor.lastrowid - MAX_BATCHES,))
                        publish = (stream, ack + 1, end, payload)
                        ack = end
                if publish is not None:
                    self.log.warning("crossdesk_viewer_diagnostics stream=%s firstSeq=%d ackedThrough=%d rows=%s", *publish)
            return {ATTEMPT_VERSION if attempt else VERSION: 1, "ackedThrough": ack}
        except (OSError, sqlite3.Error) as exc:
            # Never ACK I/O failure and never echo path, SQL, or request data.
            raise Refused(503, "Diagnostic storage unavailable") from exc
