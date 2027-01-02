# In-app update launched by a portable copy must not upgrade a different,
# registered Sunday. Run only on the clean Windows release runner.
# user:做 1-8，最优秀的标准，最高质量，全力以赴+(Windows 正式包必须通过真实应用内更新与同路径重开验收)
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Installer,
    [Parameter(Mandatory = $true)][string]$PriorInstaller,
    [string]$UiManifest,
    [switch]$ExistingExplorer
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$next=(Resolve-Path -LiteralPath $Installer).Path
$old=(Resolve-Path -LiteralPath $PriorInstaller).Path
if ([IO.Path]::GetFileName($next) -notmatch '^Sunday_(\d+\.\d+\.\d+)_x64-setup\.exe$') { throw 'Invalid new installer filename' }
$nextVersion=$Matches[1]
if ([IO.Path]::GetFileName($old) -notmatch '^Sunday_(\d+\.\d+\.\d+)_x64-setup\.exe$') { throw 'Invalid previous installer filename' }
$oldVersion=$Matches[1]
if (-not $env:RUNNER_TEMP) {throw 'Run this test only on the isolated Windows release runner'}
$root=Join-Path $env:RUNNER_TEMP ("sunday-in-app-target-"+[guid]::NewGuid().ToString('N').Substring(0,8))
$decoy=Join-Path $root 'RegisteredCopy'
$portable=Join-Path $root 'Portable Constant'
$portableDataDir=Join-Path $portable '.lam'
New-Item -ItemType Directory $root,$portableDataDir -Force | Out-Null
if (!$UiManifest) { New-Item -ItemType Directory (Join-Path $portable 'sunday-backend') -Force | Out-Null }
function Assert($condition,[string]$message){
    if (-not $condition) {throw "IN-APP UPGRADE TARGET FAILED: $message"}
    Write-Host "  ok: $message"
}
function Invoke-Setup([string]$file,[string[]]$setupArgs,[string]$label){
    $log=Join-Path $root "$label.log"
    $proc=Start-Process -FilePath $file -ArgumentList ($setupArgs+@('/LOG="'+$log+'"')) -PassThru -WindowStyle Hidden
    if(-not $proc.WaitForExit(300000)){
        Stop-Process -Id $proc.Id -ErrorAction SilentlyContinue
        throw "Installer '$label' timed out: $log"
    }
    if($proc.ExitCode){Get-Content -LiteralPath $log -Tail 12 -ErrorAction SilentlyContinue | Out-Host}
    return [int]$proc.ExitCode
}
$base=@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
$inApp=@('/SILENT','/NORESTART','/AUTORESTART=1')
$offendingReg='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B191096-6A27-42BF-B8E3-98E01D43DBB4}_is1'
$oldHome=$env:LAMTOOLS_HOME
$oldData=$env:LAMTOOLS_CORE_DATA_DIR
function Assert-WebViewFixtureOwner([int]$hostProcessId,[int]$debugPort){
    $until=(Get-Date).AddSeconds(90)
    do {
        $listeners=@(Get-NetTCPConnection -LocalPort $debugPort -State Listen -ErrorAction SilentlyContinue)
        if($listeners.Count){break}
        Start-Sleep -Milliseconds 250
    } while((Get-Date) -lt $until)
    Assert ($listeners.Count -gt 0) 'the fixture WebView is listening'
    foreach($socket in $listeners){
        Assert ($socket.LocalAddress -in @('127.0.0.1','::1')) 'the debugger only listens on loopback'
        $ancestor=[int]$socket.OwningProcess
        $owned=$false
        for($i=0;$i -lt 12 -and $ancestor -gt 0;$i++){
            if($ancestor -eq $hostProcessId){$owned=$true;break}
            $process=Get-CimInstance Win32_Process -Filter "ProcessId=$ancestor" -ErrorAction SilentlyContinue
            if(!$process){break}
            $ancestor=[int]$process.ParentProcessId
        }
        Assert $owned 'debugger belongs to the exact fixture Host process'
    }
}

$feed=$null
$gateFailed=$false
$diagnostics=Join-Path $env:RUNNER_TEMP 'sunday-windows-update-ui-diagnosis'
$uiTrace=Join-Path $diagnostics 'update-ui.log'
$oldEnv=@{}
foreach($key in @('LAMTOOLS_DESKTOP_UPDATE_URL','LAMTOOLS_UPDATE_DIR','LAMTOOLS_CORE_CONFIG_ROOT','WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS')){
    $oldEnv[$key]=[Environment]::GetEnvironmentVariable($key,'Process')
}
if ($UiManifest) {
    Assert ($env:GITHUB_ACTIONS -eq 'true' -and $env:RUNNER_ENVIRONMENT -eq 'github-hosted') 'UI gate requires a disposable GitHub-hosted Windows release runner'
    Assert (!(Test-Path -LiteralPath $offendingReg)) 'no pre-existing Sunday registration on the release runner'
    Assert (!@(Get-Process Sunday -ErrorAction SilentlyContinue).Count) 'no unrelated running Sunday'
}
if ($ExistingExplorer) {
    Assert ([bool]$UiManifest) 'Explorer mode requires the complete normal UI fixture'
    . (Join-Path $PSScriptRoot 'probe-update-explorer-045.ps1')
    $explorerEvidence=Join-Path $env:RUNNER_TEMP 'sunday-explorer-job-evidence.json'
}
try {
    Assert ((Invoke-Setup $old ($base+@('/DIR="'+$decoy+'"')) 'register-decoy') -eq 0) 'previous stable installer registered a different directory'
    $registered=(Get-ItemProperty -LiteralPath $offendingReg -Name InstallLocation).InstallLocation
    Assert ($registered.TrimEnd('\') -ieq $decoy) 'registered install location is the decoy, not the portable launch folder'
    $decoyHost=Join-Path $decoy 'Sunday.exe'
    $decoyCore=Join-Path $decoy 'sunday-backend\sunday-core.exe'
    $hostBefore=(Get-FileHash -LiteralPath $decoyHost).Hash
    $coreBefore=(Get-FileHash -LiteralPath $decoyCore).Hash
    Assert ((Get-Item -LiteralPath $decoyHost).VersionInfo.ProductVersion -eq $oldVersion) 'registered and portable starting binaries are the previous version'
    if ($UiManifest) {
        # The real UI launcher needs the complete installed PyInstaller onedir
        # payload, not just the bootloader used by the installer-target fixture.
        foreach ($item in Get-ChildItem -LiteralPath $decoy -Force) {
            if ($item.Name -match '(?i)^unins\d+\.(exe|dat|msg)$' -or $item.Name -in @('.lam','lam_projects')) {continue}
            Assert (!(($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) 'the registered fixture payload entry is regular'
            Copy-Item -LiteralPath $item.FullName -Destination $portable -Recurse -Force
        }
        $portableCore=Join-Path $portable 'sunday-backend\sunday-core.exe'
        Assert ((Get-FileHash -LiteralPath $portableCore).Hash -eq $coreBefore) 'portable copy has the verified previous native Core'
        Assert (Test-Path -LiteralPath (Join-Path $portable 'sunday-backend\_internal\python314.dll') -PathType Leaf) 'portable copy has the previous Core onedir runtime'
        # Preserve the legacy Constant bootloader naming regression coverage.
        Move-Item -LiteralPath $portableCore -Destination (Join-Path $portable 'sunday-backend\SundayCore.exe')
    } else {
        Copy-Item -LiteralPath $decoyHost -Destination (Join-Path $portable 'Sunday.exe')
        Copy-Item -LiteralPath $decoyCore -Destination (Join-Path $portable 'sunday-backend\SundayCore.exe')
    }
    $marker=Join-Path $portableDataDir 'previous-user-data.txt'
    $content='portable user state marker ' + [guid]::NewGuid().ToString('n')
    Set-Content -LiteralPath $marker -Value $content -Encoding utf8
    if ($UiManifest) {
        $project=Join-Path $portable 'lam_projects'
        New-Item -Path $project -ItemType Directory -Force | Out-Null
        $projectMarker=Join-Path $project 'existing-project.txt'
        Set-Content -LiteralPath $projectMarker -Value $content -Encoding utf8NoBOM
    }

    $env:LAMTOOLS_HOME=Join-Path $root 'not-a-Sunday\.lam'
    $env:LAMTOOLS_CORE_DATA_DIR=$env:LAMTOOLS_HOME
    Assert ((Invoke-Setup $next $inApp 'invalid-launch') -ne 0) 'unverified in-app target is refused, without installing to the registry fallback'
    Assert ((Get-FileHash -LiteralPath $decoyHost).Hash -eq $hostBefore) 'refusal did not modify the different registered program'

    $env:LAMTOOLS_HOME=$portableDataDir
    $env:LAMTOOLS_CORE_DATA_DIR=$portableDataDir
    $newHost=Join-Path $portable 'Sunday.exe'
    $newCore=Join-Path $portable 'sunday-backend\sunday-core.exe'
    $nativeOldPid=0
    $verifiedInstallerHash=(Get-FileHash -LiteralPath $next -Algorithm SHA256).Hash
    if ($UiManifest) {
        $manifest=(Resolve-Path -LiteralPath $UiManifest).Path
        $pin=Get-Content -LiteralPath $manifest -Raw -Encoding utf8 | ConvertFrom-Json
        Assert ($pin.version -eq $nextVersion -and $pin.sha256 -ieq $verifiedInstallerHash -and $pin.size -eq (Get-Item -LiteralPath $next).Length) 'candidate matches the exact staged manifest'
        $fixtureId=[guid]::NewGuid().ToString('n')
        $feedPortFile=Join-Path $root 'feed-port.txt'
        $feedStdout=Join-Path $root 'feed.log'
        $feedStderr=Join-Path $root 'feed-error.log'
        $feed=Start-Process -FilePath python -ArgumentList @(
            ('"'+(Join-Path $PSScriptRoot 'windows-update-ui-feed.py')+'"'),
            '--installer',('"'+$next+'"'),'--manifest',('"'+$manifest+'"'),'--port',('"'+$feedPortFile+'"'),'--fixture-id',$fixtureId
        ) -RedirectStandardOutput $feedStdout -RedirectStandardError $feedStderr -PassThru -WindowStyle Hidden
        $deadline=(Get-Date).AddSeconds(40)
        while (!(Test-Path -LiteralPath $feedPortFile) -and (Get-Date) -lt $deadline -and !$feed.HasExited) {Start-Sleep -Milliseconds 200}
        Assert ((Test-Path -LiteralPath $feedPortFile) -and !$feed.HasExited) 'verified isolated feed is listening'
        $feedPort=[int](Get-Content -LiteralPath $feedPortFile -Raw)
        $env:LAMTOOLS_DESKTOP_UPDATE_URL="http://127.0.0.1:$feedPort/desktop-update.json"
        $env:LAMTOOLS_UPDATE_DIR=Join-Path $root 'verified-download'
        $env:LAMTOOLS_CORE_CONFIG_ROOT=Join-Path $portableDataDir 'core'
        $config=Join-Path $env:LAMTOOLS_CORE_CONFIG_ROOT 'config'
        New-Item -Path $config -ItemType Directory -Force | Out-Null
        # GitHub first is deliberately unreachable for this profile only; the
        # real official-site fallback serves the exact same pre-pinned bytes.
        @{core=@{network=@{proxy="http://127.0.0.1:$feedPort"; no_proxy='localhost,127.0.0.1'; ca_cert=''}}} |
            ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $config 'settings.jsonc') -Encoding utf8NoBOM
        $listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
        try {
            $listener.Start()
            $debugPort=([Net.IPEndPoint]$listener.LocalEndpoint).Port
        } finally { $listener.Stop() }
        $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=$debugPort --remote-debugging-address=127.0.0.1"
        $oldExe=Join-Path $portable 'Sunday.exe'
        if ($ExistingExplorer) {
            $nativeOld=Start-SundayFromExistingExplorer $oldExe $portable $root $explorerEvidence
        } else {
            $nativeOld=Start-Process -FilePath $oldExe -WorkingDirectory $portable -PassThru
        }
        $nativeOldPid=$nativeOld.Id
        Assert-WebViewFixtureOwner $nativeOldPid $debugPort
        if ($ExistingExplorer) { Write-SundayExplorerCoreEvidence $explorerEvidence $nativeOldPid (Join-Path $portable 'sunday-backend\SundayCore.exe') }
        New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
        & node (Join-Path $PSScriptRoot 'windows-update-ui-driver.mjs') $debugPort update $oldVersion $nextVersion $fixtureId | Tee-Object -FilePath $uiTrace | Out-Host
        Assert ($LASTEXITCODE -eq 0) "real $oldVersion update card confirmed the pinned version without a visible error"
        Assert ($nativeOld.WaitForExit(45000)) 'the old application quits itself after hand-off'
        $received=Join-Path (Join-Path $env:LAMTOOLS_UPDATE_DIR $verifiedInstallerHash.ToLowerInvariant()) ([IO.Path]::GetFileName($next))
        Assert ((Test-Path -LiteralPath $received) -and (Get-FileHash -LiteralPath $received -Algorithm SHA256).Hash -eq $verifiedInstallerHash) 'the application downloaded the exact staged installer to an initially empty verified cache'
        Assert (Select-String -LiteralPath $feedStdout -SimpleMatch 'manifest ' -Quiet) 'the real updater used the local manifest'
        Assert (Select-String -LiteralPath $feedStdout -SimpleMatch 'sent ' -Quiet) 'the local feed transferred installer bytes'
        $installLog=Join-Path $env:LAMTOOLS_UPDATE_DIR 'install-last.log'
        $limit=(Get-Date).AddSeconds(300)
        do {
            $running=@(Get-Process Sunday -ErrorAction SilentlyContinue | Where-Object {
                $_.Path -ieq $newHost -and $_.Id -ne $nativeOldPid
            })
            if (!$running.Count) {Start-Sleep -Milliseconds 500}
        } until ($running.Count -or (Get-Date) -gt $limit)
        Assert ($running.Count -eq 1) 'the application-triggered installer reopened exactly one new process at the same path'
    } else {
        Assert ((Invoke-Setup $next $inApp 'normal-in-app') -eq 0) 'direct fixture uses the original in-app installer arguments'
        $installLog=Join-Path $root 'normal-in-app.log'
    }

    Assert ((Get-Item -LiteralPath $newHost).VersionInfo.ProductVersion -eq $nextVersion) 'portable launch directory received the new shell'
    Assert ((Get-Item -LiteralPath $newCore).VersionInfo.ProductVersion -eq $nextVersion) 'portable launch directory received the new Core'
    Assert ((Get-FileHash -LiteralPath $decoyHost).Hash -eq $hostBefore -and (Get-FileHash -LiteralPath $decoyCore).Hash -eq $coreBefore) 'other registered copy files are byte-for-byte unchanged'
    Assert (((Get-Content -LiteralPath $marker -Raw).Trim()) -eq $content) 'portable user data survives'
    Assert (Select-String -LiteralPath $installLog -SimpleMatch "Verified in-app update directory: $portable" -Quiet) 'the log identifies the verified launching install instead of the registry fallback'
    $running=$null
    $limit=(Get-Date).AddSeconds(35)
    while(!$running -and (Get-Date) -lt $limit){
        $running=Get-Process Sunday -ErrorAction SilentlyContinue | Where-Object Path -IEQ $newHost
        if(!$running) {Start-Sleep -Milliseconds 400}
    }
    Assert ([bool]$running) 'the updater reopens the same portable installation'
    $portLog=Join-Path $portableDataDir 'backend.log'
    $ready=$false
    $limit=(Get-Date).AddSeconds(120)
    while(!$ready -and (Get-Date) -lt $limit){
        if(Test-Path -LiteralPath $portLog){
            try {
                $logs=Get-Content -LiteralPath $portLog -Tail 100
                $match=[regex]::Matches(($logs -join [char]10),'Starting Sunday backend on 127\.0\.0\.1:(\d+)')
                if($match.Count){
                    $port=$match[$match.Count-1].Groups[1].Value
                    $ready=(Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/health" -TimeoutSec 2).StatusCode -eq 200
                }
            }catch{}
        }
        if(!$ready){Start-Sleep -Milliseconds 700}
    }
    Assert $ready 'the automatically reopened portable backend is healthy'
    if ($UiManifest) {
        Assert ($running.Id -ne $nativeOldPid) 'the reopened app is not the old process'
        Assert ((Test-Path -LiteralPath $projectMarker) -and ((Get-Content -LiteralPath $projectMarker -Raw).Trim() -ceq $content)) 'portable project data survives'
        $children=@(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($running.Id)" | Where-Object ExecutablePath -IEQ $newCore)
        Assert ($children.Count -eq 1) 'the healthy restarted application is running the Core from its own installation'
        Assert-WebViewFixtureOwner $running.Id $debugPort
        & node (Join-Path $PSScriptRoot 'windows-update-ui-driver.mjs') $debugPort shell $oldVersion $nextVersion $fixtureId
        Assert ($LASTEXITCODE -eq 0) 'the reopened native application has independent left More and right sidebar switches'
        & node (Join-Path $PSScriptRoot 'windows-capture-ui-driver.mjs') $debugPort (Join-Path $env:RUNNER_TEMP 'sunday-0417-capture-proof.json')
        Assert ($LASTEXITCODE -eq 0) 'the updated native capture closes, Markdown card appears and follow-up uses same image and history'
        [ordered]@{
            prior_version=$oldVersion; version=$nextVersion
            installer_sha256=$verifiedInstallerHash.ToLowerInvariant()
            host_sha256=(Get-FileHash -LiteralPath $newHost).Hash.ToLowerInvariant()
            core_sha256=(Get-FileHash -LiteralPath $newCore).Hash.ToLowerInvariant()
            host_path=$running.Path; host_pid=$running.Id; core_pid=$children[0].ProcessId
            initial_pid=$nativeOldPid; registered_files_unchanged=$true
            preserved_portable_marker=$true; preserved_project_marker=$true; reopened_health_ok=$true; user_entry_points_ok=$true
        } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $env:RUNNER_TEMP 'sunday-windows-update-ui-proof.json') -Encoding utf8NoBOM
    }
} catch {
    $gateFailed=$true
    throw
} finally {
    if ($UiManifest -and $gateFailed) {
        # Disposable synthetic test data only. Keep bounded tails before cleanup;
        # the proof remains required in its original, separate success step.
        New-Item -ItemType Directory -Path $diagnostics -Force | Out-Null
        $files=@{
            'feed.log'=(Join-Path $root 'feed.log')
            'feed-error.log'=(Join-Path $root 'feed-error.log')
            'core.log'=(Join-Path $portableDataDir 'backend.log')
            'installer.log'=(Join-Path $root 'verified-download\install-last.log')
            'installer-failure.log'=(Join-Path $root 'verified-download\install-failure.txt')
        }
        foreach($item in $files.GetEnumerator()){
            if(Test-Path -LiteralPath $item.Value){
                $tail=Get-Content -LiteralPath $item.Value -Tail 120 -ErrorAction SilentlyContinue
                $tail | Set-Content -LiteralPath (Join-Path $diagnostics $item.Key) -Encoding utf8NoBOM
                if($item.Key -in @('feed.log','feed-error.log')){$tail | Out-Host}
            }
        }
        $cache=Join-Path $root 'verified-download'
        if(Test-Path -LiteralPath $cache){
            Get-ChildItem -LiteralPath $cache -File -Recurse | Select-Object -First 30 Name,Length |
                ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $diagnostics 'cache-file-sizes.json') -Encoding utf8NoBOM
        }
    }
    if ($feed -and !$feed.HasExited) { Stop-Process -Id $feed.Id -ErrorAction SilentlyContinue }
    foreach($key in $oldEnv.Keys){[Environment]::SetEnvironmentVariable($key,$oldEnv[$key],'Process')}
    $env:LAMTOOLS_HOME=$oldHome
    $env:LAMTOOLS_CORE_DATA_DIR=$oldData
    # These are disposable runner paths owned by this scenario.
    $prefix=$portable.TrimEnd('\')+'\'
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue|Where-Object {$_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)}|ForEach-Object {
        Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
    }
}
