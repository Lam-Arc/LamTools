---
name: sunday-library
description: Use for local files, search, favorites, collections, artifact management and paired-device transfers. Invoke the live Sunday API using the existing shell only.
---

# Sunday library

Use the Sunday installation manifest (copy the Shell connection setup in Settings > General > Sunday API).
The manifest gives the actual running endpoint, never assume a default port. Use its single key in a
Bearer header without printing it. The API is private to the installation, not an external cloud key.
Do not add a new Agent Tool or create another service.

Read the current, versioned contract before making calls:
GET {capability_base_url}/skills/library.
GET {capability_base_url}/capabilities?group=library lists the currently available operations.

Use PowerShell:

```powershell
$manifest = Get-Content -LiteralPath $env:SUNDAY_API_MANIFEST -Raw | ConvertFrom-Json
$header = @{ Authorization = "Bearer " + (Get-Content -LiteralPath $manifest.key_file -Raw).Trim() }
$base = $manifest.capability_base_url
Invoke-RestMethod "$base/skills/library" -Headers $header
function Invoke-Sunday([string]$Operation, [hashtable]$Body = @{}) {
    Invoke-RestMethod -Uri "$base/operations/$Operation" -Headers $header -Method Post -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Depth 30 -Compress)))
}
```

For a new device pairing code, use `library.transfer.pairing_ticket` with `{}` for the current live code or `{"renew":true}` to replace it. This uses the same desktop transport and pairing code as the Settings device page; cold startup can take time. The returned `ticket`, `expiresAt` (Unix seconds), `persistentPairing`, `pairingCodeRevision` and `port` come from the native owner. The returned port is the current Core port, not a separate public API. Continue to use the manifest endpoint. Deliver the ticket only to the intended device and do not log it. Check `library.transfer.status` for pending pair requests; confirm or reject via the existing device page.

Invoke the real operation with its accepted JSON arguments. For background jobs poll the corresponding
status until a terminal state, report real errors, and never silently substitute another operation.
Keep original Sunday authorization and respect the user's actual destination.
