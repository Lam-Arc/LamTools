# Sunday M 0.1.7 · Android ARM64 1134

发布应用包：com.lamtools.sunday.core，Android 8.0（API 26）及以上，arm64-v8a。
主机端请使用 Windows 0.3.54 及以上。Sunday 负责设备配对和授权；媒体链路使用 CrossDesk 原生协议和官方服务。
客户端首次使用时会请求同意隐私说明。请只向信任的设备开放远程控制。安装包不携带用户配置、账户、私钥或配对记录。

## 对应源码

- 此目录是应用、Kotlin 适配层、Android 宿主、前端与来宾 Core 源码。应用基于 Android 1132，恢复原生远程桌面，更新文件编辑与工具记录写入逻辑。构建记录及 APK 校验值见同一 Release 的 SundayM-1134-build.json。
- SundayM-1134-guest-sources.zip 包含来宾环境依赖源码，与 1132 的对应依赖一致。
- SundayM-1134-remote-native-source.zip 是原生媒体库的完整源码和依赖。按照 README.txt 解压，其中嵌套的源码包保留了构建阶段的原始锁文件。只使用 build/link/libcrossdesk_android.so，不使用该源码包里的旧测试 Java 和测试 AAR。
- SundayM-1134-remote-java-source.zip 是本版的 19 份 Java 源码、AAR 元数据、完整许可和重建工具。使用其 README.txt 及 rebuild_aar.py，把上一步原生库和 Java 组合为 1134 AAR。此 AAR 不是使用旧版部署环境生成的。
- 本版对应源码和发行包：https://github.com/Lam-Arc/LamTools/releases/tag/android-v0.1.7-1134 。各组件保留原作者和授权文本。

## 重建

使用新建的短路径目录，从源码根目录执行。以本文件为准。BUILD-1132.md 只提供延用的来宾基础环境说明，其旧版本号、最低 Android 版本和「不含远控」说明不适用于本版。

1. 在 Linux 或 WSL 里按 BUILD-1132.md 的环境要求，通过 core/android-runtime/tools/build-1132.sh aarch64 构建来宾环境。脚本沿用旧名称，读取本源码目录中的新版 Core。新建专用缓存、输出目录，导出 SUNDAY_RT_CACHE 和 SUNDAY_RT_OUT 指向它们。构建后用 python3 core/android-runtime/tools/runtime_identity.py core 检查源身份。实际发行的 rootfs 基于 1132 构建，保留其元数据，仅替换 BUILD-1134-guest.json 所列的三个 Python 模块并更新清单。
2. 使用 JDK 17、Android SDK 36、NDK r28c、CMake 3.22.1 与 Python 3.14 按两个远控源码包说明重建 AAR。不得将个人数据或账户写入 AAR。
3. Windows x64 安装 PowerShell 7、Rust 和 aarch64-linux-android 目标、Node 24 和 npm 11。设置 JAVA_HOME、ANDROID_HOME，按锁文件分别在 core/ui 和 core/desktop 运行 npm ci，使用 Tauri CLI 2.11.4。若只安装 CLI，设置 TAURI_CLI 指向其 tauri.js。
4. 执行 pwsh -NoProfile -File core/android-host/scripts/build-1134.ps1 -RuntimeAssets <包含runtime目录的ARM64资源目录> -CrossDeskArchive <重建的AAR> -Workers 2 。在依赖已缓存时可加 -Offline。脚本会验证输入、生成可丢弃的 Gradle 项目、构建并校验未签名的 release APK。用自己的签名密钥签名，不要包含开发机状态或生产凭据。
5. 不同工具链、目录或本地修改会改变二进制散列。修改版本需要复核对应源码和产物，并据此重建相应完整性清单。签名密钥不属于源码的一部分，个人构建使用独立签名。
