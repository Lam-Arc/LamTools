# (只发布固定哈希的运行组件与上游许可，不把权重塞入安装包。)
param(
  [Parameter(Mandatory=$true)][string]$PayloadDir,
  [Parameter(Mandatory=$true)][string]$BackendDir
)
$ErrorActionPreference = 'Stop'
$payload = (Resolve-Path -LiteralPath $PayloadDir).ProviderPath
$backend = (Resolve-Path -LiteralPath $BackendDir).ProviderPath
$engineHash = '832FE5909C7DA3BE23BC439D02599D3CF2078050A2EA35CC9D53130B3CEA49EC'
$workerHash = 'F6EEC05EA383B5F844E914E88E4828F887C085015B4859F615D3555E2C83610D'
$worker = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..\src\lamtools_core\local_models\tide_worker.py'))
$binary = Join-Path $payload 'tide.exe'
$license = Join-Path $payload 'STRATA-LICENSE.txt'
foreach ($file in @($binary,$worker,$license,(Join-Path $backend 'SundayCore.exe'))) {
  $item = Get-Item -LiteralPath $file
  if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Invalid Tide staging input.' }
}
if ((Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash -ne $engineHash) {
  throw 'Tide executable does not match the pinned first release.'
}
if ((Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash -ne $workerHash) {
  throw 'Tide worker does not match the first-release runtime manifest.'
}
$notices = @{
  'ggml-LICENSE.txt' = '94F29BBED6A22C35B992C5C6EBF0E7C92F13B836B90F36F461C9CF2F0F1D010D'
  'zstd-LICENSE.txt' = '7055266497633C9025B777C78EB7235AF13922117480ED5C674677ADC381C9D8'
  'stb-LICENSE.txt' = '76AE95C8DC44CC872B34C8E20302EAAA5B63A15488DA48FCEAEB1CEE8376E52C'
  'sfnx-LICENSE.txt' = '59EF21A388858B230584B95718798AD66C2EAE90A85603A58383480EC2E1A849'
  'sfnx-NOTICE.md' = '033EC0E41D04ABFBB598838C8B46F745190D811D943D2F180DC661D3E550C30E'
  'gufo-NOTICE.md' = '7A761A4014ADAA4AED7D4A933CAED0F63872048337DDAFD8338F03E8624332B4'
  'libstrix-NOTICE.md' = '775926B6633EA018F3429D43BF0EE6E1429E6833BD68A08BC04840AB4DBF430F'
}
foreach ($name in $notices.Keys) {
  $p = Join-Path (Join-Path $payload 'licenses') $name
  if ((Get-Item -LiteralPath $p).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Invalid notice.' }
  if ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $notices[$name]) { throw "Unexpected third-party notice: $name" }
}
if ((Get-FileHash -LiteralPath $license -Algorithm SHA256).Hash -ne '949B9B0AADA7476006469E58EE4FFB0E0F68C2D9137E90A356757B61A09D37F0') {
  throw 'Strata license hash does not match the verified upstream tree.'
}
$l = Get-Content -LiteralPath $license -Raw -Encoding UTF8
if ($l -notmatch 'MIT License' -or $l -notmatch 'Copyright \(c\) 2026 Niko1221 and the Strata contributors' -or
    $l -notmatch 'Permission is hereby granted' -or $l -notmatch 'THE SOFTWARE IS PROVIDED "AS IS"') {
  throw 'Strata upstream MIT license is missing.'
}
if ((Get-Item -LiteralPath $backend).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Invalid installer staging folder.' }
$dest = Join-Path $backend 'tide-compact'
if (Test-Path -LiteralPath $dest) { throw 'Tide payload already exists. Use a fresh installer stage.' }
New-Item -ItemType Directory -Path $dest | Out-Null
Copy-Item -LiteralPath $binary,$worker,$license -Destination $dest
$noticesDest = Join-Path $dest 'licenses'
New-Item -ItemType Directory -Path $noticesDest | Out-Null
foreach ($name in $notices.Keys) { Copy-Item -LiteralPath (Join-Path (Join-Path $payload 'licenses') $name) -Destination $noticesDest }
@(
  'Tide Compact 0.1.7 for Sunday; Windows x86_64 / NVIDIA sm_89 / CUDA 13'
  'Based on Strata v0.1.79, commit bda530469671. Reuses Strata Control model preparation and serving.'
  'Full upstream MIT notice: STRATA-LICENSE.txt. Additional notices: licenses/.'
  'Upstream: https://github.com/Niko1221/Strata/tree/bda530469671'
  'Model (external download, Apache-2.0): https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata'
  'No weights or CUDA runtime libraries are included in this payload.'
) | Set-Content -LiteralPath (Join-Path $dest 'NOTICE.txt') -Encoding utf8
if ((Get-FileHash -LiteralPath (Join-Path $dest 'tide.exe') -Algorithm SHA256).Hash -ne $engineHash) {
  throw 'Staged Tide payload did not verify.'
}
Write-Host "Tide Compact payload staged (optional Windows Ada backend; no weights)."
