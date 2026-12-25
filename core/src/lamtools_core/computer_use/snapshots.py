"""Bounded, window-scoped history of the model-visible UIA projection.

An explicit observation always enumerates the native provider. Events are hints,
not proof of an unchanged tree. Delta transfer only changes serialization.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import threading


@dataclass(frozen=True)
class Snapshot:
    token: str
    epoch: str
    version: int
    max_nodes: int
    rows: tuple[tuple[str, str], ...]
    complete: bool


@dataclass(frozen=True)
class Projection:
    mode: str
    snapshot: Snapshot
    base: str | None = None
    removed: tuple[str, ...] = ()
    updated: tuple[tuple[str, str], ...] = ()
    order: tuple[str, ...] | None = None
    reason: str | None = None

    def render(self) -> str:
        h = f"snapshot={self.snapshot.token} mode={self.mode}"
        if self.mode == "full":
            return "\n".join((h, *(line for _, line in self.snapshot.rows)))
        h += f" base={self.base}"
        lines = [h]
        lines.extend(f"- {ref}" for ref in self.removed)
        lines.extend(f"+ {line}" for _, line in self.updated)
        if self.order is not None:
            lines.append("order: " + " ".join(self.order))
        if len(lines) == 1:
            lines.append("unchanged")
        return "\n".join(lines)

    def apply(self, old: Snapshot) -> tuple[tuple[str, str], ...]:
        if self.mode == "full":
            return self.snapshot.rows
        if old.token != self.base:
            raise ValueError("snapshot base mismatch")
        rows = dict(old.rows)
        for ref in self.removed:
            rows.pop(ref)
        rows.update(self.updated)
        order = self.order if self.order is not None else tuple(rows)
        if set(order) != set(rows) or len(order) != len(rows):
            raise ValueError("invalid delta order")
        return tuple((ref, rows[ref]) for ref in order)


class SnapshotHistory:
    """One instance per controlling session; never retain native objects."""
    def __init__(self, capacity: int = 16):
        self._capacity = capacity
        self._history: OrderedDict[tuple[int, str], Snapshot] = OrderedDict()
        self._lock = threading.Lock()

    def observe(self, hwnd: int, tree: dict, max_nodes: int,
                rows: tuple[tuple[str, str], ...], base: str | None) -> Projection:
        epoch = tree.get("epoch")
        version = tree.get("version")
        native_snapshot = tree.get("snapshot")
        valid_identity = isinstance(epoch, str) and bool(epoch) and type(version) is int and type(native_snapshot) is int
        complete = (valid_identity and not tree.get("truncated") and
                    tree.get("event_before") == tree.get("event_after") and
                    len({ref for ref, _ in rows}) == len(rows))
        token = f"{epoch}:{version}:{native_snapshot}" if valid_identity else "unversioned"
        current = Snapshot(token, epoch or "", version if type(version) is int else 0, max_nodes, rows, complete)
        with self._lock:
            previous = self._history.get((hwnd, base)) if base is not None else None
            # A missing, stale, raced or truncated base can never claim unchanged.
            if valid_identity:
                self._history[(hwnd, token)] = current
                self._history.move_to_end((hwnd, token))
                while len(self._history) > self._capacity:
                    self._history.popitem(last=False)
            if (previous is None or not previous.complete or not current.complete or
                    previous.epoch != current.epoch or previous.version >= current.version or
                    previous.max_nodes != current.max_nodes):
                return Projection("full", current, reason="base_unavailable_or_incomplete" if base else None)
            old_rows, new_rows = dict(previous.rows), dict(rows)
            removed = tuple(ref for ref in old_rows if ref not in new_rows)
            updated = tuple((ref, line) for ref, line in rows if old_rows.get(ref) != line)
            # Dict insertion order after remove/update is the default transport order.
            next_order = tuple(ref for ref in old_rows if ref in new_rows) + tuple(ref for ref in new_rows if ref not in old_rows)
            desired = tuple(new_rows)
            patch = Projection("delta", current, base, removed, updated,
                               desired if desired != next_order else None)
            full = Projection("full", current, reason="delta_not_smaller")
            return patch if len(patch.render().encode()) < len(full.render().encode()) else full
