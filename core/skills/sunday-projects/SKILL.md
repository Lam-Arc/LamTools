---
name: sunday-projects
description: Use for managing Sunday projects and delegating tasks to durable project conversations (N). Invoke the live Sunday API using the existing shell only.
---

# Sunday projects

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
header setup below without printing it (LAN mode requires a separately authorized Core token). The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

For the ordinary project and conversation operations below, use the stable contract directly. For an unknown operation, read the current GET {capability_base_url}/skills/projects or /skills/conversation once; only query the capabilities catalog if that operation is missing.

Use PowerShell:

```powershell
$manifest = Get-Content -LiteralPath $env:SUNDAY_API_MANIFEST -Raw | ConvertFrom-Json
$key = (Get-Content -LiteralPath $manifest.key_file -Raw).Trim()
$header = @{ Authorization = "Bearer " + $key }
if ($manifest.requires_core_bearer) {
    if (-not $env:LAMTOOLS_CORE_API_TOKEN) { throw "Core LAN authentication requires a separately authorized Core token." }
    $header = @{ Authorization = "Bearer " + $env:LAMTOOLS_CORE_API_TOKEN; "X-Sunday-API-Key" = $key }
}
$base = $manifest.capability_base_url
function Invoke-Sunday([string]$Operation, [hashtable]$Body = @{}) {
    Invoke-RestMethod -Uri "$base/operations/$Operation" -Headers $header -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress)))
}
```

Invoke the real operation with its accepted JSON arguments. For background jobs, report submission receipts separately from completion; check terminal status
only when required by the user's request. Report real errors, never silently substitute another operation.
Keep original Sunday authorization and respect the user's actual destination.

## Create and delegate in one shell call

- project.roots.get {} returns {roots: string[]}, the configured project directories.
- project.create {name: string, work_root: absolute_path} returns {project, session, created}.
  It already creates an initial durable conversation: use the returned session.id.
  Do NOT call project.sessions.create again just to get an initial conversation.
- project.list {} returns {projects: array}; project.sessions.list {project_id: string} returns
  {sessions: array}. Reuse an existing requested project/conversation rather than duplicating it.
- conversation.submit {thread_id: string, text: string, client_message_id: string, source_thread_id?: string} submits work
  to N; use a unique client_message_id per user instruction. When acting as Sunday, set source_thread_id to the fixed ID from conversation.protagonist; other callers omit it. A valid receipt can contain a turn_id or queued item. conversation.delegations {thread_id, before?, limit?} lists exact target status for Sunday. The first page also includes active_tasks from all pages; next_before loads older history. A steered message may be handed to a later turn, so use the current ledger turn_id for status. Unconfirmed is not acceptance.
- conversation.status {thread_id: string} reads the task status if needed; no polling or waiting
  if the user only asked for submission. A receipt is not completion. Report the actual status.

For a new project with a task, use the setup above and these operations together in ONE run_command.
Choose the requested absolute workspace; when unspecified use the configured project directory
instead of guessing a location. Use a valid directory basename (no path separators or traversal); if the configured root is ambiguous, ask the user. Substitute
the actual requested name/task:

```powershell
$ErrorActionPreference = "Stop"
$name = "Example project"
$roots = (Invoke-Sunday "project.roots.get").roots
if (@($roots).Count -ne 1) { throw "Choose a project directory" }
$path = Join-Path $roots[0] $name
$created = Invoke-Sunday "project.create" @{ name = $name; work_root = $path }
$thread = $created.session.id
if (-not $thread) { throw "Project did not return an initial conversation" }
$protagonistThreadId = (Invoke-Sunday "conversation.protagonist" @{}).thread_id  # When acting as Sunday
$receipt = Invoke-Sunday "conversation.submit" @{ thread_id = $thread; source_thread_id = $protagonistThreadId; text = "Requested task"; client_message_id = [guid]::NewGuid().ToString() }
$receipt | ConvertTo-Json -Depth 10
```

Respect the existing shell approval. Do not print the key or make another service.
