param(
    [Parameter(Mandatory = $true)]
    [string]$Db,
    [string]$Python = 'python',
    [switch]$NoBackup,
    [switch]$DryRun
)

# Legacy arguments are accepted to explain the change, not to enable writes.
$ErrorActionPreference = 'Stop'
if ($NoBackup -or -not $DryRun) {
    throw '旧版数据库清理已停用；统计请明确传入 -DryRun 和 -Db。'
}
$script = Join-Path $PSScriptRoot 'cleanup_constant_db.py'
& $Python -I $script --db $Db
exit $LASTEXITCODE
