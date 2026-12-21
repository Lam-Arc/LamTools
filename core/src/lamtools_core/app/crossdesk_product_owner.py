"""Product owner of the original CrossDesk WSS. Not a WebSocket implementation.

The original server is a pinned project executable, owned through private
inherited pipes. Only the trusted Core may bind its socket observations to a
current Sunday control lease. No private identity material crosses this API.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .crossdesk_pairing import CrossDeskApprovedJoin, CrossDeskJoinUnavailable, CrossDeskPairingAuthority

_KEY = re.compile(r"[0-9a-f]{64}")
_HANDLE = re.compile(r"[0-9a-f]{32}")
_ALIAS = re.compile(r"[A-Za-z0-9_-]{1,32}")
_ID = re.compile(r"[0-9]{3,20}")
_LEASE = re.compile(r"[A-Za-z0-9_-]{22}")
_DOWN = object()
_OFFICIAL_PROFILE = {"mode": "official-crossdesk", "officialUseApproved": True}
_OFFICIAL_ENDPOINT = ("api.crossdesk.cn", 9099)


def _read_profile(project_file: Path) -> dict:
    if not project_file.is_absolute() or not project_file.is_file():
        raise ValueError("Invalid project CrossDesk owner configuration")
    try:
        with project_file.open("rb") as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            raise ValueError()
        doc = json.loads(raw.decode("utf-8-sig"))
        if type(doc) is not dict:
            raise ValueError()
        return doc
    except (ValueError, OSError):
        raise ValueError("Invalid project CrossDesk owner configuration") from None


@dataclass(frozen=True)
class OwnerConfig:
    executable: Path
    digest: str
    certs: Path
    database: Path
    logs: Path
    realm: str
    port: int
    advertised: tuple[str, int] | None = None
    stun_url: str | None = None

    @property
    def client_endpoint(self) -> tuple[str, int]:
        return self.advertised or (self.realm, self.port)

    @classmethod
    def load(cls, project_file: Path, *, _decoded: dict | None = None) -> OwnerConfig:
        doc = _read_profile(project_file) if _decoded is None else _decoded
        base = project_file.resolve().parent
        try:
            keys = {"executable", "sha256", "certsDir", "dbPath", "logDir", "realm", "port"}
            optional = set(doc) - keys
            if not keys <= set(doc) or not optional <= {"clientEndpoint", "irohTunnel", "stunUrl"}:
                raise ValueError()
            if "irohTunnel" in doc and (doc["irohTunnel"] is not True or "clientEndpoint" in doc
                                       or doc["realm"] != "127.0.0.1"):
                raise ValueError()
            stun = doc.get("stunUrl")
            if "stunUrl" in doc and (not isinstance(stun, str) or len(stun) > 256
                                    or not re.fullmatch(r"stun:[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*:[1-9][0-9]{0,4}", stun)
                                    or int(stun.rsplit(":", 1)[1]) > 65535):
                raise ValueError()
            def inside(key):
                rel = Path(doc[key])
                out = (base / rel).resolve()
                if rel.is_absolute() or not out.is_relative_to(base) or out == base:
                    raise ValueError()
                return out
            exe, certs, db, logs = map(inside, ("executable", "certsDir", "dbPath", "logDir"))
            if exe.name.lower() not in {"crossdesk_server.exe", "crossdesk_server"} or not exe.is_file():
                raise ValueError()
            if not certs.is_dir() or not db.parent.is_dir() or not logs.is_dir() or db.is_dir():
                raise ValueError()
            digest = doc["sha256"].lower()
            if not _KEY.fullmatch(digest): raise ValueError()
            port = doc["port"]
            if type(port) is not int or not 1024 <= port <= 65535: raise ValueError()
            realm = doc["realm"]
            if realm not in ("127.0.0.1", "localhost"):
                raise ValueError()
            # user:“UI 不变，远控链路整体移交 corssdesk 源码”+(原版 WSS 通过明确配置的 TLS 入口接收两端连接)
            advertised = None
            if "clientEndpoint" in doc:
                endpoint = doc["clientEndpoint"]
                if not isinstance(endpoint, dict) or set(endpoint) != {"realm", "port"}:
                    raise ValueError()
                host, client_port = endpoint["realm"], endpoint["port"]
                label = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                if (not isinstance(host, str) or len(host) > 253
                        or not re.fullmatch(rf"(?:{label}\.)+[A-Za-z](?:[A-Za-z0-9-]{{0,61}}[A-Za-z0-9])?", host)
                        or type(client_port) is not int or not 1 <= client_port <= 65535):
                    raise ValueError()
                advertised = host, client_port
            return cls(exe, digest, certs, db, logs, realm, port, advertised, stun)
        except (KeyError, TypeError, AttributeError, ValueError, OSError):
            raise ValueError("Invalid project CrossDesk owner configuration") from None

    def check_digest(self):
        with self.executable.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != self.digest:
            raise ValueError("CrossDesk owner executable pin mismatch")


class NativeActor:
    """One subprocess; on ambiguity deny control and retain it until reaped."""
    def __init__(self, config: OwnerConfig):
        self.cfg = config
        self._lock = threading.Lock()
        self._proc = None
        self._replies = queue.Queue(maxsize=2)
        self._closed = False
        self.last_exit_code = None
        # Local, fixed diagnostic only; process command/pipe errors are private.
        self.last_reap_status = None

    def start(self):
        with self._lock:
            if self._proc is not None or self._closed: raise CrossDeskJoinUnavailable()
            self.cfg.check_digest()
            env = {k: v for k, v in os.environ.items() if k.upper() in
                   {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ"}}
            # user:“跨网p2p吧？跟sundayM同一路径，也方便维护”+(音视频地址探测配置仍交给原版 CrossDesk)。
            if self.cfg.stun_url:
                env["CROSSDESK_ICE_SERVERS"] = json.dumps([{"urls": [self.cfg.stun_url]}])
            self._proc = p = subprocess.Popen(
                [str(self.cfg.executable), "--sunday-owned-stdio", str(self.cfg.port),
                 str(self.cfg.certs), str(self.cfg.database), str(self.cfg.logs)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=self.cfg.executable.parent, close_fds=True,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            threading.Thread(target=self._read, args=(p,), daemon=True,
                             name="sunday-crossdesk-owner-replies").start()
        try:
            if self.call("ready", timeout=15) is not True: raise CrossDeskJoinUnavailable()
        except BaseException:
            self.close()
            raise

    def _read(self, p):
        try:
            # This product mode reserves stdout exclusively for control and
            # sends ordinary original WSS logging elsewhere. Unexpected stdout
            # is a protocol failure, never a successful owner response.
            while line := p.stdout.readline(8193):
                if len(line)>8192 or not line.endswith(b"\n") or not line.startswith(b'{"sunday_owner":'):
                    break
                try: obj = json.loads(line)
                except (UnicodeError, ValueError): break
                if type(obj) is not dict or set(obj) != {"sunday_owner"}: break
                if self._closed or self._proc is not p: return
                self._replies.put_nowait(obj["sunday_owner"])
        except (ValueError, OSError, queue.Full):
            pass
        finally:
            if not self._closed and self._proc is p:
                try: self._replies.put_nowait(_DOWN)
                except queue.Full: pass

    @staticmethod
    def _confirmed_exit(p):
        try:
            return p.poll()
        except (OSError, ValueError):
            return None

    def _terminate_locked(self, *, graceful=False):
        # Logical revocation is immediate. It is deliberately distinct from
        # confirmation that the original, sole child actually exited.
        self._closed = True
        p = self._proc
        if p is None:
            return
        self.last_reap_status = "awaiting_exit_confirmation"
        try: p.stdin.close()
        except (OSError, ValueError): pass
        code = self._confirmed_exit(p)
        if code is None:
            try:
                code = p.wait(timeout=7 if graceful else .5)
            except subprocess.TimeoutExpired:
                # TerminateProcess / kill requesting teardown is not proof of
                # death, especially when Windows reports delayed termination.
                try: p.kill()
                except (OSError, ValueError): pass
                try: code = p.wait(timeout=2)
                except (subprocess.TimeoutExpired, OSError, ValueError): pass
            except (OSError, ValueError):
                pass
        if code is None:
            code = self._confirmed_exit(p)
        if code is None:
            # No late replies or new requests are usable. close() may retry
            # cleanup on this exact Popen, never a guessed or reused PID.
            return
        self.last_exit_code = code
        self.last_reap_status = "confirmed_exit"
        self._proc = None
        try: p.stdout.close()
        except (OSError, ValueError): pass

    def available_now(self) -> bool:
        # Read only the OS process state; never contend on the stdio RPC lock.
        p = self._proc
        if p is None or self._closed:
            return False
        try:
            return p.poll() is None and p is self._proc and not self._closed
        except (OSError, ValueError):
            return False

    def call(self, op, *, timeout=1.5, **fields):
        with self._lock:
            p = self._proc
            if self._closed or p is None: raise CrossDeskJoinUnavailable()
            try:
                if p.poll() is not None: raise OSError()
                # One small serialized request; original server never returns unbounded rows.
                p.stdin.write((json.dumps({"op": op, **fields}, separators=(",", ":"))+"\n").encode("ascii"))
                p.stdin.flush()
                result = self._replies.get(timeout=timeout)
                if result is _DOWN: raise OSError()
                return result
            except (ValueError, OSError, queue.Empty) as exc:
                self._terminate_locked()
                code = "deadline" if isinstance(exc, queue.Empty) else "protocol_or_exit"
                raise CrossDeskJoinUnavailable(f"Original owner {op} unavailable: {code}") from None

    def close(self):
        with self._lock:
            graceful = not self._closed
            self._closed = True
            p = self._proc
            if graceful and p is not None:
                try:
                    if p.poll() is None:
                        p.stdin.write(b'{"op":"stop"}\n')
                        p.stdin.flush()
                except (OSError, ValueError): pass
            self._terminate_locked(graceful=graceful)


@dataclass
class _Enrollment:
    key: str
    controller: str
    native_key: str | None = None
    confirmed: bool = False
    pending_until: float = 0.0


class ProductOwner:
    managed = False

    def __init__(self, actor: NativeActor, realm: str, port: int, *, clock: Callable = time.monotonic):
        self.actor, self.realm, self.port, self.clock = actor, realm, port, clock
        self._state = threading.Lock()
        self._host = None
        self._rows: dict[tuple[str, str], _Enrollment] = {}
        self._closed_generations = queue.Queue(maxsize=8)
        self.authority = CrossDeskPairingAuthority(publish=self._publish, renew=self._renew,
                                                   withdraw=self._withdraw, clock=clock)

    def start(self):
        self.actor.start()

    def close(self):
        self.actor.close()

    def register_host(self, host_alias, host_key):
        if not _ALIAS.fullmatch(host_alias) or not _KEY.fullmatch(host_key) or host_key == "0" * 64:
            raise CrossDeskJoinUnavailable()
        with self._state:
            if self._host not in (None, (host_alias, host_key)):
                raise CrossDeskJoinUnavailable()
            self._host = (host_alias, host_key)

    def forget(self, peer, session):
        with self._state: self._rows.pop((peer, session), None)
        self.flush_retired()

    def flush_retired(self):
        # Authority invokes withdrawal while holding its own non-reentrant lock.
        # Confirm native teardown only after that call unwinds.
        while True:
            try: gen = self._closed_generations.get_nowait()
            except queue.Empty: return
            self.authority.retire_from_verified_native_owner(gen)

    def enroll(self, peer, session, key):
        if not _KEY.fullmatch(peer) or not _LEASE.fullmatch(session) or not _KEY.fullmatch(key):
            raise CrossDeskJoinUnavailable()
        with self._state:
            if self._host is None:
                raise CrossDeskJoinUnavailable()
            ident = (peer, session)
            found = self._rows.get(ident)
            if found is None:
                if (len(self._rows) >= 32 or key == self._host[1] or
                    any(key in (other.key, other.native_key) for other in self._rows.values())):
                    raise CrossDeskJoinUnavailable()
                value = self.actor.call("enroll", loginPublicKey=key)
                if (not isinstance(value, str) or not _ID.fullmatch(value) or
                    value == self._host[0] or any(other.controller == value for other in self._rows.values())):
                    raise CrossDeskJoinUnavailable()
                found = self._rows[ident] = _Enrollment(key, value)
            if found.key != key:
                raise CrossDeskJoinUnavailable()
            return {"realm": self.realm, "port": self.port, "registeredControllerId": found.controller,
                    "registeredWssPublicKey": found.key, "transmissionId": self._host[0]}

    def bind(self, peer, session, native_key):
        if not _KEY.fullmatch(native_key) or native_key == "0" * 64:
            raise CrossDeskJoinUnavailable()
        with self._state:
            row = self._rows.get((peer, session))
            if (row is None or row.native_key not in (None, native_key) or self._host is None or
                native_key in (row.key, self._host[1]) or any(
                    native_key in (other.key, other.native_key) for other in self._rows.values() if other is not row)):
                raise CrossDeskJoinUnavailable()
            if row.native_key is None or (not row.confirmed and row.pending_until <= self.clock()):
                row.pending_until = self.clock() + 20.0
            row.native_key = native_key
            return {"accepted": True, "controllerId": row.controller, "nativeTrustPublicKey": native_key}

    def bound(self, peer, session, controller, native_key):
        with self._state:
            row = self._rows.get((peer, session))
            if row is None or row.native_key is None or (row.controller,row.native_key) != (controller,native_key):
                raise CrossDeskJoinUnavailable()
            if not row.confirmed and row.pending_until <= self.clock(): raise CrossDeskJoinUnavailable()
            row.confirmed = True

    def pairs(self, active):
        with self._state:
            return [{"registeredControllerId": row.controller, "nativeTrustPublicKey": row.native_key}
                    for key, row in self._rows.items() if key in active and row.native_key is not None
                    and (row.confirmed or row.pending_until > self.clock())]

    def intent(self, peer, session):
        self.flush_retired()
        with self._state:
            row = self._rows.get((peer, session))
            if not row or not row.confirmed or not self._host:
                raise CrossDeskJoinUnavailable()
            binding = self.actor.call("observe", hostAlias=self._host[0], hostLoginPublicKey=self._host[1],
                                      guestControllerId=row.controller, guestLoginPublicKey=row.key)
            if not isinstance(binding, str) or not _HANDLE.fullmatch(binding):
                raise CrossDeskJoinUnavailable()
        return self.authority.offer_from_verified_native_owner(peer, session, binding)

    def signal_actor_available(self) -> bool:
        # Nonblocking process observation, not an ACK or grant.
        return self.actor.available_now()

    def input_scope(self, peer, session):
        # This is a scope descriptor for the local native broker, not an
        # input authorization. Only the original host can prove DeviceTrust.
        if not self.signal_actor_available():
            raise CrossDeskJoinUnavailable()
        self.flush_retired()
        generation = self.authority.current_generation(peer, session)
        if generation is None:
            raise CrossDeskJoinUnavailable()
        with self._state:
            row = self._rows.get((peer, session))
            if row is None or not row.confirmed or row.native_key is None:
                raise CrossDeskJoinUnavailable()
            scope = {"generation": generation, "controllerId": row.controller,
                     "nativeTrustPublicKey": row.native_key}
        if (not self.signal_actor_available()
                or self.authority.current_generation(peer, session) != generation):
            raise CrossDeskJoinUnavailable()
        return scope

    def _ttl(self, expiry):
        return min(20_000, max(0, int((expiry-self.clock())*1_000)))

    def _publish(self, item: CrossDeskApprovedJoin):
        ttl = self._ttl(item.expires_at)
        return bool(ttl and self.actor.call("publish", binding=item.native_binding,
                                            generation=item.generation, ttlMs=ttl) is True)

    def _renew(self, generation, expiry):
        ttl = self._ttl(expiry)
        return bool(ttl and self.actor.call("renew", generation=generation, ttlMs=ttl) is True)

    def _withdraw(self, generation):
        if self.actor.call("revoke", generation=generation) is not True:
            raise CrossDeskJoinUnavailable()
        self._closed_generations.put_nowait(generation)


@dataclass
class _ManagedBinding:
    controller: str
    native_key: str
    generation: str
    pending_until: float
    confirmed: bool = False


class ManagedProductOwner:
    """Scope a registered CrossDesk controller to an existing Sunday lease.

    Authenticated native host registration is received only from the private
    broker. A client-asserted controller ID/key is *not* original authentication:
    the broker exposes a pairing grant and requires the original host to prove
    the same connected DeviceTrust instance before authorizing any input.
    The Core never owns public signaling, a credential, or a TURN allocation.
    """
    managed = True
    realm, port = _OFFICIAL_ENDPOINT

    def __init__(self, *, clock: Callable = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._host: tuple[str, str] | None = None
        self._rows: dict[tuple[str, str], _ManagedBinding] = {}
        self._opened = False
        # Interface for existing Core sessions. This is not the private WSS
        # actor's Join/withdrawal protocol, and its retry evidence is not reused.
        self.authority = self

    def start(self):
        with self._lock:
            self._opened = True

    def close(self):
        with self._lock:
            self._opened = False
            self._rows.clear()
            self._host = None

    def register_host(self, host_alias, host_key):
        if not _ID.fullmatch(host_alias) or not _KEY.fullmatch(host_key) or host_key == "0" * 64:
            raise CrossDeskJoinUnavailable()
        with self._lock:
            if not self._opened or self._host not in (None, (host_alias, host_key)):
                raise CrossDeskJoinUnavailable()
            self._host = (host_alias, host_key)

    def managed_target(self):
        with self._lock:
            if not self._opened or self._host is None:
                raise CrossDeskJoinUnavailable()
            return {"realm": self.realm, "port": self.port, "transmissionId": self._host[0]}

    def managed_bind(self, peer, session, controller, native_key):
        if (not _KEY.fullmatch(peer) or not _LEASE.fullmatch(session) or
                not _ID.fullmatch(controller) or not _KEY.fullmatch(native_key) or
                native_key == "0" * 64):
            raise CrossDeskJoinUnavailable()
        with self._lock:
            if (not self._opened or self._host is None or
                controller == self._host[0] or native_key == self._host[1]):
                raise CrossDeskJoinUnavailable()
            scope = (peer, session)
            row = self._rows.get(scope)
            if row is None:
                if len(self._rows) >= 32 or any(
                        controller == v.controller or native_key == v.native_key
                        for v in self._rows.values()):
                    raise CrossDeskJoinUnavailable()
                row = self._rows[scope] = _ManagedBinding(
                    controller, native_key, secrets.token_hex(16), self.clock() + 20.0)
            elif (row.controller, row.native_key) != (controller, native_key):
                raise CrossDeskJoinUnavailable()
            elif not row.confirmed and row.pending_until <= self.clock():
                row.pending_until = self.clock() + 20.0
            return {"accepted": True, "controllerId": row.controller,
                    "nativeTrustPublicKey": row.native_key}

    def bound(self, peer, session, controller, native_key):
        with self._lock:
            row = self._rows.get((peer, session))
            if (not self._opened or self._host is None or row is None or
                (row.controller, row.native_key) != (controller, native_key) or
                (not row.confirmed and row.pending_until <= self.clock())):
                raise CrossDeskJoinUnavailable()
            row.confirmed = True

    def pairs(self, active):
        with self._lock:
            if not self._opened or self._host is None:
                return []
            now = self.clock()
            return [{"registeredControllerId": row.controller, "nativeTrustPublicKey": row.native_key}
                    for lease, row in self._rows.items() if lease in active
                    and (row.confirmed or row.pending_until > now)]

    def input_scope(self, peer, session):
        # A same-lease descriptor for the original native read, never a positive
        # witness by itself. The broker checks the current host generation too.
        with self._lock:
            row = self._rows.get((peer, session))
            if not self._opened or self._host is None or row is None or not row.confirmed:
                raise CrossDeskJoinUnavailable()
            return {"generation": row.generation, "controllerId": row.controller,
                    "nativeTrustPublicKey": row.native_key}

    def signal_actor_available(self):
        # There is no local signaling actor. Only the native broker judges
        # authenticated original WSS readiness and clears grants on host loss.
        return self._opened

    def extend_current(self, peer, session, core_expires_at):
        # Core's existing timer and checked active snapshot own this scope.
        # Never pretend to renew a remote WSS admission.
        return None

    def retire(self, peer, session):
        self.forget(peer, session)
        # Do not issue the old fast-recovery receipt for a public WSS socket.
        # The local row's removal is not an original WSS withdrawal ACK.
        return False

    def forget(self, peer, session):
        with self._lock:
            self._rows.pop((peer, session), None)


def configured_owner(environ=None):
    env = os.environ if environ is None else environ
    if env.get("SUNDAY_REMOTE_BACKEND") != "crossdesk-original":
        return None
    file = env.get("SUNDAY_CROSSDESK_OWNER_CONFIG")
    if not file:
        raise ValueError("CrossDesk original backend needs an explicit project owner config")
    path = Path(file)
    doc = _read_profile(path)
    if (set(doc) == _OFFICIAL_PROFILE.keys() and
        doc["mode"] == _OFFICIAL_PROFILE["mode"] and doc["officialUseApproved"] is True):
        return ManagedProductOwner()
    config = OwnerConfig.load(path, _decoded=doc)
    return ProductOwner(NativeActor(config), *config.client_endpoint)
