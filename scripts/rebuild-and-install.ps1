# Rebuild Sunday, install into the running install directory, then launch it.
#
# One-shot script for: compile -> stage -> Inno setup -> silent upgrade -> start.
# Designed to be launched detached (it must survive the caller exiting).
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\rebuild-and-install.ps1
#   ... -InstallDir "D:\somewhere"   to target another directory
#
# Every step is appended to .lam\logs\rebuild-install-<stamp>.log;
# the last line is either "RESULT OK" or "RESULT FAIL <reason>".

param(
    [string]$InstallDir = 'C:\sunday\constant',
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$InstallDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallDir).TrimEnd('\')
if (-not $InstallDir -or $InstallDir -eq [IO.Path]::GetPathRoot($InstallDir).TrimEnd('\')) {
    throw 'Select an application directory, not a drive root.'
}
$Version = (Get-Content -LiteralPath "$Root\core\desktop\src-tauri\tauri.conf.json" -Raw -Encoding UTF8 | ConvertFrom-Json).version
if ($Version -notmatch '^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$') { throw 'Invalid desktop version' }
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$LogDir = Join-Path $Root '.lam\logs'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "rebuild-install-$Stamp.log"

function Write-Log([string]$Message) {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $Message
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
}

function Ensure-AppRunning() {
    $exe = Join-Path $InstallDir 'Sunday.exe'
    if (-not (Test-Path -LiteralPath $exe)) { return }
    $running = Get-Process -Name Sunday -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }
    if ($running) { return }
    Write-Log "relaunching existing install $exe"
    Start-Process -FilePath $exe -WorkingDirectory $InstallDir | Out-Null
}

function Fail([string]$Reason) {
    Write-Log "RESULT FAIL $Reason"
    if ($installAttempted -and -not $NoLaunch) { Ensure-AppRunning }
    exit 1
}

Write-Log "script start (install dir: $InstallDir)"
Write-Log "log: $Log"

# user:“优化现有的，但是不加新功能”+(打包成功后由安装器统一释放程序文件，保留项目中的独立工具。)
$installAttempted = $false

# ---------------------------------------------------------------- 2) package
Write-Log 'running scripts/package.ps1'
# 通过 cmd 重定向输出：直接嵌套 powershell 在这个环境里会以 0xC0000142(DLL init failed) 退出。
$pkg = Join-Path $Root 'scripts\package.ps1'
$pkgLog = Join-Path $LogDir "package-$Stamp.log"
$cmdLine = '"' + (Get-Command powershell.exe).Source + '" -NoProfile -ExecutionPolicy Bypass -File "' + $pkg + '" > "' + $pkgLog + '" 2>&1'
# cmd /s strips one outer pair of quotes. Preserve the inner path quotes.
$pkgProc = Start-Process -FilePath $env:ComSpec -ArgumentList @('/d', '/s', '/c', ('"' + $cmdLine + '"')) -Wait -PassThru -WindowStyle Hidden
Write-Log "package exit=$($pkgProc.ExitCode) log=$pkgLog"
if (Test-Path -LiteralPath $pkgLog) {
    Get-Content -LiteralPath $pkgLog -Tail 40 | ForEach-Object { Add-Content -LiteralPath $Log -Value $_ -Encoding UTF8 }
}
if ($pkgProc.ExitCode -ne 0) { Fail "package.ps1 exit=$($pkgProc.ExitCode) (see $pkgLog)" }

# ---------------------------------------------------------------- 3) installer
$releaseDir = Join-Path $Root 'core\desktop\src-tauri\target\release'
$setupPath = Join-Path $releaseDir ('bundle\inno\Sunday_{0}_x64-setup.exe' -f $Version)
$setup = Get-Item -LiteralPath $setupPath -ErrorAction SilentlyContinue
if (-not $setup -or $setup.PSIsContainer -or $setup.Length -eq 0 -or
    ($setup.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Fail "installer missing or invalid: $setupPath" }
Write-Log "installer: $($setup.FullName) ($($setup.Length) bytes, $($setup.LastWriteTime))"

$payload = @{
    'Sunday.exe' = Join-Path $releaseDir 'Sunday.exe'
    'sunday-p2p.exe' = Join-Path $Root 'core\p2p\target\release\sunday-p2p.exe'
    'sunday-backend\sunday-core.exe' = Join-Path $Root 'core\dist\SundayCore\SundayCore.exe'
}
$expected = @{}
foreach ($name in $payload.Keys) {
    if (-not (Test-Path -LiteralPath $payload[$name] -PathType Leaf)) { Fail "missing build output for $name" }
    $expected[$name] = (Get-FileHash -LiteralPath $payload[$name] -Algorithm SHA256).Hash
}

$hash = (Get-FileHash -LiteralPath $setup.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Log "sha256: $hash"
Set-Content -LiteralPath "$($setup.FullName).sha256" -Value "$hash  $($setup.Name)" -Encoding ASCII

# ---------------------------------------------------------------- 4) install
Write-Log "installing silently into $InstallDir"
# Start-Process joins arguments before passing the command line to Windows.
$setupArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CLOSEAPPLICATIONS', ('/DIR="' + $InstallDir + '"'))
$installAttempted = $true
$install = Start-Process -FilePath $setup.FullName -ArgumentList $setupArgs -Wait -PassThru -WindowStyle Hidden
Write-Log "installer exit=$($install.ExitCode)"
if ($install.ExitCode -ne 0) { Fail "installer exit=$($install.ExitCode)" }

$installAttempted = $false
foreach ($name in $expected.Keys) {
    $installed = Join-Path $InstallDir $name
    if (-not (Test-Path -LiteralPath $installed -PathType Leaf) -or
        (Get-FileHash -LiteralPath $installed -Algorithm SHA256).Hash -ne $expected[$name]) {
        Fail "installed file does not match this build: $installed"
    }
}
$exe = Join-Path $InstallDir 'Sunday.exe'
$info = Get-Item -LiteralPath $exe
Write-Log "installed exe: $($info.Length) bytes, $($info.LastWriteTime)"

# ---------------------------------------------------------------- 5) launch
if ($NoLaunch) {
    Write-Log 'launch skipped (-NoLaunch)'
} else {
    Write-Log "starting $exe"
    Start-Process -FilePath $exe -WorkingDirectory $InstallDir | Out-Null
    Start-Sleep -Seconds 5
    $started = Get-Process -Name Sunday -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }
    if (-not $started) {
        Write-Log 'warning: process not observed 5s after start'
    } else {
        Write-Log "started pid=$($started[0].Id) responding=$($started[0].Responding)"
    }
}

Write-Log 'RESULT OK'
exit 0
