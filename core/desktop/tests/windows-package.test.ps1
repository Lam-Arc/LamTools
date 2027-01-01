# user:“优化现有的，但是不加新功能”+(隔离构建、进程与安装，复现旧文件、缺件和带空格的路径。)
# Run with pwsh -NoProfile -File core/desktop/tests/windows-package.test.ps1
# All process lookups, compilers, installers and launches below are stand-ins.
param([switch]$Keep)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
. (Join-Path $repo 'scripts\verify-run-root.ps1')
$run = New-SundayVerificationRun '' 'package test'
$caseRoot = $run.Path
$failures = [Collections.Generic.List[string]]::new()
function Check($Condition, $Description) {
    if (-not $Condition) { $failures.Add($Description); Write-Host "FAIL $Description" }
    else { Write-Host "ok $Description" }
}
function Put($Path, $Content = 'fixture') {
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($Path))
    [IO.File]::WriteAllText($Path, $Content)
}

$portable = Join-Path $caseRoot 'Portable Sunday'
$release = Join-Path $caseRoot 'core\desktop\src-tauri\target\release'
$bundle = Join-Path $release 'bundle\inno'
$core = Join-Path $caseRoot 'core\dist\SundayCore'
$db = Join-Path $core '_internal\lamtools_core\app\sunday_core_db.dll'
$transport = Join-Path $caseRoot 'core\p2p\target\release\sunday-p2p.exe'
$trace = [Collections.Generic.List[string]]::new()
$shellTrace = [Collections.Generic.List[string]]::new()

function Get-Process {
    param($Id, $Name, $ErrorAction)
    if ($Id -in 99999981, 99999982) {
        $module = if ($Id -eq 99999981) { "$portable\sunday-p2p.exe" } else { "$portable\lam_projects\tool.exe" }
        [pscustomobject]@{Id=$Id; Path=''; ProcessName='holder'; MainWindowHandle=0; Modules=@([pscustomobject]@{FileName=$module})}
    }
    if (-not $Id -and -not $Name) {
        [pscustomobject]@{Path="$portable\lam_projects\tool.exe"; Id=99999991; ProcessName='tool'}
    }
}
function Get-CimInstance {
    param($Class, $Filter, $ErrorAction)
    if ($Filter -eq "Name='_unins.tmp'") {
        foreach ($row in @(@(99999992, $portable), @(99999993, "$portable Beta"), @(99999994, "$portable\lam_projects"))) {
            [pscustomobject]@{Name='_unins.tmp'; ProcessId=$row[0]; ExecutablePath=''; CommandLine=('/SECONDPHASE="{0}\unins000.exe"' -f $row[1])}
        }
    }
}
function Stop-Process { param($Id); $trace.Add("stop $Id") }
function Start-Sleep {}
function tasklist.exe {
    if ($args[1] -eq 'sunday-p2p.exe') { '"holder","99999981"'; '"other","99999982"' }
}
function Start-Process {
    param($FilePath, $ArgumentList, [switch]$Wait, [switch]$PassThru, $WindowStyle, $WorkingDirectory)
    if ($FilePath -eq $env:ComSpec) {
        $shellTrace.Add(($ArgumentList -join ' '))
    } else {
        $trace.Add("start $FilePath $ArgumentList")
    }
    [pscustomobject]@{ExitCode=0}
}
function npm.cmd { $global:LASTEXITCODE = 0 }
function cargo {
    $i = [array]::IndexOf($args, '--target-dir')
    $target = if ($i -lt 0) { $env:CARGO_TARGET_DIR } else { $args[$i+1] }
    $trace.Add("cargo $target")
    $global:LASTEXITCODE = 0
}
function py { $global:LASTEXITCODE = 0 }
function npx { $trace.Add("tauri $env:CARGO_TARGET_DIR"); $global:LASTEXITCODE = 0 }

$oldTarget = $env:CARGO_TARGET_DIR
try {
    Push-Location -LiteralPath $caseRoot
    # Windows PowerShell 5.1 decodes unmarked scripts using the ANSI code page.
    # A trailing byte of a UTF-8 comment can consume the next LF on CP936.
    foreach ($script in @('scripts\package.ps1', 'scripts\rebuild-and-install.ps1', 'core\desktop\installer\build-installer.ps1')) {
        $source = Join-Path $repo $script
        $expectedText = [IO.File]::ReadAllText($source)
        $decoded = [IO.File]::ReadAllText($source, [Text.Encoding]::GetEncoding(936))
        Check ($decoded -ceq $expectedText) "Windows PowerShell reads every line of $script"
    }
    $helper = Join-Path $repo 'core\desktop\installer\sunday-release-files.ps1'
    $reportFile = Join-Path $caseRoot 'release.tsv'
    $assets = @('Sunday.exe', 'sunday-p2p.exe', 'sunday-backend\sunday-core.exe',
                'sunday-backend\_internal\payload.txt', 'lamcore.exe', 'LamCore\legacy.dll', 'lamcore-backend\old.dll')
    $private = @('.lam\settings.json', 'lam_projects\tool.exe', 'notes.txt')
    foreach ($file in ($assets + $private)) {
        Put "$portable\$file"
        (Get-Item -LiteralPath "$portable\$file").IsReadOnly = $true
    }
    & $helper -Directory $portable -Report $reportFile -GraceSeconds 0 -ForceWaitSeconds 0
    Check ($LASTEXITCODE -eq 0) 'release clean files'
    $reportText = Get-Content -LiteralPath $reportFile -Raw
    foreach ($file in $private) {
        Check ((Get-Item -LiteralPath "$portable\$file").IsReadOnly -and -not $reportText.Contains($file)) "preserve $file"
    }
    foreach ($file in $assets) {
        Check (-not (Get-Item -LiteralPath "$portable\$file").IsReadOnly) "prepare $file"
    }
    Check ($reportText.Contains('99999992') -and -not $reportText.Contains('99999993') -and -not $reportText.Contains('99999994')) 'exact legacy uninstaller directory only'
    $optional = @('wgc_plugin.dll', 'crossdesk-runtime\sunday_crossdesk_host.dll', 'crossdesk-runtime\slint_cpp.dll',
                  'crossdesk-official-deployment.json', 'LibreOffice-NOTICE.txt')
    foreach ($file in $optional) {
        Put "$portable\$file"
        (Get-Item -LiteralPath "$portable\$file").IsReadOnly = $true
    }
    & $helper -Directory $portable -Report $reportFile -GraceSeconds 0 -ForceWaitSeconds 0
    Check (@($optional | Where-Object { -not (Get-Item -LiteralPath "$portable\$_").IsReadOnly }).Count -eq 0) 'preserve unstaged optional components'
    & $helper -Directory $portable -Report $reportFile -GraceSeconds 0 -ForceWaitSeconds 0 -CrossDesk -CrossDeskPolicy -OfficeNotice
    Check (@($optional | Where-Object { (Get-Item -LiteralPath "$portable\$_").IsReadOnly }).Count -eq 0) 'prepare included components'
    $lock = [IO.File]::Open("$portable\sunday-backend\_internal\payload.txt", 'Open', 'Read', 'None')
    try {
        & $helper -Directory $portable -Report $reportFile -GraceSeconds 0 -ForceWaitSeconds 0
        Check ($LASTEXITCODE -eq 2 -and (Get-Content -LiteralPath $reportFile -Raw).Contains('payload.txt')) 'report a locked backend data file'
    } finally { $lock.Dispose() }
    $lock = [IO.File]::Open("$portable\sunday-p2p.exe", 'Open', 'Read', 'None')
    try {
        $trace.Clear()
        & $helper -Directory $portable -Report $reportFile -GraceSeconds 0 -ForceWaitSeconds 0
        Check ($LASTEXITCODE -eq 2 -and (Get-Content -LiteralPath $reportFile -Raw).Contains('sunday-p2p.exe')) 'report a locked transport'
        Check ($trace.Contains('stop 99999981') -and -not $trace.Contains('stop 99999982')) 'match only modules of the application'
    } finally { $lock.Dispose() }
    $iss = Get-Content -LiteralPath (Join-Path $repo 'core\desktop\installer\Sunday.iss') -Raw
    $guard = (($iss -split 'function CountLockedProgramFiles')[1] -split 'procedure CurStepChanged')[0]
    foreach ($file in @('sunday-p2p.exe', 'wgc_plugin.dll', 'sunday_crossdesk_host.dll', 'slint_cpp.dll')) {
        Check ($guard.Contains($file)) "recheck $file before replacing the backend"
    }

    [void][IO.Directory]::CreateDirectory("$caseRoot\scripts")
    foreach ($script in @('package.ps1', 'rebuild-and-install.ps1')) {
        Copy-Item -LiteralPath "$repo\scripts\$script" -Destination "$caseRoot\scripts\$script"
    }
    Put "$caseRoot\core\desktop\src-tauri\tauri.conf.json" '{"version":"0.4.15"}'
    Put "$caseRoot\core\desktop\installer\build-installer.ps1" '$global:LASTEXITCODE = 0'
    foreach ($plugin in @('imagegen', 'websearch', 'network-exploration')) {
        Put "$core\_internal\resources\plugins\bundled\$plugin\manifest.json"
    }
    Put "$release\Sunday.exe"
    Put "$core\SundayCore.exe"
    Put $transport
    $env:CARGO_TARGET_DIR = Join-Path $caseRoot 'other checkout'
    $missing = $false
    try { & "$caseRoot\scripts\package.ps1" -SkipTauri *> $null }
    catch { $missing = $_.Exception.Message -match 'sunday_core_db\.dll' }
    Check $missing 'stop before distributing a missing session database'
    Put $db ''
    $empty = $false
    try { & "$caseRoot\scripts\package.ps1" -SkipTauri *> $null }
    catch { $empty = $_.Exception.Message -match 'sunday_core_db\.dll' }
    Check $empty 'stop before distributing an empty session database'
    Put $db
    & "$caseRoot\scripts\package.ps1" *> $null
    Check ($LASTEXITCODE -eq 0) 'complete staged payload succeeds'
    Check ($trace.Contains("cargo $caseRoot\core\sunday-core\target") -and $trace.Contains("cargo $caseRoot\core\p2p\target") -and $trace.Contains("tauri $caseRoot\core\desktop\src-tauri\target")) 'build into the same directories used for staging'
    Check ($env:CARGO_TARGET_DIR -eq "$caseRoot\other checkout") 'restore caller cargo environment'

    $expected = "$bundle\Sunday_0.4.15_x64-setup.exe"
    $stale = "$bundle\Sunday_0.4.14_x64-setup.exe"
    Put $expected
    Put $stale
    (Get-Item -LiteralPath $stale).LastWriteTimeUtc = [datetime]::UtcNow.AddDays(1)
    $trace.Clear()
    & "$caseRoot\scripts\rebuild-and-install.ps1" -InstallDir "$portable\" -NoLaunch
    Check ($LASTEXITCODE -eq 0) 'matching build accepted'
    Check ($shellTrace[0].StartsWith('/d /s /c ""') -and $shellTrace[0].EndsWith('" 2>&1"') -and
        $shellTrace[0].Contains('-File "' + $caseRoot + '\scripts\package.ps1"')) 'keep the package and log paths quoted through cmd'
    Check (-not $trace.Contains('stop 99999991')) 'project tools stay running'
    Check (($trace -like "start $expected *").Count -eq 1) 'choose configured version over a newer timestamp'
    Check (($trace -join ' ').Contains('/DIR="' + $portable + '"')) 'quote the complete install directory'
    $trace.Clear()
    & "$caseRoot\scripts\rebuild-and-install.ps1" -InstallDir '.\Portable Sunday' -NoLaunch
    Check ($LASTEXITCODE -eq 0 -and ($trace -join ' ').Contains('/DIR="' + $portable + '"')) 'resolve relative install paths from the caller location'
    Put "$portable\sunday-backend\sunday-core.exe" 'older'
    $trace.Clear()
    & "$caseRoot\scripts\rebuild-and-install.ps1" -InstallDir $portable -NoLaunch
    Check ($LASTEXITCODE -ne 0) 'detect an unchanged old backend after a nominally successful setup'
    Check (-not $trace.Contains('stop 99999991')) 'do not treat an arbitrary project tool as part of the app'
    Check (-not ($trace -like "start $portable\Sunday.exe *")) 'respect NoLaunch on a failed replacement'
    Put "$caseRoot\core\desktop\src-tauri\tauri.conf.json" '{"version":"0.4.16"}'
    $trace.Clear()
    & "$caseRoot\scripts\rebuild-and-install.ps1" -InstallDir $portable -NoLaunch
    Check ($LASTEXITCODE -ne 0 -and -not $trace.Count) 'do not install or start a different build when the matching package is missing'
    if ($failures.Count) { throw ($failures -join ', ') }
} finally {
    $env:CARGO_TARGET_DIR = $oldTarget
    Pop-Location
    if ($Keep) { Write-Host "Evidence: $caseRoot" }
    else { Remove-SundayVerificationRun $run }
}
