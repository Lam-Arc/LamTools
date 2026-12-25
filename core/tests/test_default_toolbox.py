from __future__ import annotations

import pytest

from lamtools_core.agent import SubAgentRunResult
from lamtools_core.tool import ToolCall
from lamtools_core.tool.default_toolbox import build_core_toolbox


class FakeMCPCaller:
    """Minimal MCP registry surface.

    The toolbox only needs ``call`` at run time, but grading an
    ``mcp action=run`` reaches ``resolve`` for the target tool's declared
    level, so the fake exposes one tool there.
    """

    class _Tool:
        permission = "ask_user"
        level = 2

    def __init__(self) -> None:
        self.calls = []
        self.resolved: list[str] = []

    def resolve(self, tool_name):
        self.resolved.append(tool_name)
        return self._Tool()

    async def call(self, tool_name, arguments):
        self.calls.append((tool_name, arguments))
        return f"mcp:{tool_name}:{arguments['value']}"


class FakeSubAgentRunner:
    def __init__(self) -> None:
        self.calls = []

    async def run(
        self,
        *,
        task,
        agent="",
        model="",
        mode="",
        attachments=None,
        parent_call_id="",
        parent_run_id="",
        parent_turn_id="",
    ):
        self.calls.append(
            {
                "task": task,
                "agent": agent,
                "model": model,
                "mode": mode,
                "attachments": attachments,
                "parent_call_id": parent_call_id,
                "parent_run_id": parent_run_id,
                "parent_turn_id": parent_turn_id,
            }
        )
        return f"sub:{task}"


class ReasoningAwareSubAgentRunner:
    def __init__(self) -> None:
        self.calls = []

    async def run(self, **kwargs):
        self.calls.append(kwargs)
        return "sub:reasoning"


class FailingSubAgentRunner:
    def __init__(self) -> None:
        self.calls = 0

    async def run(
        self,
        *,
        task,
        agent="",
        model="",
        mode="",
        attachments=None,
        parent_call_id="",
        parent_run_id="",
        parent_turn_id="",
    ):
        self.calls += 1
        return SubAgentRunResult(
            session_id="parent:sub:worker",
            run_id=f"child-run-{self.calls}",
            decision="failed",
        )


class DiagnosticFailingSubAgentRunner:
    """Returns a failed result with full diagnostics for failure-forwarding tests."""

    async def run(self, **_kwargs):
        return SubAgentRunResult(
            session_id="parent:sub:worker",
            run_id="child-run-diag",
            decision="failed",
            model_rounds=5,
            tool_call_count=5,
            tool_call_breakdown={"read_file": 4, "write_file": 1},
            death_scene=(
                "--- Sub-agent death scene (last model round) ---\n"
                "Model reply: (empty — no text produced)\n"
                "Tools called this round: (none)"
            ),
        )


class NoProgressSubAgentRunner:
    async def run(self, **_kwargs):
        return SubAgentRunResult(
            session_id="parent:sub:worker",
            run_id="child-run-wait",
            decision="wait",
            pending_waiting_request={
                "request_kind": "no_progress",
                "message": "same failure observed four times",
            },
        )


class FakeSkillRegistry:
    def __init__(self, skill_dir):
        self.skill_dir = skill_dir

    def prompt_index(self, work_root):
        return f"fake index for {work_root}"

    def load_prompt_content(self, work_root, name):
        _ = work_root
        return f'<skill_content name="{name}">Fake Skill</skill_content>'

    def get(self, work_root, name):
        _ = work_root, name

        class SkillRef:
            location = self.skill_dir / "SKILL.md"

        return SkillRef()


def test_strict_tool_schema_closes_nullable_object_properties(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)
    mcp = next(spec for spec in toolbox.tool_specs() if spec.name == "mcp")
    arguments = mcp.input_schema["properties"]["arguments"]

    assert arguments["type"] == ["object", "null"]
    assert arguments["additionalProperties"] is False


def _assert_strict_schema(node, path="schema"):
    assert isinstance(node, dict), f"{path} must be an object"
    assert any(key in node for key in ("type", "anyOf", "$ref")), (
        f"{path} has no type/anyOf/$ref: {node}"
    )

    schema_type = node.get("type")
    is_object = schema_type == "object" or (
        isinstance(schema_type, list) and "object" in schema_type
    ) or "properties" in node
    if is_object:
        properties = node.get("properties")
        assert isinstance(properties, dict), f"{path}.properties must be an object"
        assert node.get("additionalProperties") is False, f"{path} is open"
        assert set(node.get("required") or []) == set(properties), (
            f"{path}.required does not cover every property"
        )
        for key, child in properties.items():
            _assert_strict_schema(child, f"{path}.properties.{key}")

    is_array = schema_type == "array" or (
        isinstance(schema_type, list) and "array" in schema_type
    )
    if is_array:
        assert isinstance(node.get("items"), dict), f"{path}.items is missing"
        _assert_strict_schema(node["items"], f"{path}.items")

    for index, branch in enumerate(node.get("anyOf") or []):
        _assert_strict_schema(branch, f"{path}.anyOf[{index}]")
    for name, definition in (node.get("$defs") or {}).items():
        _assert_strict_schema(definition, f"{path}.$defs.{name}")


def test_all_model_tool_schemas_are_strict_compatible(tmp_path):
    from lamtools_core.plugins.bundled.workflow.backend.runtime import (
        WorkflowDef,
        WorkflowInputParam,
        WorkflowNode,
        WorkflowPort,
    )
    from lamtools_core.tool import ToolSpec
    from lamtools_core.tool.default_toolbox import (
        DESKTOP_OVERLAY_TOOL_NAME,
        RETIRED_TOOL_NAMES,
        bundled_core_tool_specs,
        core_model_tools,
        default_core_tool_specs,
    )
    from lamtools_core.tool.durable_tools import durable_tool_specs
    from lamtools_core.plugins.bundled.workflow.backend.build_tools import workflow_build_tool_specs
    from lamtools_core.plugins.bundled.workflow.backend.tools import workflow_tool_specs
    from lamtools_core.plugin_system.manager_tools import plugin_manager_tool_specs

    workflow = WorkflowDef(
        name="dynamic",
        nodes=[
            WorkflowNode(
                id="input",
                kind="command",
                ports=[WorkflowPort(name="payload", type="any")],
            )
        ],
        input_params=[WorkflowInputParam(name="items", type="array")],
    )
    specs = [
        *default_core_tool_specs(),
        *bundled_core_tool_specs(),
        *durable_tool_specs(goal=True, arrange=True),
        *workflow_build_tool_specs(),
        *plugin_manager_tool_specs(),
        *workflow_tool_specs([workflow]),
        ToolSpec(name="empty_schema", input_schema={}),
        ToolSpec(
            name="untyped_property",
            input_schema={
                "type": "object",
                "properties": {"value": {}},
            },
        ),
        ToolSpec(name="malformed_root", input_schema={"description": "no parameters"}),
    ]

    definitions = core_model_tools(specs)
    # user:“Web search几乎不可用，可以禁用掉了”+(退役工具永远不进模型清单，
    # 数量按过滤后的期望值算，而不是按传进来的 specs 条数算)。
    # The overlay is an application-owned operation, not a model tool.
    excluded = {*RETIRED_TOOL_NAMES, DESKTOP_OVERLAY_TOOL_NAME}
    expected = [spec.name for spec in specs if spec.name not in excluded]
    assert [definition["function"]["name"] for definition in definitions] == expected
    for definition in definitions:
        _assert_strict_schema(
            definition["function"]["parameters"],
            definition["function"]["name"],
        )


def test_retired_web_search_never_reaches_the_model(tmp_path):
    """user:“Web search几乎不可用，可以禁用掉了”+
    (退役工具即便插件仍然启用，也不能出现在送给模型的工具清单里；
     搜索统一走内置浏览器的 browser.search，避免两个搜索工具让模型选错)。
    """
    toolbox = build_core_toolbox(work_root=tmp_path)
    names = {tool["function"]["name"] for tool in toolbox.model_tools()}
    assert "web_search" not in names


def test_core_toolbox_exposes_generic_tool_specs(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)

    names = [spec.name for spec in toolbox.tool_specs()]
    specs = {spec.name: spec for spec in toolbox.tool_specs()}

    assert "read_file" in names
    assert "document_normalize" not in names
    assert "write_spreadsheet" not in names
    assert "run_tests" not in names
    assert "browser_check" not in names
    assert "write_file" in names
    assert "run_command" in names
    # S3：git/web_search/generate_image 已外移为内置插件（基础集 15）
    assert "git_diff" not in names
    assert "git_status" not in names
    assert "web_search" not in names
    assert "generate_image" not in names
    assert "web_fetch" in names
    # MCP tools are not individual tools any more: the ``mcp`` entry is the
    # only MCP surface (test_mcp_command_migration pins the same contract).
    assert "mcp" in names
    assert "mcp_tool" not in names
    assert "mcp_activate" not in names
    assert "load_skill" in names
    assert "sub_agent" in names
    sub_agent_schema = specs["sub_agent"].input_schema
    assert "reasoning_level" in sub_agent_schema["properties"]
    assert "reasoning_effort" not in sub_agent_schema["properties"]
    # 工具面把每个声明属性都算 required，可选参数靠 null 表达（work_root 就是这样）。
    assert sub_agent_schema["required"] == [
        "action", "type", "name", "model", "reasoning_level",
        "offset", "max_chars", "work_root",
    ]
    assert toolbox.tool_permissions["write_file"] == "ask_user"
    assert toolbox.tool_permissions["read_file"] == "auto_allow"
    assert toolbox.tool_permissions["load_skill"] == "auto_allow"
    assert "library" in names
    assert toolbox.tool_permissions["library"] == "auto_allow"
    assert specs["library"].metadata["category"] == "library"
    assert "File deliberately" in specs["library"].description
    assert "register" in specs["library"].input_schema["properties"]["action"]["enum"]
    assert "DOCX" in specs["read_file"].description
    assert "PDF" in specs["read_file"].description
    assert "path_outside_root" in {
        item["type"] for item in specs["write_file"].metadata["failure_modes"]
    }
    assert specs["write_file"].input_schema["properties"]["expected_file_hash"]["type"] == ["string", "null"]
    assert specs["write_file"].input_schema["properties"]["must_not_exist"]["type"] == ["boolean", "null"]
    assert specs["edit_file"].input_schema["properties"]["occurrence"]["type"] == ["integer", "null"]
    assert "before_context" in specs["edit_file"].input_schema["properties"]
    assert "expected_content_hash" in specs["edit_file"].input_schema["properties"]
    assert 'JSON null without quotes' in specs["edit_file"].description
    assert 'the placeholder string "null" is also read as absent' in specs["edit_file"].input_schema["properties"]["before_context"]["description"]
    assert 'the placeholder string "null" is also read as absent' in specs["edit_file"].input_schema["properties"]["after_context"]["description"]
    assert specs["write_file"].metadata["recovery"]


def test_core_toolbox_only_advertises_mcp_gateways_when_caller_is_available(tmp_path):
    """The ``mcp`` entry is advertised only when a caller is configured, and
    the retired per-server gateways stay unavailable either way."""
    without_mcp = build_core_toolbox(work_root=tmp_path)
    without_names = {tool["function"]["name"] for tool in without_mcp.model_tools()}
    assert "mcp" not in without_names
    assert not ({"mcp_activate", "mcp_tool"} & without_names)

    with_mcp = build_core_toolbox(work_root=tmp_path, mcp_caller=FakeMCPCaller())
    with_names = {tool["function"]["name"] for tool in with_mcp.model_tools()}
    assert "mcp" in with_names
    assert not ({"mcp_activate", "mcp_tool"} & with_names)


def test_write_checklist_description_covers_optional_planning_contract(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)

    description = next(spec for spec in toolbox.tool_specs() if spec.name == "write_checklist").description

    assert "optionally" in description.lower()
    assert "simple tasks may skip" in description.lower()
    assert "3-7" in description
    assert "non-overlapping" in description.lower()
    assert "verifiable" in description.lower()
    assert "sub-agents" in description.lower()
    assert "evidence" in description.lower()


@pytest.mark.asyncio
async def test_write_checklist_normalizes_none_files(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)

    result = await toolbox.execute(
        ToolCall(
            id="checklist-none-files",
            name="write_checklist",
            arguments={
                "design_summary": "Inspect the project",
                "files": None,
                "steps": [{"id": "s1", "description": "Inspect sources"}],
            },
        )
    )

    assert result.status == "ok"
    assert result.metadata["plan_files"] == []
    assert result.metadata["task_plan"]["files"] == []


@pytest.mark.asyncio
async def test_write_checklist_preserves_deliverables_in_outputs(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)

    result = await toolbox.execute(
        ToolCall(
            id="checklist-deliverables",
            name="write_checklist",
            arguments={
                "design_summary": "Add checklist coverage",
                "files": ["core/tests/test_default_toolbox.py"],
                "steps": [
                    {
                        "id": "s1",
                        "description": "Add focused tests",
                        "deliverables": ["passing pytest assertions"],
                    }
                ],
            },
        )
    )

    assert result.status == "ok"
    assert result.metadata["plan_steps"][0]["deliverables"] == ["passing pytest assertions"]
    assert result.metadata["task_plan"]["steps"][0]["deliverables"] == ["passing pytest assertions"]
    assert "passing pytest assertions" in result.content


@pytest.mark.asyncio
async def test_core_toolbox_executes_read_file(tmp_path):
    (tmp_path / "note.txt").write_text("hello core\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=tmp_path)

    result = await toolbox.execute(ToolCall(id="call-1", name="read_file", arguments={"path": "note.txt"}))

    assert result.status == "ok"
    assert "hello core" in result.content


def test_core_toolbox_marks_approval_required_tools(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path)

    write_call = toolbox.prepare_call(
        ToolCall(id="write-1", name="write_file", arguments={"path": "out.txt", "content": "hello"})
    )
    # An MCP run is graded by the target tool's declaration, so the entry
    # tool stays level 1 while the run needs confirmation.
    mcp_call = toolbox.prepare_call(
        ToolCall(
            id="mcp-1",
            name="mcp",
            arguments={"action": "run", "tool_name": "mcp__server__tool", "arguments": {}},
        )
    )
    command_call = toolbox.prepare_call(
        ToolCall(id="edit-1", name="edit_file", arguments={"path": "a.txt", "old_string": "x", "new_string": "y"})
    )

    assert write_call.requires_approval is True
    assert write_call.metadata["approval"]["tier"] == "ask_user"
    assert mcp_call.requires_approval is True
    assert mcp_call.metadata["approval"]["tier"] == "ask_user"
    assert command_call.requires_approval is True
    assert command_call.metadata["approval"]["tier"] == "ask_user"


def test_core_toolbox_auto_approve_keeps_hard_blocks(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path, approval_policy="auto_approve")

    write_call = toolbox.prepare_call(
        ToolCall(id="write-1", name="write_file", arguments={"path": "out.txt", "content": "hello"})
    )
    secret_call = toolbox.prepare_call(
        ToolCall(id="write-secret", name="write_file", arguments={"path": ".env", "content": "bad"})
    )

    assert write_call.requires_approval is False
    assert write_call.metadata["approval"]["auto_approved"] is True
    assert secret_call.metadata["approval"]["blocked"] is True


def test_core_toolbox_auto_preset_approves_outside_workdir(tmp_path):
    """自动预设直接批准；工作目录之外不再是需要点头的例外（2026-09-27）。"""
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    (outside / "note.txt").write_text("outside read\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")

    call = toolbox.prepare_call(
        ToolCall(id="read-outside", name="read_file", arguments={"path": str(outside / "note.txt")})
    )

    assert call.requires_approval is False
    assert call.metadata["approval"]["outside_workdir"] is False
    assert call.metadata["approval"]["auto_approved"] is True


@pytest.mark.asyncio
async def test_core_toolbox_reads_live_session_permissions_before_each_tool(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    target = outside / "note.txt"
    target.write_text("live\n", encoding="utf-8")
    permissions = {
        "approval_policy": "require",
        "active_tier": "full_edit",
        "tier_tools": {},
        "allow_access_outside_workdir": False,
    }
    toolbox = build_core_toolbox(
        work_root=workspace,
        runtime_permissions_provider=lambda: permissions,
    )

    first = toolbox.prepare_call(
        ToolCall(id="write-ask", name="write_file", arguments={"path": "out.txt", "content": "x"})
    )
    assert first.requires_approval is True

    permissions.update({
        "approval_policy": "auto_approve",
        "allow_access_outside_workdir": False,
    })
    second = toolbox.prepare_call(
        ToolCall(id="write-auto", name="write_file", arguments={"path": "out.txt", "content": "x"})
    )
    assert second.requires_approval is False
    assert second.metadata["approval"]["auto_approved"] is True

    permissions["allow_access_outside_workdir"] = True
    read = toolbox.prepare_call(
        ToolCall(id="read-outside", name="read_file", arguments={"path": str(target)})
    )
    result = await toolbox.execute(read)
    assert result.status == "ok"
    assert "live" in result.content

    permissions.update({
        "approval_policy": "require",
        "allow_access_outside_workdir": False,
    })
    third = toolbox.prepare_call(
        ToolCall(id="write-ask-again", name="write_file", arguments={"path": "out.txt", "content": "x"})
    )
    assert third.requires_approval is True


def test_core_toolbox_question_always_requires_approval(tmp_path):
    """question bypasses ApprovalGate — always requires user input,
    even under auto_approve (full_edit) and regardless of active_tier."""
    toolbox = build_core_toolbox(work_root=tmp_path, approval_policy="auto_approve")

    call = toolbox.prepare_call(
        ToolCall(id="q-1", name="question", arguments={"question": "公仓还是私仓？"})
    )

    assert call.requires_approval is True
    assert call.metadata["approval"]["requires_approval"] is True
    assert call.metadata["approval"]["blocked"] is False
    # Must NOT be auto-approved
    assert call.metadata["approval"].get("auto_approved") is not True
    assert call.metadata["approval"]["reason"] == "Question requires user input"


def test_core_toolbox_question_requires_approval_under_require_policy(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path, approval_policy="require")

    call = toolbox.prepare_call(
        ToolCall(id="q-2", name="question", arguments={"question": "继续？"})
    )

    assert call.requires_approval is True
    assert call.metadata["approval"]["requires_approval"] is True


@pytest.mark.asyncio
async def test_core_toolbox_writes_outside_path_without_asking(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")

    call = toolbox.prepare_call(
        ToolCall(
            id="write-outside",
            name="write_file",
            arguments={"path": str(outside / "note.txt"), "content": "written\n"},
        )
    )

    assert call.requires_approval is False
    assert call.metadata["approval"]["outside_workdir"] is False
    result = await toolbox.execute(call)

    assert result.status == "ok"
    assert (outside / "note.txt").read_text(encoding="utf-8") == "written\n"


@pytest.mark.asyncio
async def test_core_toolbox_reads_edits_and_lists_outside_paths(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    target = outside / "note.txt"
    target.write_text("outside read\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")

    async def run(call):
        prepared = toolbox.prepare_call(call)
        assert prepared.requires_approval is False
        return await toolbox.execute(prepared)

    read_result = await run(
        ToolCall(id="read-outside", name="read_file", arguments={"path": str(target)})
    )
    assert read_result.status == "ok"
    assert "outside read" in read_result.content

    write_result = await run(
        ToolCall(
            id="write-outside",
            name="write_file",
            arguments={"path": str(outside / "new.txt"), "content": "written\n"},
        )
    )
    assert write_result.status == "ok"
    assert (outside / "new.txt").read_text(encoding="utf-8") == "written\n"

    edit_result = await run(
        ToolCall(
            id="edit-outside",
            name="edit_file",
            arguments={"path": str(target), "old_string": "outside", "new_string": "edited"},
        )
    )
    assert edit_result.status == "ok"
    assert target.read_text(encoding="utf-8") == "edited read\n"

    list_result = await run(
        ToolCall(id="list-outside", name="list_dir", arguments={"path": str(outside)})
    )
    assert list_result.status == "ok"
    assert "note.txt" in list_result.content


@pytest.mark.asyncio
async def test_core_toolbox_sensitive_write_stays_hard_blocked_outside(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")

    call = toolbox.prepare_approved_call(
        ToolCall(
            id="write-env",
            name="write_file",
            arguments={"path": str(outside / ".env"), "content": "KEY=1"},
            metadata={"approval": {"approved": True}},
        )
    )
    result = await toolbox.execute(call)

    assert result.status == "blocked"
    assert "sensitive pattern" in result.error
    assert not (outside / ".env").exists()


@pytest.mark.asyncio
async def test_core_toolbox_runs_command_touching_outside_path(tmp_path):
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside"
    workspace.mkdir()
    outside.mkdir()
    target = outside / "note.txt"
    target.write_text("shell read\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")

    call = toolbox.prepare_call(
        ToolCall(id="cat-outside", name="run_command", arguments={"command": f'cat "{target}"'})
    )

    assert call.requires_approval is False
    assert call.metadata["approval"]["outside_workdir"] is False
    result = await toolbox.execute(call)

    assert result.status == "ok"
    assert "shell read" in result.content


@pytest.mark.asyncio
async def test_core_toolbox_loads_skill_assets_without_asking(tmp_path):
    """技能自带目录在加载后视为已授权，不再弹确认。"""
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    skill_dir = tmp_path / "resources" / "skills" / "sample"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: sample\ndescription: Sample skill\n---\nRead helper.txt.\n",
        encoding="utf-8",
    )
    (skill_dir / "helper.txt").write_text("skill asset\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=workspace, skill_registry=FakeSkillRegistry(skill_dir))
    await toolbox.execute(ToolCall(id="load", name="load_skill", arguments={"name": "sample"}))

    call = toolbox.prepare_call(
        ToolCall(id="read-asset", name="read_file", arguments={"path": str(skill_dir / "helper.txt")})
    )
    result = await toolbox.execute(call)

    assert call.requires_approval is False
    assert result.status == "ok"
    assert "skill asset" in result.content


@pytest.mark.asyncio
async def test_core_toolbox_reads_outside_workdir_by_default(tmp_path):
    """工作目录之外默认即可读写（2026-09-27 产品决定）。"""
    root = tmp_path / "root"
    workspace = root / "project"
    outside = root / "outside"
    workspace.mkdir(parents=True)
    outside.mkdir()
    (outside / "secret.txt").write_text("top secret\n", encoding="utf-8")

    async def run(toolbox, call):
        return await toolbox.execute(toolbox.prepare_call(call))

    toolbox = build_core_toolbox(work_root=workspace, approval_policy="auto_approve")
    result = await run(
        toolbox,
        ToolCall(id="read-ok", name="read_file", arguments={"path": str(outside / "secret.txt")}),
    )
    assert result.status == "ok"
    assert "top secret" in result.content

    result = await run(
        toolbox,
        ToolCall(id="write-ok", name="write_file", arguments={"path": str(outside / "new.txt"), "content": "new\n"}),
    )
    assert result.status == "ok"
    assert (outside / "new.txt").read_text(encoding="utf-8") == "new\n"

    # Sensitive-pattern hard blocks are unrelated to the workspace boundary and
    # still apply.
    result = await run(
        toolbox,
        ToolCall(id="env-blocked", name="write_file", arguments={"path": str(outside / ".env"), "content": "KEY=1"}),
    )
    assert result.status == "blocked"
    assert "sensitive pattern" in result.error


@pytest.mark.asyncio
async def test_core_toolbox_executes_injected_mcp_caller(tmp_path):
    caller = FakeMCPCaller()
    toolbox = build_core_toolbox(work_root=tmp_path, mcp_caller=caller, approval_policy="auto_approve")

    call = toolbox.prepare_call(
        ToolCall(
            id="mcp-1",
            name="mcp",
            arguments={"action": "run", "tool_name": "server.echo", "arguments": {"value": "ok"}},
        )
    )
    result = await toolbox.execute(call)

    assert result.status == "ok"
    assert result.content == "mcp:server.echo:ok"
    assert caller.calls == [("server.echo", {"value": "ok"})]


@pytest.mark.asyncio
async def test_core_toolbox_executes_injected_sub_agent_runner(tmp_path):
    runner = FakeSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    result = await toolbox.execute(
        ToolCall(
            id="sub-1",
            name="sub_agent",
            arguments={"task": "inspect", "agent": "reader"},
        )
    )

    assert result.status == "ok"
    assert result.content == "sub:inspect"
    assert runner.calls[0]["agent"] == "reader"


@pytest.mark.asyncio
async def test_core_toolbox_forwards_sub_agent_model_and_mode(tmp_path):
    runner = FakeSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    result = await toolbox.execute(
        ToolCall(
            id="sub-model-mode",
            name="sub_agent",
            arguments={
                "task": "inspect",
                "agent": "reader",
                "model": "strong-model",
                "mode": "consider",
            },
        )
    )

    assert result.status == "ok"
    assert runner.calls[0]["model"] == "strong-model"
    assert runner.calls[0]["mode"] == "consider"


@pytest.mark.asyncio
async def test_core_toolbox_forwards_canonical_sub_agent_reasoning_override(tmp_path):
    runner = ReasoningAwareSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    result = await toolbox.execute(
        ToolCall(
            id="sub-reasoning",
            name="sub_agent",
            arguments={
                "task": "inspect",
                "agent": "reader",
                "reasoning_level": "xh",
            },
        )
    )

    assert result.status == "ok"
    assert runner.calls[0]["reasoning_level"] == "xhigh"


@pytest.mark.asyncio
async def test_core_toolbox_defaults_sub_agent_model_and_mode_to_empty(tmp_path):
    runner = FakeSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    await toolbox.execute(
        ToolCall(
            id="sub-defaults",
            name="sub_agent",
            arguments={"task": "inspect", "agent": "reader"},
        )
    )

    # When omitted, model/mode are empty so the sub-agent follows the main model and full access.
    assert runner.calls[0]["model"] == ""
    assert runner.calls[0]["mode"] == ""


@pytest.mark.asyncio
async def test_core_toolbox_forwards_sub_agent_attachments(tmp_path):
    runner = FakeSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    await toolbox.execute(
        ToolCall(
            id="sub-att",
            name="sub_agent",
            arguments={
                "task": "describe the image",
                "agent": "viewer",
                "model": "xopkimik26",
                "attachments": ["att-1", "att-2"],
            },
        )
    )

    assert runner.calls[0]["attachments"] == ["att-1", "att-2"]
    assert runner.calls[0]["model"] == "xopkimik26"


@pytest.mark.asyncio
async def test_core_toolbox_does_not_rerun_identical_failed_sub_agent_task(tmp_path):
    runner = FailingSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    first = await toolbox.execute(ToolCall(
        id="sub-failed-1",
        name="sub_agent",
        arguments={"task": "inspect", "agent": "worker"},
    ))
    second = await toolbox.execute(ToolCall(
        id="sub-failed-2",
        name="sub_agent",
        arguments={"task": "inspect", "agent": "worker"},
    ))

    assert first.status == "failed"
    assert second.status == "failed"
    assert runner.calls == 1
    assert second.metadata["duplicate_failure_blocked"] is True


@pytest.mark.asyncio
async def test_core_toolbox_sub_agent_failure_forwards_diagnostics(tmp_path):
    """Failed sub-agent results must forward model_rounds, tool_call_breakdown,
    and death_scene to the parent agent in both content and metadata."""
    runner = DiagnosticFailingSubAgentRunner()
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=runner)

    result = await toolbox.execute(ToolCall(
        id="sub-diag-1",
        name="sub_agent",
        arguments={"task": "inspect", "agent": "worker"},
    ))

    assert result.status == "failed"
    # Metadata carries the raw diagnostic fields
    assert result.metadata["model_rounds"] == 5
    assert result.metadata["tool_call_breakdown"] == {"read_file": 4, "write_file": 1}
    assert "death_scene" in result.metadata
    # Content is a rich multi-line message the model can read
    assert "SUB_AGENT FAILED:" in result.content
    assert "model_rounds: 5" in result.content
    assert "tool_calls: 5 (read_file=4, write_file=1)" in result.content
    assert "death scene" in result.content
    assert "Model reply: (empty" in result.content
    assert "Tools called this round: (none)" in result.content
    # The error field itself must carry the death scene (wired via
    # failure_message()) so callers that surface only the error — e.g. the
    # approval-continuation path in default_agent — still see the reason.
    assert result.error.startswith("Sub-agent failed without a final response.")
    assert "death scene" in result.error
    assert "Model reply: (empty" in result.error
    # No duplication: the death scene renders exactly once in content
    assert result.content.count("death scene") == 1


def test_sub_agent_run_result_failure_message_embeds_death_scene():
    """failure_message() must append the death scene so the parent agent sees
    why the sub-agent died (model reply + tool statuses), not a generic line."""
    result = SubAgentRunResult(
        session_id="s",
        run_id="r",
        decision="failed",
        death_scene=(
            "--- Sub-agent death scene (last model round) ---\n"
            "Model reply: I could not find the file\n"
            "Tools called this round: (none)"
        ),
    )
    message = result.failure_message()
    assert message.startswith("Sub-agent failed without a final response.")
    assert "death scene" in message
    assert "Model reply: I could not find the file" in message

    # Without a death scene the message stays as before
    plain = SubAgentRunResult(session_id="s", run_id="r", decision="failed").failure_message()
    assert plain == "Sub-agent failed without a final response."

    # An explicit error wins as the summary; the death scene is still appended
    with_error = SubAgentRunResult(
        session_id="s",
        run_id="r",
        decision="failed",
        error="boom",
        death_scene="--- Sub-agent death scene (last model round) ---\nModel reply: nope",
    ).failure_message()
    assert with_error.startswith("boom")
    assert "Model reply: nope" in with_error


@pytest.mark.asyncio
async def test_core_toolbox_propagates_sub_agent_no_progress_without_calling_it_approval(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path, sub_agent_runner=NoProgressSubAgentRunner())

    result = await toolbox.execute(ToolCall(
        id="sub-wait-1",
        name="sub_agent",
        arguments={"task": "inspect", "agent": "worker"},
    ))

    assert result.status == "blocked"
    assert result.content == "Sub-agent paused after making no progress."
    assert result.metadata["wait_reason"] == "no_progress"
    assert result.metadata["pending_approval"] == {}
    assert result.metadata["pending_waiting_request"]["request_kind"] == "no_progress"


@pytest.mark.asyncio
async def test_core_toolbox_loads_skill_and_adds_resource_root(tmp_path):
    skill_dir = tmp_path / ".lam" / "skills" / "sample"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: sample\n"
        "description: Sample skill for Core.\n"
        "---\n"
        "# Sample Skill\n"
        "Read helper.txt when asked.\n",
        encoding="utf-8",
    )
    (skill_dir / "helper.txt").write_text("skill helper content\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=tmp_path)

    load_result = await toolbox.execute(
        ToolCall(id="skill-1", name="load_skill", arguments={"name": "sample"})
    )
    read_result = await toolbox.execute(
        ToolCall(id="read-helper", name="read_file", arguments={"path": "helper.txt"})
    )

    assert load_result.status == "ok"
    assert "<skill_content name=\"sample\">" in load_result.content
    assert "Read helper.txt when asked." in load_result.content
    assert read_result.status == "ok"
    assert "skill helper content" in read_result.content


@pytest.mark.asyncio
async def test_core_toolbox_accepts_custom_skill_registry(tmp_path):
    skill_dir = tmp_path / "member-skills" / "sample"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("# Sample\n", encoding="utf-8")
    (skill_dir / "helper.txt").write_text("custom registry helper\n", encoding="utf-8")
    toolbox = build_core_toolbox(work_root=tmp_path, skill_registry=FakeSkillRegistry(skill_dir))

    load_result = await toolbox.execute(
        ToolCall(id="skill-custom", name="load_skill", arguments={"name": "sample"})
    )
    read_result = await toolbox.execute(
        ToolCall(id="read-custom-helper", name="read_file", arguments={"path": "helper.txt"})
    )

    assert load_result.status == "ok"
    assert read_result.status == "ok"
    assert "custom registry helper" in read_result.content


# ---------------------------------------------------------------------------
# loadtools mode enforcement at execution time
# ---------------------------------------------------------------------------

def _chat_toolbox(tmp_path):
    from lamtools_core.tool.loadtools import default_load_tools

    return build_core_toolbox(
        work_root=tmp_path,
        load_tools=default_load_tools(),
        active_mode="chat",
    )


def test_core_toolbox_mode_enforcement_blocks_write_in_chat(tmp_path):
    """Visibility and enforcement must agree.

    The chat whitelist hides write tools from the model, and a write that
    still arrives (stale context, direct execute) is refused with the mode
    reason.  ``run_command`` stays advertised on purpose: one tool, graded per
    command, so read-only commands remain usable while dangerous ones are
    refused by the operation level.
    """
    toolbox = _chat_toolbox(tmp_path)

    for name in ("write_file", "edit_file"):
        call = toolbox.prepare_call(ToolCall(id=f"mode-{name}", name=name, arguments={}))

        approval = call.metadata["approval"]
        assert approval["blocked"] is True
        assert call.requires_approval is False
        assert "chat mode" in approval["reason"]

    # An empty command cannot be graded and is refused by the level cap.
    empty_command = toolbox.prepare_call(
        ToolCall(id="mode-cmd-empty", name="run_command", arguments={})
    )
    assert empty_command.metadata["approval"]["blocked"] is True
    assert empty_command.metadata["approval"]["available_level"] == 1

    read_only_command = toolbox.prepare_call(
        ToolCall(id="mode-cmd", name="run_command", arguments={"command": "git status"})
    )
    assert read_only_command.metadata["approval"]["blocked"] is False


def test_core_toolbox_mode_enforcement_allows_read_in_chat(tmp_path):
    toolbox = _chat_toolbox(tmp_path)

    call = toolbox.prepare_call(
        ToolCall(id="mode-read", name="read_file", arguments={"path": "x.txt"})
    )

    assert call.metadata["approval"]["blocked"] is False


@pytest.mark.asyncio
async def test_core_toolbox_mode_blocked_call_returns_error_to_model(tmp_path):
    toolbox = _chat_toolbox(tmp_path)

    call = toolbox.prepare_call(
        ToolCall(id="mode-write", name="write_file", arguments={"path": "out.txt", "content": "x"})
    )
    result = await toolbox.execute(call)

    assert result.status == "blocked"
    # The model is told the mode refuses the write, which matches what the mode
    # failed to advertise.
    assert "chat mode" in result.error


def test_core_toolbox_chat_command_grading_blocks_dangerous_and_wrapping(tmp_path):
    """chat keeps run_command, so the per-command level is the whole boundary.

    Visibility hides the write tools, and this guards the other half: read-only
    commands still work, while a destructive command or one that hides behind a
    shell wrapper is refused by the level cap.  A wrapper must not become a
    permission bypass.
    """
    toolbox = _chat_toolbox(tmp_path)

    for command in ("git status", "ls -la", "cat notes.txt"):
        call = toolbox.prepare_call(
            ToolCall(id=f"ok-{command}", name="run_command", arguments={"command": command})
        )
        assert call.metadata["approval"]["blocked"] is False, command

    for command in (
        "rm -rf build",
        "git reset --hard",
        "bash -c \"rm -rf build\"",
        "echo ok > out.txt",
        "cat notes.txt && rm notes.txt",
    ):
        call = toolbox.prepare_call(
            ToolCall(id=f"no-{command}", name="run_command", arguments={"command": command})
        )
        assert call.metadata["approval"]["blocked"] is True, command


def test_core_toolbox_mode_execute_mode_is_full_access(tmp_path):
    from lamtools_core.tool.loadtools import default_load_tools

    toolbox = build_core_toolbox(
        work_root=tmp_path,
        load_tools=default_load_tools(),
        active_mode="execute",
    )

    call = toolbox.prepare_call(ToolCall(id="mode-exec", name="write_file", arguments={}))

    # Mode does not block; normal approval gating still applies.
    assert call.metadata["approval"]["blocked"] is False
    assert call.requires_approval is True


def test_core_toolbox_mode_unknown_mode_does_not_block(tmp_path):
    from lamtools_core.tool.loadtools import default_load_tools

    toolbox = build_core_toolbox(
        work_root=tmp_path,
        load_tools=default_load_tools(),
        active_mode="bogus-mode",
    )

    call = toolbox.prepare_call(ToolCall(id="mode-unknown", name="write_file", arguments={}))

    assert call.metadata["approval"]["blocked"] is False


def test_core_toolbox_chat_mode_caps_writes_without_loadtools(tmp_path):
    """chat's read-only cap does not depend on load_tools being loaded."""
    toolbox = build_core_toolbox(work_root=tmp_path, active_mode="chat")

    call = toolbox.prepare_call(ToolCall(id="mode-noload", name="write_file", arguments={}))

    assert call.metadata["approval"]["blocked"] is True
    assert call.metadata["approval"]["available_level"] == 1


def test_core_toolbox_workflow_mode_allows_dynamic_workflow_tools(tmp_path):
    from lamtools_core.tool import ToolSpec
    from lamtools_core.tool.loadtools import default_load_tools

    class FakeWorkflowBundle:
        specs = [ToolSpec(name="wf_run_dynamic", metadata={"category": "workflow"}, permission="auto_allow")]
        handlers = {}

    toolbox = build_core_toolbox(
        work_root=tmp_path,
        load_tools=default_load_tools(),
        active_mode="workflow",
        plugin_tool_providers=[lambda: FakeWorkflowBundle],
        plugin_mode_tool_sets={"workflow": {"wf_run_dynamic"}},
    )

    dynamic = toolbox.prepare_call(ToolCall(id="wf-dyn", name="wf_run_dynamic", arguments={}))
    assert dynamic.metadata["approval"]["blocked"] is False
    # write_file is not in the workflow whitelist — still blocked.
    write = toolbox.prepare_call(ToolCall(id="wf-write", name="write_file", arguments={}))
    assert write.metadata["approval"]["blocked"] is True


def test_core_toolbox_chat_mode_blocks_dynamic_workflow_tools(tmp_path):
    from lamtools_core.tool import ToolSpec
    from lamtools_core.tool.loadtools import default_load_tools

    class FakeWorkflowBundle:
        specs = [ToolSpec(name="wf_run_dynamic", metadata={"category": "workflow"}, permission="auto_allow")]
        handlers = {}

    toolbox = build_core_toolbox(
        work_root=tmp_path,
        load_tools=default_load_tools(),
        active_mode="chat",
        plugin_tool_providers=[lambda: FakeWorkflowBundle],
        plugin_mode_tool_sets={"workflow": {"wf_run_dynamic"}},
    )

    call = toolbox.prepare_call(ToolCall(id="wf-dyn-chat", name="wf_run_dynamic", arguments={}))
    assert call.metadata["approval"]["blocked"] is True


# ── generate_image ──────────────────────────────────────────────────────────

class FakeImageResponse:
    def __init__(self, status_code=200, json_data=None, content=b"", headers=None):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._json

    def raise_for_status(self):
        assert self.status_code < 400, f"HTTP {self.status_code}"


class FakeImageClient:
    """In-memory httpx.AsyncClient stand-in; routes keyed by 'post:<url>' / 'get:<url>'."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.posts = []
        self.multipart_posts = []
        self.gets = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, url, json=None, files=None, data=None):
        self.posts.append((url, json))
        if files is not None:
            self.multipart_posts.append((url, files, data))
        return self.routes.get("post:" + url, FakeImageResponse())

    async def get(self, url):
        self.gets.append(url)
        return self.routes.get("get:" + url, FakeImageResponse())


def _install_fake_image_client(monkeypatch, client):
    monkeypatch.setattr("lamtools_core.tool.image_tools.httpx.AsyncClient", lambda *a, **k: client)


_PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

IMAGE_CONFIG = {
    "enabled": True,
    "api_url": "https://img.example.com/v1",
    "api_key": "sk-test",
    "model": "img-model-1",
}


def test_core_toolbox_exposes_generate_image_spec(tmp_path):
    # user:“换芯声明”+generate_image 经统一装配（同名核心工具按名补全）
    from lamtools_core.plugin_system.capabilities import PluginToolSpec
    from lamtools_core.plugin_system.runtime import _tool_spec

    plugin_specs = [
        _tool_spec(
            PluginToolSpec(
                name="generate_image",
                permission="ask_user",
                handler="x:y",
                plugin="imagegen",
                plugin_root=str(tmp_path),
            )
        )
    ]
    assert plugin_specs[0].metadata["category"] == "image"  # 半声明式从 core 常量补全
    toolbox = build_core_toolbox(
        work_root=tmp_path,
        imagegen_config=IMAGE_CONFIG,
        plugin_tool_specs=plugin_specs,
    )

    specs = {spec.name: spec for spec in toolbox.tool_specs()}
    assert "generate_image" in specs
    spec = specs["generate_image"]
    assert spec.permission == "ask_user"
    assert spec.metadata["category"] == "image"
    assert "prompt" in {key for key in spec.input_schema["properties"]}
    assert "reference_urls" in spec.input_schema["properties"]
    assert {item["type"] for item in spec.metadata["failure_modes"]} >= {"missing_image_provider", "api_timeout"}
    assert spec.metadata["recovery"]


def test_generate_image_disabled_tool_hidden(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path, disabled_tools={"generate_image"})

    names = [spec.name for spec in toolbox.tool_specs()]
    assert "generate_image" not in names
    assert toolbox.tool_permissions["generate_image"] == "hard_block"


def test_generate_image_requires_approval(tmp_path):
    toolbox = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG)

    call = toolbox.prepare_call(ToolCall(id="img-1", name="generate_image", arguments={"prompt": "a cat"}))

    assert call.requires_approval is True
    assert call.metadata["approval"]["tier"] == "ask_user"

    auto = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG, approval_policy="auto_approve")
    call2 = auto.prepare_call(ToolCall(id="img-2", name="generate_image", arguments={"prompt": "a cat"}))
    assert call2.requires_approval is False
    assert call2.metadata["approval"]["auto_approved"] is True


@pytest.mark.asyncio
async def test_generate_image_missing_provider(tmp_path):
    # generate_image is a level-2 operation; declare the preset so the case
    # tests the missing-provider error rather than the approval gate.
    toolbox = build_core_toolbox(
        work_root=tmp_path, imagegen_config=None, approval_policy="auto_approve"
    )

    result = await toolbox.execute(ToolCall(id="img-1", name="generate_image", arguments={"prompt": "a cat"}))

    assert result.status == "failed"
    assert result.metadata.get("error") == "missing_image_provider"


@pytest.mark.asyncio
async def test_generate_image_text_to_image(tmp_path, monkeypatch):
    import base64

    client = FakeImageClient(routes={
        "post:https://img.example.com/v1/images/generations": FakeImageResponse(
            json_data={"data": [{"b64_json": base64.b64encode(_PNG_BYTES).decode()}]}
        ),
    })
    _install_fake_image_client(monkeypatch, client)
    toolbox = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG, approval_policy="auto_approve")

    result = await toolbox.execute(
        ToolCall(id="img-1", name="generate_image", arguments={"prompt": "a red cat", "count": 2})
    )

    assert result.status == "ok"
    url, payload = client.posts[0]
    assert url.endswith("/images/generations")
    assert payload["prompt"] == "a red cat"
    assert payload["n"] == 2
    assert payload["model"] == "img-model-1"
    assert result.artifacts and result.artifacts[0].kind == "image"
    rel = result.artifacts[0].uri
    assert rel.startswith(".lam/artifacts/images/")
    saved = tmp_path / rel
    assert saved.exists()
    assert saved.read_bytes() == _PNG_BYTES


@pytest.mark.asyncio
async def test_generate_image_reference_edit_with_local_reference(tmp_path, monkeypatch):
    import base64

    (tmp_path / "ref.png").write_bytes(_PNG_BYTES)
    client = FakeImageClient(routes={
        "post:https://img.example.com/v1/images/edits": FakeImageResponse(
            json_data={"data": [{"b64_json": base64.b64encode(_PNG_BYTES).decode()}]}
        ),
    })
    _install_fake_image_client(monkeypatch, client)
    toolbox = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG, approval_policy="auto_approve")

    result = await toolbox.execute(
        ToolCall(
            id="img-edit-1",
            name="generate_image",
            arguments={"prompt": "make it night", "reference_urls": ["ref.png"]},
        )
    )

    assert result.status == "ok"
    assert client.multipart_posts, "expected a multipart /images/edits request"
    url, files, data = client.multipart_posts[0]
    assert url.endswith("/images/edits")
    assert data["prompt"] == "make it night"
    assert data["model"] == "img-model-1"
    assert files[0][0] == "image"
    assert files[0][1][1] == _PNG_BYTES  # local reference uploaded as file bytes
    assert files[0][1][2] == "image/png"
    assert result.artifacts and result.artifacts[0].kind == "image"
    assert (tmp_path / result.artifacts[0].uri).exists()


@pytest.mark.asyncio
async def test_generate_image_reference_edit_with_http_url(tmp_path, monkeypatch):
    import base64

    client = FakeImageClient(routes={
        "get:https://cdn.example.com/ref.png": FakeImageResponse(
            content=_PNG_BYTES, headers={"content-type": "image/png"}
        ),
        "post:https://img.example.com/v1/images/edits": FakeImageResponse(
            json_data={"data": [{"b64_json": base64.b64encode(_PNG_BYTES).decode()}]}
        ),
    })
    _install_fake_image_client(monkeypatch, client)
    toolbox = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG, approval_policy="auto_approve")

    result = await toolbox.execute(
        ToolCall(
            id="img-edit-2",
            name="generate_image",
            arguments={"prompt": "make it night", "reference_urls": ["https://cdn.example.com/ref.png"]},
        )
    )

    assert result.status == "ok"
    assert client.gets == ["https://cdn.example.com/ref.png"]
    assert client.multipart_posts and client.multipart_posts[0][0].endswith("/images/edits")
    assert client.multipart_posts[0][1][0][1][1] == _PNG_BYTES


@pytest.mark.asyncio
async def test_generate_image_timeout_returns_failed(tmp_path, monkeypatch):
    import httpx

    class SlowClient(FakeImageClient):
        async def post(self, url, json=None):
            raise httpx.ReadTimeout("timed out", request=None)

    _install_fake_image_client(monkeypatch, SlowClient())
    toolbox = build_core_toolbox(work_root=tmp_path, imagegen_config=IMAGE_CONFIG, approval_policy="auto_approve")

    result = await toolbox.execute(ToolCall(id="img-t", name="generate_image", arguments={"prompt": "slow"}))

    assert result.status == "failed"
    assert "超时" in result.error


def test_declared_tool_permissions_agree_with_operation_levels():
    """A tool's declared permission tier and its operation level must agree.

    They are two views of one decision: ``auto_allow`` means "never asks" and
    ``ask_user`` means "asks once", which the level table expresses as 1 and 2.
    When they disagree the gate silently follows the level table and the
    declared tier becomes dead data, so a tool can ask (or be blocked by the
    capability cap) while its own declaration says it never asks.  Tools whose
    level is computed per call (``run_command``, ``mcp``) or that the gate
    special-cases before grading (``question``) are absent from this table.
    """
    from lamtools_core.tool.default_toolbox import DEFAULT_TOOL_PERMISSIONS
    from lamtools_core.tool.operation_levels import OPERATION_LEVELS

    expected_level = {"auto_allow": 1, "ask_user": 2}
    conflicts = [
        (name, tier, OPERATION_LEVELS[name])
        for name, tier in sorted(DEFAULT_TOOL_PERMISSIONS.items())
        if tier in expected_level
        and name in OPERATION_LEVELS
        and OPERATION_LEVELS[name] != expected_level[tier]
    ]

    assert conflicts == []


def test_core_toolbox_sub_agent_spawn_needs_no_approval(tmp_path):
    """Spawning a sub-agent is not itself a write.

    The child is built with the same approval policy, preset and capability
    tier, so every operation it attempts is graded again by its own gate.  A
    spawn-time prompt therefore protects nothing and only asks the user to
    confirm work whose actual writes will still be graded.
    """
    toolbox = build_core_toolbox(work_root=tmp_path)
    call = toolbox.prepare_call(
        ToolCall(id="sub-gate", name="sub_agent", arguments={"task": "inspect", "agent": "reader"})
    )

    assert call.metadata["approval"]["level"] == 1
    assert call.metadata["approval"]["blocked"] is False
    assert call.requires_approval is False

    # ``access_tools.jsonc`` grants sub_agent to the read_only capability, so
    # the capability cap must not turn that grant into a hard block.
    read_only = build_core_toolbox(work_root=tmp_path, active_tier="read_only")
    read_only_call = read_only.prepare_call(
        ToolCall(id="sub-ro", name="sub_agent", arguments={"task": "inspect", "agent": "reader"})
    )

    assert read_only_call.metadata["approval"]["blocked"] is False
    assert read_only_call.metadata["approval"]["level"] == 1
