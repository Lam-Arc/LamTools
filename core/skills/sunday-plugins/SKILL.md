---
name: sunday-plugins
description: Advanced plugin lifecycle administration (enable, disable, uninstall, reload) not covered by native plugin tools.
---

# Sunday plugins

Use native `plugin_list`, `plugin_deps`, `plugin_install` (including normal update), `plugin_config` and `plugin_config_save` for ordinary installed-plugin discovery, dependency checks, installation/update and settings. Do not load this Skill or invoke Shell for those actions when the native tool covers the request.
Use API only for uncovered lifecycle or version-specific operations such as plugin.enable, plugin.disable, plugin.uninstall, plugin.reload, or update requiring exact version constraints. Inspect current state and respect existing authorization; never install unrequested third-party code or bypass native approval.

Use the automatically inherited SUNDAY_API_MANIFEST. Read its key_file using the header setup below; never print credentials. LAN mode requires the separately authorized Core token, not a second copy of the Sunday key. Use Windows host PowerShell from WSL. Do not guess port or start another service.
Read GET {capability_base_url}/skills/plugins once for the uncovered operation's current contract; use /capabilities?group=plugins only if needed.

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
