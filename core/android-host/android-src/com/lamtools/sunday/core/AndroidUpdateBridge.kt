package com.lamtools.sunday.core

import android.content.ClipData
import android.content.Context
import android.content.ComponentName
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FilterInputStream
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.FutureTask
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.HttpsURLConnection

/** PackageManager and Android's installer remain the authorities. Never accepts a URL or file from JS. */
object AndroidUpdateBridge {
    private const val DIRECTORY = "sunday-android-apk"
    private const val PACKAGE_MIME = "application/vnd.android.package-archive"
    private const val MAX_MANIFEST = 32 * 1024
    private const val DOWNLOAD_MS = 25 * 60 * 1000L
    private lateinit var app: Context
    private val lock = Any()
    private val worker = Executors.newSingleThreadExecutor { runnable -> Thread(runnable, "sunday-apk-update") }
    private val checking = AtomicBoolean()
    private var selected: AndroidRelease? = null
    private var transfer: Transfer? = null
    private var preparingInstaller = false

    private class Transfer(val release: AndroidRelease) {
        val cancelled = AtomicBoolean()
        var state = "downloading"
        var bytes = 0L
        var error: String? = null
        var apk: File? = null
    }

    private external fun nativeRegister()
    fun attach(context: Context) {
        if (!::app.isInitialized) app = context.applicationContext
        nativeRegister()
    }

    @JvmStatic fun request(operation: String): String {
        val result = try {
            check(::app.isInitialized && app.packageName == AndroidRelease.PACKAGE)
            when (operation) {
                "check" -> checkRelease()
                "download" -> beginDownload()
                "status" -> synchronized(lock) { status() }
                "cancel" -> synchronized(lock) {
                    transfer?.takeIf { it.state == "downloading" }?.cancelled?.set(true)
                    status()
                }
                "install" -> handOff()
                else -> failure("不支持的手机更新操作。")
            }
        } catch (_: Exception) {
            failure("手机更新暂不可用，请重试。")
        }
        return result.toString()
    }

    private fun checkError(message: String) = JSONObject().put("status", "check_failed").put("error", message)
    private fun failure(message: String) = JSONObject().put("ok", false).put("error", message)

    private fun status(): JSONObject {
        val result = JSONObject().put("ok", true)
        val job = transfer ?: return result.put("state", "idle")
        return result.put("state", job.state).put("received", job.bytes).put("total", job.release.size)
            .put("route", "direct").putOpt("error", job.error)
    }

    private fun checkRelease(): JSONObject {
        if (!checking.compareAndSet(false, true)) return checkError("正在检查手机更新，请稍候。")
        try {
            val installed = installed()
            val response = JSONObject().put("current_version", installed.versionName)
            val primary = runCatching { readRelease(AndroidRelease.MANIFEST, installed.packageName) }
            val release = primary.getOrElse { readRelease(AndroidRelease.MANIFEST_MIRROR, installed.packageName) }
            val current = installed.code()
            val compatible = release.compatible(Build.VERSION.SDK_INT, Build.SUPPORTED_ABIS)
            val state = when {
                release.code <= current -> "up_to_date"
                compatible -> "update_available"
                else -> "check_failed"
            }
            synchronized(lock) {
                selected = release.takeIf { state == "update_available" }
                // A running download belongs to its immutable release; a new check must not mutate it.
                val previous = transfer
                if (!preparingInstaller && previous != null && previous.state != "downloading" && previous.release != selected) {
                    transfer = null
                    previous.apk?.delete()
                }
            }
            response.put("status", state).put("source", if (primary.isSuccess) "site" else "github")
                .put("latest_version", if (state == "up_to_date") installed.versionName else release.name)
            if (state == "update_available") {
                response.put("release_notes", release.notes)
                    .put("release_url", "https://github.com/Lam-Arc/LamTools/releases/tag/android-v${release.name}-${release.code}")
                    .put("size", release.size).put("install_supported", true)
                    .put("install_hint", "由 Android 系统安装器确认，不会静默安装。")
            } else if (!compatible && release.code > current) {
                response.put("error", "新版不支持当前 Android 版本或设备架构。")
            }
            return response
        } catch (_: Exception) {
            // Do not expose connection details or stale availability after an invalid official manifest.
            synchronized(lock) { selected = null }
            return checkError("暂时无法读取官网的手机更新清单，请稍后重试。")
        } finally {
            checking.set(false)
        }
    }

    private fun readRelease(address: String, packageName: String): AndroidRelease =
        https(address) { connection ->
            connection.setRequestProperty("Accept", "application/json")
            check(connection.responseCode == 200)
            val doc = connection.inputStream.use { stream ->
                val buffer = ByteArray(4096)
                val out = ByteArrayOutputStream()
                while (true) {
                    val count = stream.read(buffer)
                    if (count == -1) break
                    check(out.size() + count <= MAX_MANIFEST)
                    out.write(buffer, 0, count)
                }
                JSONObject(out.toString("UTF-8"))
            }
            AndroidRelease.parse(doc, packageName)
        }

    private fun beginDownload(): JSONObject = synchronized(lock) {
        if (preparingInstaller) return failure("正在打开 Android 安装器。")
        if (transfer?.state == "downloading") return status()
        val release = selected ?: return failure("请先检查手机更新。")
        if (transfer?.let { it.release == release && it.state == "verified" } == true) return status()
        val job = Transfer(release)
        transfer = job
        worker.execute { download(job) }
        status()
    }

    private fun download(job: Transfer) {
        var partial: File? = null
        var ready: File? = null
        try {
            val release = job.release
            val dir = File(app.cacheDir, DIRECTORY)
            check(dir.isDirectory || dir.mkdir())
            val verified = File(dir, "verified")
            check(verified.isDirectory || verified.mkdir())
            val apk = File(verified, "SundayM-${release.code}-${release.hash}.apk")
            // No partial file lies in the FileProvider's granted directory.
            dir.listFiles()?.filter { it.isFile && it.name.endsWith(".part.apk") }?.forEach { it.delete() }
            verified.listFiles()?.filter { it.isFile && it.name != apk.name }?.forEach { it.delete() }
            ready = apk
            if (apk.exists()) {
                if (runCatching { verifyArchive(apk, release) }.isSuccess) {
                    finish(job, apk)
                    return
                }
                check(apk.delete())
            }
            check(dir.usableSpace >= release.size + 16 * 1024 * 1024)
            val temp = File.createTempFile("SundayM-", ".part.apk", dir)
            partial = temp
            val started = android.os.SystemClock.elapsedRealtime()
            AndroidUpdateRead(release.size) { start, end ->
                openApkPart(release, start, end)
            }.use { stream ->
                release.copyChecked(stream, temp,
                    { !job.cancelled.get() && android.os.SystemClock.elapsedRealtime() - started < DOWNLOAD_MS },
                    { received -> synchronized(lock) { job.bytes = received } })
            }
            check(!job.cancelled.get())
            // Verify before making even a read-only URI available to the system installer.
            verifyArchive(temp, release, integrityVerified = true)
            check(!job.cancelled.get() && temp.renameTo(apk))
            finish(job, apk)
        } catch (_: Exception) {
            ready?.delete()
            synchronized(lock) {
                job.state = if (job.cancelled.get()) "cancelled" else "failed"
                if (job.state == "failed") job.error = "手机安装包下载或校验失败，请检查网络和剩余空间后重试。"
            }
        } finally {
            partial?.delete()
        }
    }

    private fun finish(job: Transfer, apk: File) = synchronized(lock) {
        if (job.cancelled.get()) {
            apk.delete()
            job.state = "cancelled"
        } else if (selected != job.release) {
            apk.delete()
            job.state = "failed"
            job.error = "可用的手机版本已变化，请重新检查更新。"
        } else {
            job.apk = apk
            job.bytes = job.release.size
            job.state = "verified"
        }
    }

    private fun verifyArchive(file: File, release: AndroidRelease, integrityVerified: Boolean = false) {
        check(file.isFile && file.length() == release.size)
        if (!integrityVerified) check(AndroidRelease.hashFile(file) == release.hash)
        val installed = installed()
        val downloaded = app.packageManager.getPackageArchiveInfo(file.absolutePath, signatureFlag())
            ?: error("unreadable APK")
        val actual = downloaded.applicationInfo ?: error("missing APK information")
        check(downloaded.packageName == installed.packageName && downloaded.packageName == AndroidRelease.PACKAGE)
        check(downloaded.code() == release.code && downloaded.code() > installed.code())
        check(downloaded.versionName == release.name)
        check(actual.minSdkVersion == release.minSdk && release.compatible(Build.VERSION.SDK_INT, Build.SUPPORTED_ABIS))
        check(AndroidRelease.apkAbis(file) == release.abis)
        check(actual.flags and ApplicationInfo.FLAG_DEBUGGABLE == 0)
        // Exact active signer set; fail closed instead of trying to implement certificate rotation here.
        val signer = signers(installed)
        check(signer.isNotEmpty() && signer == signers(downloaded))
    }

    private fun handOff(): JSONObject {
        val job = synchronized(lock) {
            if (preparingInstaller) return failure("正在打开 Android 安装器。")
            val found = transfer?.takeIf { it.state == "verified" && it.release == selected }
                ?: return failure("请先下载并校验手机安装包。")
            preparingInstaller = true
            found
        }
        try {
            val apk = job.apk ?: return failure("请重新下载手机安装包。")
            try {
                verifyArchive(apk, job.release)
            } catch (_: Exception) {
                synchronized(lock) {
                    apk.delete()
                    transfer = null
                }
                return failure("手机安装包校验未通过，请重新下载。")
            }
            val activity = MainActivity.current() ?: return failure("请回到 Sunday M 前台后再试。")
            val task = FutureTask {
                if (activity !== MainActivity.current() || activity.isFinishing || activity.isDestroyed || !activity.hasWindowFocus()) {
                    return@FutureTask failure("请回到 Sunday M 前台后再试。")
                }
                if (synchronized(lock) { job.release != selected }) {
                    return@FutureTask failure("可用的手机版本已变化，请重新检查更新。")
                }
                if (!app.packageManager.canRequestPackageInstalls()) {
                    activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${app.packageName}")))
                    return@FutureTask failure("请在系统设置允许 Sunday M 安装应用，返回后再点安装。")
                }
                val uri = FileProvider.getUriForFile(app, "${app.packageName}.androidupdate", apk)
                val intent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(uri, PACKAGE_MIME)
                    clipData = ClipData.newRawUri("Sunday M", uri)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                val installer = app.packageManager.resolveActivity(intent, PackageManager.MATCH_SYSTEM_ONLY)
                    ?.activityInfo ?: return@FutureTask failure("Android 系统安装器不可用。")
                intent.component = ComponentName(installer.packageName, installer.name)
                activity.startActivity(intent)
                JSONObject().put("ok", true).put("awaiting_user", true).put("message", "已交给 Android 系统安装器。")
            }
            activity.runOnUiThread(task)
            return try {
                task.get(5, TimeUnit.SECONDS)
            } catch (_: Exception) {
                task.cancel(false)
                failure("无法打开 Android 系统安装器，请重试。")
            }
        } finally {
            synchronized(lock) { preparingInstaller = false }
        }
    }

    private fun installed(): PackageInfo = app.packageManager.getPackageInfo(app.packageName, signatureFlag())
    @Suppress("DEPRECATION")
    private fun signatureFlag(): Int =
        if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES

    @Suppress("DEPRECATION")
    private fun PackageInfo.code(): Long = if (Build.VERSION.SDK_INT >= 28) longVersionCode else versionCode.toLong()

    @Suppress("DEPRECATION")
    private fun signers(pkg: PackageInfo): Set<String> {
        val all = if (Build.VERSION.SDK_INT >= 28) pkg.signingInfo?.apkContentsSigners else pkg.signatures
        return all.orEmpty().map { AndroidRelease.hex(MessageDigest.getInstance("SHA-256").digest(it.toByteArray())) }.toSet()
    }

    private fun openApkPart(release: AndroidRelease, start: Long, end: Long): AndroidUpdateRead.Part {
        val range = "bytes=$start-$end"
        var result = connection(release.url)
        try {
            result.setRequestProperty("Range", range)
            if (URL(release.url).host == "github.com" && result.responseCode in setOf(302, 303, 307, 308)) {
                val redirected = URL(result.getHeaderField("Location"))
                require(redirected.protocol == "https" && redirected.userInfo == null &&
                    redirected.port == -1 && redirected.host == "release-assets.githubusercontent.com")
                result.disconnect()
                result = connection(redirected.toString())
                result.setRequestProperty("Range", range)
            }
            val acceptedEnd = when (result.responseCode) {
                206 -> {
                    require(result.getHeaderField("Content-Range") == "bytes $start-$end/${release.size}")
                    end
                }
                // A mirror can legitimately disregard an initial Range. Never
                // accept a whole-body response after any bytes were consumed.
                200 -> {
                    require(start == 0L)
                    release.size - 1
                }
                else -> throw java.io.IOException("Android package download unavailable")
            }
            require(result.contentLengthLong < 0 || result.contentLengthLong == acceptedEnd - start + 1)
            val owned = result
            val stream = object : FilterInputStream(owned.inputStream) {
                override fun close() {
                    try { super.close() } finally { owned.disconnect() }
                }
            }
            return AndroidUpdateRead.Part(stream, acceptedEnd)
        } catch (error: Exception) {
            result.disconnect()
            throw error
        }
    }

    private fun connection(address: String): HttpsURLConnection {
        val connection = URL(address).openConnection() as HttpsURLConnection
        connection.instanceFollowRedirects = false
        connection.useCaches = false
        connection.connectTimeout = 12_000
        connection.readTimeout = 12_000
        connection.setRequestProperty("Accept-Encoding", "identity")
        return connection
    }

    private fun <T> https(address: String, fetch: (HttpsURLConnection) -> T): T {
        val connection = connection(address)
        try {
            return fetch(connection)
        } finally {
            connection.disconnect()
        }
    }
}
