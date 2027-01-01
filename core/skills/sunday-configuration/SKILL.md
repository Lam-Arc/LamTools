---
name: sunday-configuration
description: Use for Sunday model/provider and other application configuration. Invoke the live Sunday API using the existing shell only.
---

# Sunday configuration

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
header setup below without printing it (LAN mode requires a separately authorized Core token). The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

For ordinary preferences use the stable contract below. For other configuration operations, read
GET {capability_base_url}/skills/configuration once: it includes the live operation contracts.
Only query GET {capability_base_url}/capabilities?group=configuration when you need an operation
that is absent from the skill reference. Do not make both discovery calls by default.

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

## Ordinary preferences (one shell call)

Use config.preferences.get with {namespace: string}; config.preferences.update with
{namespace: string, value: object}. They use the same settings owner as the UI.
Send only the requested changed fields. Known namespaces:
- core.language: locale (zh-CN, zh-TW, ja, en).
- core.sendBehavior: mode (guide, queue).
- core.assistantDisplay: name (up to 40 characters), bubblesEnabled, splitEnabled, avatarSize,
  avatarRoundness, bubbleShape (card, capsule), bubbleGlass, bubbleUserColor, bubbleAssistantColor.
- core.keepAwake: enabled, display_while_working.
- core.memoryResume: enabled, threshold_gb.
- core.realtime: subtitle_backdrop.

For a simple change, append the read, patch and readback to the PowerShell setup above and execute
this as ONE run_command, not separate model/tool turns. Stop on error and report the returned status.
For example, when asked to rename the assistant (substitute the actual requested name):

```powershell
$ErrorActionPreference = "Stop"
$ns = "core.assistantDisplay"
$before = Invoke-Sunday "config.preferences.get" @{ namespace = $ns }
$updated = Invoke-Sunday "config.preferences.update" @{ namespace = $ns; value = @{ name = "My Sunday" } }
$verified = Invoke-Sunday "config.preferences.get" @{ namespace = $ns }
$verified.value.name
```

The existing shell permission system still applies. Never print the key or bypass an authorization.
If a known operation is unavailable, read the live skill reference; never guess or modify config files.
