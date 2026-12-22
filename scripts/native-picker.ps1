param([Parameter(Mandatory=$true)][string]$Installer)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') { throw 'Run only on a disposable GitHub-hosted Windows runner' }
$sha='12d37f830ae0ead78d422f27485d359e36cced1ba206650063a44de4741ff35e'
$installer=(Resolve-Path -LiteralPath $Installer).ProviderPath
if ((Get-Item -LiteralPath $installer).Length -ne 211584279 -or (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash -ine $sha) { throw 'Frozen installer mismatch' }
if (Get-Process Sunday -ErrorAction SilentlyContinue) { throw 'Unrelated Sunday already running' }
if(Test-Path -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B191096-6A27-42BF-B8E3-98E01D43DBB4}_is1') { throw 'Unexpected existing Sunday registration in disposable runner' }
$root=Join-Path $env:RUNNER_TEMP 'sunday-native-voice-045'
$proof=Join-Path $root 'evidence'
$private=Join-Path $root 'isolated-data'
$destination=Join-Path $root 'installed'
New-Item -ItemType Directory -Path $proof,$private -Force | Out-Null
. (Join-Path $PSScriptRoot 'probe-update-explorer-045.ps1')
$explorerProof=Join-Path $proof 'explorer-proof.json'
$null=Resolve-SundayExistingExplorer $explorerProof
$log=Join-Path $proof 'installer.log'
$setupArgs=@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
$setupArgs+=@('/DIR="'+$destination+'"')
$setupArgs+=@('/LOG="'+$log+'"')
$install=Start-Process -FilePath $installer -ArgumentList $setupArgs -WindowStyle Hidden -PassThru
if (!$install.WaitForExit(200000)) {throw 'Installer timed out'}
if ($install.ExitCode -ne 0) {
    Get-Content -LiteralPath $log -Tail 18 -ErrorAction SilentlyContinue | Out-Host
    throw "Frozen installer exit $($install.ExitCode)"
}
$exe=Join-Path $destination 'Sunday.exe'
$backendCandidates=@('SundayCore.exe','sunday-core.exe') | ForEach-Object { Join-Path $destination ('sunday-backend\'+$_) } | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf }
if ($backendCandidates.Count -ne 1 -or !(Test-Path -LiteralPath $exe -PathType Leaf)) { throw 'Expected installed Host/Core missing or ambiguous' }
$core=@($backendCandidates)[0]
$env:LAMTOOLS_HOME=$private
$env:LAMTOOLS_CORE_DATA_DIR=$private
$env:LAMTOOLS_CORE_CONFIG_ROOT=Join-Path $private 'core'
$socket=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
try { $socket.Start(); $port=$socket.LocalEndpoint.Port } finally { $socket.Stop() }
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=$port --remote-debugging-address=127.0.0.1"
$native=Start-SundayFromExistingExplorer $exe $destination $root $explorerProof
$handback=Join-Path $proof 'sunday-native-voice-import-proof.json'
try {
    $until=(Get-Date).AddSeconds(50)
    do {
        $listeners=@(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        if(!$listeners.Count){Start-Sleep -Milliseconds 310}
    } while (!$listeners.Count -and (Get-Date) -lt $until)
    if(!$listeners.Count){throw 'Fixture WebView did not start'}
    foreach($l in $listeners){
        if($l.LocalAddress -notin @('localhost','127.0.0.1','::1')){throw 'Non-loopback WebView debugger'}
        $ancestor=[int]$l.OwningProcess
        $owned=$false
        for($i=0;$i -lt 12 -and $ancestor -gt 0;$i++){
            if($ancestor -eq $native.Id){$owned=$true;break}
            $process=Get-CimInstance Win32_Process -Filter "ProcessId=$ancestor" -ErrorAction SilentlyContinue
            if(!$process){break}
            $ancestor=[int]$process.ParentProcessId
        }
        if(!$owned){throw 'Debugger is not from the exact installed test Host'}
    }
    $coreDeadline=(Get-Date).AddSeconds(25)
    do {
        $coreChild=Get-CimInstance Win32_Process -Filter "ParentProcessId=$($native.Id)" | Where-Object ExecutablePath -IEQ $core
        if(!$coreChild){Start-Sleep -Milliseconds 300}
    } while (!$coreChild -and (Get-Date) -lt $coreDeadline)
    Write-SundayExplorerCoreEvidence $explorerProof $native.Id $core
    python (Join-Path $PSScriptRoot 'native-picker.py') --port $port --host $native.Id --root $root --data $private --out $handback
    if ($LASTEXITCODE -ne 0) { throw 'Actual native picker gate failed' }
    $r=Get-Content -LiteralPath $handback -Raw | ConvertFrom-Json -AsHashtable
    $r.installer_size=(Get-Item -LiteralPath $installer).Length
    $r.host_sha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    $r.core_sha256=(Get-FileHash -LiteralPath $core -Algorithm SHA256).Hash.ToLowerInvariant()
    $r.explorer_parent_proved=(Get-Content -LiteralPath $explorerProof -Raw | ConvertFrom-Json).explorer_parent_proved
    $r | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $handback -Encoding utf8NoBOM
    Get-Content -LiteralPath $handback | Out-Host
} finally {
    # Hosted runner only, exact test Host; no interactive processes outside this fixture.
    if (!$native.HasExited) { $native.CloseMainWindow() | Out-Null }
}
