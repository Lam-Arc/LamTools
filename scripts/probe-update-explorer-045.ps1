# Test harness only. An already-running Explorer starts the previous signed-in user's application.
# No Job flags, registry keys, permissions or installer checks are changed.
[CmdletBinding()]
param([switch]$ProbeOnly,[string]$EvidencePath)
function Initialize-SundayExplorerProbe {
    if ('SundayQaExplorerProcess' -as [type]) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SundayQaExplorerProcess {
    [DllImport("user32.dll")] public static extern IntPtr GetShellWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("kernel32.dll", SetLastError = true)] static extern IntPtr OpenProcess(uint access, bool inherit, uint id);
    [DllImport("kernel32.dll", SetLastError = true)] static extern bool IsProcessInJob(IntPtr p, IntPtr job, out bool result);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    public static string Job(uint id) {
        IntPtr h = OpenProcess(0x1000, false, id);
        if (h == IntPtr.Zero) return "unknown-open-" + Marshal.GetLastWin32Error();
        try {
            if (!IsProcessInJob(h, IntPtr.Zero, out bool result)) return "unknown-query-" + Marshal.GetLastWin32Error();
            return result ? "inside" : "outside";
        } finally { CloseHandle(h); }
    }
}
'@
}
function Resolve-SundayExistingExplorer([string]$EvidencePath) {
    Initialize-SundayExplorerProbe
    $shellWindow=[SundayQaExplorerProcess]::GetShellWindow()
    $runner=(Get-Process -Id $PID)
    $record=[ordered]@{
        captured_utc=[DateTime]::UtcNow.ToString('o'); runner_pid=$PID; runner_session=$runner.SessionId
        runner_job=[SundayQaExplorerProcess]::Job($PID)
        shell_window=$shellWindow.ToInt64(); shell_pid=$null; shell_path=$null
        shell_session=$null; shell_job=$null; dispatcher_owner_pid=$null
        dispatch_source=$null; reason='no_existing_shell_window'; ready=$false
    }
    $dispatch=$null
    try {
        if ($shellWindow -ne [IntPtr]::Zero) {
            [uint32]$owner=0
            $null=[SundayQaExplorerProcess]::GetWindowThreadProcessId($shellWindow,[ref]$owner)
            $shellProcess=Get-Process -Id $owner -ErrorAction Stop
            $record.shell_pid=$owner
            $record.shell_path=$shellProcess.Path
            $record.shell_session=$shellProcess.SessionId
            $record.shell_job=[SundayQaExplorerProcess]::Job($owner)
            if ($shellProcess.Path -ine (Join-Path $env:WINDIR 'explorer.exe') -or $shellProcess.SessionId -ne $runner.SessionId) {
                $record.reason='existing_shell_is_not_explorer_in_runner_session'
            } else {
                $shell=New-Object -ComObject Shell.Application
                $windows=$shell.Windows()
                $place=$null; $empty=$null; [int]$desktopWindow=0
                try {
                    $window=$windows.FindWindowSW([ref]$place,[ref]$empty,8,[ref]$desktopWindow,1)
                    if ($null -ne $window -and $null -ne $window.Document) {
                        $dispatch=$window.Document.Application
                        if ($null -ne $dispatch) {
                            [uint32]$dispatcher=0
                            $null=[SundayQaExplorerProcess]::GetWindowThreadProcessId([IntPtr]$desktopWindow,[ref]$dispatcher)
                            if ($dispatcher -eq $owner) {
                                $record.dispatcher_owner_pid=$dispatcher
                                $record.dispatch_source='existing_desktop_shell'
                            } else { $dispatch=$null }
                        }
                    }
                } catch { $dispatch=$null }
                if ($null -eq $dispatch) {
                    foreach ($window in @($windows)) {
                        if ($null -eq $window -or $window.FullName -ine $shellProcess.Path -or !$window.HWND) { continue }
                        [uint32]$dispatcher=0
                        $null=[SundayQaExplorerProcess]::GetWindowThreadProcessId([IntPtr]$window.HWND,[ref]$dispatcher)
                        if ($dispatcher -ne $owner -or $null -eq $window.Document) { continue }
                        $dispatch=$window.Document.Application
                        if ($null -ne $dispatch) {
                            $record.dispatcher_owner_pid=$dispatcher
                            $record.dispatch_source='existing_explorer_folder_window'
                            break
                        }
                    }
                }
                $record.ready=($null -ne $dispatch)
                $record.reason=if ($record.ready) {'ready'} else {'existing_explorer_has_no_verified_dispatcher'}
            }
        }
    } catch {
        $record.reason='explorer_probe_failed'
        $record.exception=$_.Exception.GetType().FullName + ': ' + $_.Exception.Message
    }
    $record | ConvertTo-Json | Set-Content -LiteralPath $EvidencePath -Encoding utf8NoBOM
    if (!$record.ready) { throw "No normal Explorer launch in this runner: $($record.reason)" }
    [pscustomobject]@{Shell=$dispatch; PID=[int]$record.dispatcher_owner_pid}
}
function Start-SundayFromExistingExplorer([string]$Executable,[string]$PortableRoot,[string]$FixtureRoot,[string]$EvidencePath) {
    $explorer=Resolve-SundayExistingExplorer $EvidencePath
    $launcher=Join-Path $FixtureRoot 'explorer-qa-launch.ps1'
    $config=Join-Path $FixtureRoot 'explorer-qa-launch.json'
    $result=Join-Path $FixtureRoot 'explorer-qa-started.json'
    $launchEnvironment=[ordered]@{}
    foreach ($key in @('LAMTOOLS_HOME','LAMTOOLS_CORE_DATA_DIR','LAMTOOLS_CORE_CONFIG_ROOT','LAMTOOLS_DESKTOP_UPDATE_URL','LAMTOOLS_UPDATE_DIR','WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS')) {
        $launchEnvironment[$key]=[Environment]::GetEnvironmentVariable($key,'Process')
    }
    [ordered]@{exe=$Executable; cwd=$PortableRoot; receipt=$result; fixture_env=$launchEnvironment} |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $config -Encoding utf8NoBOM
    @'
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Spec)
$ErrorActionPreference='Stop'
$f=Get-Content -LiteralPath $Spec -Raw -Encoding utf8 | ConvertFrom-Json
foreach ($entry in $f.fixture_env.PSObject.Properties) {
    [Environment]::SetEnvironmentVariable($entry.Name, $entry.Value, 'Process')
}
$wrapper=Get-CimInstance Win32_Process -Filter "ProcessId=$PID"
$hostProcess=Start-Process -FilePath $f.exe -WorkingDirectory $f.cwd -PassThru
$receiptTemp=$f.receipt+'.tmp'
[ordered]@{launcher_pid=$PID; launcher_parent_pid=[int]$wrapper.ParentProcessId; host_pid=$hostProcess.Id; launched_utc=[DateTime]::UtcNow.ToString('o')} |
    ConvertTo-Json | Set-Content -LiteralPath $receiptTemp -Encoding utf8NoBOM
Move-Item -LiteralPath $receiptTemp -Destination $f.receipt
'@ | Set-Content -LiteralPath $launcher -Encoding utf8NoBOM
    $hostShell=Join-Path $PSHOME 'pwsh.exe'
    $launchArgs='-NoProfile -NonInteractive -File "'+$launcher+'" -Spec "'+$config+'"'
    $null=$explorer.Shell.ShellExecute($hostShell,$launchArgs,$FixtureRoot,'open',0)
    $deadline=[DateTime]::UtcNow.AddSeconds(25)
    while (!(Test-Path -LiteralPath $result -PathType Leaf) -and [DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 200 }
    if (!(Test-Path -LiteralPath $result -PathType Leaf)) { throw 'The existing Explorer did not report a native host launch' }
    $receipt=Get-Content -LiteralPath $result -Raw -Encoding utf8 | ConvertFrom-Json
    $native=Get-Process -Id $receipt.host_pid -ErrorAction Stop
    $process=Get-CimInstance Win32_Process -Filter "ProcessId=$($native.Id)" -ErrorAction Stop
    $proof=Get-Content -LiteralPath $EvidencePath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $proof.launcher_pid=$receipt.launcher_pid; $proof.launcher_parent_pid=$receipt.launcher_parent_pid
    $proof.host_pid=$native.Id; $proof.host_parent_pid=[int]$process.ParentProcessId; $proof.host_path=$native.Path
    $proof.host_job=[SundayQaExplorerProcess]::Job($native.Id); $proof.launched_utc=$receipt.launched_utc
    $proof.explorer_parent_proved=($receipt.launcher_parent_pid -eq $explorer.PID -and [int]$process.ParentProcessId -eq $receipt.launcher_pid -and $native.Path -ieq $Executable)
    $proof | ConvertTo-Json | Set-Content -LiteralPath $EvidencePath -Encoding utf8NoBOM
    if (!$proof.explorer_parent_proved) { throw 'Windows did not establish the exact Explorer → launcher → installed previous Host chain' }
    return $native
}
function Write-SundayExplorerCoreEvidence([string]$EvidencePath,[int]$HostId,[string]$CorePath) {
    $watch=[Diagnostics.Stopwatch]::StartNew()
    do {
        if (!(Get-Process -Id $HostId -ErrorAction SilentlyContinue)) {
            throw 'Previous packaged Host exited before it started its own Core.'
        }
        $children=@(Get-CimInstance Win32_Process -Filter "ParentProcessId=$HostId" -ErrorAction Stop)
        $core=@($children | Where-Object ExecutablePath -IEQ $CorePath)
        if ($core.Count -gt 1) { throw 'Previous packaged Host started more than one matching Core.' }
        if ($core.Count -eq 1) { break }
        Start-Sleep -Milliseconds 350
    } while ($watch.Elapsed.TotalSeconds -lt 90)
    if ($core.Count -ne 1) {
        $names=($children | ForEach-Object {$_.Name}) -join ', '
        throw "Previous packaged Host did not start its exact Core within 90 seconds. Direct children: $names"
    }
    $proof=Get-Content -LiteralPath $EvidencePath -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable
    $proof.initial_core_pid=$core[0].ProcessId
    $proof.initial_core_probe_elapsed_ms=[int]$watch.Elapsed.TotalMilliseconds
    $proof.initial_core_job=[SundayQaExplorerProcess]::Job($core[0].ProcessId)
    $proof | ConvertTo-Json | Set-Content -LiteralPath $EvidencePath -Encoding utf8NoBOM
}
if ($ProbeOnly) {
    if (!$EvidencePath) { throw 'Specify a scratch evidence path; do not change system state' }
    $null=Resolve-SundayExistingExplorer $EvidencePath
    Get-Content -LiteralPath $EvidencePath -Raw -Encoding utf8 | Out-Host
}
