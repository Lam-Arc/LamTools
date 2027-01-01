---
name: sunday-network
description: Use for Easy Net diagnostics, proxy, network configuration, settings and downloads. Invoke the live Sunday API using the existing shell only.
---

# Sunday network

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
header setup below without printing it (LAN mode requires a separately authorized Core token). The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

For the stable read-only status operations below, call them directly with an empty JSON object.
For other operations read GET {capability_base_url}/skills/network once; only query
GET {capability_base_url}/capabilities?group=network when the reference omits an operation.
Do not repeat discovery by default. A missing/unavailable operation is not proof of an empty result.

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

Invoke the real operation with its accepted JSON arguments. For background jobs poll the corresponding
status until a terminal state, report real errors, and never silently substitute another operation.
Keep original Sunday authorization and respect the user's actual destination.

## Quick status (read-only)
- `easynet.status`: live Easy Net status; if not exposed, distinguish an unavailable plugin from an actual disconnected network.
- When the enabled Easy Net plugin exposes the native `network_download` tool, use it directly for ordinary queued HTTP/HTTPS downloads. Use this skill/API for state, inspection, proxy, configuration and advanced transfer operations.
For an advanced API download, `easynet.transfer.add` accepts url, absolute directory,
filename, connections (1..16), route (auto/direct/proxy, default auto), and optional
sha256. An explicit route overrides the legacy proxy boolean. Read the returned gid
and use `easynet.transfer.list` to check that task. Waiting/active is not completion;
a terminal error or paused status must be reported, not silently retried.
Do not start a proxy, change settings, or install a plugin just to answer a status question.
