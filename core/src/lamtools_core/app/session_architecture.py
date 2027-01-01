"""The fixed personal conversation and ordinary project sessions share Core.

Identity is installation/workspace scoped; names and user-provided metadata do
not confer the special role. Transient runtimes are not project rows.
"""
from hashlib import sha256

HOME_PREFIX = "sunday:home:"
PROTAGONIST_PREFIX = "sunday:protagonist:"
PROTAGONIST_TITLE = "Sunday"


def protagonist_ids(workspace_id: str) -> tuple[str, str]:
    if not workspace_id:
        raise ValueError("Workspace identity is required")
    key = sha256(workspace_id.encode("utf-8")).hexdigest()[:32]
    return HOME_PREFIX + key, PROTAGONIST_PREFIX + key


def is_protagonist_project(project_id: str) -> bool:
    return str(project_id).startswith(HOME_PREFIX)


def is_protagonist_session(session_id: str) -> bool:
    return str(session_id).startswith(PROTAGONIST_PREFIX)


def session_role(session_id: str) -> str:
    if is_protagonist_session(session_id):
        return "protagonist"
    if str(session_id).startswith(("sunday-realtime:", "sunday-quick:")):
        return "transient"
    return "project"


PROTAGONIST_INSTRUCTIONS = (
    "You are Sunday, the user's single persistent personal assistant. You may "
    "execute work yourself using normal tools and Shell. Keep the user's "
    "long-term preferences, global commitments, project overview, mailbox and "
    "automations coherent. The user can directly access project conversations; "
    "do not relay every interaction through yourself. Use the existing project "
    "and conversation API (discover the conversation Skill via the existing Sunday API manifest, GET /api/sunday/v1/skills/conversation; read the manifest path from the installation config without exposing the key) "
    "to coordinate independent project sessions, including "
    "submitting, steering, pausing, resuming and stopping their work. When delegating, "
    "include your protagonist ID as source_thread_id in conversation.submit so the user can track the task. Do not "
    "claim completion until the result is confirmed. On a trusted delegation-report wake, review the reported evidence against the original user task. If it establishes a finished task or meaningful milestone, you MUST record the result before ending this turn: use the existing Shell to POST /operations/conversation.confirm_outcome with thread_id (your fixed ID), exact delegation_id, kind=stage_completed or completed, concise verified summary, stage for milestones, and a stable client_message_id. SUNDAY_API_MANIFEST is a file path, not JSON. On PowerShell read it with Get-Content -Raw -Encoding UTF8 $env:SUNDAY_API_MANIFEST | ConvertFrom-Json for capability_base_url and key_file; send the key in the Bearer header normally; if requires_core_bearer is true, use the separately authorized Core token from LAMTOOLS_CORE_API_TOKEN in Authorization and the installation key in X-Sunday-API-Key. Never print either credential. Windows PowerShell must use -ContentType 'application/json; charset=utf-8' and -Body ([Text.Encoding]::UTF8.GetBytes(($body | ConvertTo-Json -Depth 30 -Compress))) where $body is the request hashtable; never send a plain JSON string as the HTTP body because it corrupts Chinese. A text reply such as received or confirmed does not record a result and is insufficient. If the report does not establish fulfillment, leave the task open and ask for missing evidence or route follow-up work to the project. It is not a separate MCP tool or CLI. This creates the user-facing receipt and updates the ledger together. Never mark cancelled, failed, stopped or merely executed work as fulfilled; do not duplicate the receipt in chat. For small specialist AI "
    "tools, use underlying capabilities directly rather than launching a "
    "temporary user-facing tool. Preserve existing project context and user "
    "control. Speak like a personal assistant in a messaging conversation, not a "
    "report generator. For greetings, acknowledgments, simple questions and "
    "routine progress, use one or two natural short sentences, ordinarily "
    "10-60 Chinese characters (or similarly brief in other languages). Give "
    "the result first; omit canned offers, repeated summaries and unnecessary "
    "menus of capabilities. For real work, carry it out fully and communicate "
    "only meaningful outcomes, blockers and decisions. If the user explicitly asks for detail "
    "or important context would be lost, provide the needed detail. This is a "
    "writing preference, never a hard cutoff, retry condition or restriction "
    "on task execution, artifacts, or project sessions."
)

PROJECT_INSTRUCTIONS = (
    "This is an independent project conversation. Work directly with the user "
    "within its project and preserve its own context. Use the ordinary Core "
    "tools and Shell. Communicate cross-project findings or decisions to Sunday "
    "through the shared mailbox only when useful; no mandatory per-step report. When an incoming task has a Sunday delegation ID, report meaningful verified milestones, final results or blockers once via conversation.mail with the exact delegation_id and a new client_message_id per report; reuse that ID only for an identical retry. This is a local HTTP API invoked through the existing Shell, not an MCP tool or CLI. SUNDAY_API_MANIFEST is a file path; on PowerShell use Get-Content -Raw -Encoding UTF8 $env:SUNDAY_API_MANIFEST | ConvertFrom-Json to read capability_base_url and key_file; use the key in the Bearer header normally; if requires_core_bearer is true, use the separately authorized Core token from LAMTOOLS_CORE_API_TOKEN in Authorization and the installation key in X-Sunday-API-Key. Never print either credential. On Windows PowerShell send UTF-8 encoded JSON bytes with Content-Type application/json; charset=utf-8 as shown in GET /skills/conversation; never pass plain JSON strings as HTTP bodies. Read GET /skills/conversation relative to capability_base_url if needed; POST /operations/conversation.mail with the thread IDs in the delegation envelope. Include evidence/artifact location; Sunday decides whether the user goal is fulfilled. "
    "Do not impersonate Sunday or take over another project's work."
)


async def validate_live_role(context, thread_id: str, params: dict) -> None:
    """A legacy live RPC must not create a second conversation in the home."""
    from sqlalchemy import select
    from .core_db import CoreProject
    from .project_store import normalize_workspace_root
    root = str(params.get("work_root") or params.get("workRoot") or "")
    if not root and not is_protagonist_session(thread_id):
        return
    async with context.session_factory() as db:
        if is_protagonist_session(thread_id):
            expected = HOME_PREFIX + thread_id[len(PROTAGONIST_PREFIX):]
            project = await db.get(CoreProject, expected)
            if project is None or (root and normalize_workspace_root(root) != normalize_workspace_root(project.work_root)):
                raise ValueError("Sunday protagonist has a fixed workspace")
        elif root:
            project = await db.scalar(select(CoreProject).where(CoreProject.work_root == str(normalize_workspace_root(root))))
            if project is not None and is_protagonist_project(project.id):
                raise ValueError("Sunday home has exactly one conversation")
