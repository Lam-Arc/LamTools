---
name: sunday-skills
description: Use for finding and managing installed skills. Invoke the live Sunday API using the existing shell only.
---

# Sunday skills

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
Bearer header without printing it. The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

Read the current, versioned contract before making calls:
GET {capability_base_url}/skills/skills.
GET {capability_base_url}/capabilities?group=skills lists the currently available operations.

Use PowerShell:

```powershell
$manifest = Get-Content -LiteralPath $env:SUNDAY_API_MANIFEST -Raw | ConvertFrom-Json
$header = @{ Authorization = "Bearer " + (Get-Content -LiteralPath $manifest.key_file -Raw).Trim() }
$base = $manifest.capability_base_url
Invoke-RestMethod "$base/skills/skills" -Headers $header
function Invoke-Sunday([string]$Operation, [hashtable]$Body = @{}) {
    Invoke-RestMethod -Uri "$base/operations/$Operation" -Headers $header -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress)))
}
```

Invoke the real operation with its accepted JSON arguments. For background jobs poll the corresponding
status until a terminal state, report real errors, and never silently substitute another operation.
Keep original Sunday authorization and respect the user's actual destination.
