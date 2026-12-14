"""Join an original native CrossDesk session under an existing Sunday remote lease.

The trusted launcher supplies the WSS actor callbacks; the browser and generic
Core HTTP proxy never supply WSS identities or a provider. Actors must not
perform network I/O under these callbacks: they enqueue into their own worker.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Callable


class CrossDeskJoinUnavailable(Exception):
    """A stale, unscoped, rejected or unavailable original native join."""


_PEER = re.compile(r"[0-9a-f]{64}")
_INTENT = re.compile(r"[0-9a-f]{32}")
_LEASE = re.compile(r"[A-Za-z0-9_-]{22}")
_MAX_PENDING = 32
_STARTUP_TTL = 20.0


@dataclass(frozen=True, slots=True, repr=False)
class CrossDeskApprovedJoin:
    peer: str
    session_id: str
    generation: str
    # Opaque object owned by the original WSS actor: exact live host/guest
    # socket+key, transmission, request id. Never deserialized from JSON.
    native_binding: object
    expires_at: float


@dataclass(frozen=True, slots=True, repr=False)
class _Pending:
    peer: str
    session_id: str
    native_binding: object
    expires_at: float


class CrossDeskPairingAuthority:
    def __init__(self, *, publish: Callable[[CrossDeskApprovedJoin], bool],
                 renew: Callable[[str, float], bool], withdraw: Callable[[str], None],
                 clock: Callable[[], float] = time.monotonic):
        self._publish = publish
        self._renew = renew
        self._withdraw = withdraw
        self._clock = clock
        self._lock = threading.Lock()
        self._offers: dict[str, _Pending] = {}
        self._active: CrossDeskApprovedJoin | None = None
        self._retiring = False
        self._withdraw_sent = False
        self._renew_in_flight: CrossDeskApprovedJoin | None = None

    def offer_from_verified_native_owner(self, peer: str, session_id: str, native_binding: object) -> str:
        """Issued over existing trusted native linkage after exact WSS verification.

        Only the in-process pairing/WSS owner calls this. UI, peer JSON, HTTP
        headers and the original dialog cannot invent or submit a binding.
        """
        if not (_PEER.fullmatch(peer) and _LEASE.fullmatch(session_id)) or native_binding is None:
            raise CrossDeskJoinUnavailable()
        with self._lock:
            moment = self._clock()
            self._offers = {k: row for k, row in self._offers.items() if row.expires_at > moment}
            if len(self._offers) >= _MAX_PENDING:
                raise CrossDeskJoinUnavailable()
            handle = secrets.token_hex(16)
            self._offers[handle] = _Pending(peer, session_id, native_binding, moment + _STARTUP_TTL)
            return handle

    def authorize_paired_join(self, *, peer: str, session_id: str, intent_handle: str,
                             core_expires_at: float) -> None:
        if not _INTENT.fullmatch(intent_handle):
            raise CrossDeskJoinUnavailable()
        with self._lock:
            row = self._offers.get(intent_handle)
            moment = self._clock()
            if (row is None or row.peer != peer or row.session_id != session_id
                    or not moment < min(row.expires_at, core_expires_at)):
                raise CrossDeskJoinUnavailable()
            # Never open a second concurrent backend or let another attempt
            # replace the selected original session without owner retirement.
            if self._active is not None:
                raise CrossDeskJoinUnavailable()
            del self._offers[intent_handle]  # failed publishes also cannot be replayed
            binding = CrossDeskApprovedJoin(peer, session_id, secrets.token_hex(16),
                                            row.native_binding, min(row.expires_at, core_expires_at))
            self._active = binding
            try:
                published = self._publish(binding)
            except Exception:
                # An actor might have queued before failing. Block overlap
                # until that exact generation is confirmed shut down.
                self._request_withdraw(binding)
                raise CrossDeskJoinUnavailable() from None
            if published is not True:
                # The trusted actor explicitly did not take ownership.
                self._active = None
                raise CrossDeskJoinUnavailable()

    def current_generation(self, peer: str, session_id: str) -> str | None:
        """Read the current owned Join grant only; never extend it."""
        with self._lock:
            item = self._active
            if (item is None or self._retiring or item.peer != peer or
                    item.session_id != session_id or item.expires_at <= self._clock()):
                return None
            return item.generation

    def extend_current(self, peer: str, session_id: str, core_expires_at: float) -> None:
        with self._lock:
            found = self._active
            if (found is None or self._retiring
                    or (found.peer, found.session_id) != (peer, session_id)):
                return
            moment = self._clock()
            if found.expires_at <= moment or core_expires_at <= moment:
                self._request_withdraw(found)
                return
            desired = min(core_expires_at, moment + _STARTUP_TTL)
            if desired - found.expires_at < 1.0 or self._renew_in_flight is found:
                return
            self._renew_in_flight = found

        # The original owner still serializes stdio; input queries must not wait
        # behind unrelated renewal I/O. In flight, only the old expiry is valid.
        renewed = False
        try:
            renewed = self._renew(found.generation, desired) is True
        except Exception:
            pass
        finally:
            with self._lock:
                if self._renew_in_flight is found:
                    self._renew_in_flight = None
                if self._active is found and not self._retiring:
                    if renewed and self._clock() < min(found.expires_at, desired):
                        self._active = CrossDeskApprovedJoin(peer, session_id, found.generation,
                                                             found.native_binding, desired)
                    else:
                        # No late acknowledgement can reactivate an old or
                        # expired generation, even if the wire write succeeded.
                        self._request_withdraw(found)

    def retire(self, peer: str, session_id: str) -> bool:
        # An acknowledgement is separate from disabling input immediately.
        # An unacknowledged revoke also keeps blocking every overlapping Join.
        with self._lock:
            self._offers = {token: row for token, row in self._offers.items()
                            if (row.peer, row.session_id) != (peer, session_id)}
            found = self._active
            if found is None or (found.peer, found.session_id) != (peer, session_id):
                return True
            self._request_withdraw(found)
            return self._withdraw_sent

    def _request_withdraw(self, found: CrossDeskApprovedJoin) -> None:
        self._retiring = True
        if self._withdraw_sent:
            return
        try:
            self._withdraw(found.generation)
        except Exception:
            # No further input or overlapping starts. Another trusted retire
            # can retry; actual native ownership is still awaiting closure.
            return
        self._withdraw_sent = True

    def retire_from_verified_native_owner(self, generation: str) -> None:
        """The trusted native owner reports a real close; stale close is inert."""
        with self._lock:
            found = self._active
            if found is not None and found.generation == generation:
                self._active = None
                self._retiring = False
                self._withdraw_sent = False
