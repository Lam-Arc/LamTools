# Rebuild the public Android ARM64 release. Signing and distribution are not performed.
param(
    [Parameter(Mandatory)][string]$RuntimeAssets,
    [switch]$Offline,
    [ValidateRange(1,64)][int]$Workers=3
)
$ErrorActionPreference='Stop'
$hostDir=(Resolve-Path "$PSScriptRoot\..").Path
$root=(Resolve-Path "$hostDir\..\..").Path
$uiDir=Join-Path $root 'core\ui'
if (!$env:JAVA_HOME -or !$env:ANDROID_HOME) {throw 'Set JAVA_HOME for JDK 17 and ANDROID_HOME.'}
$env:ANDROID_SDK_ROOT=$env:ANDROID_HOME
$env:ANDROID_NDK_HOME="$env:ANDROID_HOME\ndk\28.2.13676358"
$env:NDK_HOME=$env:ANDROID_NDK_HOME
$env:CI='true'
$env:PYTHONUTF8='1'
$env:SUNDAY_RT_ABI='aarch64'
$env:SUNDAY_RT_ASSETS=(Resolve-Path $RuntimeAssets).Path
$manifest=Get-Content "$env:SUNDAY_RT_ASSETS\runtime\manifest.json" -Raw | ConvertFrom-Json
if ($manifest.abi -ne 'aarch64' -or $manifest.coreVersion -ne '0.3.52-a2') { throw 'Unexpected guest runtime' }
if (!$env:TAURI_CLI) { $env:TAURI_CLI="$root\core\desktop\node_modules\@tauri-apps\cli\tauri.js" }
$cliVersion=& node $env:TAURI_CLI --version
if ($LASTEXITCODE -or $cliVersion -notmatch '\b2\.11\.4\b') { throw 'Install the locked Tauri CLI 2.11.4' }
foreach ($var in 'SUNDAY_REMOTE_BACKEND','SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE','SUNDAY_CROSSDESK_EMBED_AAR','SUNDAY_CROSSDESK_EMBED_AAR_SHA256','SUNDAY_BUILD_MANAGED_RTC_SDK','SUNDAY_DEV_PINNED_MINIRTC_JNI','SUNDAY_ANDROID_OWNED_QUALIFICATION','SUNDAY_QA_KEY_PATH','ANDROID_IGNORE_TAURI_VERSION_MISMATCH','TAURI_CONFIG','RUSTFLAGS','CARGO_ENCODED_RUSTFLAGS') {
    Remove-Item "Env:$var" -ErrorAction SilentlyContinue
}
$env:CARGO_BUILD_JOBS=[string]$Workers
$env:RAYON_NUM_THREADS='2'
if (!$env:CARGO_TARGET_DIR) {$env:CARGO_TARGET_DIR=Join-Path $root 'target\android-1132'}
$env:CARGO_NET_OFFLINE=if ($Offline) {'true'} else {'false'}
$bin="$env:NDK_HOME\toolchains\llvm\prebuilt\windows-x86_64\bin"
$env:CC_aarch64_linux_android="$bin\aarch64-linux-android24-clang.cmd"
$env:CXX_aarch64_linux_android="$bin\aarch64-linux-android24-clang++.cmd"
$env:AR_aarch64_linux_android="$bin\llvm-ar.exe"
$env:CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER=$env:CC_aarch64_linux_android
$cargoDir=if($env:CARGO_HOME){$env:CARGO_HOME}else{Join-Path $HOME '.cargo'}
$maps=@("$HOME=/build/home","$root=/build/sunday","$env:CARGO_TARGET_DIR=/build/target","$env:ANDROID_HOME=/build/sdk","$cargoDir=/build/cargo")
$flags=@('-Clink-arg=-landroid','-Clink-arg=-llog','-Clink-arg=-lOpenSLES') + @($maps | ForEach-Object {"--remap-path-prefix=$_"})
$env:CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS=$flags -join ' '
# tauri android build sets target flags itself; encoded flags take precedence.
$env:CARGO_ENCODED_RUSTFLAGS=$flags -join [char]31
$env:CFLAGS_aarch64_linux_android=($maps | ForEach-Object {'"-ffile-prefix-map='+$_+'"'}) -join ' '
$env:CXXFLAGS_aarch64_linux_android=$env:CFLAGS_aarch64_linux_android
$env:GRADLE_OPTS='-Dorg.gradle.project.kotlin.incremental=false -Dorg.gradle.project.kotlin.compiler.execution.strategy=in-process'
Push-Location $uiDir
try {
    & npm.cmd run build:android
    if($LASTEXITCODE){throw 'Vite failed'}
    if((Get-Content dist-android-app\sunday-remote-backend.json -Raw | ConvertFrom-Json).backend -ne ''){throw 'Unexpected media opt-in'}
} finally { Pop-Location }
Push-Location $hostDir
try {
    & cargo fetch --locked --target aarch64-linux-android --manifest-path src-tauri\Cargo.toml
    if($LASTEXITCODE){throw 'Locked dependencies unavailable'}
    $wrap='src-tauri\gen\android\gradlew.bat'
    if (!(Test-Path $wrap)) {
        & node $env:TAURI_CLI android init --ci --skip-targets-install
        if($LASTEXITCODE){throw 'Tauri init failed'}
    }
    if($Offline){
        $path=(Resolve-Path $wrap).Path
        $old=[IO.File]::ReadAllText($path)
        $tag='org.gradle.wrapper.GradleWrapperMain'
        if(!$old.Contains($tag+' --offline')){
            if(!$old.Contains($tag+' %*')){throw 'Unsupported Gradle template'}
            [IO.File]::WriteAllText($path,$old.Replace($tag+' %*',$tag+' --offline --no-daemon --max-workers=2 %*'))
        }
    }
    & python -B scripts/seed_public.py
    if($LASTEXITCODE){throw 'Generated inputs failed'}
    & python -B scripts/android_project.py sync
    if($LASTEXITCODE){throw 'Sync failed'}
    & python -B scripts/android_project.py build --release --target aarch64 --timeout 2400
    if($LASTEXITCODE){throw 'Build failed'}
    $artifact='src-tauri\gen\android\app\build\outputs\apk\universal\release\app-universal-release-unsigned.apk'
    & python -B scripts/android_project.py verify --release --target aarch64 --apk $artifact
    if($LASTEXITCODE){throw 'Unsigned build verification failed'}
    Resolve-Path $artifact
} finally {Pop-Location}