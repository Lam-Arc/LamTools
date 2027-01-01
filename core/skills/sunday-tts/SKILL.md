---
name: sunday-tts
description: Use for voice discovery, synthesis, WAV export, training and voice workshop. Invoke the live Sunday API using the existing shell only.
---

# Sunday tts

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
header setup below without printing it (LAN mode requires a separately authorized Core token). The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

For the stable read-only status operations below, call them directly with an empty JSON object.
For other operations read GET {capability_base_url}/skills/tts once; only query
GET {capability_base_url}/capabilities?group=tts when the reference omits an operation.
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
- `tts.status`: `ready` describes the Star studio engine, not every installed voice; inspect `trainedVoices`, `sharedPlayback`, `busy`, `phase` and `issue`. If checking is true, briefly retry status.
- `tts.workshop_voices`: discover trained voice IDs and readiness before selecting a custom voice. The old luna/iris/kai/river presets are retired; never substitute them or another voice silently. Use star only when its studio engine is ready.
- `tts.generate_wav` returns a background job receipt, not a completed file. Poll export_status to a terminal state and verify complete, completedClauses == totalClauses, and the requested WAV exists. Report failed/cancelled/interrupted jobs accurately.
- `tts.preferences_get`: current voice preferences; no synthesis. Query only if needed.
Never install or generate audio just to check readiness.
