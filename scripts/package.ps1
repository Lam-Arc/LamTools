<#
.SYNOPSIS
  Build the Sunday standalone desktop application and Windows setup.
.DESCRIPTION
  Usage:
    .\scripts\package.ps1 [-SkipTauri] [-TidePayloadDir <folder>]

  Steps:
    1. Build the Core Desktop UI frontend (Vite SPA)
    2. Bundle Python backend with PyInstaller into dist/SundayCore/
    3. Build the Tauri application executable without a Tauri bundle
    4. Stage the application/backend and compile the repository-owned Inno installer
#>
param([switch]$SkipTauri, [string]$TidePayloadDir)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$TauriConfigPath = "$Root\core\desktop\src-tauri\tauri.conf.json"
$Version = (Get-Content -LiteralPath $TauriConfigPath -Raw | ConvertFrom-Json).version
if ($Version -notmatch '^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$') {
    throw "Invalid version '$Version' in $TauriConfigPath"
}

# ------------------------------------------------------------------
# 1. Build frontend
# ------------------------------------------------------------------
Write-Host "=== Step 1/4: Build Sunday Desktop UI frontend ===" -ForegroundColor Cyan

Push-Location "$Root\core\desktop"
try {
    & node --test tests/realtime-session.test.mjs
    if ($LASTEXITCODE -ne 0) { throw "Realtime STT submission contract failed." }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Frontend build failed." -ForegroundColor Red
        exit 1
    }
    Write-Host "  Frontend built -> core/desktop/dist/" -ForegroundColor Green
} finally {
    Pop-Location
}

# ------------------------------------------------------------------
# 2. PyInstaller bundle
# ------------------------------------------------------------------
Write-Host "`n=== Step 2/4: PyInstaller backend bundle ===" -ForegroundColor Cyan

# 唯一受支持的 spec 是 core/lamtools-core-backend.spec（路径相对 spec 所在目录，
# 与 CI release.yml 完全一致）。不要用仓库根遗留的旧 spec（已删除）。
Push-Location "$Root\core"
try {
    # user:“打包发布，更新安装”+(本地和 CI 都在冻结前构建 Rust 会话数据库)。
    & cargo build --locked --release --manifest-path sunday-core/Cargo.toml -p sunday-core-db
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & py -3.14 -m PyInstaller lamtools-core-backend.spec --clean --noconfirm
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] PyInstaller build failed." -ForegroundColor Red
        exit 1
    }
    $BundledPluginsDir = "$Root\core\dist\SundayCore\_internal\resources\plugins\bundled"
    # user:“网络拓展作为新的内置插件，其他不作为新的内置插件”+(市场插件永不进入主程序安装包)。
    foreach ($ExcludedPlugin in @("workflow", "qq-bot", "bili-scroll", "excalidraw")) {
        $ExcludedPluginDir = "$BundledPluginsDir\$ExcludedPlugin"
        if (Test-Path -LiteralPath $ExcludedPluginDir) {
            Write-Host "[FAIL] Excluded bundled plugin was embedded in the backend bundle: $ExcludedPluginDir" -ForegroundColor Red
            exit 1
        }
    }
    # user:“git 插件删掉，run_command 就能做”+git 已随插件系统重构删除，
    # 必需清单同步为 imagegen / websearch（与 test_bundled_plugins 断言一致）。
    foreach ($RequiredPlugin in @("imagegen", "websearch", "network-exploration")) {
        $RequiredPluginDir = "$BundledPluginsDir\$RequiredPlugin"
        if (-not (Test-Path -LiteralPath $RequiredPluginDir)) {
            Write-Host "[FAIL] Required bundled plugin is missing: $RequiredPluginDir" -ForegroundColor Red
            exit 1
        }
    }
    Write-Host "  Plugin boundary verified (desktop pet and workflow excluded)." -ForegroundColor Green
    & py -3.14 "$Root\scripts\verify-backend-ws.py" `
        --exe "$Root\core\dist\SundayCore\SundayCore.exe" `
        --port (Get-Random -Minimum 5901 -Maximum 65000)
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Packaged backend WebSocket/Study/native STT RPC smoke failed." -ForegroundColor Red
        exit 1
    }
    Write-Host "  Packaged backend Study RPC verified." -ForegroundColor Green
    Write-Host "  Backend -> core/dist/SundayCore/" -ForegroundColor Green
} finally {
    Pop-Location
}

# ------------------------------------------------------------------
# 3. Tauri application executable
# ------------------------------------------------------------------
if (-not $SkipTauri) {
    Write-Host "`n=== Step 3/4: P2P transport + Tauri application executable ===" -ForegroundColor Cyan

    # user:“sunday-p2p.exe 纳入正式构建与安装”+(远程连接跑在它里面；与 CI 用同一条命令，
    # 免得本地打出来的包装上去以后远程连接不可用)。
    Push-Location $Root
    try {
        & cargo build --release --manifest-path core/p2p/Cargo.toml
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[FAIL] P2P transport build failed." -ForegroundColor Red
            exit 1
        }
    } finally {
        Pop-Location
    }

    Push-Location "$Root\core\desktop"
    try {
        & npx tauri build --no-bundle
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[FAIL] Tauri build failed." -ForegroundColor Red
            exit 1
        }
        Write-Host "  Tauri binary built." -ForegroundColor Green
    } finally {
        Pop-Location
    }

    Write-Host "`n=== Step 4/4: Sunday Inno Setup installer ===" -ForegroundColor Cyan
    $ReleaseDir = [System.IO.Path]::GetFullPath("$Root\core\desktop\src-tauri\target\release")
    $StageDir = [System.IO.Path]::GetFullPath((Join-Path $ReleaseDir "sunday-installer\stage"))
    $ReleasePrefix = $ReleaseDir.TrimEnd('\') + '\'
    if (-not $StageDir.StartsWith($ReleasePrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing unsafe installer stage path: $StageDir"
    }
    if (Test-Path -LiteralPath $StageDir) {
        Remove-Item -LiteralPath $StageDir -Recurse -Force
    }
    New-Item -ItemType Directory -Path $StageDir -Force | Out-Null

    $TauriBinary = Join-Path $ReleaseDir "Sunday.exe"
    $BackendBundle = "$Root\core\dist\SundayCore"
    if (-not (Test-Path -LiteralPath $TauriBinary -PathType Leaf)) {
        throw "Tauri application executable is missing: $TauriBinary"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $BackendBundle "SundayCore.exe") -PathType Leaf)) {
        throw "Backend bundle is missing: $BackendBundle"
    }
    Copy-Item -LiteralPath $TauriBinary -Destination (Join-Path $StageDir "Sunday.exe")
    # user:“正式安装包”+(传输程序与 Sunday.exe 同级：宿主按这个位置找它)。
    $TransportBinary = Join-Path $Root "core\p2p\target\release\sunday-p2p.exe"
    if (-not (Test-Path -LiteralPath $TransportBinary -PathType Leaf)) {
        throw "P2P transport binary is missing: $TransportBinary"
    }
    Copy-Item -LiteralPath $TransportBinary -Destination (Join-Path $StageDir "sunday-p2p.exe")
    Copy-Item -LiteralPath $BackendBundle -Destination (Join-Path $StageDir "sunday-backend") -Recurse
    if ($TidePayloadDir) {
        & "$Root\core\desktop\installer\stage-tide-compact.ps1" -PayloadDir $TidePayloadDir -BackendDir (Join-Path $StageDir "sunday-backend")
    }

    # user:“在这一次的 setup 里头再打一个清理脚本”+(安装包带上 Constant 数据库
    # 清理入口：停进程、剥历史内联图片、裁掉过期同步日志、VACUUM)。
    foreach ($CleanupFile in @("cleanup-constant-db.ps1", "cleanup_constant_db.py")) {
        $CleanupSource = Join-Path "$Root\scripts" $CleanupFile
        if (-not (Test-Path -LiteralPath $CleanupSource -PathType Leaf)) {
            throw "Cleanup script is missing: $CleanupSource"
        }
        Copy-Item -LiteralPath $CleanupSource -Destination (Join-Path $StageDir $CleanupFile)
    }

    $InstallerOutput = Join-Path $ReleaseDir "bundle\inno"
    $InstallerBuildArgs = @{
        Version = $Version
        SourceRoot = $StageDir
        OutputDir = $InstallerOutput
    }
    & "$Root\core\desktop\installer\build-installer.ps1" @InstallerBuildArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Sunday installer build failed." -ForegroundColor Red
        exit 1
    }
    Write-Host "  Installer -> $InstallerOutput\Sunday_${Version}_x64-setup.exe" -ForegroundColor Green
}

# ------------------------------------------------------------------
# Done
# ------------------------------------------------------------------
Write-Host "`n=== Package complete ===" -ForegroundColor Green
Write-Host ""
Write-Host "Artifacts:"
Write-Host "  Backend:      $Root\core\dist\SundayCore\SundayCore.exe"
Write-Host "  Tauri binary: $Root\core\desktop\src-tauri\target\release\Sunday.exe"
Write-Host "  Installer:    $Root\core\desktop\src-tauri\target\release\bundle\inno\Sunday_${Version}_x64-setup.exe"
Write-Host ""
Write-Host "Dev mode (skip PyInstaller, uses source Python):" -ForegroundColor Yellow
Write-Host "  cd core\desktop && npx tauri dev"
