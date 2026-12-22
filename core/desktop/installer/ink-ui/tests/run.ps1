# Build and test the real native UI DLL without showing a desktop window.
# Requires the normal installer build prerequisite: Visual Studio C++ x86 toolset.
param(
    [string] $VcVars32,
    [switch] $KeepArtifacts
)
$ErrorActionPreference = 'Stop'
if (-not $VcVars32) {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
        throw 'Visual Studio Build Tools with C++ x86/x64 are required, or pass -VcVars32.'
    }
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (-not $vs) { throw 'Visual Studio C++ x86/x64 toolset not found.' }
    $VcVars32 = Join-Path $vs 'VC\Auxiliary\Build\vcvars32.bat'
}
$VcVars32 = (Resolve-Path -LiteralPath $VcVars32).ProviderPath
$tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).ProviderPath
$out = Join-Path $tempRoot ('SundayInkUi-tests-' + [Guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Path $out)
$succeeded = $false
try {
    & (Join-Path $PSScriptRoot '..\build.cmd') $VcVars32 $out
    if ($LASTEXITCODE -ne 0) { throw "Native UI build failed ($LASTEXITCODE)." }
    & (Join-Path $PSScriptRoot 'build.cmd') $VcVars32 $out
    if ($LASTEXITCODE -ne 0) { throw "Lifecycle test build failed ($LASTEXITCODE)." }
    & (Join-Path $out 'InkUiLifecycle.exe') (Join-Path $out 'SundayInkUi.dll')
    if ($LASTEXITCODE -ne 0) { throw "Native UI lifecycle test failed ($LASTEXITCODE)." }
    $succeeded = $true
} finally {
    if ($succeeded -and -not $KeepArtifacts) {
        # These are the exact temporary files from this invocation.
        $created = (Resolve-Path -LiteralPath $out).ProviderPath
        if ([IO.Path]::GetDirectoryName($created) -eq $tempRoot.TrimEnd('\') -and
            [IO.Path]::GetFileName($created).StartsWith('SundayInkUi-tests-')) {
            Remove-Item -LiteralPath $created -Recurse -Force
        }
    } else {
        Write-Host "Test artifacts: $out"
    }
}
