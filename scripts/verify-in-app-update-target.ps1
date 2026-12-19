# In-app update launched by a portable copy must not upgrade a different,
# registered Sunday. Run only on the clean Windows release runner.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Installer,
    [Parameter(Mandatory = $true)][string]$PriorInstaller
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
$targetDataDir=Join-Path $portable '.lam'
New-Item -ItemType Directory $root,$targetDataDir,(Join-Path $portable 'sunday-backend') -Force | Out-Null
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
try {
    Assert ((Invoke-Setup $old ($base+@('/DIR="'+$decoy+'"')) 'register-decoy') -eq 0) 'previous stable installer registered a different directory'
    $registered=(Get-ItemProperty -LiteralPath $offendingReg -Name InstallLocation).InstallLocation
    Assert ($registered.TrimEnd('\') -ieq $decoy) 'registered install location is the decoy, not the portable launch folder'
    $decoyHost=Join-Path $decoy 'Sunday.exe'
    $decoyCore=Join-Path $decoy 'sunday-backend\sunday-core.exe'
    $hostBefore=(Get-FileHash -LiteralPath $decoyHost).Hash
    $coreBefore=(Get-FileHash -LiteralPath $decoyCore).Hash
    Assert ((Get-Item -LiteralPath $decoyHost).VersionInfo.ProductVersion -eq $oldVersion) 'registered and portable starting binaries are the previous version'
    Copy-Item -LiteralPath $decoyHost -Destination (Join-Path $portable 'Sunday.exe')
    # The Windows Constant directory still uses the older non-hyphenated name.
    Copy-Item -LiteralPath $decoyCore -Destination (Join-Path $portable 'sunday-backend\SundayCore.exe')
    $marker=Join-Path $targetDataDir 'previous-user-data.txt'
    $content='portable user state marker ' + [guid]::NewGuid().ToString('n')
    Set-Content -LiteralPath $marker -Value $content -Encoding utf8

    $env:LAMTOOLS_HOME=Join-Path $root 'not-a-Sunday\.lam'
    $env:LAMTOOLS_CORE_DATA_DIR=$env:LAMTOOLS_HOME
    Assert ((Invoke-Setup $next $inApp 'invalid-launch') -ne 0) 'unverified in-app target is refused, without installing to the registry fallback'
    Assert ((Get-FileHash -LiteralPath $decoyHost).Hash -eq $hostBefore) 'refusal did not modify the different registered program'

    $env:LAMTOOLS_HOME=$targetDataDir
    $env:LAMTOOLS_CORE_DATA_DIR=$targetDataDir
    Assert ((Invoke-Setup $next $inApp 'normal-in-app') -eq 0) 'normal in-app installer succeeds without /DIR with its original /SILENT /NORESTART /AUTORESTART=1 switches'
    $newHost=Join-Path $portable 'Sunday.exe'
    $newCore=Join-Path $portable 'sunday-backend\sunday-core.exe'
    Assert ((Get-Item -LiteralPath $newHost).VersionInfo.ProductVersion -eq $nextVersion) 'portable launch directory received the new shell'
    Assert ((Get-Item -LiteralPath $newCore).VersionInfo.ProductVersion -eq $nextVersion) 'portable launch directory received the new Core'
    Assert ((Get-FileHash -LiteralPath $decoyHost).Hash -eq $hostBefore -and (Get-FileHash -LiteralPath $decoyCore).Hash -eq $coreBefore) 'other registered copy files are byte-for-byte unchanged'
    Assert (((Get-Content -LiteralPath $marker -Raw).Trim()) -eq $content) 'portable user data survives'
    Assert (Select-String -LiteralPath (Join-Path $root 'normal-in-app.log') -SimpleMatch "Verified in-app update directory: $portable" -Quiet) 'the log identifies the verified launching install instead of the registry fallback'
    $running=$null
    $limit=(Get-Date).AddSeconds(35)
    while(!$running -and (Get-Date) -lt $limit){
        $running=Get-Process Sunday -ErrorAction SilentlyContinue | Where-Object Path -IEQ $newHost
        if(!$running) {Start-Sleep -Milliseconds 400}
    }
    Assert ([bool]$running) 'the updater reopens the same portable installation'
    $portLog=Join-Path $targetDataDir 'backend.log'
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
} finally {
    $env:LAMTOOLS_HOME=$oldHome
    $env:LAMTOOLS_CORE_DATA_DIR=$oldData
    # These are disposable runner paths owned by this scenario.
    $prefix=$portable.TrimEnd('\')+'\'
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue|Where-Object {$_.ExecutablePath -and $_.ExecutablePath.StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)}|ForEach-Object {
        Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
    }
}
