---
name: sunday-library
description: Paired-device transfers and advanced Library management (engine, collection lifecycle, cross-project catalog, attachments). Not ordinary native library tool actions.
---

# Sunday library

Use native `library` for current-project catalog actions and `library_files`, `library_files_move`, `library_note_save` for ordinary file search, stat, preview, open, locate, collect/favorite, manual collection creation/addition, move and note access. Do not load this Skill or invoke Shell for those actions when the native tool covers the request.
Use the API only for uncovered operations: library engine/status/roots, advanced search and collection management (smart collections, rename/remove/items), asset forget/relink, other file operations such as rename/copy, cross-project catalog, attachments, wiki, or paired-device transfer. Preserve original paths, revisions and authorization. Asset forget does not delete the source file.
For pairing, `library.transfer.pairing_ticket` with {} returns the current code; {"renew":true} replaces it. Use the same manifest endpoint. The host returns ticket, expiresAt, persistentPairing, pairingCodeRevision and port. Send the ticket only to its intended recipient; never log it. Check library.transfer.status and use the existing device page for pair confirmation/rejection. For an initiated transfer, distinguish receipt from completion and check the specific transfer status when needed.

Use the automatically inherited SUNDAY_API_MANIFEST. Read its key_file using the header setup below; never print credentials. LAN mode requires the separately authorized Core token, not a second copy of the Sunday key. Use Windows host PowerShell from WSL. Do not guess port or start another service.
Read GET {capability_base_url}/skills/library once for the uncovered operation's current contract; use /capabilities?group=library only if needed.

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
