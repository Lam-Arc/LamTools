"""Process-owned, durable sub-agent lifecycle and mailbox supervision."""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import inspect
import json
import logging
import re
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Literal
from weakref import WeakKeyDictionary, WeakValueDictionary

from lamtools_core.app.rust_db import (
    RustCoreDb,
    RustDbError,
    acquire_rust_db_for_path,
    release_rust_db_for_path,
)
from lamtools_core.config.model_store import ModelStore
from lamtools_core.llm import REASONING_LEVELS
from lamtools_core.runtime_owner import (
    LIVE_RUN_STATES,
    is_own_token,
    owner_is_live,
    owner_token,
    read_owner,
)

_logger = logging.getLogger(__name__)

#: A member run that exceeds this wall-clock budget is presumed hung.  The
#: watchdog (every 15s) marks it failed and notifies the parent; without a
#: bound a blocked provider call kept a member "running" indefinitely.
SUB_AGENT_MAX_RUN_SECONDS = 2 * 60 * 60

#: Upper bounds for member work.  A per-session cap keeps one supervisor from
#: spawning an unbounded number of model calls; the registry cap bounds how
#: many idle supervisors (each with a runner and MCP registry) stay resident.
SUB_AGENT_MAX_CONCURRENT_RUNS = 8
SUB_AGENT_MAX_SUPERVISORS = 64
# 成员库的同步 sqlite3 忙等上限：默认 5 秒会把事件循环（以及连接池超时计时）冻住。
SUB_AGENT_SQLITE_TIMEOUT_SECONDS = 2.0

SUB_AGENT_TYPES = ("consider", "execute")
# 允许中文名字（例如「张前端」这类稳定称呼），仍须以小写拉丁字母或汉字开头。
SUB_AGENT_NAME_PATTERN = re.compile(r"^[a-z\u4e00-\u9fff][a-z0-9_\u4e00-\u9fff]{0,63}$")
_REASONING_ALIASES = {"xh": "xhigh"}

#: Optional process-wide sink that mirrors every durable member record into the
#: turn-control read model (``core_agent_runs``). It is a projection, not a
#: second authority: ``sub_agents.sqlite3`` still owns mailboxes and recovery,
#: while snapshots/recovery can query one cross-thread table.
_agent_run_store_factory: Callable[[], Any] | None = None


def set_agent_run_store_factory(factory: Callable[[], Any] | None) -> None:
    global _agent_run_store_factory
    _agent_run_store_factory = factory


def _agent_run_from_record(parent_thread_id: str, record: "SubAgentRecord") -> Any:
    from .turn.model import AgentRun

    turn_id = str(record.source_turn_id or "")
    if not turn_id and record.source_run_id:
        turn_id = f"{parent_thread_id}:turn:{record.source_run_id}"
    if not turn_id:
        turn_id = f"{parent_thread_id}:turn:member:{record.name}"
    return AgentRun(
        agent_run_id=f"{parent_thread_id}:agent:{record.name}",
        parent_turn_id=turn_id,
        parent_thread_id=parent_thread_id,
        parent_run_id=str(record.source_run_id or ""),
        name=record.name,
        type=record.type,
        model_id=record.model_id,
        reasoning_level=record.reasoning_level,
        status=record.status,  # type: ignore[arg-type]
        lease_until_ms=int(record.lease_until * 1000) if record.lease_until else 0,
        sub_session_id=record.sub_session_id,
        source_call_id=record.source_call_id,
        source_run_id=record.source_run_id,
        source_turn_id=record.source_turn_id,
        summary=record.summary,
        started_at_ms=int(record.started_at * 1000) if record.started_at else 0,
        completed_at_ms=int(record.completed_at * 1000) if record.completed_at else 0,
        elapsed_ms=int(record.elapsed_ms or 0),
        metadata={"runtime_owner": dict(record.runtime_owner or {})},
    )
_child_identity: contextvars.ContextVar[tuple["SubAgentSupervisor", str, str] | None] = (
    contextvars.ContextVar("lamtools_sub_agent_identity", default=None)
)
_child_invocation_id: contextvars.ContextVar[str] = contextvars.ContextVar(
    "lamtools_sub_agent_invocation_id", default=""
)


@dataclass
class SubAgentRecord:
    parent_thread_id: str
    type: str
    name: str
    model_id: str
    reasoning_level: str
    status: str
    summary: str = ""
    started_at: float | None = None
    completed_at: float | None = None
    elapsed_ms: int | None = None
    sub_session_id: str = ""
    source_call_id: str = ""
    source_run_id: str = ""
    source_turn_id: str = ""
    source_message_id: str = ""
    source_part_id: str = ""
    runtime_owner: dict[str, Any] = field(default_factory=dict)
    #: Absolute wall-clock deadline for the current run.  A member with no
    #: lease never expires; a run that exceeds it is marked failed by the
    #: watchdog instead of showing "running" forever.
    lease_until: float = 0.0
    # user:“修 问题严重的话 就重新设计”+(每次执行与控制动作使用持久令牌，使旧结果失去写入权)。
    execution_token: str = ""
    # user:“给我把 2 阶段做完，前端除外”+(成员持久捕获执行目录，不改变项目/模型配置根)。
    execution_directory: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SubAgentOperationResult:
    """Transient lifecycle semantics paired with a durable sub-agent record."""

    record: SubAgentRecord
    lifecycle_action: Literal["created", "enabled", "closed", "deleted"]

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.record.to_dict(),
            "lifecycle_action": self.lifecycle_action,
        }


def validate_name(value: object) -> str:
    name = str(value or "")
    if not SUB_AGENT_NAME_PATTERN.fullmatch(name):
        raise ValueError("name must match ^[a-z][a-z0-9_]{0,63}$")
    return name


def validate_type(value: object) -> str:
    candidate = str(value or "")
    if candidate not in SUB_AGENT_TYPES:
        raise ValueError("type must be exactly 'consider' or 'execute'")
    return candidate


def validate_reasoning(value: object) -> str:
    normalized = str(value or "").strip().lower()
    candidate = _REASONING_ALIASES.get(normalized, normalized)
    if candidate not in REASONING_LEVELS:
        raise ValueError("reasoning_level must be one of off, light, medium, high, xhigh, max")
    return candidate


def _display_keys(model: Any) -> set[str]:
    """Case-folded human-facing labels a model may be referred to by.

    The label the running agent actually sees is the ``<provider>/<display_name>``
    form rendered by the desktop model-display resolver, so the bare display
    name, the provider-prefixed label and the provider_id-prefixed label are all
    accepted as display references.  Labels are compared case-insensitively
    because models commonly echo them lower-cased; uniqueness still decides
    between a single hit and an ambiguous rejection.
    """
    display = (model.display_name or "").strip()
    if not display:
        return set()
    keys = {display}
    provider = (model.provider or "").strip()
    if provider:
        keys.add(f"{provider}/{display}")
    provider_id = (model.provider_id or "").strip()
    if provider_id:
        keys.add(f"{provider_id}/{display}")
    return {key.casefold() for key in keys}


def _model_option_label(model: Any) -> str:
    """Render one selectable model as ``"<real model_id>" (<display label>)``.

    The real model id leads because that is the value the caller should use;
    the display label is kept only as a human-readable note.
    """
    real_id = model.model_id or model.id
    display = (model.display_name or "").strip()
    provider = (model.provider or model.provider_id or "").strip()
    label = f"{provider}/{display}" if provider and display else display
    if label and label != real_id:
        return f'"{real_id}" ({label})'
    return f'"{real_id}"'


def _available_models_hint(models: list[Any], *, limit: int = 50) -> str:
    """Comma-separated selectable model ids (display labels in parentheses)."""
    options = [_model_option_label(model) for model in models[:limit]]
    text = ", ".join(options)
    if len(models) > limit:
        text += f", …(+{len(models) - limit} more)"
    return text


def resolve_model_id(value: object, *, work_root: str | Path | None = None) -> str:
    """Resolve a model reference to the canonical real ``model_id``.

    Order: an exact real model id (upstream ``model_id`` or record id) wins; a
    human-readable display label matches only when it identifies exactly one
    model.  An ambiguous label or an unknown reference fails with a message
    that lists the real model ids, so the caller can correct itself in one step
    instead of guessing again.
    """
    ref = str(value or "").strip()
    if not ref:
        raise ValueError("model is required")
    models = ModelStore().list_sync(work_root=str(work_root) if work_root else None)
    if not models:
        raise ValueError("model is required: no models are configured")
    # 1) Exact real model id (upstream model_id or the record id) — highest priority.
    exact = [model for model in models if ref == model.model_id or ref == model.id]
    if len(exact) == 1:
        return exact[0].model_id
    if len(exact) > 1:
        raise ValueError(
            f"model reference is ambiguous: {ref!r} matches "
            f"{len(exact)} models ({_available_models_hint(exact)}); "
            "use a unique model_id"
        )
    # 2) A display label may match (case-insensitively), but only when it is
    #    unambiguous; 3) a duplicated label is rejected with every colliding
    #    candidate listed.
    display = [model for model in models if ref.casefold() in _display_keys(model)]
    if len(display) == 1:
        return display[0].model_id
    if len(display) > 1:
        raise ValueError(
            f"model display label is ambiguous: {ref!r} matches "
            f"{len(display)} models ({_available_models_hint(display)}); "
            "use an exact model_id"
        )
    # 4) Nothing matched — hand back the selectable real model ids.
    raise ValueError(
        f"unknown model: {ref}. Available model IDs: {_available_models_hint(models)}"
    )


def _result_status(result: Any) -> str:
    decision = str(getattr(result, "decision", "done") or "done").strip().lower()
    error = str(getattr(result, "error", "") or "").strip().lower()
    if error == "paused":
        # The kernel parked this child on a session pause. ``paused`` is taken:
        # for a member it already means "parked at a human boundary" (a
        # question), and the two must stay distinguishable in the record.
        return "suspended"
    if decision == "wait":
        return "paused"
    if decision in {"cancelled", "canceled", "interrupted"}:
        return "interrupted"
    if decision in {"failed", "error"} or getattr(result, "error", ""):
        return "failed"
    return "idle"


def _owned_elsewhere(record: SubAgentRecord) -> bool:
    """Whether a live owner other than this process still runs the member.

    A record with no local drive task but this process's own owner token is not
    "owned elsewhere": this process already released the drive (Stop, close, or
    a finished run), so the member is free for takeover. Another host's or a
    different process's live token must still be refused.
    """
    return owner_is_live(record.runtime_owner) and not is_own_token(record.runtime_owner)


class SubAgentSupervisor:
    """Long-lived owner for one parent's named child agents.

    SQLite is deliberately separate from the turn checkpoint transaction: a
    parent turn can finish while a child continues, and mailbox writes must not
    depend on a soon-to-be-disposed turn/MCP registry.
    """

    def __init__(
        self,
        *,
        parent_thread_id: str,
        runner: Any,
        database_path: str | Path,
        agent_run_store: Any | None = None,
    ) -> None:
        self.parent_thread_id = str(parent_thread_id)
        self.runner = runner
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self._agent_run_store = agent_run_store
        if self._agent_run_store is None and _agent_run_store_factory is not None:
            try:
                self._agent_run_store = _agent_run_store_factory()
            except BaseException:
                self._agent_run_store = None
        self._agent_run_tasks: set[asyncio.Task[Any]] = set()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        # Member runs executed inline by the caller (an answered question or
        # approval continuation). They are not drive tasks, but a Stop must be
        # able to cancel them like any other member work.
        self._inline_tasks: dict[str, asyncio.Task[Any]] = {}
        # Serializes every writer of one child session: drive tasks, answered
        # questions and approval continuations.  The runner's own lock is per
        # runner instance, and a continuation is built from a different runner,
        # so it cannot provide this guarantee.
        self._agent_locks: dict[str, asyncio.Lock] = {}
        self._run_semaphore = asyncio.Semaphore(SUB_AGENT_MAX_CONCURRENT_RUNS)
        self._resume_names: set[str] = set()
        self._pending_prompts: dict[str, str] = {}
        # Continuation text for a scheduled resume. ``None`` means "use the
        # runner's default (interruption-aware) text"; a user pause schedules
        # ``""`` for a pure continuation from committed history.
        self._resume_prompts: dict[str, str | None] = {}
        # Session-level pause signal shared with every child kernel this
        # supervisor drives. Set = the user paused the session; cleared = the
        # session continues.
        self._pause_event: asyncio.Event | None = None
        # Mailbox rows are the queue. These sets only reserve offers within one
        # invocation; unacknowledged rows survive process exit/checkpoint failure.
        self._offered_mail: dict[str, set[str]] = {}
        self._initial_mail_ids: dict[str, list[str]] = {}
        # member -> (call_id, run_id, turn_id) of the instruction it is executing.
        # A supplement consumed at a step boundary takes over this slot so the
        # child's following events nest under the supplement, not under the call
        # that opened the turn.
        self._child_sources: dict[str, tuple[str, str, str]] = {}
        self._provider_messages_by_invocation: dict[str, set[str]] = {}
        self._closed = False
        self._initializing = False
        self._owned_runner: Any | None = None
        # Session-scoped activity signal: set on every member state change that a
        # parent run may be waiting for (completion, failure, close, orphan).
        self._activity = asyncio.Event()
        # The turn whose "members still running" fact is currently published
        # (recorded by the kernel loop when it publishes it at a turn terminal),
        # so the fact can be retracted for that same turn once the last member
        # it named finishes. Empty when no such fact is outstanding.
        self._member_wait_turn_id = ""
        # user:“开始”+(复用或按路径引用计数打开 Rust WAL 数据库引擎，消除事件循环同步 sqlite3 阻塞)。
        self._rust_db, self._owns_rust_db_ref = acquire_rust_db_for_path(self.database_path, strict=True)
        try:
            self._init_db()
        except BaseException:
            self.release_db()
            raise

    def _active_rust_db(self) -> RustCoreDb | None:
        if self._rust_db is not None and self._rust_db.is_active:
            return self._rust_db
        return None

    def release_db(self) -> None:
        if getattr(self, "_owns_rust_db_ref", False):
            self._owns_rust_db_ref = False
            release_rust_db_for_path(self.database_path)
        self._rust_db = None

    def _raw_sub_agent_rows(self) -> list[sqlite3.Row]:
        with self._connection() as db:
            return db.execute(
                "SELECT name,payload FROM sub_agents WHERE parent_thread_id=? ORDER BY name",
                (self.parent_thread_id,),
            ).fetchall()

    def update_runner(self, runner: Any) -> None:
        self.runner = runner

    def execution_token(self, name: str) -> str:
        return self._required(validate_name(name)).execution_token

    def result_is_current(self, name: str, token: str) -> bool:
        record = self._load(validate_name(name))
        return bool(record and record.execution_token == token
                    and record.status not in {"terminated", "closed", "deleted"})

    def agent_lock(self, name: str) -> asyncio.Lock:
        key = str(name or "")
        lock = self._agent_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._agent_locks[key] = lock
        return lock

    def has_active_work(self) -> bool:
        return self._initializing or any(not task.done() for task in self._tasks.values()) or any(
            not task.done() for task in self._inline_tasks.values()
        )

    def _connect(self) -> sqlite3.Connection:
        # user:“覆盖异常中断、任务取消、超时、并发竞争、数据库断连及应用退出等场景”+(成员库是同步 sqlite3，
        # 默认忙等 5 秒且跑在事件循环线程上，一次锁等待会把整个应用连同连接池计时一起冻住)。
        connection = sqlite3.connect(
            self.database_path,
            timeout=SUB_AGENT_SQLITE_TIMEOUT_SECONDS,
        )
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        """A short-lived connection that commits (or rolls back) **and closes**.

        sqlite3's own connection context manager only commits — it never closes
        the handle — so ``with self._connect() as db`` leaked one connection per
        call, for the life of the process (2026-09-25 audit P3).
        """
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _init_db(self) -> None:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            rust_db.call_sync("sub_agent_init_db")
            return
        with self._connection() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sub_agents (
                  parent_thread_id TEXT NOT NULL, name TEXT NOT NULL, payload TEXT NOT NULL,
                  PRIMARY KEY(parent_thread_id, name)
                )
                """
            )
            mailbox_columns = {
                str(row["name"])
                for row in db.execute("PRAGMA table_info(sub_agent_mailbox)").fetchall()
            }
            if mailbox_columns and "message_key" not in mailbox_columns:
                db.execute("ALTER TABLE sub_agent_mailbox RENAME TO sub_agent_mailbox_legacy")
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sub_agent_mailbox (
                  id TEXT PRIMARY KEY, parent_thread_id TEXT NOT NULL, name TEXT NOT NULL,
                  direction TEXT NOT NULL, body TEXT NOT NULL, digest TEXT NOT NULL,
                  message_key TEXT NOT NULL, created_at REAL NOT NULL, delivered_at REAL,
                  tags TEXT NOT NULL DEFAULT '', wake INTEGER NOT NULL DEFAULT 0,
                  wake_count INTEGER NOT NULL DEFAULT 0,
                  source_call_id TEXT NOT NULL DEFAULT '',
                  source_run_id TEXT NOT NULL DEFAULT '',
                  source_turn_id TEXT NOT NULL DEFAULT '',
                  UNIQUE(parent_thread_id, name, direction, message_key)
                )
                """
            )
            if mailbox_columns and "message_key" not in mailbox_columns:
                db.execute(
                    """
                    INSERT OR IGNORE INTO sub_agent_mailbox(
                      id,parent_thread_id,name,direction,body,digest,message_key,created_at,delivered_at
                    )
                    SELECT id,parent_thread_id,name,direction,body,digest,id,created_at,delivered_at
                    FROM sub_agent_mailbox_legacy
                    """
                )
                db.execute("DROP TABLE sub_agent_mailbox_legacy")
            # user:“消息需带tag，若带有唤醒tag，则将其唤醒”+(旧库就地补列：语义标签、
            # 唤醒标记与已唤醒次数；既有行默认不唤醒，历史未投递事件由
            # migrate_pending_member_events_to_wake 一次性转成唤醒消息。)
            present_mailbox_columns = {
                str(row["name"])
                for row in db.execute("PRAGMA table_info(sub_agent_mailbox)").fetchall()
            }
            for column, ddl in (
                ("tags", "ALTER TABLE sub_agent_mailbox ADD COLUMN tags TEXT NOT NULL DEFAULT ''"),
                ("wake", "ALTER TABLE sub_agent_mailbox ADD COLUMN wake INTEGER NOT NULL DEFAULT 0"),
                (
                    "wake_count",
                    "ALTER TABLE sub_agent_mailbox ADD COLUMN wake_count INTEGER NOT NULL DEFAULT 0",
                ),
                # user:“修”+(补充消息要带着送达它的那次父调用：界面按这个调用给
                # 子代理事件认亲，缺了它补充只能排在它触发的输出后面)。
                (
                    "source_call_id",
                    "ALTER TABLE sub_agent_mailbox ADD COLUMN source_call_id TEXT NOT NULL DEFAULT ''",
                ),
                (
                    "source_run_id",
                    "ALTER TABLE sub_agent_mailbox ADD COLUMN source_run_id TEXT NOT NULL DEFAULT ''",
                ),
                (
                    "source_turn_id",
                    "ALTER TABLE sub_agent_mailbox ADD COLUMN source_turn_id TEXT NOT NULL DEFAULT ''",
                ),
            ):
                if column not in present_mailbox_columns:
                    db.execute(ddl)
            db.execute(
                "CREATE INDEX IF NOT EXISTS sub_agent_mailbox_wake "
                "ON sub_agent_mailbox(parent_thread_id, direction, delivered_at, wake)"
            )
            # 成员状态变化事件：与「成员来信」邮箱分开存放，避免改变既有
            # 邮箱语义；事件按 event_key 幂等，投递状态由 delivered_at 记录。
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sub_agent_events (
                  id TEXT PRIMARY KEY, parent_thread_id TEXT NOT NULL, name TEXT NOT NULL,
                  payload TEXT NOT NULL, event_key TEXT NOT NULL, created_at REAL NOT NULL,
                  delivered_at REAL,
                  UNIQUE(parent_thread_id, event_key)
                )
                """
            )

    async def recover(self) -> None:
        """Converge orphaned process-owned work after application restart."""
        interrupted: list[SubAgentRecord] = []
        async with self._lock:
            # The registry is shared with CLI/other hosts. Never reap work still
            # owned by a live process, including the pre-kernel launch boundary.
            rust_db = self._active_rust_db()
            if rust_db is not None:
                res = await rust_db.call(
                    "sub_agent_list",
                    {"parent_thread_id": self.parent_thread_id},
                )
                candidates = list((res or {}).get("records") or [])
            else:
                candidates = [json.loads(row["payload"]) for row in self._raw_sub_agent_rows()]
            live_names: set[str] = set()
            store = getattr(self.runner, "state_store", None)
            for payload in candidates:
                owner = payload.get("runtime_owner") or {}
                if not owner and store is not None and payload.get("sub_session_id"):
                    state = await store.get(payload["sub_session_id"])
                    owner = read_owner(getattr(state, "metadata", {}))
                if owner_is_live(owner) and payload.get("name"):
                    live_names.add(str(payload["name"]))
            if rust_db is not None:
                # Re-include records still owned inline by runtime_owner before Rust marks non-live running rows interrupted
                still_live = set(live_names)
                for payload in candidates:
                    if payload.get("name") and owner_is_live(payload.get("runtime_owner")):
                        still_live.add(str(payload["name"]))
                res = await rust_db.call(
                    "sub_agent_recover_mark_interrupted",
                    {
                        "parent_thread_id": self.parent_thread_id,
                        "live_names": sorted(still_live),
                        "now": time.time(),
                    },
                )
                for payload in (res or {}).get("interrupted") or []:
                    interrupted.append(SubAgentRecord(**payload))
            else:
                with self._connection() as db:
                    rows = db.execute(
                        "SELECT name,payload FROM sub_agents WHERE parent_thread_id=?",
                        (self.parent_thread_id,),
                    ).fetchall()
                    for row in rows:
                        payload = json.loads(row["payload"])
                        if (payload.get("status") == "running" and row["name"] not in live_names
                                and not owner_is_live(payload.get("runtime_owner"))):
                            payload["status"] = "interrupted"
                            payload["completed_at"] = time.time()
                            if payload.get("started_at"):
                                payload["elapsed_ms"] = int((payload["completed_at"] - payload["started_at"]) * 1000)
                            db.execute(
                                "UPDATE sub_agents SET payload=? WHERE parent_thread_id=? AND name=?",
                                (json.dumps(payload), self.parent_thread_id, row["name"]),
                            )
                            interrupted.append(SubAgentRecord(**payload))
        # 事件写入放在连接释放之后：独立连接不会与外层写事务互相锁住。
        for record in interrupted:
            await self._record_member_event(record, "member_interrupted", detail="进程重启时该成员仍在运行")
        # user:“主子代理控制关系持久保存，重启后仍可完整恢复”+重启对账建出来的
        # 监督器就是本进程的成员所有者；登记它是为了让恢复入口按持久记录找到人，
        # 而不是碰运气看启动时是否恰好缓存过这个会话（AR-03）。
        _remember_supervisor(self)

    async def create(self, *, type: object, name: object, model: object,
                     reasoning_level: object, source_ids: dict[str, str] | None = None) -> SubAgentRecord:
        result = await self.create_operation(
            type=type,
            name=name,
            model=model,
            reasoning_level=reasoning_level,
            source_ids=source_ids,
        )
        return result.record

    async def create_operation(
        self,
        *,
        type: object,
        name: object,
        model: object,
        reasoning_level: object,
        source_ids: dict[str, str] | None = None,
        execution_directory: str | None = None,
    ) -> SubAgentOperationResult:
        child_type = validate_type(type)
        child_name = validate_name(name)
        model_id = resolve_model_id(model, work_root=getattr(self.runner, "work_root", None))
        reasoning = validate_reasoning(reasoning_level)
        desired = (child_type, child_name, model_id, reasoning)
        async with self._lock:
            existing = self._load(child_name)
            captured_directory = existing.execution_directory if existing else ""
            if existing is None and execution_directory is not None:
                from lamtools_core.plugin_system.working_directory import directory_exists
                project = Path(self.runner.work_root).resolve()
                if not isinstance(execution_directory, str) or not Path(execution_directory).is_absolute() or not directory_exists(project, execution_directory):
                    raise ValueError("Child execution directory must be an existing directory inside the original project")
                captured_directory = str(Path(execution_directory))
            if existing and existing.status not in {"closed", "interrupted", "terminated", "failed"}:
                current = (existing.type, existing.name, existing.model_id, existing.reasoning_level)
                if current != desired:
                    raise ValueError("active sub-agent exists with a different configuration")
                self._refresh_source(existing, source_ids)
                self._save(existing)
                return SubAgentOperationResult(existing, "enabled")
            if existing:
                current = (existing.type, existing.name, existing.model_id, existing.reasoning_level)
                if current != desired:
                    raise ValueError("closed sub-agent can only be reopened with its exact configuration")
            ids = source_ids or {}
            source_turn_id = str(ids.get("turn_id") or "")
            source_run_id = str(ids.get("run_id") or "")
            previous = existing or SubAgentRecord(
                parent_thread_id=self.parent_thread_id,
                type=child_type,
                name=child_name,
                model_id=model_id,
                reasoning_level=reasoning,
                status="idle",
            )
            record = SubAgentRecord(
                parent_thread_id=self.parent_thread_id, type=child_type, name=child_name,
                model_id=model_id, reasoning_level=reasoning, status="idle",
                execution_directory=captured_directory,
                summary=previous.summary,
                sub_session_id=f"{self.parent_thread_id}:sub:{child_name}",
                source_call_id=str(ids.get("call_id") or previous.source_call_id),
                source_run_id=source_run_id or previous.source_run_id,
                source_turn_id=source_turn_id or previous.source_turn_id,
                source_message_id=str(
                    ids.get("message_id")
                    or (f"assistant:{source_turn_id}" if source_turn_id else "")
                    or (f"assistant:{source_run_id}" if source_run_id else "")
                    or previous.source_message_id
                ),
                source_part_id=str(
                    ids.get("part_id")
                    or (f"part-{ids.get('call_id')}" if ids.get("call_id") else "")
                    or previous.source_part_id
                ),
            )
            self._refresh_source(record, ids)
            self._save(record)
            return SubAgentOperationResult(record, "enabled" if existing else "created")

    def member_execution_directory(self, name):
        # user:“给我把 2 阶段做完，前端除外”+(恢复继续读取原成员记录；丢失目录明确失败，不跟随父会话漂移)。
        from lamtools_core.plugin_system.working_directory import directory_exists
        record = self._load(name)
        if record is None:
            raise ValueError("Child member is unavailable")
        project = Path(self.runner.work_root).resolve()
        path = record.execution_directory or str(project)
        if not Path(path).is_absolute() or not directory_exists(project, path):
            raise ValueError("Captured child execution directory is unavailable")
        return path

    def _refresh_source(
        self,
        record: SubAgentRecord,
        source_ids: dict[str, str] | None,
    ) -> None:
        """Bind a lifecycle/message action to its current parent source."""
        ids = source_ids or {}
        call_id = str(ids.get("call_id") or "")
        run_id = str(ids.get("run_id") or "")
        turn_id = str(ids.get("turn_id") or "")
        if call_id:
            record.source_call_id = call_id
            source_boundary = run_id or turn_id
            record.source_part_id = str(
                ids.get("part_id")
                or (
                    f"{self.parent_thread_id}:{source_boundary}:{call_id}:tool"
                    if source_boundary
                    else f"part-{call_id}"
                )
            )
        elif ids.get("part_id"):
            record.source_part_id = str(ids["part_id"])
        if run_id:
            record.source_run_id = run_id
        if turn_id:
            record.source_turn_id = turn_id
        message_id = str(ids.get("message_id") or "")
        if message_id:
            record.source_message_id = message_id
        elif turn_id:
            record.source_message_id = f"assistant:{turn_id}"
        elif run_id:
            record.source_message_id = f"assistant:{run_id}"

    async def close(self, *, type: object, name: object, model: object,
                    reasoning_level: object,
                    source_ids: dict[str, str] | None = None) -> SubAgentRecord:
        result = await self.close_operation(
            type=type,
            name=name,
            model=model,
            reasoning_level=reasoning_level,
            source_ids=source_ids,
        )
        return result.record

    async def close_operation(
        self,
        *,
        type: object,
        name: object,
        model: object,
        reasoning_level: object,
        source_ids: dict[str, str] | None = None,
    ) -> SubAgentOperationResult:
        child_name = validate_name(name)
        child_type = validate_type(type)
        model_id = resolve_model_id(model, work_root=getattr(self.runner, "work_root", None))
        reasoning = validate_reasoning(reasoning_level)
        task: asyncio.Task[None] | None = None
        async with self._lock:
            record = self._required(child_name)
            if (record.type, record.model_id, record.reasoning_level) != (child_type, model_id, reasoning):
                raise ValueError("close configuration does not match the durable sub-agent record")
            self._refresh_source(record, source_ids)
            previous_status = record.status
            record.status = "closed"
            if previous_status == "running":
                record.completed_at = time.time()
                if record.started_at:
                    record.elapsed_ms = int((record.completed_at - record.started_at) * 1000)
            elif record.completed_at is None:
                record.completed_at = time.time()
                record.elapsed_ms = record.elapsed_ms or 0
            self._save(record)
            self._pending_prompts.pop(child_name, None)
            self._child_sources.pop(child_name, None)
            task = self._tasks.pop(child_name, None)
            inline = self._inline_tasks.pop(child_name, None)
            for candidate in (task, inline):
                if candidate and not candidate.done():
                    candidate.cancel()
            if inline and inline is not task:
                task = inline if task is None else task
            await self._record_member_event(record, "member_closed")
        if task:
            await asyncio.gather(task, return_exceptions=True)
        if inline and inline is not task:
            await asyncio.gather(inline, return_exceptions=True)
        return SubAgentOperationResult(record, "closed")

    async def delete(self, *, name: object) -> dict[str, Any]:
        return await self.delete_operation(name=name)

    async def delete_operation(self, *, name: object) -> dict[str, Any]:
        """Remove one sub-agent and everything that belongs to it alone.

        Scope is explicit. Removed: the member's own record, its lifecycle
        events and its mailbox in the sub-agent database, and its own session
        family in the application database — its runtime state, its full
        internal transcript, and any attachment it uploaded that no live library
        entry references. Protected (never candidates): the session's own
        conversation and summary, the parent session's checkpoints, the library,
        and every other member. The session's conversation and checkpoints live
        under the parent thread id, not the member's sub-session id, so they are
        outside the purge by construction.

        A running member is refused rather than cancelled: it may be producing
        the user's results, and ``close`` already exists as the explicit stop.
        Deleting rows out from under a live task is exactly the half-deleted
        state to avoid, so the caller stops the member first and then deletes.
        """
        child_name = validate_name(name)
        async with self._lock:
            record = self._load(child_name)
            if record is None:
                raise ValueError(f"sub-agent not found: {child_name}")
            task = self._tasks.get(child_name)
            inline = self._inline_tasks.get(child_name)
            if (
                record.status == "running"
                or (task is not None and not task.done())
                or (inline is not None and not inline.done())
                or child_name in self._pending_prompts
            ):
                raise ValueError(
                    f"sub-agent '{child_name}' is running; stop it first with "
                    "sub_agent close, then delete"
                )
            # Publish a durable deletion marker before removing the record.
            # The member's forwarded rows live under the parent thread and are
            # not part of the child-session purge; this fact lets the snapshot
            # and the interface hide that subtree on every later load.
            record.status = "deleted"
            self._mirror_agent_run(record)
            await self._record_member_event(record, "member_deleted")
            await self._publish_member_status(record, event="member_deleted")
            # Purge the member's own session family before the durable record is
            # removed: a failure here leaves the record in place for a retry
            # instead of orphaning rows nothing can find again.
            freed = await self._purge_sub_session(record)
            rust_db = self._active_rust_db()
            if rust_db is not None:
                await rust_db.call(
                    "sub_agent_delete_member",
                    {"parent_thread_id": self.parent_thread_id, "name": child_name},
                )
            else:
                with self._connection() as db:
                    db.execute(
                        "DELETE FROM sub_agents WHERE parent_thread_id=? AND name=?",
                        (self.parent_thread_id, child_name),
                    )
                    db.execute(
                        "DELETE FROM sub_agent_events WHERE parent_thread_id=? AND name=?",
                        (self.parent_thread_id, child_name),
                    )
                    db.execute(
                        "DELETE FROM sub_agent_mailbox WHERE parent_thread_id=? AND name=?",
                        (self.parent_thread_id, child_name),
                    )
            self._pending_prompts.pop(child_name, None)
            self._tasks.pop(child_name, None)
            self._offered_mail.pop(child_name, None)
            self._initial_mail_ids.pop(child_name, None)
            return {
                **record.to_dict(),
                "lifecycle_action": "deleted",
                "freed_sub_session": freed,
            }

    async def _purge_sub_session(self, record: SubAgentRecord) -> bool:
        """Delete the member's own session family from the application database.

        Reuses the project's session-deletion cascade, which owns the library
        protection: an attachment referenced by a live library entry survives
        even though it belongs to the member's session. The parent thread's rows
        carry a different session id and are never in scope.
        """
        session_id = str(record.sub_session_id or "")
        if not session_id:
            return False
        store = getattr(self.runner, "state_store", None)
        coordinator = getattr(store, "write_coordinator", None)
        if coordinator is None:
            # No application database reachable through this runner (an
            # in-memory/legacy store), so there are no such rows to remove.
            return False
        from .app.core_session_store import delete_session_records

        async def purge(db: Any) -> None:
            await delete_session_records(db, [session_id])

        await coordinator.run(purge)
        return True

    async def message(self, *, type: object, name: object, prompt: object,
                      source_ids: dict[str, str] | None = None) -> dict[str, Any]:
        child_type = validate_type(type)
        child_name = validate_name(name)
        body = str(prompt or "").strip()
        if not body:
            raise ValueError("prompt is required")
        async with self._lock:
            record = self._required(child_name)
            if record.type != child_type or record.status in {
                "closed", "interrupted", "terminated", "failed"
            }:
                raise ValueError("sub-agent must exist, match type, and be active")
            task = self._tasks.get(child_name)
            if record.status == "running" and (task is None or task.done()) and owner_is_live(record.runtime_owner):
                raise ValueError("sub-agent is owned by another running process")
            self._refresh_source(record, source_ids)
            self._save(record)
            ids = source_ids or {}
            call_id = str(ids.get("call_id") or "")
            run_id = str(ids.get("run_id") or "")
            message_key = f"{run_id}:{call_id}" if call_id else uuid.uuid4().hex
            inserted, message_id = self._mail_with_id(
                child_name,
                "parent_to_child",
                body,
                message_key=message_key,
                source_call_id=call_id,
                source_run_id=run_id,
                source_turn_id=str(ids.get("turn_id") or ""),
            )
            if not inserted:
                return {
                    "accepted": True,
                    "deduplicated": True,
                    "message_id": message_id,
                    "type": child_type,
                    "name": child_name,
                    "lifecycle_action": "message_sent",
                }
            task = self._tasks.get(child_name)
            if task is not None and not task.done():
                publish_running = False
            else:
                record.status = "running"
                record.started_at = time.time()
                record.completed_at = None
                record.elapsed_ms = None
                record.lease_until = time.time() + SUB_AGENT_MAX_RUN_SECONDS
                record.runtime_owner = owner_token()
                self._save(record)
                self._queue_initial_mail(child_name)
                self._tasks[child_name] = asyncio.create_task(
                    self._drive(child_name), name=f"sub-agent:{self.parent_thread_id}:{child_name}"
                )
                publish_running = True
        if publish_running:
            # The member's own "running" transition, published while the parent
            # turn is still open (one event per transition).
            await self._publish_member_status(record, event="member_running")
        delivery_mode = "new_turn" if publish_running else "next_boundary"
        _logger.info("sub-agent message accepted parent=%s name=%s message_id=%s delivery=%s",
                     self.parent_thread_id, child_name, message_id, delivery_mode)
        return {
            "accepted": True,
            "deduplicated": False,
            "message_id": message_id,
            "delivery_mode": delivery_mode,
            "type": child_type,
            "name": child_name,
            "lifecycle_action": "message_sent",
        }

    def track_inline_task(self, name: object, task: asyncio.Task[Any] | None) -> str:
        """Register (or clear) a member run the caller executes inline.

        The approval/question continuation runs inside the caller's request, not
        in a drive task, so without this a Stop could not reach it.
        """
        child_name = str(name or "").strip()
        if not child_name:
            return ""
        if task is None:
            self._inline_tasks.pop(child_name, None)
        else:
            record = self._required(child_name)
            if record.status in {"terminated", "closed", "deleted"}:
                raise ValueError("Sub-agent was terminated")
            record.execution_token = uuid.uuid4().hex
            self._save(record)
            self._inline_tasks[child_name] = task
            return record.execution_token
        return ""

    async def interrupt_active(
        self, *, include_paused: bool = False, final_status: str | None = None,
        member_name: str | None = None,
        control_guard: Callable[[], bool] | None = None,
    ) -> list[dict[str, Any]]:
        """Interrupt every locally owned active child and return its records.

        The parent turn may already be terminal, so this operation deliberately
        targets the supervisor's member tasks instead of the parent runtime
        registry.  A user pause keeps members waiting on a question: that card
        is still the user's.  A user terminate is different — it promises to
        discard unanswered member questions, so ``include_paused`` also stops
        members parked at a human boundary and clears their durable request.
        """
        victims: list[SubAgentRecord] = []
        tasks: list[asyncio.Task[None]] = []
        async with self._lock:
            if control_guard is not None and not control_guard():
                return []
            # user:“继续”+(单成员入口只筛选这一成员；原会话级停止默认范围保持)。
            if member_name is not None:
                self._required(validate_name(member_name))
            names = {member_name} if member_name is not None else set(self._tasks)
            for payload in self._list_rows():
                if member_name is not None and payload.get("name") != member_name:
                    continue
                record = SubAgentRecord(**payload)
                task = self._tasks.get(record.name)
                active = record.status in {"running", "pending"} or (
                    task is not None and not task.done()
                )
                if include_paused and record.status in {"paused", "suspended", "interrupted"}:
                    active = True
                if not active:
                    continue
                if task is None and record.status == "running" and _owned_elsewhere(record):
                    raise ValueError(
                        f"sub-agent '{record.name}' is owned by another running process"
                    )
                # user:“终止不能复用可恢复的 interrupted”+用户终止写独立终态，
                # 只有崩溃重启留下的 interrupted 才允许被 Resume 复活。
                record.status = final_status or (
                    "terminated" if include_paused else "interrupted"
                )
                record.execution_token = uuid.uuid4().hex
                record.completed_at = time.time()
                if record.started_at:
                    record.elapsed_ms = int((record.completed_at - record.started_at) * 1000)
                self._save(record)
                self._pending_prompts.pop(record.name, None)
                self._child_sources.pop(record.name, None)
                self._initial_mail_ids.pop(record.name, None)
                self._offered_mail.pop(record.name, None)
                self._resume_names.discard(record.name)
                self._resume_prompts.pop(record.name, None)
                if task is not None and not task.done():
                    task.cancel()
                    tasks.append(task)
                inline = self._inline_tasks.pop(record.name, None)
                if inline is not None and not inline.done():
                    inline.cancel()
                    tasks.append(inline)
                self._tasks.pop(record.name, None)
                victims.append(record)
            # A stale task entry with no durable row must not keep the member
            # drain signal alive after a stop.
            for name in names - {record.name for record in victims}:
                task = self._tasks.get(name)
                if task is not None and task.done():
                    self._tasks.pop(name, None)
        for record in victims:
            await self._record_member_event(
                record, "member_interrupted", detail="用户停止了该子代理"
            )
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if include_paused:
            for record in victims:
                await self._clear_child_pending(record.sub_session_id)
        # Cancellation persists through the kernel's detached cancel finalizer,
        # which can still be in flight when the task is gone. A Resume issued
        # right after Stop must not race that write, so Stop only reports done
        # once each child state has left the live set (bounded; the record
        # itself is already interrupted either way and the kernel adopts its
        # own stale run).
        await self._await_children_settled(victims)
        await self._maybe_report_members_drained()
        return [record.to_dict() for record in victims]

    async def interrupt_member(self, name: str) -> dict[str, Any]:
        # user:“继续”+(具名单成员中断复用原取消和落盘，不设置会影响所有成员的暂停信号)。
        child_name = validate_name(name)
        identity = current_child_identity()
        if identity is not None and identity[0] is self and identity[2] == child_name:
            raise ValueError("A member cannot interrupt and join itself")
        victims = await self.interrupt_active(member_name=child_name)
        if victims:
            return {**victims[0], "lifecycle_action": "interrupted"}
        async with self._lock:
            return {**self._required(child_name).to_dict(), "lifecycle_action": "unchanged"}

    async def resume_member(self, name: str) -> dict[str, Any]:
        child_name = validate_name(name)
        rows = await self._resume_records(statuses={"interrupted"}, prompt=None,
                                          member_name=child_name, require_continuation=True)
        if not rows:
            raise ValueError("Only an inactive interrupted member may be resumed")
        return {**rows[0], "lifecycle_action": "resumed"}

    async def _clear_child_pending(self, session_id: str) -> None:
        """Drop a parked member's durable question when the user terminates.

        A paused member keeps its card for a *pause*; a terminate promises to
        discard it.  Clearing the runtime request here also makes the backend
        auto-continue scheduler unable to resurrect the member later.
        """
        store = getattr(self.runner, "state_store", None)
        if store is None or not session_id:
            return
        try:
            state = await store.get(session_id)
        except BaseException:
            _logger.exception("[sub-agent] could not read child state %s", session_id)
            return
        if state is None or not isinstance(getattr(state, "metadata", None), dict):
            return
        if "pending_approval" not in state.metadata and "pending_waiting_request" not in state.metadata:
            return
        state.metadata.pop("pending_approval", None)
        state.metadata.pop("pending_waiting_request", None)
        try:
            await store.save(state)
        except BaseException:
            _logger.exception("[sub-agent] could not clear child pending %s", session_id)

    async def expire_lease(self, name: str) -> dict[str, Any] | None:
        """Stop a member whose run exceeded the wall-clock lease.

        Without this a blocked provider call showed as "running" forever: the
        user had no signal and no automatic recovery.  The failure is recorded
        as a member event so the parent can be woken with the explanation.
        """
        child_name = validate_name(name)
        task: asyncio.Task[Any] | None = None
        inline: asyncio.Task[Any] | None = None
        async with self._lock:
            record = self._load(child_name)
            if record is None or record.status != "running":
                return None
            if not record.lease_until or time.time() <= record.lease_until:
                return None
            record.status = "failed"
            record.summary = "Sub-agent execution exceeded its lease and was stopped."
            record.completed_at = time.time()
            record.lease_until = 0.0
            if record.started_at:
                record.elapsed_ms = int((record.completed_at - record.started_at) * 1000)
            self._save(record)
            task = self._tasks.pop(child_name, None)
            inline = self._inline_tasks.pop(child_name, None)
            for candidate in (task, inline):
                if candidate is not None and not candidate.done():
                    candidate.cancel()
        for candidate in (task, inline):
            if candidate is not None:
                await asyncio.gather(candidate, return_exceptions=True)
        await self._record_member_event(
            record, "member_failed", detail="lease_expired"
        )
        await self._publish_member_status(record, event="member_failed")
        return record.to_dict()

    async def _await_children_settled(
        self, records: list[SubAgentRecord], *, timeout: float = 3.0
    ) -> None:
        store = getattr(self.runner, "state_store", None)
        pending = [record.sub_session_id for record in records if record.sub_session_id]
        if store is None or not pending:
            return
        deadline = time.monotonic() + timeout
        while pending and time.monotonic() < deadline:
            remaining: list[str] = []
            for session_id in pending:
                try:
                    state = await store.get(session_id)
                except BaseException:
                    continue
                if state is not None and state.status in LIVE_RUN_STATES:
                    remaining.append(session_id)
            pending = remaining
            if pending:
                await asyncio.sleep(0.025)

    @property
    def pause_event(self) -> asyncio.Event:
        """Session pause signal shared by every child kernel of this session."""
        if self._pause_event is None:
            self._pause_event = asyncio.Event()
        return self._pause_event

    async def pause_active(self, *, control_guard: Callable[[], bool] | None = None) -> list[dict[str, Any]]:
        """Park every locally owned active child without killing its work.

        The mirror image of :meth:`interrupt_active`: the child kernel observes
        the shared pause event, drops the step it is in, and keeps a resumable
        state; its record moves to ``suspended`` so the session can continue it
        later. Children parked on a question stay where they are: that card is
        still the user's to answer, and nothing here consumes it.
        """
        victims: list[SubAgentRecord] = []
        tasks: list[asyncio.Task[None]] = []
        async with self._lock:
            # user:“修 问题严重的话 就重新设计”+(等锁期间目标已换代时，旧暂停既不能发信号，也不能修改成员)。
            if control_guard is not None and not control_guard():
                return []
            self.pause_event.set()
            names = set(self._tasks)
            for payload in self._list_rows():
                record = SubAgentRecord(**payload)
                task = self._tasks.get(record.name)
                active = record.status in {"running", "pending"} or (
                    task is not None and not task.done()
                )
                if not active:
                    continue
                if task is None and _owned_elsewhere(record):
                    raise ValueError(
                        f"sub-agent '{record.name}' is owned by another running process"
                    )
                record.status = "suspended"
                record.execution_token = uuid.uuid4().hex
                record.completed_at = time.time()
                if record.started_at:
                    record.elapsed_ms = int((record.completed_at - record.started_at) * 1000)
                self._save(record)
                self._pending_prompts.pop(record.name, None)
                self._child_sources.pop(record.name, None)
                self._initial_mail_ids.pop(record.name, None)
                self._offered_mail.pop(record.name, None)
                self._resume_names.discard(record.name)
                self._resume_prompts.pop(record.name, None)
                if task is not None and not task.done():
                    # Abort work that cannot poll the pause event (a long tool).
                    # The kernel tells this teardown apart from a cancel and
                    # still converges on the paused state.
                    task.cancel()
                    tasks.append(task)
                inline = self._inline_tasks.pop(record.name, None)
                if inline is not None and not inline.done():
                    inline.cancel()
                    tasks.append(inline)
                self._tasks.pop(record.name, None)
                victims.append(record)
            for name in names - {record.name for record in victims}:
                task = self._tasks.get(name)
                if task is not None and task.done():
                    self._tasks.pop(name, None)
        for record in victims:
            await self._record_member_event(
                record, "member_suspended", detail="用户暂停了该子代理"
            )
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._await_children_settled(victims)
        await self._maybe_report_members_drained()
        return [record.to_dict() for record in victims]

    async def resume_interrupted(self) -> list[dict[str, Any]]:
        """Schedule interrupted children from their committed child history."""
        return await self._resume_records(statuses={"interrupted"}, prompt=None)

    async def resume_suspended(self) -> list[dict[str, Any]]:
        """Continue the children a user pause parked, from committed history.

        Pure continuation: no synthetic prompt, the child's own history says
        what is left to do. The pause event is cleared first so the resumed
        kernels do not immediately park again.
        """
        event = self._pause_event
        if event is not None:
            event.clear()
        return await self._resume_records(statuses={"suspended"}, prompt="")

    async def _resume_records(
        self,
        *,
        statuses: set[str],
        prompt: str | None,
        member_name: str | None = None,
        require_continuation: bool = False,
    ) -> list[dict[str, Any]]:
        # user:“修 问题严重的话 就重新设计”+(没有真实执行器时不能先写正在恢复)。
        resumed: list[SubAgentRecord] = []
        async with self._lock:
            # user:“继续”+(具名恢复不能清除父会话暂停，也不能以全新run伪装已提交状态的继续)。
            if member_name is not None:
                self._required(validate_name(member_name))
            if require_continuation and self._pause_event is not None and self._pause_event.is_set():
                raise ValueError("Parent session is paused; resume it through the session controller")
            for payload in self._list_rows():
                if member_name is not None and payload.get("name") != member_name:
                    continue
                record = SubAgentRecord(**payload)
                if record.status not in statuses:
                    continue
                if not any(callable(getattr(self.runner, attr, None)) for attr in ("run", "resume_interrupted")):
                    raise ValueError("Sub-agent execution owner is not configured")
                task = self._tasks.get(record.name)
                if task is not None and not task.done():
                    continue
                if task is None and _owned_elsewhere(record):
                    continue
                if require_continuation:
                    store = getattr(self.runner, "state_store", None)
                    if not callable(getattr(self.runner, "resume_interrupted", None)) or not callable(getattr(store, "get", None)):
                        raise ValueError("Committed-state continuation provider is unavailable")
                    # user:“继续”+(冷恢复尚未重建共享事件时，也遵守父会话已经落盘的暂停状态)。
                    parent_state = await store.get(self.parent_thread_id)
                    if parent_state is not None and parent_state.status in {"paused", "suspended"}:
                        raise ValueError("Parent committed state is paused; resume it through the session controller")
                    state = await store.get(record.sub_session_id)
                    if state is None or state.status in LIVE_RUN_STATES:
                        raise ValueError("Child committed state is missing or still active")
                    metadata = state.metadata if isinstance(state.metadata, dict) else {}
                    if not str(metadata.get("turn_id") or state.run_id or "").strip():
                        raise ValueError("Child logical turn identity is missing")
                record.status = "running"
                record.started_at = time.time()
                record.completed_at = None
                record.elapsed_ms = None
                record.lease_until = time.time() + SUB_AGENT_MAX_RUN_SECONDS
                record.runtime_owner = owner_token()
                record.execution_token = uuid.uuid4().hex
                self._save(record)
                self._resume_names.add(record.name)
                self._resume_prompts[record.name] = prompt
                self._tasks[record.name] = asyncio.create_task(
                    self._drive(record.name, require_continuation=require_continuation),
                    name=f"sub-agent-resume:{self.parent_thread_id}:{record.name}",
                )
                resumed.append(record)
        for record in resumed:
            # The durable outbox is what publishes this transition when no
            # parent turn holds a live sink (e.g. Resume from the lifecycle RPC
            # after a restart); the direct publish is the in-turn fast path.
            await self._record_member_event(record, "member_resumed")
            await self._publish_member_status(record, event="member_running")
        return [record.to_dict() for record in resumed]

    async def _drive(self, name: str, *, require_continuation: bool = False) -> None:
        execution_token = ""
        try:
            while True:
                async with self._lock:
                    resume = name in self._resume_names
                    if resume:
                        self._resume_names.discard(name)
                    prompt = self._pending_prompts.pop(name, "")
                    resume_prompt = self._resume_prompts.pop(name, None)
                    initial_ids = self._initial_mail_ids.pop(name, [])
                    if prompt or resume:
                        record = self._required(name)
                        execution_token = record.execution_token
                        if record.status in {"closed", "terminated", "deleted"}:
                            stop_driving = True
                        else:
                            record.execution_token = uuid.uuid4().hex
                            execution_token = record.execution_token
                            stop_driving = False
                            record.status = "running"
                            record.started_at = record.started_at or time.time()
                            record.completed_at = None
                            record.elapsed_ms = None
                            record.lease_until = time.time() + SUB_AGENT_MAX_RUN_SECONDS
                            self._save(record)
                    else:
                        record = self._required(name)
                        if record.status == "running":
                            record.status = "idle"
                            self._save(record)
                        stop_driving = True
                if stop_driving:
                    await self._maybe_report_members_drained(exclude=name)
                    return
                run_runner = self._owned_runner
                signature_fn = getattr(self.runner, "config_signature", None)
                current_signature = signature_fn() if callable(signature_fn) else None
                if run_runner is not None and current_signature is not None:
                    owned_signature = getattr(run_runner, "_config_signature", None)
                    if owned_signature is not None and owned_signature != current_signature:
                        # The parent's project/model/permissions changed since
                        # the clone was built. Rebuild it instead of running a
                        # new turn with stale configuration.
                        closer = getattr(run_runner, "close", None)
                        if callable(closer):
                            try:
                                await closer()
                            except BaseException:
                                _logger.exception("[sub-agent] failed to close the stale runner")
                        run_runner = None
                        self._owned_runner = None
                if run_runner is None:
                    factory = getattr(self.runner, "create_supervisor_runner", None)
                    run_runner = await factory() if callable(factory) else self.runner
                    setattr(run_runner, "_config_signature", current_signature)
                    self._owned_runner = run_runner
                else:
                    # The owned runner preserves its independent MCP registry,
                    # but turn-local sinks must follow the latest parent run.
                    for attribute in ("parent_event_sink", "parent_guidance_sink"):
                        if hasattr(self.runner, attribute):
                            setattr(run_runner, attribute, getattr(self.runner, attribute))
                setter = getattr(run_runner, "set_pause_event", None)
                if callable(setter):
                    setter(self.pause_event)
                # user:“修”+(先认领本次运行的来源调用，再让执行器按事件读取它：
                # 期间被消化的补充会改写这个槽位，之后的输出才算在补充名下)。
                self._child_sources[name] = (
                    record.source_call_id,
                    record.source_run_id,
                    record.source_turn_id,
                )
                provider = lambda child=name: self._child_source(child)  # noqa: E731
                token = _child_identity.set((self, record.type, record.name))
                invocation_id = uuid.uuid4().hex
                self._provider_messages_by_invocation[invocation_id] = set()
                invocation_token = _child_invocation_id.set(invocation_id)
                try:
                    # Only the child invocation is serialized. The closeout
                    # below runs outside this lock so a message that arrives
                    # while the previous run is draining can start the next
                    # run instead of waiting for bookkeeping.
                    async with self.agent_lock(name):
                        async with self._run_semaphore:
                            # user:“继续”+(实际持有的执行器也须支持继续；克隆缺少能力时失败，不能退回新run)。
                            if resume and require_continuation and not callable(getattr(run_runner, "resume_interrupted", None)):
                                raise ValueError("Owned runner does not support committed-state continuation")
                            if resume and hasattr(run_runner, "resume_interrupted"):
                                result = await run_runner.resume_interrupted(
                                    **self._provider_kwargs(
                                        getattr(run_runner, "resume_interrupted", None), provider
                                    ),
                                    session_id=record.sub_session_id,
                                    agent=record.name,
                                    model=record.model_id,
                                    reasoning_level=record.reasoning_level,
                                    mode=record.type,
                                    parent_call_id=record.source_call_id,
                                    parent_run_id=record.source_run_id,
                                    parent_turn_id=record.source_turn_id,
                                    supervisor=self,
                                    prompt=resume_prompt,
                                )
                            else:
                                result = await run_runner.run(
                                    **self._provider_kwargs(getattr(run_runner, "run", None), provider),
                                    task=prompt or "Continue the interrupted sub-agent task using committed conversation history.",
                                    agent=record.name, model=record.model_id,
                                    reasoning_level=record.reasoning_level, mode=record.type,
                                    parent_call_id=record.source_call_id,
                                    parent_run_id=record.source_run_id,
                                    parent_turn_id=record.source_turn_id,
                                    late_context=self._late_context(record),
                                    guidance_source=lambda child=name: self.consume_guidance(child),
                                    guidance_finalizer=lambda child=name: self.finalize_guidance(child),
                                    guidance_acknowledger=lambda ids, child=name: self.acknowledge_guidance(child, ids),
                                    initial_guidance_ids=initial_ids,
                                )
                finally:
                    _child_invocation_id.reset(invocation_token)
                    _child_identity.reset(token)
                    self._provider_messages_by_invocation.pop(invocation_id, None)
                async with self._lock:
                    current = self._required(name)
                    if not self.result_is_current(name, execution_token):
                        return
                    # user:“把最多 500 字符这个限制给去掉”+(上游记录也保留完整最终消息，避免通知前已被截断。)
                    current.summary = str(getattr(result, "message", "") or getattr(result, "error", ""))
                    decision = str(getattr(result, "decision", "done"))
                    current.status = _result_status(result)
                    # An answer accepted during question writeback/closeout has
                    # no further kernel boundary in this invocation. Keep the
                    # existing drive alive only for a newly unoffered message,
                    # never for a manual session pause.
                    continue_question = (
                        current.status == "suspended"
                        and getattr(result, "pause_reason", "") == "question"
                        and not self.pause_event.is_set()
                        and any(
                            row["id"] not in self._offered_mail.get(name, set())
                            for row in self.pending_guidance(name)
                        )
                    )
                    if continue_question:
                        current.status = "running"
                    else:
                        current.completed_at = time.time()
                        current.elapsed_ms = int((current.completed_at - (current.started_at or current.completed_at)) * 1000)
                        current.lease_until = 0.0
                    if not self._save_if_current(current, execution_token):
                        return
                    # Guidance accepted after the kernel sealed its final step
                    # becomes the immediate next run; the normal busy path is
                    # consumed inside the same run at a step boundary.
                    # A normally returned successful/waiting runner has persisted
                    # the input it accepted. The kernel acknowledges sooner, at
                    # its checkpoints; this also supports simpler host runners.
                    if decision in {"done", "wait"}:
                        self.acknowledge_guidance(name, list(self._offered_mail.get(name, set())))
                    self._offered_mail.pop(name, None)
                    if current.status == "idle" or continue_question:
                        self._queue_initial_mail(name)
                    if not continue_question:
                        await self._record_member_event(
                            current,
                            "member_finished" if current.status == "idle" else f"member_{current.status}",
                        )
                    terminal_member = (
                        not continue_question and current.status != "idle"
                    ) or name not in self._pending_prompts
                    if terminal_member:
                        # Release ownership before any awaited closeout work.
                        # A new message must start a new drive, rather than enter
                        # a task that has already sealed its final boundary.
                        if self._tasks.get(name) is asyncio.current_task():
                            self._tasks.pop(name, None)
                if terminal_member:
                    await self._maybe_report_members_drained(exclude=name)
                    return
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            async with self._lock:
                record = self._load(name)
                if record and self.result_is_current(name, execution_token):
                    self._offered_mail.pop(name, None)
                    self._initial_mail_ids.pop(name, None)
                    record.status = "failed"
                    record.summary = str(exc)[:1000]
                    record.completed_at = time.time()
                    record.lease_until = 0.0
                    if self._save_if_current(record, execution_token):
                        await self._record_member_event(record, "member_failed", detail=str(exc))
            await self._maybe_report_members_drained(exclude=name)

    def _child_source(self, name: str) -> tuple[str, str, str]:
        """The parent call the child's next events belong to."""
        return self._child_sources.get(name, ("", "", ""))

    @staticmethod
    def _provider_kwargs(target: Any, provider: Any) -> dict[str, Any]:
        """Offer the attribution provider only to runners that accept it.

        A host runner that knows the provider follows the instruction being
        executed; an older or third-party runner keeps the static stamp it was
        constructed with, so delegating still works.
        """
        if not callable(target):
            return {}
        try:
            inspect.signature(target).bind_partial(parent_source_provider=provider)
        except (TypeError, ValueError):
            return {}
        return {"parent_source_provider": provider}

    @staticmethod
    def _late_context(record: SubAgentRecord) -> str:
        return (
            "[Request-local sub-agent context]\n"
            f"name: {record.name}\ntype: {record.type}\nmodel_id: {record.model_id}\n"
            f"reasoning_level: {record.reasoning_level}\nsummary: {record.summary or '(none)'}"
        )

    async def child_message(self, message: object, *, message_id: object = "") -> dict[str, Any]:
        identity = _child_identity.get()
        if identity is None or identity[0] is not self:
            raise ValueError("message is only available inside a bound sub-agent context")
        body = str(message or "").strip()
        if not body:
            raise ValueError("message is required")
        _supervisor, child_type, name = identity
        provider_message_id = str(message_id or uuid.uuid4().hex)
        invocation_id = _child_invocation_id.get() or "legacy"
        seen = self._provider_messages_by_invocation.setdefault(invocation_id, set())
        if provider_message_id in seen:
            inserted = False
            message_key = provider_message_id
        else:
            seen.add(provider_message_id)
            message_key = provider_message_id
            inserted = self._mail(
                name, "child_to_parent", body, message_key=message_key, tags="message", wake=1
            )
            if not inserted:
                message_key = f"{invocation_id}:{provider_message_id}"
                inserted = self._mail(
                    name, "child_to_parent", body, message_key=message_key, tags="message", wake=1
                )
        injected = False
        record = self._load(name)
        sink = getattr(self.runner, "parent_guidance_sink", None)
        if inserted and record is not None and callable(sink):
            guidance_id = f"sub-agent:{self.parent_thread_id}:{name}:{message_key}"
            sink_args = (
                self.parent_thread_id,
                record.source_run_id,
                body,
                guidance_id,
            )
            guidance_metadata = {
                "source": "sub_agent",
                "name": name,
                "type": child_type,
                "status": record.status,
                "summary": record.summary,
                "session_id": record.sub_session_id,
                "sub_session_id": record.sub_session_id,
                "model_id": record.model_id,
                "reasoning_level": record.reasoning_level,
                "parent_call_id": record.source_call_id,
                "parent_run_id": record.source_run_id,
                "parent_turn_id": record.source_turn_id,
                "invocation_id": invocation_id,
            }
            try:
                inspect.signature(sink).bind(*sink_args, guidance_metadata)
            except (TypeError, ValueError):
                # Keep compatibility with injected/legacy four-argument sinks.
                injected = bool(sink(*sink_args))
            else:
                injected = bool(sink(*sink_args, guidance_metadata))
            if injected and not getattr(sink, "acknowledges_after_checkpoint", False):
                rust_db = self._active_rust_db()
                if rust_db is not None:
                    rust_db.call_sync(
                        "sub_agent_mail_mark_delivered_by_key",
                        {
                            "parent_thread_id": self.parent_thread_id,
                            "name": name,
                            "direction": "child_to_parent",
                            "message_key": message_key,
                            "now": time.time(),
                        },
                    )
                else:
                    with self._connection() as db:
                        db.execute(
                            "UPDATE sub_agent_mailbox SET delivered_at=? WHERE parent_thread_id=? AND name=? AND direction='child_to_parent' AND message_key=?",
                            (time.time(), self.parent_thread_id, name, message_key),
                        )
        return {"accepted": True, "deduplicated": not inserted, "injected": injected, "type": child_type, "name": name}

    def ask_parent(self, questions: list[dict[str, Any]]) -> dict[str, Any]:
        """Ask the parent agent (the member's user) a question.

        user:“对于子代理来说，它视父代理为用户，它的question也应该由父代理处理”
        +(成员提问写一条带唤醒标记的信箱消息；父代理用 sub_agent_message 回答。
        成员的提问不进入任何用户界面。)
        """
        identity = _child_identity.get()
        if identity is None or identity[0] is not self:
            raise ValueError("ask_parent is only available inside a bound sub-agent context")
        _supervisor, child_type, name = identity
        # The parent is this member's user. Preserve the actual decision
        # context instead of reducing a structured question to its title.
        lines = []
        for item in questions:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            question_id = str(item.get("id") or "").strip()
            question_type = str(item.get("type") or "text")
            required = "required" if item.get("required") else "optional"
            lines.append(f"- {name} asks [{question_id}; {question_type}; {required}]: {title}")
            description = str(item.get("description") or "").strip()
            if description:
                lines.append(f"  Context: {description}")
            for option in item.get("options") or []:
                if isinstance(option, dict):
                    label = str(option.get("label") or "").strip()
                    detail = str(option.get("description") or "").strip()
                    if label:
                        lines.append(f"  - {label}" + (f": {detail}" if detail else ""))
            placeholder = str(item.get("placeholder") or "").strip()
            if placeholder:
                lines.append(f"  Hint: {placeholder}")
        body = "\n".join(lines) or f"- {name} needs your decision."
        invocation_id = _child_invocation_id.get() or "legacy"
        message_key = f"question:{invocation_id}:{uuid.uuid4().hex[:12]}"
        inserted = self._mail(
            name,
            "child_to_parent",
            body,
            message_key=message_key,
            tags="question",
            wake=1,
        )
        return {
            "accepted": True,
            "deduplicated": not inserted,
            "type": child_type,
            "name": name,
            "message_key": message_key,
        }

    def pending_guidance(self, name: str) -> list[dict[str, Any]]:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_pending_guidance",
                {"parent_thread_id": self.parent_thread_id, "name": name},
            )
            return list((res or {}).get("rows") or [])
        with self._connection() as db:
            rows = db.execute(
                "SELECT id,body,created_at,source_call_id,source_run_id,source_turn_id "
                "FROM sub_agent_mailbox WHERE parent_thread_id=? AND name=? "
                "AND direction='parent_to_child' AND delivered_at IS NULL ORDER BY created_at,id",
                (self.parent_thread_id, name),
            ).fetchall()
        return [dict(row) for row in rows]

    def _queue_initial_mail(self, name: str) -> None:
        rows = self.pending_guidance(name)
        if not rows:
            return
        first = rows[0]
        self._pending_prompts[name] = first["body"]
        self._initial_mail_ids[name] = [first["id"]]
        self._offered_mail.setdefault(name, set()).add(first["id"])

    def consume_guidance(self, name: str) -> list[dict[str, Any]]:
        offered = self._offered_mail.setdefault(name, set())
        rows = [row for row in self.pending_guidance(name) if row["id"] not in offered]
        offered.update(row["id"] for row in rows)
        # user:“修”+(这一步消化了哪条补充，子代理接下来产生的事件就归属那条补充的
        # 调用行；不切换的话整轮输出都挂在开场那条消息下，补充只能排在输出后面)。
        for row in rows:
            call_id = str(row.get("source_call_id") or "")
            if call_id:
                self._child_sources[name] = (
                    call_id,
                    str(row.get("source_run_id") or ""),
                    str(row.get("source_turn_id") or ""),
                )
        return [{"content": row["body"], "metadata": {
            "guidance_id": row["id"], "sent_at": row["created_at"], "source": "parent_to_child",
        }} for row in rows]

    def acknowledge_guidance(self, name: str, ids: list[str]) -> None:
        if not ids:
            return
        rust_db = self._active_rust_db()
        if rust_db is not None:
            rust_db.call_sync(
                "sub_agent_ack_guidance",
                {
                    "parent_thread_id": self.parent_thread_id,
                    "name": name,
                    "ids": [str(i) for i in ids],
                    "now": time.time(),
                },
            )
            return
        with self._connection() as db:
            db.executemany(
                "UPDATE sub_agent_mailbox SET delivered_at=COALESCE(delivered_at,?) "
                "WHERE id=? AND parent_thread_id=? AND name=? AND direction='parent_to_child'",
                [(time.time(), message_id, self.parent_thread_id, name) for message_id in ids],
            )

    def finalize_guidance(self, name: str) -> list[dict[str, Any]] | None:
        guidance = self.consume_guidance(name)
        return guidance or None

    async def list(self) -> list[dict[str, Any]]:
        async with self._lock:
            rust_db = self._active_rust_db()
            if rust_db is not None:
                res = await rust_db.call(
                    "sub_agent_list",
                    {"parent_thread_id": self.parent_thread_id},
                )
                return list((res or {}).get("records") or [])
            # user:“QueuePool limit of size 4 overflow 4 reached, connection timed out, timeout 30.00”+
            # (列表是被界面高频轮询的读操作：同步 sqlite 读放线程里，锁等待不再阻塞事件循环)。
            return await asyncio.to_thread(self._list_rows)

    def _list_rows(self) -> list[dict[str, Any]]:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_list",
                {"parent_thread_id": self.parent_thread_id},
            )
            return list((res or {}).get("records") or [])
        with self._connection() as db:
            rows = db.execute(
                "SELECT payload FROM sub_agents WHERE parent_thread_id=? ORDER BY name",
                (self.parent_thread_id,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    async def request_local_context(self, name: str) -> str:
        async with self._lock:
            return self._late_context(self._required(validate_name(name)))

    async def finalize_resumed(self, name: str, result: Any, *, expected_token: str | None = None) -> SubAgentRecord:
        """Converge the durable lifecycle record after approval continuation."""
        async with self._lock:
            record = self._required(validate_name(name))
            # user:“修 问题严重的话 就重新设计”+(终止不可被迟到的审批结果或旧执行覆盖)。
            if record.status in {"terminated", "closed", "deleted"} or (
                expected_token is not None and record.execution_token != expected_token
            ):
                return record
            # user:“把最多 500 字符这个限制给去掉”+(审批或问询恢复后的最终消息同样完整保存。)
            record.summary = str(
                getattr(result, "message", "") or getattr(result, "error", "")
            )
            record.status = _result_status(result)
            record.completed_at = time.time()
            record.lease_until = 0.0
            record.elapsed_ms = int(
                (record.completed_at - (record.started_at or record.completed_at)) * 1000
            )
            if not self._save_if_current(record, expected_token if expected_token is not None else record.execution_token):
                return self._required(validate_name(name))
            return record

    async def finalize_terminal(
        self,
        name: str,
        *,
        status: str = "failed",
        summary: str = "",
        expected_token: str | None = None,
    ) -> dict[str, Any] | None:
        """Converge a member record after a denied or failed continuation.

        The record was ``paused`` while the card waited.  Without this sync it
        stayed paused after the child state had already become cancelled or
        failed, so the interface showed a member that could never finish.
        """
        child_name = validate_name(name)
        async with self._lock:
            record = self._load(child_name)
            if record is None:
                return None
            if record.status in {"terminated", "closed", "deleted"} or (
                expected_token is not None and record.execution_token != expected_token
            ):
                return record.to_dict()
            record.status = status
            record.summary = str(summary or record.summary or "")[:1000]
            record.completed_at = time.time()
            record.lease_until = 0.0
            if record.started_at:
                record.elapsed_ms = int((record.completed_at - record.started_at) * 1000)
            if not self._save_if_current(record, expected_token if expected_token is not None else record.execution_token):
                return self._required(child_name).to_dict()
        await self._record_member_event(record, f"member_{status}")
        await self._publish_member_status(record, event=f"member_{status}")
        return record.to_dict()

    async def drain_parent_mailbox(self) -> list[dict[str, Any]]:
        async with self._lock:
            rust_db = self._active_rust_db()
            if rust_db is not None:
                res = await rust_db.call(
                    "sub_agent_drain_parent_mailbox",
                    {
                        "parent_thread_id": self.parent_thread_id,
                        "mark_delivered": True,
                        "now": time.time(),
                    },
                )
                return list((res or {}).get("rows") or [])
            with self._connection() as db:
                rows = db.execute(
                    "SELECT id,name,body,created_at FROM sub_agent_mailbox WHERE parent_thread_id=? AND direction='child_to_parent' AND delivered_at IS NULL ORDER BY created_at,id",
                    (self.parent_thread_id,),
                ).fetchall()
                now = time.time()
                db.executemany("UPDATE sub_agent_mailbox SET delivered_at=? WHERE id=?", [(now, row["id"]) for row in rows])
            return [dict(row) for row in rows]

    # ── 成员状态变化：会话级事件（供父回合唤醒） ──────────────────────
    #
    # 成员的完成/失败/关闭/被中断会以结构化事件写入父邮箱（持久、按
    # message_key 幂等），并点亮活动信号。父回合结束前可以 drain 这些事件；
    # 若成员仍在跑，则等待下一次活动信号（有租约上限，超时如实上报）。

    def _notify_activity(self) -> None:
        self._activity.set()

    def _pending_mail_count(self) -> int:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_pending_event_count",
                {"parent_thread_id": self.parent_thread_id},
            )
            return int((res or {}).get("count") or 0)
        with self._connection() as db:
            row = db.execute(
                "SELECT COUNT(*) AS n FROM sub_agent_events WHERE parent_thread_id=? AND delivered_at IS NULL",
                (self.parent_thread_id,),
            ).fetchone()
        return int((row["n"] if row else 0) or 0)

    def _write_member_event(self, record: SubAgentRecord, event: str, *, detail: str = "") -> str:
        """Persist one member state change as a durable, session-scoped event.

        Returns the inserted row id, or ``""`` when the transition was already
        recorded. The id doubles as the guidance id of the live delivery, so a
        parent checkpoint acknowledgement marks exactly this row delivered.
        """
        event_id = uuid.uuid4().hex
        event_payload = {
            "event": event,
            "name": record.name,
            "type": record.type,
            "status": record.status,
            # user:“把最多 500 字符这个限制给去掉”+(完成通知向主代理传递完整最终消息。)
            "summary": record.summary or "",
            "detail": str(detail or "")[:500],
            "elapsed_ms": record.elapsed_ms,
            "occurred_at": record.completed_at or time.time(),
        }
        key = f"{event}:{record.name}:{record.completed_at or record.started_at or 0}"
        try:
            rust_db = self._active_rust_db()
            if rust_db is not None:
                res = rust_db.call_sync(
                    "sub_agent_write_event",
                    {
                        "parent_thread_id": self.parent_thread_id,
                        "name": record.name,
                        "payload": event_payload,
                        "event_key": key,
                        "now": time.time(),
                    },
                )
                returned_id = str((res or {}).get("event_id") or "")
                if not returned_id:
                    return ""
                event_id = returned_id
            else:
                with self._connection() as db:
                    cursor = db.execute(
                        "INSERT OR IGNORE INTO sub_agent_events(id,parent_thread_id,name,payload,event_key,created_at) VALUES(?,?,?,?,?,?)",
                        (event_id, self.parent_thread_id, record.name, json.dumps(event_payload, ensure_ascii=False), key, time.time()),
                    )
                if cursor.rowcount == 0:
                    return ""
        except Exception:
            # Registry state survives; the application reconciliation retries
            # publication. Keep the failed outbox write observable in logs.
            _logger.exception("sub-agent lifecycle event write failed parent=%s name=%s event=%s",
                              self.parent_thread_id, record.name, event)
            return ""
        self._notify_activity()
        _notify_member_event()
        # user:“所有message均唤醒”+(成员完成/失败也写一条带唤醒标记的信箱消息：
        # 唤醒只认信箱，事件表退化为审计。父子两条通道因此只有一种载体。)
        # Only terminal results wake; pause/resume/close/interruption remain durable
        # mail without starting an unsolicited model turn. Explicit messages and
        # questions retain their own wake flag.
        wake_key = f"wake:{key}"
        self._mail(
            record.name,
            "child_to_parent",
            member_wake_prompt([{"payload": event_payload}])
            or format_member_event(event_payload),
            message_key=wake_key,
            tags=event,
            wake=int(event in MEMBER_WAKE_EVENTS),
        )
        # user:“子代理异常，主诉：子代理完成后不会回传最终回复”+(父回合还在跑时，
        # 成员一完成就把完整最终消息作为指导注入该回合；回合已结束则由信箱的
        # wake 路径在下一回合投递，两条路都靠 delivered_at 去重。)
        self._deliver_member_event_live(
            record,
            event,
            event_payload,
            event_id,
            guidance_id=f"sub-agent:{self.parent_thread_id}:{record.name}:{wake_key}",
        )
        return event_id

    def _deliver_member_event_live(
        self,
        record: SubAgentRecord,
        event: str,
        payload: dict[str, Any],
        event_id: str,
        guidance_id: str = "",
    ) -> bool:
        """Hand a finished member's final message to a still-running parent.

        Uses the same guidance channel as the child ``message`` tool, so the
        kernel takes it at its next step boundary and forces one more step if
        the parent had already produced a final answer. A parent run that is no
        longer alive rejects the injection; the durable row then stays pending
        for the next-turn wake path.
        """
        if event not in MEMBER_WAKE_EVENTS:
            return False
        sink = getattr(self.runner, "parent_guidance_sink", None)
        if not callable(sink):
            return False
        text = member_wake_prompt([{"payload": payload}])
        if not text:
            return False
        metadata = {
            "source": "sub_agent",
            "name": record.name,
            "type": record.type,
            "status": record.status,
            "summary": record.summary,
            "session_id": record.sub_session_id,
            "sub_session_id": record.sub_session_id,
            "model_id": record.model_id,
            "reasoning_level": record.reasoning_level,
            "parent_call_id": record.source_call_id,
            "parent_run_id": record.source_run_id,
            "parent_turn_id": record.source_turn_id,
            "lifecycle_event": event,
        }
        args = (self.parent_thread_id, record.source_run_id, text, guidance_id or event_id)
        try:
            inspect.signature(sink).bind(*args, metadata)
        except (TypeError, ValueError):
            # Keep compatibility with injected/legacy four-argument sinks.
            try:
                return bool(sink(*args))
            except BaseException:
                return False
        try:
            return bool(sink(*args, metadata))
        except BaseException:
            return False

    async def _record_member_event(self, record: SubAgentRecord, event: str, *, detail: str = "") -> None:
        """Persist a member state change and publish it to the open session.

        The durable row is written by ``_write_member_event``; the publish pushes
        the member's own status onto the parent's live stream so the interface
        can show it while the turn is still open. Bounded by construction: one
        event per lifecycle transition, never per streamed child event.
        """
        self._write_member_event(record, event, detail=detail)
        await self._publish_member_status(record, event=event)

    def _member_status_event_id(self, record: SubAgentRecord) -> str:
        # user:“check，事件通道压力过高：可靠通道 32/64；已丢弃 257 帧可丢进度；正在自动恢复，无需操作”+(提取确定性状态事件 ID 供对账阶段提前判重)
        return hashlib.sha256(
            f"member-status:{self.parent_thread_id}:{record.name}:{record.status}:"
            f"{record.started_at}:{record.completed_at}:{record.source_turn_id}".encode()
        ).hexdigest()[:32]

    async def _publish_member_status(
        self,
        record: SubAgentRecord,
        *,
        event: str,
        sink: Any | None = None,
    ) -> None:
        """Publish one member's durable status onto the parent's live stream.

        Driven by the member's own lifecycle (started / finished / failed /
        paused / closed / interrupted), not by the parent's tool-call row, so a
        member that finishes mid-turn reads as finished immediately instead of
        staying "running" until the turn ends or the periodic record poll runs.
        Best-effort: an absent or failing sink never affects the member.
        """
        target_sink = sink if sink is not None else getattr(self.runner, "parent_event_sink", None)
        if target_sink is None:
            return
        from lamtools_core.event import CoreEvent

        # The record uses ``source_*`` names while the projection reads
        # ``parent_*``. Publish both so a status row can be nested under the
        # member's parent card instead of floating with no linkage.
        record_payload = record.to_dict()
        record_payload.update({
            "agent": record.name,
            "parent_call_id": record.source_call_id,
            "parent_run_id": record.source_run_id,
            "parent_turn_id": record.source_turn_id,
        })

        try:
            await target_sink.emit(CoreEvent(
                name="runtime.sub_agent_status",
                category="message",
                payload={"event": event, "sub_agent": record_payload},
                event_id=self._member_status_event_id(record),
                session_id=self.parent_thread_id,
                run_id=str(record.source_run_id or ""),
                turn_id=str(record.source_turn_id or ""),
                tags=["sub_agent", "status"],
            ))
        except asyncio.CancelledError:
            raise
        except Exception:
            _logger.exception("sub-agent status publication failed parent=%s name=%s event=%s",
                              self.parent_thread_id, record.name, event)
            return

    async def drain_member_events(self) -> list[dict[str, Any]]:
        """Deliver (once) every pending member state-change event."""
        async with self._lock:
            rust_db = self._active_rust_db()
            if rust_db is not None:
                res = await rust_db.call(
                    "sub_agent_drain_member_events",
                    {"parent_thread_id": self.parent_thread_id, "now": time.time()},
                )
                return list((res or {}).get("events") or [])
            with self._connection() as db:
                rows = db.execute(
                    "SELECT id,payload,created_at FROM sub_agent_events WHERE parent_thread_id=? AND delivered_at IS NULL ORDER BY created_at,id",
                    (self.parent_thread_id,),
                ).fetchall()
                now = time.time()
                db.executemany(
                    "UPDATE sub_agent_events SET delivered_at=? WHERE id=?",
                    [(now, row["id"]) for row in rows],
                )
        events: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row["payload"])
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                events.append(payload)
        return events

    async def has_active_members(self) -> bool:
        """True while any member has queued work or a run in flight."""
        async with self._lock:
            if self._pending_prompts:
                return True
            if any(not task.done() for task in self._tasks.values()):
                return True
            return any(not task.done() for task in self._inline_tasks.values())

    def note_member_wait_turn(self, turn_id: object) -> None:
        """Record the turn whose members-running fact is currently published.

        Called by the kernel loop when it publishes the fact at a turn terminal,
        so the supervisor can retract it for that same turn once the last member
        it named finishes.
        """
        self._member_wait_turn_id = str(turn_id or "")

    def _no_members_remain(self, *, exclude: str = "") -> bool:
        """True when nothing is queued and no member other than ``exclude`` runs.

        ``exclude`` is the member whose own drive loop is finishing: its task is
        still alive while it emits this check, so it must not count itself.
        """
        if self._pending_prompts:
            return False
        if any(not task.done() for name, task in self._inline_tasks.items() if name != exclude):
            return False
        return all(task.done() for name, task in self._tasks.items() if name != exclude)

    async def report_members_drained(self) -> bool:
        """Retract the members-running fact once nothing is left to run.

        Publishes ``runtime.sub_agent_report`` (``waiting_on_members`` false) to
        the parent thread for the turn recorded by ``note_member_wait_turn``, so
        an ended turn stops advertising members that have since finished. The
        recorded turn is consumed, so one drain publishes one retraction.
        """
        turn_id = self._member_wait_turn_id
        if not turn_id:
            return False
        sink = getattr(self.runner, "parent_event_sink", None)
        if sink is None:
            return False
        from lamtools_core.event import CoreEvent

        try:
            await sink.emit(CoreEvent(
                name="runtime.sub_agent_report",
                category="message",
                payload={"waiting_on_members": False, "members": []},
                session_id=self.parent_thread_id,
                turn_id=turn_id,
                tags=["sub_agent", "report"],
            ))
        except BaseException:
            return False
        self._member_wait_turn_id = ""
        return True

    async def _maybe_report_members_drained(self, *, exclude: str = "") -> None:
        """Retract the published fact when the last of its members just ended."""
        if not self._member_wait_turn_id or not self._no_members_remain(exclude=exclude):
            return
        try:
            await self.report_members_drained()
        except BaseException:
            return

    async def active_member_status(self) -> list[dict[str, Any]]:
        """Snapshot of members still running (for lease-timeout reporting).

        One query for every running member: this runs at the end of a turn that
        still has members, so it must not cost one connection per member.
        """
        async with self._lock:
            names = [name for name, task in self._tasks.items() if not task.done()]
        if not names:
            return []
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = await rust_db.call(
                "sub_agent_list_by_names",
                {"parent_thread_id": self.parent_thread_id, "names": names},
            )
            payloads = list((res or {}).get("records") or [])
        else:
            placeholders = ",".join("?" for _ in names)
            try:
                with self._connection() as db:
                    rows = db.execute(
                        f"SELECT payload FROM sub_agents WHERE parent_thread_id=? AND name IN ({placeholders})",
                        (self.parent_thread_id, *names),
                    ).fetchall()
            except sqlite3.OperationalError:
                return []
            payloads = [json.loads(row["payload"]) for row in rows]
        now = time.time()
        out: list[dict[str, Any]] = []
        for payload in payloads:
            record = SubAgentRecord(**payload)
            out.append(
                {
                    "name": record.name,
                    "type": record.type,
                    "status": record.status,
                    "running_ms": int((now - (record.started_at or now)) * 1000),
                    "summary": (record.summary or "")[:200],
                }
            )
        out.sort(key=lambda item: item["name"])
        return out

    async def sync_agent_runs(self) -> int:
        """Rebuild this parent's agent_runs projection from durable records.

        Startup recovery calls this after the sqlite registry is settled, so a
        projection lost while the process was down is restored from the same
        authority the supervisor uses.
        """
        store = self._agent_run_store
        if store is None:
            return 0
        live_names: set[str] = set()
        for payload in await self.list():
            name = str(payload.get("name") or "")
            record = self._load(name)
            if record is None:
                continue
            live_names.add(name)
            await store.upsert_agent_run(
                _agent_run_from_record(self.parent_thread_id, record)
            )
        # A record that no longer exists was deleted while the projection could
        # not be written. Keep the row (transcript identity) but hide it.
        for run in await store.list_agent_runs(parent_thread_id=self.parent_thread_id):
            if run.name and run.name not in live_names and run.status != "deleted":
                run.status = "deleted"
                await store.upsert_agent_run(run)
        return len(live_names)

    async def wait_for_activity(self, timeout: float) -> str:
        """Wait for the next member state change.

        Returns ``"activity"`` when something changed (or undelivered mail is
        already waiting) and ``"timeout"`` when the lease expired first.
        """
        self._activity.clear()
        if self._pending_mail_count() > 0:
            return "activity"
        try:
            await asyncio.wait_for(self._activity.wait(), timeout=max(float(timeout), 0.0))
            return "activity"
        except (TimeoutError, asyncio.TimeoutError):
            return "timeout"

    async def shutdown(self) -> None:
        self._closed = True
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        closer = getattr(self._owned_runner, "close", None)
        if callable(closer):
            await closer()
        self._owned_runner = None
        async with self._lock:
            for name in list(self._tasks):
                record = self._load(name)
                if record and record.status == "running":
                    record.status = "interrupted"
                    record.completed_at = time.time()
                    self._save(record)
                    await self._record_member_event(
                        record, "member_interrupted", detail="进程关闭时该成员仍在运行"
                    )
            self._tasks.clear()
        if self._agent_run_tasks:
            await asyncio.gather(*list(self._agent_run_tasks), return_exceptions=True)
        key = (str(self.database_path.parent.resolve()), self.parent_thread_id)
        if _SUPERVISORS.get(key) is self:
            _SUPERVISORS.pop(key, None)
        self.release_db()

    def _required(self, name: str) -> SubAgentRecord:
        record = self._load(name)
        if record is None:
            raise ValueError(f"sub-agent not found: {name}")
        return record

    def _load(self, name: str) -> SubAgentRecord | None:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_load",
                {"parent_thread_id": self.parent_thread_id, "name": name},
            )
            if res and res.get("found") and isinstance(res.get("record"), dict):
                return SubAgentRecord(**res["record"])
            return None
        with self._connection() as db:
            row = db.execute("SELECT payload FROM sub_agents WHERE parent_thread_id=? AND name=?", (self.parent_thread_id, name)).fetchone()
        return SubAgentRecord(**json.loads(row["payload"])) if row else None

    def _save(self, record: SubAgentRecord) -> None:
        if not record.execution_token:
            record.execution_token = uuid.uuid4().hex
        rust_db = self._active_rust_db()
        if rust_db is not None:
            rust_db.call_sync(
                "sub_agent_save",
                {
                    "parent_thread_id": self.parent_thread_id,
                    "name": record.name,
                    "record": record.to_dict(),
                },
            )
        else:
            with self._connection() as db:
                db.execute(
                    "INSERT INTO sub_agents(parent_thread_id,name,payload) VALUES(?,?,?) ON CONFLICT(parent_thread_id,name) DO UPDATE SET payload=excluded.payload",
                    (self.parent_thread_id, record.name, json.dumps(record.to_dict(), ensure_ascii=False)),
                )
        self._mirror_agent_run(record)

    def _save_if_current(self, record: SubAgentRecord, token: str) -> bool:
        # user:“修 问题严重的话 就重新设计”+(在同一数据库写入中校验执行凭据，其他连接提交的终止同样优先)。
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_save_if_current",
                {
                    "parent_thread_id": self.parent_thread_id,
                    "name": record.name,
                    "token": token,
                    "record": record.to_dict(),
                },
            )
            changed = bool((res or {}).get("changed"))
        else:
            with self._connection() as db:
                changed = bool(db.execute(
                    "UPDATE sub_agents SET payload=? WHERE parent_thread_id=? AND name=? "
                    "AND COALESCE(json_extract(payload, '$.execution_token'), '')=? "
                    "AND json_extract(payload, '$.status') NOT IN ('terminated','closed','deleted')",
                    (json.dumps(record.to_dict(), ensure_ascii=False), self.parent_thread_id, record.name, token),
                ).rowcount)
        if changed:
            self._mirror_agent_run(record)
        return changed

    def _mirror_agent_run(self, record: SubAgentRecord) -> None:
        """Project one durable record into the turn-control read model.

        The mirror is best-effort and never blocks a member transition: a
        failed projection is repaired by ``reconcile_sub_agent_state`` at the
        next startup or watchdog pass. Keeping it off the sqlite commit path
        also means a core.db lock can never freeze sub-agent lifecycle work.
        """
        store = self._agent_run_store
        if store is None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        run = _agent_run_from_record(self.parent_thread_id, record)
        task = loop.create_task(
            store.upsert_agent_run(run), name=f"agent-run:{run.agent_run_id}"
        )
        self._agent_run_tasks.add(task)

        def _finished(done: asyncio.Task[Any]) -> None:
            self._agent_run_tasks.discard(done)
            if done.cancelled():
                return
            exc = done.exception()
            if exc is not None:
                # The projection is repaired by sync_agent_runs; never let a
                # mirror failure surface as an unretrieved task exception.
                _logger.debug(
                    "[sub-agent] agent_run mirror failed name=%s: %s",
                    record.name,
                    exc,
                )

        task.add_done_callback(_finished)

    def _mail(
        self,
        name: str,
        direction: str,
        body: str,
        *,
        message_key: str,
        tags: str = "",
        wake: int = 0,
        source_call_id: str = "",
        source_run_id: str = "",
        source_turn_id: str = "",
    ) -> bool:
        """Write one mailbox row.

        ``tags`` names what the message is (question / message / finished /
        failed) and ``wake`` marks it as a reason to wake the parent: the wake
        watchdog reads this table, not the audit event table.
        """
        inserted, _ = self._mail_with_id(
            name,
            direction,
            body,
            message_key=message_key,
            tags=tags,
            wake=wake,
            source_call_id=source_call_id,
            source_run_id=source_run_id,
            source_turn_id=source_turn_id,
            fetch_id=False,
        )
        return inserted

    def _mail_with_id(
        self,
        name: str,
        direction: str,
        body: str,
        *,
        message_key: str,
        tags: str = "",
        wake: int = 0,
        source_call_id: str = "",
        source_run_id: str = "",
        source_turn_id: str = "",
        fetch_id: bool = True,
    ) -> tuple[bool, str | None]:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync(
                "sub_agent_mail_insert",
                {
                    "parent_thread_id": self.parent_thread_id,
                    "name": name,
                    "direction": direction,
                    "body": body,
                    "message_key": message_key,
                    "tags": str(tags or ""),
                    "wake": 1 if wake else 0,
                    "source_call_id": str(source_call_id or ""),
                    "source_run_id": str(source_run_id or ""),
                    "source_turn_id": str(source_turn_id or ""),
                    "fetch_id": fetch_id,
                    "now": time.time(),
                },
            )
            return bool((res or {}).get("inserted")), (res or {}).get("message_id")
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        new_id = uuid.uuid4().hex
        with self._connection() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO sub_agent_mailbox(id,parent_thread_id,name,direction,body,digest,message_key,created_at,tags,wake,source_call_id,source_run_id,source_turn_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    new_id,
                    self.parent_thread_id,
                    name,
                    direction,
                    body,
                    digest,
                    message_key,
                    time.time(),
                    str(tags or ""),
                    1 if wake else 0,
                    str(source_call_id or ""),
                    str(source_run_id or ""),
                    str(source_turn_id or ""),
                ),
            )
            inserted = cursor.rowcount > 0
            msg_id: str | None = new_id if inserted else None
            if not inserted and fetch_id:
                row = db.execute(
                    "SELECT id FROM sub_agent_mailbox WHERE parent_thread_id=? AND name=? "
                    "AND direction=? AND message_key=?",
                    (self.parent_thread_id, name, direction, message_key),
                ).fetchone()
                msg_id = str(row["id"]) if row else None
            return inserted, msg_id

    def mail_receipt_matches(
        self, receipt: str | None, *, name: str, direction: str,
        message_key: str, body: str, tags: str, wake: int,
    ) -> bool:
        """Verify a duplicate's immutable evidence, including its wake semantics.

        Both mailbox writers persist the same digest in the same SQLite file.
        The native writer has committed before returning its duplicate receipt;
        a short read-only check is needed only on retry, not on first delivery.
        """
        if not receipt:
            return False
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = rust_db.call_sync("sub_agent_mail_receipt_matches", {
                "id": receipt, "parent_thread_id": self.parent_thread_id,
                "name": name, "direction": direction, "message_key": message_key,
                "digest": digest, "tags": tags, "wake": 1 if wake else 0,
            })
            return bool(res.get("matches"))
        with self._connection() as db:
            row = db.execute(
                "SELECT digest,tags,wake FROM sub_agent_mailbox "
                "WHERE id=? AND parent_thread_id=? AND name=? AND direction=? AND message_key=?",
                (receipt, self.parent_thread_id, name, direction, message_key),
            ).fetchone()
        return bool(row and row["digest"] == digest
                    and row["tags"] == tags and row["wake"] == (1 if wake else 0))

    def delivered_guidance_bodies(self, name: str) -> list[str]:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            return list(rust_db.call_sync("sub_agent_delivered_guidance_bodies", {
                "parent_thread_id": self.parent_thread_id, "name": name,
            }).get("bodies") or [])
        with self._connection() as db:
            rows = db.execute(
                "SELECT body FROM sub_agent_mailbox WHERE parent_thread_id=? AND name=? "
                "AND direction='parent_to_child' AND delivered_at IS NOT NULL",
                (self.parent_thread_id, name),
            ).fetchall()
        return [str(row["body"]) for row in rows]


_SUPERVISORS: dict[tuple[str, str], SubAgentSupervisor] = {}

# Creating a supervisor is slow (runner construction, plugin assembly, recovery
# scan) and the UI polls `sub_agent.list`, so a cold thread can receive several
# concurrent first calls. Without serialization each of them builds its own
# runner and opens its own database access. The lock is per (event loop, key):
# asyncio locks bind to the loop that first contends on them, and embedding
# hosts can drive one process from more than one loop.
_CREATE_LOCKS: "WeakKeyDictionary[asyncio.AbstractEventLoop, WeakValueDictionary[str, asyncio.Lock]]" = (
    WeakKeyDictionary()
)


def _create_lock(key: tuple[str, str]) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    locks = _CREATE_LOCKS.get(loop)
    if locks is None:
        locks = WeakValueDictionary()
        _CREATE_LOCKS[loop] = locks
    identity = "\x00".join(key)
    lock = locks.get(identity)
    if lock is None:
        lock = asyncio.Lock()
        locks[identity] = lock
    return lock


def _remember_supervisor(supervisor: "SubAgentSupervisor") -> None:
    """Adopt a supervisor as this process's owner of one parent session.

    The durable sub-agent rows stay the authority; this index only answers
    "who in this process can drive them", so a restart-recovered supervisor is
    reachable by ``find_sub_agent_supervisor`` instead of being invisible.
    """
    key = (str(supervisor.database_path.parent.resolve()), supervisor.parent_thread_id)
    # user:“修 问题严重的话 就重新设计”+(对账对象没有执行权，不能取代仍持有任务的所有者)。
    if supervisor._closed or not any(callable(getattr(supervisor.runner, attr, None)) for attr in ("run", "resume_interrupted")):
        return
    incumbent = _SUPERVISORS.get(key)
    if incumbent is not None and incumbent is not supervisor:
        return
    if key not in _SUPERVISORS and len(_SUPERVISORS) >= SUB_AGENT_MAX_SUPERVISORS:
        # Same bound as ``get_sub_agent_supervisor``: startup reconciliation
        # visits every parent, and an unbounded index would keep one runner per
        # session alive for the whole process. Only an idle entry is dropped.
        for candidate_key, candidate in list(_SUPERVISORS.items()):
            if candidate.has_active_work():
                continue
            _SUPERVISORS.pop(candidate_key, None)
            break
    _SUPERVISORS[key] = supervisor


def find_sub_agent_supervisor(parent_thread_id: object, *, data_dir: Path | str | None = None) -> SubAgentSupervisor | None:
    """Return the live supervisor for one parent session, if this process owns it.

    Used by the kernel loop to drain member events at the end of a turn without
    needing to know the supervisor's data directory.
    """
    thread_id = str(parent_thread_id or "")
    if not thread_id:
        return None
    if data_dir is not None:
        supervisor = _SUPERVISORS.get((str(Path(data_dir).resolve()), thread_id))
        return supervisor if supervisor is not None and not supervisor._initializing else None
    for (_, supervisor_thread_id), supervisor in _SUPERVISORS.items():
        if supervisor_thread_id == thread_id and not supervisor._initializing:
            return supervisor
    return None


async def get_sub_agent_supervisor(
    *,
    parent_thread_id: str,
    runner: Any = None,
    data_dir: str | Path,
    update_existing_runner: bool = True,
    runner_factory: Any = None,
) -> SubAgentSupervisor:
    # user:“修 问题严重的话 就重新设计”+(执行所有者的所有入口都拒绝纯投影对象)。
    if runner_factory is not None:
        if runner is not None or update_existing_runner:
            raise ValueError("Lazy runner creation is only for cold admission")
    elif not any(callable(getattr(runner, attr, None)) for attr in ("run", "resume_interrupted")):
        raise ValueError("Sub-agent execution owner is not configured")
    key = (str(Path(data_dir).resolve()), str(parent_thread_id))
    supervisor = _SUPERVISORS.get(key)
    if supervisor is None or supervisor._initializing:
        # user:“并发竞争”+(冷会话的第一批轮询会并发地各建一个监督器：锁内建只付一次插件装配与恢复扫描)。
        async with _create_lock(key):
            supervisor = _SUPERVISORS.get(key)
            if supervisor is not None:
                if update_existing_runner:
                    supervisor.update_runner(runner)
                return supervisor
            if runner_factory is not None:
                runner = await runner_factory()
                if not any(callable(getattr(runner, attr, None)) for attr in ("run", "resume_interrupted")):
                    raise ValueError("Sub-agent execution owner is not configured")
            if len(_SUPERVISORS) >= SUB_AGENT_MAX_SUPERVISORS:
                # Bound the resident set: every supervisor owns a runner and an
                # independent MCP registry, so a long-lived process that visits
                # many sessions would otherwise accumulate them forever.
                for candidate_key, candidate in list(_SUPERVISORS.items()):
                    if candidate_key == key or candidate.has_active_work():
                        continue
                    _SUPERVISORS.pop(candidate_key, None)
                    try:
                        await candidate.shutdown()
                    except BaseException:
                        _logger.exception("[sub-agent] failed to shut down an idle supervisor")
                    break
            supervisor = SubAgentSupervisor(
                parent_thread_id=parent_thread_id,
                runner=runner,
                database_path=Path(data_dir) / "sub_agents.sqlite3",
            )
            # Reserve the slot for close/eviction, but do not expose an owner
            # until recovery completes. Concurrent callers wait on the same
            # creation lock rather than skipping the orphan scan.
            supervisor._initializing = True
            _SUPERVISORS[key] = supervisor
            try:
                await supervisor.recover()
                if supervisor._closed:
                    raise RuntimeError("Sub-agent execution owner closed during recovery")
            except BaseException:
                if _SUPERVISORS.get(key) is supervisor:
                    _SUPERVISORS.pop(key, None)
                supervisor.release_db()
                raise
            finally:
                supervisor._initializing = False
    elif update_existing_runner:
        supervisor.update_runner(runner)
    return supervisor


def register_sub_agent_lifecycle_operations(
    catalog: Any,
    *,
    runner_factory: Any,
    data_dir: str | Path,
) -> None:
    """Mount the GUI/CLI-neutral lifecycle surface on an operation catalog."""

    from lamtools_core.app.operation_catalog import OperationResult

    async def supervisor_for(request: Any) -> SubAgentSupervisor:
        thread_id = str(
            request.payload.get("thread_id") or request.payload.get("threadId") or ""
        ).strip()
        if not thread_id:
            raise ValueError("thread_id is required")
        # user:“QueuePool limit of size 4 overflow 4 reached, connection timed out, timeout 30.00”+
        # (界面每 220ms 轮询一次 sub_agent.list，每条都重建一次 runner、装配一次插件、
        #  再读一次核心库；已有监督器时这些成本全是白付，并且一直占着连接池)。
        async def build_runner():
            runner = runner_factory()
            if inspect.isawaitable(runner):
                runner = await runner
            runner.session_prefix = thread_id
            # user:“修 问题严重的话 就重新设计”+(冷启动运行器继承所属会话的工作目录与权限，不使用通用工厂默认值)。
            state_store = getattr(runner, "state_store", None)
            state = await state_store.get(thread_id) if state_store is not None else None
            runtime_snapshot = dict(getattr(state, "metadata", {}).get("runtime_snapshot") or {})
            runtime_snapshot.update(dict(request.payload.get("runtime_snapshot") or {}))
            for attr in ("approval_policy", "permission_preset", "active_tier", "tier_tools", "allow_access_outside_workdir"):
                if attr in runtime_snapshot:
                    setattr(runner, attr, runtime_snapshot[attr])
            work_root = request.payload.get("work_root") or getattr(state, "metadata", {}).get("work_root")
            if work_root:
                runner.work_root = Path(work_root)
            runner.runtime_snapshot = runtime_snapshot or getattr(runner, "runtime_snapshot", None)
            return runner

        return await get_sub_agent_supervisor(
            parent_thread_id=thread_id,
            runner_factory=build_runner,
            data_dir=data_dir,
            # Lifecycle RPC runners are generic fallbacks.  An existing
            # supervisor may already hold the actual parent turn's approval,
            # event, and guidance context; do not replace it here.
            update_existing_runner=False,
        )

    async def lifecycle(request: Any) -> Any:
        try:
            supervisor = await supervisor_for(request)
            payload = request.payload
            metadata = request.metadata if isinstance(request.metadata, dict) else {}
            source_ids = {
                "call_id": str(payload.get("call_id") or metadata.get("call_id") or ""),
                "run_id": str(
                    payload.get("parent_run_id")
                    or payload.get("run_id")
                    or metadata.get("parent_run_id")
                    or metadata.get("run_id")
                    or ""
                ),
                "turn_id": str(
                    payload.get("parent_turn_id")
                    or payload.get("turn_id")
                    or metadata.get("parent_turn_id")
                    or metadata.get("turn_id")
                    or ""
                ),
                "message_id": str(metadata.get("parent_message_id") or ""),
                "part_id": str(metadata.get("parent_part_id") or ""),
            }
            if request.name == "sub_agent.list":
                return OperationResult(request.name, payload={"items": await supervisor.list()})
            if request.name == "sub_agent.interrupt_member":
                return OperationResult(request.name, payload=await supervisor.interrupt_member(payload.get("name")))
            if request.name == "sub_agent.resume_member":
                return OperationResult(request.name, payload=await supervisor.resume_member(payload.get("name")))
            if request.name == "sub_agent.create":
                result = await supervisor.create_operation(
                    type=payload.get("type"),
                    name=payload.get("name"),
                    model=payload.get("model"),
                    reasoning_level=payload.get("reasoning_level"),
                    source_ids=source_ids,
                    execution_directory=payload.get("execution_directory"),
                )
                return OperationResult(request.name, payload=result.to_dict())
            if request.name == "sub_agent.close":
                result = await supervisor.close_operation(
                    type=payload.get("type"),
                    name=payload.get("name"),
                    model=payload.get("model"),
                    reasoning_level=payload.get("reasoning_level"),
                    source_ids=source_ids,
                )
                return OperationResult(request.name, payload=result.to_dict())
            if request.name == "sub_agent.delete":
                return OperationResult(
                    request.name,
                    payload=await supervisor.delete_operation(name=payload.get("name")),
                )
            if request.name == "sub_agent.interrupt":
                # Stop for the members themselves: the parent turn may already
                # be terminal, so this never touches the parent runtime. A
                # per-member Stop keeps its documented "can be continued"
                # meaning; only a session terminate writes the final state.
                victims = await supervisor.interrupt_active(control_guard=metadata.get("control_guard"))
                return OperationResult(request.name, payload={
                    "items": victims,
                    "lifecycle_action": "members_interrupted",
                })
            if request.name == "sub_agent.terminate":
                victims = await supervisor.interrupt_active(include_paused=True, final_status="terminated", control_guard=metadata.get("control_guard"))
                return OperationResult(request.name, payload={"items": victims, "lifecycle_action": "members_terminated"})
            if request.name == "sub_agent.pause":
                # Per-member Stop has the same meaning as the session Stop: the
                # member is parked and can be continued, not killed. The kill
                # entry point stays ``sub_agent.interrupt``.
                parked = await supervisor.pause_active(control_guard=metadata.get("control_guard"))
                return OperationResult(request.name, payload={
                    "items": parked,
                    "lifecycle_action": "members_suspended",
                })
            if request.name == "sub_agent.resume":
                # One Resume press covers both stoppings: members interrupted by
                # a terminate or a crash, and members a pause parked.
                resumed = [] if payload.get("suspended_only") else await supervisor.resume_interrupted()
                resumed += await supervisor.resume_suspended()
                return OperationResult(request.name, payload={
                    "items": resumed,
                    "lifecycle_action": "members_resumed",
                })
            accepted = await supervisor.message(
                type=payload.get("type"),
                name=payload.get("name"),
                prompt=payload.get("prompt"),
                source_ids=source_ids,
            )
            return OperationResult(request.name, payload=accepted)
        except ValueError as exc:
            return OperationResult(request.name, status="error", payload={"error": str(exc)})

    for operation_name in (
        "sub_agent.list",
        "sub_agent.interrupt_member",
        "sub_agent.resume_member",
        "sub_agent.terminate",
        "sub_agent.create",
        "sub_agent.close",
        "sub_agent.delete",
        "sub_agent.message",
        "sub_agent.interrupt",
        "sub_agent.pause",
        "sub_agent.resume",
    ):
        if not catalog.has(operation_name):
            catalog.register(operation_name, lifecycle)


async def shutdown_sub_agent_supervisors() -> None:
    supervisors = list(_SUPERVISORS.values())
    _SUPERVISORS.clear()
    await asyncio.gather(*(item.shutdown() for item in supervisors), return_exceptions=True)


async def shutdown_parent_sub_agents(parent_thread_id: str) -> None:
    matches = [key for key in _SUPERVISORS if key[1] == str(parent_thread_id)]
    supervisors = [_SUPERVISORS.pop(key) for key in matches]
    await asyncio.gather(*(item.shutdown() for item in supervisors), return_exceptions=True)


def _mailbox_native_call(path: Path, op: str, payload: dict[str, Any] | None = None) -> Any:
    """Use the same SQLite implementation even when no supervisor is resident."""
    rust_db, owned = acquire_rust_db_for_path(path, strict=True)
    if rust_db is None:
        return None
    try:
        result = rust_db.call_sync(op, payload)
        if not isinstance(result, dict):
            raise RustDbError("protocol", f"Invalid native mailbox response for {op}")
        return result
    finally:
        if owned:
            release_rust_db_for_path(path)


def list_mailbox_parent_threads(path: Path) -> list[str]:
    if not path.is_file():
        return []
    res = _mailbox_native_call(path, "sub_agent_list_parent_threads")
    if res is not None:
        return list(res.get("threads") or [])
    try:
        with closing(sqlite3.connect(path)) as db:
            return [str(row[0]) for row in db.execute("SELECT DISTINCT parent_thread_id FROM sub_agents")]
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        return []


def drain_parent_mailbox(
    database_path: str | Path,
    parent_thread_id: str,
    *,
    mark_delivered: bool = True,
) -> list[dict[str, Any]]:
    path = Path(database_path)
    if not path.is_file():
        return []
    res = _mailbox_native_call(
        path,
        "sub_agent_drain_parent_mailbox",
        {
            "parent_thread_id": str(parent_thread_id),
            "mark_delivered": bool(mark_delivered),
            "now": time.time(),
        },
    )
    if res is not None:
        return list((res or {}).get("rows") or [])
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute(
                "SELECT id,name,body,created_at FROM sub_agent_mailbox WHERE parent_thread_id=? AND direction='child_to_parent' AND delivered_at IS NULL ORDER BY created_at,id",
                (str(parent_thread_id),),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table:" not in str(exc):
                raise
            return []
        if mark_delivered:
            now = time.time()
            db.executemany(
                "UPDATE sub_agent_mailbox SET delivered_at=? WHERE id=?",
                [(now, row["id"]) for row in rows],
            )
    return [dict(row) for row in rows]


def acknowledge_parent_mailbox(
    database_path: str | Path,
    parent_thread_id: str,
    message_ids: list[str],
) -> None:
    """Mark only messages actually handed to a started parent run."""
    ids = [str(item) for item in message_ids if str(item)]
    path = Path(database_path)
    if not ids or not path.is_file():
        return
    res = _mailbox_native_call(
        path,
        "sub_agent_ack_parent_mailbox",
        {"parent_thread_id": str(parent_thread_id), "ids": ids, "now": time.time()},
    )
    if res is not None:
        return
    placeholders = ",".join("?" for _ in ids)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            f"UPDATE sub_agent_mailbox SET delivered_at=? "
            f"WHERE parent_thread_id=? AND direction='child_to_parent' "
            f"AND delivered_at IS NULL AND id IN ({placeholders})",
            (time.time(), str(parent_thread_id), *ids),
        )


def acknowledge_parent_guidance(database_path: str | Path, parent_thread_id: str, guidance_ids: list[str]) -> None:
    """Translate injected guidance IDs to mailbox receipts after the parent checkpoint."""
    path = Path(database_path)
    ids = set(guidance_ids)
    if not ids or not path.is_file():
        return
    res = _mailbox_native_call(
        path,
        "sub_agent_ack_parent_guidance",
        {
            "parent_thread_id": str(parent_thread_id),
            "guidance_ids": list(ids),
            "now": time.time(),
        },
    )
    if res is not None:
        return
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute(
            "SELECT id,name,message_key FROM sub_agent_mailbox WHERE parent_thread_id=? "
            "AND direction='child_to_parent' AND delivered_at IS NULL", (parent_thread_id,),
        ).fetchall()
    acknowledge_parent_mailbox(path, parent_thread_id, [
        message_id for message_id, name, key in rows
        if f"sub-agent:{parent_thread_id}:{name}:{key}" in ids
    ])


# ── Waking an idle parent: durable member lifecycle events ──────────────────
#
# `sub_agent_events` already carries the member lifecycle facts and their
# delivery state. The kernel drains them while a parent turn is alive; when the
# turn has already ended there is nobody to drain them, so the watchdog in
# `app/memory_resume_supervisor.py` uses these helpers to find the threads that
# need waking and to claim the rows it delivers (dedupe is `delivered_at`).
#
# Only completion and failure wake a session on their own. A paused member is a
# human boundary (a question or approval is waiting for a person), and closing
# one is a user action. An interruption is reported alongside a completion or
# failure, but never starts a parent turn by itself.
MEMBER_WAKE_EVENTS = ("member_finished", "member_failed")
# When a completion/failure causes a turn, also report recover/shutdown
# interruptions from the same pending batch. An interruption alone does not
# restart a parent session; it remains durable until a suitable report occurs.
MEMBER_WAKE_REPORT_EVENTS = (*MEMBER_WAKE_EVENTS, "member_interrupted")


def member_event_payload(item: dict[str, Any]) -> dict[str, Any]:
    raw = item.get("payload")
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raw = item.get("payload_json")
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def member_event_triggers_wake(payload: dict[str, Any]) -> bool:
    return str(payload.get("event") or "") in MEMBER_WAKE_EVENTS


def member_event_is_reportable(payload: dict[str, Any]) -> bool:
    return str(payload.get("event") or "") in MEMBER_WAKE_REPORT_EVENTS


def format_member_event(payload: dict[str, Any]) -> str:
    """One human line per member state change, shared by every consumer."""
    event = str(payload.get("event") or "member_update")
    if event == "members_still_running":
        members = payload.get("members") or []
        detail = "；".join(
            "{name}（{status}，已运行 {secs:.0f} 秒）".format(
                name=str(member.get("name") or "?"),
                status=str(member.get("status") or "running"),
                secs=float(member.get("running_ms") or 0) / 1000.0,
            )
            for member in members
            if isinstance(member, dict)
        )
        suffix = "（本次等待已到租约上限）" if payload.get("lease_timed_out") else ""
        return (
            f"- 成员仍在运行{suffix}：{detail or '未知'}。"
            "你可以继续等下一个事件，也可以先推进不依赖他们的工作。"
        )
    name = str(payload.get("name") or "(未署名成员)")
    elapsed = payload.get("elapsed_ms")
    elapsed_text = (
        f"，用时 {float(elapsed) / 1000.0:.0f} 秒"
        if isinstance(elapsed, (int, float)) and elapsed
        else ""
    )
    label = {
        "member_finished": "已完成",
        "member_paused": "已暂停（在等确认或补充信息）",
        "member_failed": "已失败",
        "member_closed": "已关闭",
        "member_interrupted": "已被中断",
    }.get(event, str(payload.get("status") or event))
    summary = str(payload.get("summary") or "").strip()
    detail = str(payload.get("detail") or "").strip()
    tail = f"：{summary}" if summary else ""
    if detail and detail != summary:
        tail += f"（原因：{detail}）"
    return f"- {name} {label}{elapsed_text}{tail}"


def list_threads_with_pending_wakes(database_path: str | Path) -> list[str]:
    """Parent threads holding an undelivered wake message.

    user:“消息需带tag，若带有唤醒tag，则将其唤醒”+(唤醒的唯一数据源是信箱：
    带 wake 且未投递的 child_to_parent 消息才让线程可被唤醒。)
    """
    path = Path(database_path)
    if not path.is_file():
        return []
    res = _mailbox_native_call(path, "sub_agent_list_threads_with_pending_wakes")
    if res is not None:
        return list((res or {}).get("threads") or [])
    try:
        with closing(sqlite3.connect(path)) as db, db:
            rows = db.execute(
                "SELECT DISTINCT parent_thread_id FROM sub_agent_mailbox "
                "WHERE direction='child_to_parent' AND delivered_at IS NULL AND wake=1 "
                "AND NOT (substr(message_key,1,5)='wake:' AND substr(tags,1,7)='member_' "
                "AND tags NOT IN ('member_finished','member_failed'))"
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        return []
    return [str(row[0]) for row in rows if str(row[0] or "").strip()]


def list_threads_with_pending_member_wakes(
    database_path: str | Path,
    *,
    events: tuple[str, ...] = MEMBER_WAKE_EVENTS,
) -> list[str]:
    """Compatibility alias: wake is now driven by mailbox messages."""
    return list_threads_with_pending_wakes(database_path)


def peek_wake_messages(
    database_path: str | Path, parent_thread_id: str
) -> list[dict[str, Any]]:
    """Undelivered wake messages for one thread, without claiming them."""
    path = Path(database_path)
    if not path.is_file():
        return []
    res = _mailbox_native_call(
        path,
        "sub_agent_peek_wake_messages",
        {"parent_thread_id": str(parent_thread_id)},
    )
    if res is not None:
        return list((res or {}).get("messages") or [])
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT id,name,body,tags,wake_count,created_at FROM sub_agent_mailbox "
                "WHERE parent_thread_id=? AND direction='child_to_parent' "
                "AND delivered_at IS NULL AND wake=1 "
                "AND NOT (substr(message_key,1,5)='wake:' AND substr(tags,1,7)='member_' "
                "AND tags NOT IN ('member_finished','member_failed')) ORDER BY created_at,id",
                (str(parent_thread_id),),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        return []
    return [
        {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "body": str(row["body"]),
            "tags": str(row["tags"] or ""),
            "wake_count": int(row["wake_count"] or 0),
            "created_at": float(row["created_at"] or 0.0),
        }
        for row in rows
    ]


def mark_mailbox_wake_delivered(
    database_path: str | Path, parent_thread_id: str, ids: list[str]
) -> None:
    """Claim wake messages only after the parent turn actually started."""
    acknowledge_parent_mailbox(database_path, parent_thread_id, ids)


def bump_wake_counts(database_path: str | Path, parent_thread_id: str, ids: list[str]) -> int:
    """Increment how many times these wake messages have woken the parent."""
    clean = [str(item) for item in ids if str(item)]
    path = Path(database_path)
    if not clean or not path.is_file():
        return 0
    res = _mailbox_native_call(
        path,
        "sub_agent_bump_wake_counts",
        {"parent_thread_id": str(parent_thread_id), "ids": clean},
    )
    if res is not None:
        return int((res or {}).get("max_wake_count") or 0)
    placeholders = ",".join("?" for _ in clean)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            f"UPDATE sub_agent_mailbox SET wake_count=wake_count+1 "
            f"WHERE parent_thread_id=? AND id IN ({placeholders})",
            (str(parent_thread_id), *clean),
        )
        row = db.execute(
            f"SELECT MAX(wake_count) FROM sub_agent_mailbox "
            f"WHERE parent_thread_id=? AND id IN ({placeholders})",
            (str(parent_thread_id), *clean),
        ).fetchone()
    return int((row[0] if row else 0) or 0)


def migrate_pending_member_events_to_wake(database_path: str | Path) -> int:
    """Move legacy lifecycle events to mailbox once, waking only on results.

    Wake queries also ignore legacy nonterminal flags already stored by older
    versions, without scanning or rewriting historical mail on every poll.
    """
    path = Path(database_path)
    if not path.is_file():
        return 0
    res = _mailbox_native_call(
        path,
        "sub_agent_migrate_pending_member_events_to_wake",
        {"now": time.time()},
    )
    if res is not None:
        return int((res or {}).get("migrated") or 0)
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute(
                "SELECT id,parent_thread_id,name,payload,event_key FROM sub_agent_events "
                "WHERE delivered_at IS NULL ORDER BY created_at,id"
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table:" not in str(exc):
                raise
            return 0
        migrated = 0
        now = time.time()
        for row in rows:
            payload = member_event_payload({"payload": row["payload"]})
            event = str(payload.get("event") or "")
            if not event:
                continue
            body = format_member_event(payload)
            inserted = db.execute(
                "INSERT OR IGNORE INTO sub_agent_mailbox("
                "id,parent_thread_id,name,direction,body,digest,message_key,created_at,tags,wake"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    uuid.uuid4().hex,
                    str(row["parent_thread_id"]),
                    str(row["name"]),
                    "child_to_parent",
                    body,
                    hashlib.sha256(body.encode("utf-8")).hexdigest(),
                    f"wake:{row['event_key']}",
                    now,
                    event,
                    int(event in MEMBER_WAKE_EVENTS),
                ),
            ).rowcount
            if inserted:
                migrated += 1
            db.execute("UPDATE sub_agent_events SET delivered_at=? WHERE id=?", (now, row["id"]))
    return migrated


def auto_release_unanswered(
    database_path: str | Path, parent_thread_id: str, *, limit: int = 2
) -> list[str]:
    """Release a member whose question the parent ignored ``limit`` times.

    user:“若有必要解决这个问题，再在tool描述中加一句就足够了”+(机制上仍要一个
    出口：同一提问唤醒父代理达到上限后自动回「按合理默认继续」，避免子代理
    永久悬空。)
    """
    path = Path(database_path)
    if not path.is_file():
        return []
    res = _mailbox_native_call(
        path,
        "sub_agent_auto_release_unanswered",
        {"parent_thread_id": str(parent_thread_id), "limit": int(limit), "now": time.time()},
    )
    if res is not None:
        return list((res or {}).get("released") or [])
    released: list[str] = []
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute(
                "SELECT id,name FROM sub_agent_mailbox "
                "WHERE parent_thread_id=? AND direction='child_to_parent' "
                "AND tags='question' AND wake=1 AND delivered_at IS NOT NULL AND wake_count>=?",
                (str(parent_thread_id), int(limit)),
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if "no such table:" not in str(exc):
                raise
            return []
        now = time.time()
        for row in rows:
            name = str(row["name"])
            body = "未获答复，按合理默认继续。"
            db.execute(
                "INSERT OR IGNORE INTO sub_agent_mailbox("
                "id,parent_thread_id,name,direction,body,digest,message_key,created_at,tags,wake"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    uuid.uuid4().hex,
                    str(parent_thread_id),
                    name,
                    "parent_to_child",
                    body,
                    hashlib.sha256(body.encode("utf-8")).hexdigest(),
                    f"auto-release:{row['id']}",
                    now,
                    "release",
                    0,
                ),
            )
            db.execute("UPDATE sub_agent_mailbox SET wake=0 WHERE id=?", (row["id"],))
            released.append(name)
    return released


def peek_member_events(
    database_path: str | Path,
    parent_thread_id: str,
) -> list[dict[str, Any]]:
    """Every undelivered member event for one thread, without claiming it."""
    path = Path(database_path)
    if not path.is_file():
        return []
    res = _mailbox_native_call(
        path,
        "sub_agent_peek_member_events",
        {"parent_thread_id": str(parent_thread_id)},
    )
    if res is not None:
        return list((res or {}).get("events") or [])
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT id,payload,event_key FROM sub_agent_events "
                "WHERE parent_thread_id=? AND delivered_at IS NULL ORDER BY created_at,id",
                (str(parent_thread_id),),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        return []
    return [
        {
            "id": str(row["id"]),
            "event_key": str(row["event_key"]),
            "payload": member_event_payload({"payload": row["payload"]}),
        }
        for row in rows
    ]


def mark_member_events_delivered(database_path: str | Path, ids: list[str]) -> None:
    """Claim rows already handed to a started turn.

    Claiming only after the turn started is what keeps the wake path from
    losing an event when a start is refused: nothing is marked and the row is
    retried on the next tick. The `delivered_at IS NULL` predicate is the
    cross-path dedupe, so the kernel can never deliver a row this claimed.
    """
    clean = [str(item) for item in ids if str(item)]
    path = Path(database_path)
    if not clean or not path.is_file():
        return
    res = _mailbox_native_call(
        path,
        "sub_agent_mark_member_events_delivered",
        {"ids": clean, "now": time.time()},
    )
    if res is not None:
        return
    placeholders = ",".join("?" for _ in clean)
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                f"UPDATE sub_agent_events SET delivered_at=? "
                f"WHERE delivered_at IS NULL AND id IN ({placeholders})",
                (time.time(), *clean),
            )
    except sqlite3.OperationalError as exc:
        if "no such table:" not in str(exc):
            raise
        return


def member_wake_prompt(events: list[dict[str, Any]]) -> str:
    """One short system line per reportable member event. No coaching.

    The event itself is the input; the model is not told what to do with it, and
    every line is built from the stored event's name, state, and recorded detail.
    Interruption reasons survive process recovery and shutdown as report text.
    """
    lines: list[str] = []
    for item in events:
        if not isinstance(item, dict):
            continue
        payload = member_event_payload(item)
        name = str(payload.get("name") or "子代理")
        event = str(payload.get("event") or "")
        if event == "member_finished":
            line = f"子代理 {name} 已完成"
        elif event == "member_failed":
            line = f"子代理 {name} 已失败"
        elif event == "member_interrupted":
            line = f"子代理 {name} 已中断"
            detail = str(payload.get("detail") or "").strip()
            summary = str(payload.get("summary") or "").strip()
            suffixes: list[str] = []
            if detail:
                suffixes.append(f"原因：{detail}")
            if summary and summary != detail:
                suffixes.append(f"已保存摘要：{summary}")
            lines.append(f"{line}，{'；'.join(suffixes)}。" if suffixes else f"{line}。")
            continue
        else:
            continue
        summary = str(payload.get("summary") or "").strip()
        lines.append(f"{line}：{summary}" if summary else f"{line}。")
    return "\n".join(lines)


def wake_messages_prompt(messages: list[dict[str, Any]]) -> str:
    """One line per undelivered wake message. No coaching.

    user:“所有message均唤醒”+(唤醒输入就是信箱正文本身：完成/失败/提问/主动消息
    同形，不再按事件名重新拼装。)
    """
    lines: list[str] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        body = str(item.get("body") or "").strip()
        if not body:
            continue
        lines.append(body if body.startswith("-") else f"- {body}")
    return "\n".join(lines)


def current_child_identity() -> tuple[SubAgentSupervisor, str, str] | None:
    return _child_identity.get()


@contextmanager
def bound_child_identity(
    supervisor: SubAgentSupervisor,
    child_type: str,
    name: str,
):
    """Bind child-only tools while resuming a persisted child run."""
    identity_token = _child_identity.set((supervisor, child_type, name))
    invocation_id = uuid.uuid4().hex
    supervisor._provider_messages_by_invocation[invocation_id] = set()
    invocation_token = _child_invocation_id.set(invocation_id)
    try:
        yield
    finally:
        _child_invocation_id.reset(invocation_token)
        _child_identity.reset(identity_token)
        supervisor._provider_messages_by_invocation.pop(invocation_id, None)


# 成员事件落库后唤醒 member-wake watchdog 的回调。回合内不再消费成员事件，
# 续跑完全靠唤醒路径，所以事件一落库就立刻唤醒（由 watchdog 去抖合并），
# 而不是等下一次轮询。
_MEMBER_EVENT_NOTIFIER: Callable[[], None] | None = None


def set_member_event_notifier(notifier: Callable[[], None] | None) -> Callable[[], None]:
    global _MEMBER_EVENT_NOTIFIER
    _MEMBER_EVENT_NOTIFIER = notifier

    def unsubscribe() -> None:
        global _MEMBER_EVENT_NOTIFIER
        if _MEMBER_EVENT_NOTIFIER is notifier:
            _MEMBER_EVENT_NOTIFIER = None

    return unsubscribe

def _notify_member_event() -> None:
    notifier = _MEMBER_EVENT_NOTIFIER
    if notifier is None:
        return
    try:
        notifier()
    except Exception:  # noqa: BLE001 - a wake hint must never break the member
        pass


__all__ = [
    "MEMBER_WAKE_EVENTS",
    "MEMBER_WAKE_REPORT_EVENTS",
    "SUB_AGENT_TYPES", "SubAgentOperationResult", "SubAgentRecord", "SubAgentSupervisor", "acknowledge_parent_mailbox", "bound_child_identity", "current_child_identity", "drain_parent_mailbox",
    "auto_release_unanswered", "bump_wake_counts", "format_member_event",
    "get_sub_agent_supervisor", "list_threads_with_pending_member_wakes",
    "list_threads_with_pending_wakes", "mark_mailbox_wake_delivered",
    "migrate_pending_member_events_to_wake", "peek_wake_messages", "wake_messages_prompt",
    "mark_member_events_delivered", "member_event_is_reportable", "member_event_payload", "member_event_triggers_wake",
    "member_wake_prompt", "peek_member_events", "register_sub_agent_lifecycle_operations",
    "resolve_model_id", "set_member_event_notifier",
    "shutdown_parent_sub_agents", "shutdown_sub_agent_supervisors",
    "validate_name", "validate_reasoning", "validate_type",
]
