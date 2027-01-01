---
name: sunday-stt
description: Use for speech recognition, install components, PCM input and transcription. Invoke the live Sunday API using the existing shell only.
---

# Sunday stt

Use the Sunday installation manifest at SUNDAY_API_MANIFEST. The internal Sunday shell receives it automatically.
Only an external Agent needs to copy the Shell connection setup in Settings > General > Sunday API.
If the internal shell is WSL, invoke Windows host PowerShell; do not guess another host or port.
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
header setup below without printing it (LAN mode requires a separately authorized Core token). The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

For the stable read-only status operations below, call them directly with an empty JSON object.
For other operations read GET {capability_base_url}/skills/stt once; only query
GET {capability_base_url}/capabilities?group=stt when the reference omits an operation.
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
- `stt.status`: `supported`, `busy`, `phase`, `issue`, `ready` (array of installed/ready packs), `turns_ready`.
Supported and turns_ready are not the same as installed recognition packs. No ready packs means recognition is not ready; do not install unless requested.

Reuse an existing ready pack. Begin with a fresh session id; feed mono signed little-endian 16-bit PCM, 8000–96000 Hz, in chunks no larger than 65536 bytes, sequence starting at 0 and incrementing once per accepted chunk. Finish with the next sequence number. Check the returned issue field even on HTTP 200; abort only the same session.
