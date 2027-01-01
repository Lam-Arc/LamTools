---
name: sunday-study
description: Advanced Study UI/state operations for navigation, pins, search, layout, marks and text assistance beyond native learning tools.
---

# Sunday study

When the Study plugin provides them, use native `get_knowledge_net`, `build_knowledge_net`, `sign`, `notes` and `exam` for normal knowledge-map reading/building, assessment, note and exam actions. Do not load this Skill or invoke Shell for actions covered by those native tools.
Use API only for uncovered capabilities: study.context/session/search/pin/layout/current/marks/text/outbox, or fields/actions of the existing operations missing from native schemas. Do not use API to bypass a disabled plugin, scope restrictions or original authorization.

Use the automatically inherited SUNDAY_API_MANIFEST. Read its key_file using the header setup below; never print credentials. LAN mode requires the separately authorized Core token, not a second copy of the Sunday key. Use Windows host PowerShell from WSL. Do not guess port or start another service.
Read GET {capability_base_url}/skills/study once for the uncovered operation's current contract; use /capabilities?group=study only if needed.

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

Report actual errors and job status. Do not poll or wait for completion when the user only asked to submit.
