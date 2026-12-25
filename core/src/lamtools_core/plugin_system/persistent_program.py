"""Agent-facing PTC: bounded JSON-data interpreter, not Python execution.

Trusted plugin process programs remain supported by program_access. Each
Agent invocation binds a new host tool callback; no credentials or live
objects are stored in the persistent namespace.
"""
from __future__ import annotations

import ast
import asyncio
import json
import math
import operator
import time
import uuid
import logging
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, field

MAX_SOURCE = 8192
MAX_JSON = 65536
MAX_ITEMS = 4096
MAX_STEPS = 10000
MAX_CALLS = 32
IDLE_SECONDS = 3600
MAX_SESSIONS = 128
MAX_WAITERS = 32
_logger = logging.getLogger(__name__)
# Register only capabilities reviewed for composition; ordinary single-tool
# access remains governed by its existing permission and availability routes.
# This registry is host-owned, not selected by a program or plugin manifest.
PROGRAM_HOST_TOOLS = frozenset({"read_file", "list_dir", "search_files", "search_content", "computer_use"})
PROGRAM_DESCRIPTION = (
    "Persistent session-local JSON data interpreter; NOT general Python. "
    "Use direct tools for simple read/write/actions or full Python via the existing shell when needed; "
    "use run_code only for repeated/conditional host operations or reusable data. "
    "Supported statements: name = expression, if/else, for, while, break, continue; "
    "expressions: JSON literals, indexing, arithmetic, comparisons, and positional calls to "
    "tool, print, len, range, sum, min, max, sorted, str, int, float, bool, keys, get, append, json_parse, json_stringify. "
    "No import, def, assert, comprehensions, slices, f-strings, +=, methods, attributes, or OS/network. "
    "Write total = total + n, not total += n; append(list, value) returns a new list. "
    "For repeated host calls, supply tools=[\"read_file\"] and source="
    "'total = 0\\nfor path in [\"a.json\", \"b.json\"]:\\n    receipt = tool(\"read_file\", {\"path\": path})\\n    total = total + sum(json_parse(receipt[\"content\"]))\\ntotal'. "
    "Host tools must use tool(name, args), not direct Python calls. "
    "Variables persist across calls/turns in memory; reset discards them. "
    "Use expected_generation from a previous result if needed; fresh requires a new namespace. "
    "Delegated host tools are registered by Sunday and obey ordinary permissions. "
    "A failed host call stops the program without retry; completed assignments remain. "
    "If a task needs unsupported syntax, use an ordinary tool instead of repeatedly guessing."
)
PROGRAM_PROPERTIES = {
    "source": {"type": "string", "description": "Program source; final expression is returned."},
    "tools": {"type": "array", "items": {"type": "string"}, "description": "Tools delegated to this call; default none."},
    "reset": {"type": "boolean", "description": "Discard prior namespace before execution; default false."},
    "expected_generation": {"type": "string", "description": "Generation from previous result, or fresh to explicitly start a new namespace. A mismatched generation never executes."},
}


class ProgramError(ValueError):
    pass


def validate_program_source(value, *, allow_empty=False):
    """PTC source envelope shared with trusted managed-process programs."""
    if type(value) is not str or len(value.encode("utf-8")) > MAX_SOURCE or (
        not allow_empty and not value.strip()
    ):
        raise ProgramError("Use Python-shaped source, at most 8 KiB")
    return value


def _program_tool_value(result):
    # A tool artifact and its inline preview represent the same result. Keep
    # the URI, type, hash and geometry instead of charging 64 KiB of program
    # memory for a UI thumbnail before the caller can read a window reference.
    artifacts = result.get("artifacts")
    if not isinstance(artifacts, list):
        return result
    converted = []
    for item in artifacts:
        metadata = item.get("metadata") if isinstance(item, dict) else None
        preview = metadata.get("image_data_url") if isinstance(metadata, dict) else None
        if isinstance(preview, str) and preview.startswith("data:image/") and item.get("uri"):
            metadata = {k: v for k, v in metadata.items() if k != "image_data_url"}
            item = {**item, "metadata": {**metadata, "inline_preview_omitted": True}}
        converted.append(item)
    return {**result, "artifacts": converted}


def _json(value):
    # Limit traversal before serialization, including shared nested values.
    budget = MAX_JSON
    def visit(item, depth=0):
        nonlocal budget
        budget -= 1
        if budget < 0 or depth > 32:
            raise ProgramError("JSON value exceeds data budget")
        kind = type(item)
        if kind is str:
            budget -= len(item.encode("utf-8"))
        elif kind is int:
            if item.bit_length() > 256:
                raise ProgramError("Integer exceeds 256 bits")
        elif kind is float:
            if not math.isfinite(item):
                raise ProgramError("Non-finite number")
        elif kind in (list, dict):
            if len(item) > MAX_ITEMS:
                raise ProgramError("Collection is too large")
            if kind is dict:
                for key, child in item.items():
                    if type(key) is not str:
                        raise ProgramError("Object keys must be strings")
                    visit(key, depth + 1)
                    visit(child, depth + 1)
            else:
                for child in item:
                    visit(child, depth + 1)
        elif item is not None and kind is not bool:
            raise ProgramError("Only JSON data is supported")
        if budget < 0:
            raise ProgramError("JSON value exceeds data budget")
    visit(value)
    encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode("utf-8")) > MAX_JSON:
        raise ProgramError("JSON value exceeds 64 KiB")
    return json.loads(encoded)


FUNCTIONS = {"tool", "print", "len", "range", "sum", "min", "max", "sorted",
             "str", "int", "float", "bool", "keys", "get", "append",
             "json_parse", "json_stringify"}


def _grammar(tree):
    allowed = (
        ast.Module, ast.Assign, ast.Expr, ast.If, ast.For, ast.While,
        ast.Break, ast.Continue, ast.Pass, ast.Name, ast.Store, ast.Load,
        ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.Subscript,
        ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call,
        ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.UAdd,
        ast.USub, ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt,
        ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            raise ProgramError(f"Unsupported syntax: {type(node).__name__}")
        if isinstance(node, ast.Call) and (
            not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords
        ):
            raise ProgramError("Call must use a supported named function")
        if isinstance(node, ast.Assign) and (
            len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name)
        ):
            raise ProgramError("Assignment requires one variable")
        if isinstance(node, ast.For) and not isinstance(node.target, ast.Name):
            raise ProgramError("Loop target must be a variable")
        if isinstance(node, ast.Name) and (
            node.id.startswith("_") or (isinstance(node.ctx, ast.Store) and node.id in FUNCTIONS)
        ):
            raise ProgramError("Reserved variable name")
        if isinstance(node, (ast.For, ast.While)) and node.orelse:
            raise ProgramError("Loop else is unsupported")


@dataclass
class _Namespace:
    values: dict = field(default_factory=dict)
    generation: str = field(default_factory=lambda: uuid.uuid4().hex)
    last_used: float = field(default_factory=time.monotonic)
    retired: bool = False


@dataclass
class _Slot:
    namespace: _Namespace
    gate: asyncio.Lock = field(default_factory=asyncio.Lock)
    users: int = 0  # admitted invocations, including waiters
    epoch: int = 0


class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Interpreter:
    def __init__(self, namespace, invoke, allowed_tools, cancelled):
        self.namespace = namespace
        self.invoke = invoke
        self.allowed_tools = frozenset(allowed_tools)
        self.cancelled = cancelled
        self.steps = 0
        self.receipts = []
        self.output = []
        self.output_bytes = 0
        self.last = None

    async def tick(self):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise ProgramError("Instruction budget exceeded")
        if self.steps % 32 == 0:
            await asyncio.sleep(0)
        if self.namespace.retired or (self.cancelled and self.cancelled()):
            raise ProgramError("Program execution cancelled")

    def assign(self, name, value):
        self.namespace.values = _json({**self.namespace.values, name: value})

    async def block(self, body):
        for node in body:
            await self.tick()
            if isinstance(node, ast.Assign):
                self.assign(node.targets[0].id, await self.expr(node.value))
            elif isinstance(node, ast.Expr):
                self.last = await self.expr(node.value)
            elif isinstance(node, ast.If):
                await self.block(node.body if await self.expr(node.test) else node.orelse)
            elif isinstance(node, (ast.For, ast.While)):
                if isinstance(node, ast.For):
                    sequence = await self.expr(node.iter)
                    if type(sequence) not in (list, dict, str):
                        raise ProgramError("for requires a list, object or string")
                    iterator = iter(sequence)
                while True:
                    await self.tick()
                    if isinstance(node, ast.For):
                        try:
                            self.assign(node.target.id, next(iterator))
                        except StopIteration:
                            break
                    elif not await self.expr(node.test):
                        break
                    try:
                        await self.block(node.body)
                    except _Break:
                        break
                    except _Continue:
                        continue
            elif isinstance(node, ast.Break):
                raise _Break()
            elif isinstance(node, ast.Continue):
                raise _Continue()
            elif not isinstance(node, ast.Pass):
                raise ProgramError("Unsupported statement")

    async def expr(self, node):
        await self.tick()
        if isinstance(node, ast.Constant):
            return _json(node.value)
        if isinstance(node, ast.Name):
            if node.id not in self.namespace.values:
                raise ProgramError(f"Unknown variable {node.id!r}; namespace may have been reset")
            return self.namespace.values[node.id]
        if isinstance(node, (ast.List, ast.Tuple)):
            return _json([await self.expr(child) for child in node.elts])
        if isinstance(node, ast.Dict):
            if any(key is None for key in node.keys):
                raise ProgramError("Object unpacking unsupported")
            return _json({await self.expr(key): await self.expr(value)
                          for key, value in zip(node.keys, node.values)})
        if isinstance(node, ast.Subscript):
            return (await self.expr(node.value))[await self.expr(node.slice)]
        if isinstance(node, ast.IfExp):
            return await self.expr(node.body if await self.expr(node.test) else node.orelse)
        if isinstance(node, ast.BoolOp):
            for child in node.values:
                value = await self.expr(child)
                if (isinstance(node.op, ast.And) and not value) or (
                    isinstance(node.op, ast.Or) and value
                ):
                    return value
            return value
        if isinstance(node, ast.UnaryOp):
            ops = {ast.Not: operator.not_, ast.UAdd: operator.pos, ast.USub: operator.neg}
            return _json(ops[type(node.op)](await self.expr(node.operand)))
        if isinstance(node, ast.BinOp):
            left, right = await self.expr(node.left), await self.expr(node.right)
            if isinstance(node.op, ast.Mult):
                for seq, count in ((left, right), (right, left)):
                    if type(seq) in (list, str) and type(count) is int:
                        if len(seq) * max(0, count) > MAX_ITEMS:
                            raise ProgramError("Repeated collection exceeds limit")
            if isinstance(node.op, ast.Mod) and type(left) is str:
                raise ProgramError("String percent formatting is unsupported")
            ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                   ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
                   ast.Mod: operator.mod}
            return _json(ops[type(node.op)](left, right))
        if isinstance(node, ast.Compare):
            left = await self.expr(node.left)
            ops = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                   ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
                   ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
            for op, expression in zip(node.ops, node.comparators):
                right = await self.expr(expression)
                if not ops[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            return await self.function(node.func.id, [await self.expr(child) for child in node.args])
        raise ProgramError("Unsupported expression")

    async def function(self, name, args):
        if name == "tool":
            if len(args) != 2 or type(args[0]) is not str or type(args[1]) is not dict:
                raise ProgramError("tool(name, arguments) requires a string and object")
            if args[0] not in self.allowed_tools or args[0] == "run_code":
                raise ProgramError(f"Tool {args[0]!r} was not delegated to this invocation")
            if len(self.receipts) >= MAX_CALLS:
                raise ProgramError("Tool-call budget exceeded")
            await self.tick()
            receipt = {"name": args[0], "status": "started"}
            self.receipts.append(receipt)
            result = await self.invoke(args[0], _json(args[1]))
            receipt["status"] = str(result.get("status", "unknown"))
            if type(result.get("call_id")) is str:
                receipt["call_id"] = result["call_id"]
            if receipt["status"] != "ok":
                receipt["error"] = str(result.get("error") or "Tool did not complete")[:1024]
                raise ProgramError(receipt["error"])
            await self.tick()
            return _json(_program_tool_value(result))
        if name == "print":
            text = " ".join(str(value) for value in args)
            size = len(text.encode("utf-8")) + 1
            if self.output_bytes + size > MAX_JSON // 2:
                raise ProgramError("Program output exceeds limit")
            self.output_bytes += size
            self.output.append(text)
            return None
        if name == "range":
            if not all(type(arg) is int for arg in args):
                raise ProgramError("range requires integers")
            value = range(*args)
            if len(value) > MAX_ITEMS:
                raise ProgramError("range exceeds limit")
            return list(value)
        if name == "append":
            if len(args) != 2 or type(args[0]) is not list:
                raise ProgramError("append(list, value) returns a new list")
            return _json([*args[0], args[1]])
        if name == "keys":
            if len(args) != 1 or type(args[0]) is not dict:
                raise ProgramError("keys requires object")
            return list(args[0])
        if name == "get":
            if len(args) not in (2, 3) or type(args[0]) is not dict:
                raise ProgramError("get(object, key[, default])")
            return args[0].get(*args[1:])
        funcs = {"len": len, "sum": sum, "min": min, "max": max, "sorted": sorted,
                 "str": str, "int": int, "float": float, "bool": bool,
                 "json_parse": json.loads, "json_stringify": json.dumps}
        return _json(funcs[name](*args))


# This cancellation predicate is transmitted through the host execution context,
# including asyncio.to_thread. It is not stored with the program variables.
_active_program = ContextVar("active_program", default=None)


def current_program_cancelled():
    predicate = _active_program.get()
    return bool(predicate and predicate())


class PersistentProgramRuntime:
    """One service owner; independent FIFO queues scoped to each session."""

    def __init__(self):
        self._sessions = {}

    def reset(self, session_id):
        slot = self._sessions.get(session_id)
        if slot is None:
            return False
        slot.namespace.retired = True
        slot.epoch += 1
        if not slot.users:
            self._sessions.pop(session_id, None)
        return True

    @staticmethod
    def _stale(namespace, *, fresh=False, reason="Program namespace generation changed"):
        return {"status": "failed", "error": reason, "error_code": "program/generation-mismatch",
                "generation": namespace.generation, "state_reset": fresh,
                "confined": True, "engine": "data-only", "receipts": []}

    def _new_slot(self, session_id):
        if len(self._sessions) >= MAX_SESSIONS:
            idle = [key for key, slot in self._sessions.items() if not slot.users]
            if not idle:
                return None
            self.reset(min(idle, key=lambda key: self._sessions[key].namespace.last_used))
        slot = _Slot(_Namespace())
        self._sessions[session_id] = slot
        return slot

    async def run(self, session_id, source="", *, invoke, tools=(), reset=False,
                  cancelled=None, expected_generation=None, on_abort=None):
        if not session_id:
            raise ValueError("A host-owned session id is required")
        try:
            validate_program_source(source, allow_empty=True)
        except ProgramError as exc:
            return {"status": "failed", "error": str(exc), "receipts": []}
        now = time.monotonic()
        for key, slot in tuple(self._sessions.items()):
            if not slot.users and now - slot.namespace.last_used >= IDLE_SECONDS:
                self.reset(key)
        slot = self._sessions.get(session_id)
        fresh = slot is None
        if slot is None:
            slot = self._new_slot(session_id)
            if slot is None:
                return {"status": "failed", "error": "All program namespaces are active"}
        namespace = slot.namespace
        if expected_generation is not None and expected_generation != namespace.generation and not (
            fresh and expected_generation == "fresh"
        ):
            return self._stale(namespace, fresh=fresh)
        if namespace.retired:
            return self._stale(namespace, reason="Program namespace was retired; wait or explicitly reset")
        if slot.users >= MAX_WAITERS:
            return {"status": "failed", "error": "Program queue is full"}
        if cancelled and cancelled():
            return {"status": "failed", "error": "Program execution cancelled", "receipts": []}
        # Snapshot the generation at submission. A reset request takes
        # effect only at its FIFO position, so cancelling a queued reset
        # cannot alter the namespace. Out-of-band session destruction uses
        # reset(session_id) above and revokes the old generation immediately.
        epoch = slot.epoch
        slot.users += 1
        try:
            async with slot.gate:
                if cancelled and cancelled():
                    return {"status": "failed", "error": "Program execution cancelled", "receipts": []}
                if slot.epoch != epoch or slot.namespace is not namespace or namespace.retired:
                    return self._stale(slot.namespace, fresh=slot.namespace is not namespace,
                        reason="Program's queued namespace was retired before execution")
                if reset and not fresh:
                    namespace.retired = True
                    slot.epoch += 1
                    namespace = slot.namespace = _Namespace()
                    fresh = True
                return await self._execute(namespace, source, invoke=invoke, tools=tools,
                                           cancelled=cancelled, fresh=fresh, on_abort=on_abort)
        finally:
            slot.users -= 1
            if not slot.users and slot.namespace.retired:
                # Identity protects against a stale invocation deleting a
                # replacement slot's namespace.
                if self._sessions.get(session_id) is slot:
                    self._sessions.pop(session_id, None)

    async def _execute(self, namespace, source, *, invoke, tools, cancelled, fresh, on_abort):
        from lamtools_core.async_tasks import finish_on_cancel

        live = True

        def revoked():
            return not live or namespace.retired or bool(cancelled and cancelled())

        runner = _Interpreter(namespace, invoke, tools, revoked)
        result = {"generation": namespace.generation, "state_reset": fresh,
                  "confined": True, "engine": "data-only", "status": "completed"}
        token = _active_program.set(revoked)

        async def cleanup():
            if on_abort is not None and runner.receipts:
                try:
                    outcome = await finish_on_cancel(on_abort(tuple(runner.receipts)),
                                                     name="ptc-abort-cleanup")
                    if outcome is False:
                        result["cleanup_error"] = "Tool resource cleanup not confirmed"
                except Exception as exc:
                    result["cleanup_error"] = str(exc) or type(exc).__name__
                    _logger.warning("Program tool resource cleanup failed: %s", exc)

        try:
            tree = ast.parse(validate_program_source(source, allow_empty=True))
            _grammar(tree)
            await runner.tick()
            await runner.block(tree.body)
            await runner.tick()
        except asyncio.CancelledError:
            await cleanup()
            raise
        except Exception as exc:
            result.update(status="failed", error=str(exc) or type(exc).__name__)
            await cleanup()
        finally:
            live = False
            namespace.last_used = time.monotonic()
            _active_program.reset(token)
        result.update(stdout="\n".join(runner.output), stderr="",
                      quiescent="cleanup_error" not in result,
                      result=runner.last, value=runner.last,
                      receipts=runner.receipts, variables=sorted(namespace.values))
        return result


def runtime_for(owner):
    runtime = getattr(owner, "_persistent_program_runtime", None)
    if runtime is None:
        runtime = PersistentProgramRuntime()
        owner._persistent_program_runtime = runtime
    return runtime


@dataclass
class _HostBinding:
    runtime: PersistentProgramRuntime
    session_id: str
    invoke: object
    cancelled: object
    on_abort: object
    live: bool = True


_binding = ContextVar("ptc_host_binding", default=None)


@contextmanager
def bind_program_host(runtime, session_id, invoke, cancelled=None, on_abort=None):
    binding = _HostBinding(runtime, session_id, invoke, cancelled, on_abort)
    token = _binding.set(binding)
    try:
        yield
    finally:
        # Copies of this ContextVar in an older host task cannot revive it.
        binding.live = False
        _binding.reset(token)


async def handle_program_tool(call):
    from lamtools_core.tool import ToolResult
    binding = _binding.get()
    if binding is None or not binding.live:
        return ToolResult(call.id, call.name, status="blocked",
                          error="Program requires host-bound Agent context")
    runtime, session_id, invoke, on_abort = binding.runtime, binding.session_id, binding.invoke, binding.on_abort

    def cancelled():
        return not binding.live or bool(binding.cancelled and binding.cancelled())
    args = call.arguments
    if not isinstance(args, dict):
        return ToolResult(call.id, call.name, status="failed", error="arguments must be an object")
    tools = args.get("tools")
    if tools is None:
        tools = []
    if not isinstance(tools, list) or any(type(name) is not str for name in tools):
        return ToolResult(call.id, call.name, status="failed", error="tools must be array of names")
    reset = args.get("reset")
    source = args.get("source")
    if reset not in (True, False, None) or (reset is not None and type(reset) is not bool):
        return ToolResult(call.id, call.name, status="failed", error="reset must be boolean")
    if source is not None and type(source) is not str:
        return ToolResult(call.id, call.name, status="failed", error="source must be string")
    expected = args.get("expected_generation")
    if expected is not None and (type(expected) is not str or not expected):
        return ToolResult(call.id, call.name, status="failed", error="expected_generation must be nonempty string")
    outcome = await runtime.run(session_id, source or "", invoke=invoke, tools=tools,
                                reset=bool(reset), cancelled=cancelled,
                                expected_generation=expected, on_abort=on_abort)
    return ToolResult(call.id, call.name, status="ok" if outcome["status"] == "completed" else "failed",
                      content=json.dumps(outcome, ensure_ascii=False),
                      error=outcome.get("error", ""), error_code=outcome.get("error_code", ""), metadata={"program": outcome})
