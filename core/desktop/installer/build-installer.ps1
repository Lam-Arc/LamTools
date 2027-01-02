<#
.SYNOPSIS
  Compile the repository-owned Sunday Windows installer with Inno Setup.
.DESCRIPTION
  The source directory must contain Sunday.exe and the matching sunday-backend
  payload. The bootloader is installed as sunday-backend\sunday-core.exe.
  When two candidate names contain different builds, the caller must provide
  the bootloader path and its expected SHA-256. Inputs are never renamed.
  Inno Setup can be supplied explicitly, through INNO_SETUP_ISCC, or installed
  in one of its standard machine/current-user locations.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Version,

    [Parameter(Mandatory = $true)]
    [string]$SourceRoot,

    [Parameter(Mandatory = $true)]
    [string]$OutputDir,

    [string]$IsccPath,
    [string]$IconPath,
    [string]$WebView2BootstrapperPath,
    [string]$BackendPath,
    [string]$ExpectedBackendSha256,
    [switch]$IncludeLibreOffice,
    [switch]$NativeLibraryIndex
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-AbsolutePath {
    param([Parameter(Mandatory = $true)][string]$Path)

    if ([System.IO.Path]::IsPathRooted($Path)) {
        return [System.IO.Path]::GetFullPath($Path)
    }
    return [System.IO.Path]::GetFullPath((Join-Path (Get-Location).Path $Path))
}

function Resolve-IsccPath {
    param([AllowEmptyString()][string]$RequestedPath)

    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($RequestedPath)) {
        $candidates += $RequestedPath
    }
    if (-not [string]::IsNullOrWhiteSpace($env:INNO_SETUP_ISCC)) {
        $candidates += $env:INNO_SETUP_ISCC
    }
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        $candidates += $command.Source
    }
    $programFilesX86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if (-not [string]::IsNullOrWhiteSpace($programFilesX86)) {
        $candidates += (Join-Path $programFilesX86 'Inno Setup 6\ISCC.exe')
    }
    if (-not [string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
    }

    foreach ($candidate in $candidates | Select-Object -Unique) {
        $absolute = Get-AbsolutePath $candidate
        if (Test-Path -LiteralPath $absolute -PathType Leaf) {
            return $absolute
        }
    }
    throw 'Inno Setup 6 compiler (ISCC.exe) was not found. Install Inno Setup 6 or pass -IsccPath.'
}

function Resolve-CscPath {
    # The Restart Manager bridge is compiled here, at build time: doing it at
    # install time (PowerShell Add-Type) needs csc.exe on the user's machine,
    # which locked-down machines block.
    $candidates = @()
    if (-not [string]::IsNullOrWhiteSpace($env:WINDIR)) {
        $candidates += (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe')
        $candidates += (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
    }
    $command = Get-Command csc.exe -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        $candidates += $command.Source
    }
    foreach ($candidate in $candidates | Select-Object -Unique) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    throw 'The .NET Framework C# compiler (csc.exe) was not found. Install .NET Framework 4 or pass a machine that has it.'
}

function Build-InkWizard {
    param([Parameter(Mandatory = $true)][string]$Destination)
    # Inno 6's engine loads x86 helper DLLs even when installing the x64 product.
    # vcvars32 is a build dependency only. /MT avoids an end-user VC redistributable.
    $roots = @()
    $pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if ($pf86) {
        $vswhere = Join-Path $pf86 'Microsoft Visual Studio\Installer\vswhere.exe'
        if (Test-Path -LiteralPath $vswhere -PathType Leaf) {
            $roots += @(& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath)
        }
    }
    if ($env:VSINSTALLDIR) { $roots += $env:VSINSTALLDIR }
    $vcvars = $null
    foreach ($vs in $roots) {
        if ($vs) {
            $candidate = Join-Path $vs 'VC\Auxiliary\Build\vcvars32.bat'
            if (Test-Path -LiteralPath $candidate -PathType Leaf) { $vcvars = $candidate; break }
        }
    }
    if (-not $vcvars) { throw 'Building the Sunday setup UI needs the Visual Studio C++ x86/x64 build tools and Windows SDK on the packaging machine.' }
    $compile = Join-Path $PSScriptRoot 'ink-ui\build.cmd'
    # Emit compiler messages as console diagnostics, not as the return value.
    & $compile $vcvars $Destination | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Compiling the native setup UI failed with exit code $LASTEXITCODE." }
    $binary = Join-Path $Destination 'SundayInkUi.dll'
    if (-not (Test-Path -LiteralPath $binary -PathType Leaf)) { throw 'The native setup UI build did not produce SundayInkUi.dll.' }
    return $binary
}

function Test-PeFile {
    param([Parameter(Mandatory = $true)][string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        return $false
    }
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        return ($stream.Length -gt 100KB) -and ($stream.ReadByte() -eq 0x4D) -and ($stream.ReadByte() -eq 0x5A)
    } finally {
        $stream.Dispose()
    }
}

function Get-VerifiedVoidtoolsFile {
    param([string]$CacheDirectory, [string]$Name, [string]$Sha256)
    $path = Join-Path $CacheDirectory $Name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or
        (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $Sha256) {
        Invoke-WebRequest -Uri "https://www.voidtools.com/$Name" -OutFile $path -TimeoutSec 60
    }
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $Sha256) {
        throw "The SHA-256 of $Name does not match the pinned voidtools release."
    }
    return $path
}

function Add-EverythingPayload {
    param([string]$CacheDirectory, [string]$BackendDirectory)
    # user:“随包分发”+(本地和 CI 都随 Windows 安装器附上已验证的官方离线安装程序、ES 和许可证)。
    $setup = Get-VerifiedVoidtoolsFile $CacheDirectory 'Everything-1.4.1.1032.x64-Setup.exe' 'C42EFAD041D4C0BB4D4AC97AE7CBE89F153EC1FE078772392E749C7F5D5282D3'
    $esZip = Get-VerifiedVoidtoolsFile $CacheDirectory 'ES-1.1.0.26.zip' '978BB07DD5EA1868C716EE17B2F36BD4CBB1E2A4C2E1C439163558506492D873'
    $license = Get-VerifiedVoidtoolsFile $CacheDirectory 'License.txt' 'C13D19ADCBFD5D07E9512DE9DF99956A3423399ED1FADC5FD33186697AD8DF2F'
    $destination = Join-Path $BackendDirectory 'everything'
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    Copy-Item -LiteralPath $setup -Destination (Join-Path $destination 'Everything-Setup.exe') -Force
    Copy-Item -LiteralPath $license -Destination (Join-Path $destination 'Everything-LICENSE.txt') -Force

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [System.IO.Compression.ZipFile]::OpenRead($esZip)
    try {
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($archive.GetEntry('es.exe'), (Join-Path $destination 'es.exe'), $true)
        $reader = [System.IO.StreamReader]::new($archive.GetEntry('cli.c').Open())
        try {
            $sourceHeader = ($reader.ReadToEnd() -split '// Everything command line interface via IPC\.', 2)[0]
            $esLicense = ($sourceHeader -replace '(?m)^// ?', '').Trim()
            if ($esLicense -notmatch 'Copyright.*David Carpenter') { throw 'Missing ES license header.' }
            Set-Content -LiteralPath (Join-Path $destination 'ES-LICENSE.txt') -Value $esLicense -Encoding UTF8
        } finally { $reader.Dispose() }
    } finally { $archive.Dispose() }
}

if ($Version -notmatch '^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$') {
    throw "Invalid version '$Version'. Expected a semantic version such as 0.3.2."
}

$source = Get-AbsolutePath $SourceRoot
$output = Get-AbsolutePath $OutputDir
$scriptPath = Join-Path $PSScriptRoot 'Sunday.iss'
$repoRoot = Get-AbsolutePath (Join-Path $PSScriptRoot '..\..\..')
$icon = if ([string]::IsNullOrWhiteSpace($IconPath)) {
    Join-Path $repoRoot 'core\desktop\src-tauri\icons\icon.ico'
} else {
    Get-AbsolutePath $IconPath
}

$backendDir = Join-Path $source 'sunday-backend'
$backendNames = @('SundayCore.exe', 'LamCore.exe', 'sunday-core.exe')
$backendCandidates = @(
    foreach ($name in $backendNames) {
        $path = Join-Path $backendDir $name
        if (Test-Path -LiteralPath $path -PathType Leaf) {
            $item = Get-Item -LiteralPath $path
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Installer backend candidates must be ordinary staged files: $path"
            }
            [PSCustomObject]@{ Path = $path; SHA256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash }
        }
    }
)
if ($backendCandidates.Count -eq 0) { throw "Installer payload is missing the Sunday backend executable in $backendDir" }
if (-not [string]::IsNullOrWhiteSpace($ExpectedBackendSha256) -and $ExpectedBackendSha256 -notmatch '^[0-9a-fA-F]{64}$') {
    throw 'ExpectedBackendSha256 must be a SHA-256 hex digest.'
}
$backendGroupCount = @($backendCandidates | Group-Object -Property SHA256).Count
if (-not [string]::IsNullOrWhiteSpace($BackendPath)) {
    if ([string]::IsNullOrWhiteSpace($ExpectedBackendSha256)) { throw 'BackendPath requires its build SHA-256.' }
    $requestedBackend = Get-AbsolutePath $BackendPath
    $chosenBackend = @($backendCandidates | Where-Object { $_.Path -eq $requestedBackend })
    if ($chosenBackend.Count -ne 1) { throw 'BackendPath must name one ordinary bootloader under SourceRoot\sunday-backend.' }
    $chosenBackend = $chosenBackend[0]
} else {
    if ($backendGroupCount -ne 1) {
        throw ('Staged backends do not match; use a clean stage or specify the build output and hash. ' + (
            @($backendCandidates | ForEach-Object { "$($_.Path) $($_.SHA256)" }) -join '; '
        ))
    }
    $chosenBackend = $backendCandidates[0]
}
if ($ExpectedBackendSha256 -and $chosenBackend.SHA256 -ne $ExpectedBackendSha256) {
    throw 'The selected backend does not match the supplied build SHA-256.'
}

$requiredFiles = @(
    (Join-Path $source 'Sunday.exe'),
    # user:“sunday-p2p.exe 纳入正式构建与安装”+(远程连接靠它；宁可打包失败，
    # 也不要发出一个“远程连接默默不可用”的安装包)。
    (Join-Path $source 'sunday-p2p.exe'),
    $icon,
    $scriptPath
)
foreach ($requiredFile in $requiredFiles) {
    if (-not (Test-Path -LiteralPath $requiredFile -PathType Leaf)) {
        throw "Required installer input is missing: $requiredFile"
    }
}

# Bind the known native payload to the Broker's compile-time SHA-256 manifest.
# No profile, login key, provider approval, or other machine state is staged.
$nativeRuntimeSpecs = @(
    @{ Path = 'crossdesk-runtime\sunday_crossdesk_host.dll'; Name = 'sunday_crossdesk_host.dll' },
    @{ Path = 'crossdesk-runtime\slint_cpp.dll'; Name = 'slint_cpp.dll' },
    @{ Path = 'wgc_plugin.dll'; Name = '@wgc_plugin.dll' }
)
$nativeRuntimeDir = Join-Path $source 'crossdesk-runtime'
$brokerPath = Join-Path $source 'sunday-p2p.exe'
$brokerImage = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($brokerPath))
$manifestMatcher = 'sunday_crossdesk_host\.dll:[0-9]+:[a-fA-F0-9]{64};slint_cpp\.dll:[0-9]+:[a-fA-F0-9]{64};@wgc_plugin\.dll:[0-9]+:[a-fA-F0-9]{64}'
$stockCrossDeskRuntime = [regex]::IsMatch($brokerImage, $manifestMatcher)
$nativeFilesSeen = @($nativeRuntimeSpecs | Where-Object { Test-Path -LiteralPath (Join-Path $source $_.Path) }).Count
if (-not $stockCrossDeskRuntime -and $nativeFilesSeen -gt 0) {
    throw 'CrossDesk native files require their matching pinned Broker.'
}
if ($stockCrossDeskRuntime) {
    if (-not (Test-Path -LiteralPath $nativeRuntimeDir -PathType Container) -or
        ((Get-Item -LiteralPath $nativeRuntimeDir).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Expected a regular CrossDesk runtime directory, not a link or missing directory.'
    }
    $parts = @(
        foreach ($entry in $nativeRuntimeSpecs) {
            $path = Join-Path $source $entry.Path
            if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
                throw "CrossDesk native file is missing from the stage: $($entry.Path)"
            }
            $item = Get-Item -LiteralPath $path
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "CrossDesk native file is a link: $($entry.Path)"
            }
            $sha = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
            ('{0}:{1}:{2}' -f $entry.Name, $item.Length, $sha)
        }
    )
    if ($brokerImage.IndexOf(($parts -join ';'), [StringComparison]::OrdinalIgnoreCase) -lt 0) {
        throw 'The staged CrossDesk runtime does not match the Broker manifest.'
    }
}

# A hosted deployment policy is an externally approved release input, never
# synthesized by this installer. Bind its bytes to the matching shell before
# staging. Local/unconfigured builds do not receive a provider approval file.
$policyPath = Join-Path $source 'crossdesk-official-deployment.json'
$packagedOfficialPolicy = $false
if (Test-Path -LiteralPath $policyPath) {
    if (-not $stockCrossDeskRuntime) { throw 'An official policy needs its matching native runtime.' }
    $policyItem = Get-Item -LiteralPath $policyPath
    if ($policyItem.PSIsContainer -or ($policyItem.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $policyItem.Length -gt 8192) { throw 'Invalid official CrossDesk release policy.' }
    $contents = Get-Content -LiteralPath $policyPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if (@($contents.PSObject.Properties.Name).Count -ne 2 -or $contents.mode -cne 'official-crossdesk' -or
        $contents.officialUseApproved -isnot [bool] -or -not $contents.officialUseApproved) {
        throw 'Official CrossDesk release policy is unapproved or has unexpected fields.'
    }
    $digest = (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $shell = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes((Join-Path $source 'Sunday.exe')))
    if ($shell.IndexOf($digest, [StringComparison]::OrdinalIgnoreCase) -lt 0) {
        throw 'The official CrossDesk release policy was not pinned into this shell build.'
    }
    $packagedOfficialPolicy = $true
}

# Inno performs the deployed rename. The source staging directory and
# its candidates remain intact; only a verified private copy is embedded.

$compiler = Resolve-IsccPath $IsccPath
New-Item -ItemType Directory -Path $output -Force | Out-Null
$cacheDir = Join-Path (Split-Path -Parent $source) 'cache'
New-Item -ItemType Directory -Path $cacheDir -Force | Out-Null
if ($NativeLibraryIndex) {
    if ([string]::IsNullOrWhiteSpace($ExpectedBackendSha256)) {
        throw 'NativeLibraryIndex requires the SHA-256 of the matching candidate Core.'
    }
    Write-Host 'Native Library candidate: omitting the third-party Everything payload.'
} else {
    Add-EverythingPayload $cacheDir $backendDir
}

if ([string]::IsNullOrWhiteSpace($WebView2BootstrapperPath)) {
    $webView2 = Join-Path $cacheDir 'MicrosoftEdgeWebview2Setup.exe'
    if (-not (Test-PeFile $webView2)) {
        Write-Host 'Downloading the Microsoft Edge WebView2 evergreen bootstrapper...'
        Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $webView2
    }
} else {
    $webView2 = Get-AbsolutePath $WebView2BootstrapperPath
}
if (-not (Test-PeFile $webView2)) {
    throw "WebView2 bootstrapper is missing or invalid: $webView2"
}

# The setup asks the Windows Restart Manager which programs use the files it is
# about to replace; this assembly is that question, compiled once here.
$buildId = [guid]::NewGuid().ToString('N')
$buildOutput = Join-Path $output ("installer-run-" + $buildId)
$supportDir = Join-Path $buildOutput 'support'
New-Item -ItemType Directory -Path $supportDir -Force | Out-Null
$verifiedBackend = Join-Path $supportDir 'sunday-core.exe'
Copy-Item -LiteralPath $chosenBackend.Path -Destination $verifiedBackend
if ((Get-FileHash -LiteralPath $verifiedBackend -Algorithm SHA256).Hash -ne $chosenBackend.SHA256) {
    throw 'The backend changed while staging the installer.'
}
$inkWizardDll = Build-InkWizard -Destination $supportDir
$restartManagerSource = Join-Path $PSScriptRoot 'SundayRestartManager.cs'
$restartManagerDll = Join-Path $supportDir 'SundayRestartManager.dll'
$csc = Resolve-CscPath
Write-Host "Compiling the Restart Manager bridge with $csc"
& $csc /nologo /target:library /optimize+ "/out:$restartManagerDll" $restartManagerSource
if ($LASTEXITCODE -ne 0) {
    throw "Compiling SundayRestartManager.dll failed with exit code $LASTEXITCODE."
}
if (-not (Test-Path -LiteralPath $restartManagerDll -PathType Leaf)) {
    throw "The Restart Manager bridge was not produced: $restartManagerDll"
}

# Inno's VersionInfoVersion must be numeric, so beta/rc spellings keep their
# display form in AppVersion while the file version drops the suffix.
$VersionInfoVersion = ($Version -replace '[^0-9.].*$', '').TrimEnd('.')
if ([string]::IsNullOrWhiteSpace($VersionInfoVersion)) {
    throw "Cannot derive a numeric file version from '$Version'."
}

$arguments = @(
    "/DAppVersion=$Version",
    "/DVersionInfoVersion=$VersionInfoVersion",
    "/DSourceDir=$source",
    "/DOutputDir=$buildOutput",
    "/DBackendExecutable=$verifiedBackend",
    "/DAppIcon=$icon",
    "/DWebView2Bootstrapper=$webView2",
    "/DRestartManagerDll=$restartManagerDll",
    "/DInkWizardDll=$inkWizardDll",
    $scriptPath
)

if ($IncludeLibreOffice) {
    # user:“可不可以随包分发libreOffice提供Office类能力？”+(离线安装包附原版 MSI，普通包保持原体积)。
    $officeName = 'LibreOffice_26.8.0.3_Win_x86-64.msi'
    $officeMsi = Join-Path $cacheDir $officeName
    $officeHash = '4AA6C6E1895F4055104EFFCB556BD3362D20C6AD707C149543304F395EF9DB95'
    if (-not (Test-Path -LiteralPath $officeMsi -PathType Leaf) -or
        (Get-FileHash -LiteralPath $officeMsi -Algorithm SHA256).Hash -ne $officeHash) {
        Invoke-WebRequest -Uri "https://downloadarchive.documentfoundation.org/libreoffice/old/26.8.0.3/win/x86_64/$officeName" -OutFile $officeMsi -TimeoutSec 240
    }
    if ((Get-FileHash -LiteralPath $officeMsi -Algorithm SHA256).Hash -ne $officeHash) {
        throw 'LibreOffice MSI checksum does not match the official archive.'
    }
    $officeNotice = Join-Path $supportDir 'LibreOffice-NOTICE.txt'
    @'
LibreOffice 26.8.0.3 is provided as the unmodified installer from The Document Foundation.
License and third-party notices: https://www.libreoffice.org/licenses/
Complete corresponding source: https://downloadarchive.documentfoundation.org/libreoffice/old/26.8.0.3/src/
The LibreOffice installation also includes its full license and notices.
'@ | Set-Content -LiteralPath $officeNotice -Encoding UTF8
    $arguments = @("/DLibreOfficeMsi=$officeMsi", "/DLibreOfficeNotice=$officeNotice") + $arguments
}

if ($NativeLibraryIndex) {
    $nativeLibraryMarker = Join-Path $supportDir 'native-library-index.enabled'
    '1' | Set-Content -LiteralPath $nativeLibraryMarker -Encoding ASCII
    $arguments += "/DNativeLibraryIndexMarker=$nativeLibraryMarker"
}

if ($stockCrossDeskRuntime) { $arguments += "/DStockCrossDeskRuntime=1" }
if ($packagedOfficialPolicy) { $arguments += "/DStockCrossDeskOfficialPolicy=1" }

# ISCC's recursive file reader still has a MAX_PATH boundary even when
# PowerShell can enumerate long paths. Use a private, short junction for
# compilation only; the original verified stage and deployed paths are unchanged.
$compilerSourceAlias = $null
try {
    $longestInput = (Get-ChildItem -LiteralPath $source -File -Recurse -Force |
        ForEach-Object { $_.FullName.Length } | Measure-Object -Maximum).Maximum
    if ($longestInput -ge 260) {
        $tempRoot = [IO.Path]::GetTempPath()
        $aliasPath = Join-Path $tempRoot ('sd-' + [guid]::NewGuid().ToString('N').Substring(0, 12))
        if (Test-Path -LiteralPath $aliasPath) { throw 'Installer source alias unexpectedly exists.' }
        $aliasMax = $longestInput - $source.TrimEnd('').Length + $aliasPath.Length
        if ($aliasMax -ge 260) { throw "Installer input remains too long through temporary alias ($aliasMax characters)." }
        New-Item -ItemType Junction -Path $aliasPath -Target $source -ErrorAction Stop | Out-Null
        $compilerSourceAlias = $aliasPath
        $arguments = @($arguments | ForEach-Object {
            if ($_ -ceq "/DSourceDir=$source") { "/DSourceDir=$compilerSourceAlias" } else { $_ }
        })
        Write-Host "Using short private installer source alias ($longestInput -> $aliasMax characters)."
    }
    Write-Host "Compiling Sunday installer with $compiler"
    & $compiler @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup compiler failed with exit code $LASTEXITCODE."
    }
} finally {
    if ($compilerSourceAlias -and (Test-Path -LiteralPath $compilerSourceAlias)) {
        $aliasItem = Get-Item -LiteralPath $compilerSourceAlias
        if ($aliasItem.LinkType -ne 'Junction' -or
            ([IO.Path]::GetFullPath([string]$aliasItem.Target).TrimEnd('') -ne $source.TrimEnd(''))) {
            throw 'Installer source alias identity changed; refusing cleanup.'
        }
        [IO.Directory]::Delete($compilerSourceAlias)
    }
}

$installerName = "Sunday_${Version}_x64-setup.exe"
$builtInstaller = Join-Path $buildOutput $installerName
if (-not (Test-Path -LiteralPath $builtInstaller -PathType Leaf)) {
    throw "Inno Setup completed without this build's installer: $builtInstaller"
}
$installerPath = Join-Path $output $installerName
if ([IO.File]::Exists($installerPath)) {
    [IO.File]::Replace($builtInstaller, $installerPath, $null)
} else {
    [IO.File]::Move($builtInstaller, $installerPath)
}

[PSCustomObject]@{
    status = 'ok'
    version = $Version
    library_engine = $(if ($NativeLibraryIndex) { 'native' } else { 'everything' })
    version_info = $VersionInfoVersion
    compiler = $compiler
    source_root = $source
    build_id = $buildId
    backend_path = $chosenBackend.Path
    backend_sha256 = $chosenBackend.SHA256
    output_path = $installerPath
    output_sha256 = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).Hash
    restart_manager_dll = $restartManagerDll
    ink_wizard_dll = $inkWizardDll
    ink_wizard_sha256 = (Get-FileHash -LiteralPath $inkWizardDll -Algorithm SHA256).Hash
    size_bytes = (Get-Item -LiteralPath $installerPath).Length
} | ConvertTo-Json -Depth 2
