# Sunday M 0.1.6 · ARM64 1132

此源码对应包名 `com.lamtools.sunday.core`、versionCode 1132、minSdk 24 的公共版本。由公开 Android 基线 `de5745997e7635cedc84cad37df761a65c1b060a` 派生，包含独立的移动端 UI、Android 宿主、Core、P2P 及所用的 vendor 源码。公开版通过 iroh 与已配对电脑传输文件；普通状态点图片预览，多选状态点文件增减选择，底栏从搜索切成批量下载。对端也须支持主机文件 RPC。没有内测版的原生远程桌面组件或入口。请勿用此版本覆盖需要实验远控的内测安装。

## 构建环境

从干净的源码树开始。使用短路径、无空格目录，保留 LF，勿混用旧的 target、gen 或任一开发机配置。以下命令均从源码根目录开始。首次下载需要连接各上游软件源。

- 来宾文件系统：Linux x86_64（也可用 WSL Ubuntu），bash、Python 3.11+、curl、GNU tar、coreutils、xz、binutils、gzip 和系统 CA。无需模拟 ARM 指令。
- Android 宿主：Windows x64、PowerShell 7、MSVC C++ 构建工具、Git、Python 3.11+、Rust stable（本次 rustc 1.95.0）、JDK 17、Android SDK platform 36、build-tools 36.1.0、NDK 28.2.13676358，Gradle wrapper 8.14.3。允许创建开发符号链接。
- 工具链：Node 24、npm 11（推荐满足 core/ui/package.json 的 engines）、Tauri CLI 2.11.4。UI 和 CLI 使用各自的 package-lock.json；Rust 使用 core/android-host/src-tauri/Cargo.lock 的 Tauri 2.12.5 和 Wry 0.57.1。

## 1. 生成 Linux 运行时

在 Linux 终端执行。请提供全新的专用临时缓存与输出目录；脚本会重新生成其工作子目录。

```bash
export SUNDAY_RT_CACHE="$(mktemp -d)"
export SUNDAY_RT_OUT="$PWD/out-1132"
bash core/android-runtime/tools/build-1132.sh aarch64
python3 core/android-runtime/tools/runtime_identity.py core
```

若通过 WSL 构建，可把 SUNDAY_RT_OUT 指向 Windows 可读的独立目录。生成的 aarch64/assets 和 aarch64/jniLibs 必须保持同级。核对 assets/runtime/manifest.json 的 coreVersion 为 0.3.52-a2，coreSourceSha256 应为 `a8e4f2938b773d74708d1dd9737d533da05961b622048ca486f3886553949b8b`。源码标识涵盖来宾 Python、配置、技能与版本输入；不要把该值误当成 rootfs 的压缩包摘要。

脚本校验 Ubuntu Base 24.04.5 arm64、python-build-standalone 3.14.10（20261026）、三个 Termux 包和 wheels-arm64.sha256 中的 55 个 wheel。离线重建可预填 SUNDAY_RT_CACHE 中脚本约定的 ubuntu-base-24.04.5-base-arm64.tar.gz、cpython-3.14.10-aarch64.tar.gz、proot_5.1.107.102_aarch64.deb、libtalloc_2.5.0_aarch64.deb、libandroid-shmem_0.7_aarch64.deb，再令 SUNDAY_RT_OFFLINE_WHEELS 指向含 55 个确切文件的专属目录。上游归档移位时仅使用相同 SHA-256 的副本，不要跳过校验。

## 2. 生成未签名 APK

在 Windows PowerShell 中设置 JAVA_HOME、ANDROID_HOME，在已验证的 JDK 与 SDK 环境中执行：

```powershell
rustup target add aarch64-linux-android
npm.cmd --prefix core/ui ci --ignore-scripts --no-audit --no-fund
npm.cmd --prefix core/desktop ci --ignore-scripts --no-audit --no-fund
pwsh -NoProfile -File core/android-host/scripts/build-1132.ps1 -RuntimeAssets .\out-1132\aarch64\assets
```

也可用环境变量 TAURI_CLI 指向独立安装的 2.11.4 的 tauri.js，从而省略 core/desktop 的 npm ci。-Offline 只针对已预热的 Cargo/Gradle 依赖缓存。脚本构建 UI、生成 Gradle/Wry 工程、同步受控 Kotlin 和资源、重映射编译机路径、执行 ARM64 release 构建及 APK 核验。不要混入第三方 AAR、旧签名、配对资料、开发环境变量或 adb 操作。

产物：core/android-host/src-tauri/gen/android/app/build/outputs/apk/universal/release/app-universal-release-unsigned.apk。签名须另用自己的密钥；私钥和本机配置不属于源码。签发方对同一构建执行 android_project.py build --release --target aarch64 --sign 并验证历史签名一致。公共分发沿用既有侧载证书（证书名 Android Debug，APK 为非 debuggable 的 release，非应用商店签名）。其他密钥不能覆盖原安装。

## 3. 核验

- 保留本次生成目录，使用同样的 SUNDAY_RT_ABI=aarch64、SUNDAY_RT_ASSETS（绝对路径）。执行 `python -B core/android-host/scripts/android_project.py verify --release --target aarch64 --apk <本次APK>`；核对构建标识、清单、桥接类、Rust 库与来宾内容。单独下载的成品应对照 SHA256SUMS，不能套用别次构建的本机生成文件。
- 使用 build-tools 中的 aapt2 dump badging、zipalign -c 4、apksigner verify --verbose --print-certs（最后一项仅签名后）。签发方证书 SHA-256：`a6fed859974beadb0dd509e0a202b856e19134f6ba66b6e6d5b443c1cbc2a30c`。应仅有 arm64-v8a 架构，五个原生文件为宿主、PRoot、加载器、libtalloc、libandroid-shmem。
- 从 core/ui 执行 `npx --no-install vitest run tests/pad-download.test.ts tests/android-desktop-media-entry.test.ts tests/turn-artifacts.test.ts tests/pet-engine.test.ts`。另需实机确认跨网和真实电脑文件传输，组件测试不等同于真机验收。
- 每次生成的 buildId、压缩时间戳、构建工具元数据及签名可不同。本说明用于从源码重建功能与核验身份，不保证 APK 字节完全相同。

## 依赖与来源

见第三方源码清单 third-party-inputs.json 和 license-assets/sunday-licenses/NOTICE.txt。发布时请同时提供对应源码、上游归档及其打包配方。应用根许可证、Android 宿主和 P2P 的组件许可证分别适用。PRoot 与 loader、libtalloc、libandroid-shmem 取自未经修改的 Termux 包；Ubuntu 软件包版权文件、CPython 和 wheel 的单独说明在来宾归档内。vendor/sunday-control-wake 下为本次使用的 iroh 1.4.1 和 noq 1.4.0 及其修改；iroh 的 MIT 文本来自 n0-computer/iroh 提交 d6c6963b9602d1b8dd2ba53b6519e7eb19cc7940，BSD-3 文本适用于其对应的衍生部分。
