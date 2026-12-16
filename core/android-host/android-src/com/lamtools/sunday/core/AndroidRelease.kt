package com.lamtools.sunday.core

import org.json.JSONObject
import java.io.File
import java.io.InputStream
import java.security.MessageDigest
import java.util.zip.ZipFile

/** The Android web download channel, not the desktop Latest release or a Workbench RPC. */
internal data class AndroidRelease(
    val name: String, val code: Long, val minSdk: Int, val abis: Set<String>,
    val url: String, val size: Long, val hash: String, val notes: String,
) {
    companion object {
        const val SITE = "https://ainarit.com"
        const val MANIFEST = "$SITE/downloads/mobile-update.json"
        const val MANIFEST_MIRROR = "https://raw.githubusercontent.com/Lam-Arc/LamTools/android-updates/mobile-update.json"
        const val PACKAGE = "com.lamtools.sunday.core"
        const val MAX_BYTES = 1024L * 1024 * 1024
        private val versionPattern = Regex("[0-9]+(?:\\.[0-9]+){1,3}(?:[-+][0-9A-Za-z.-]+)?")
        private val digestPattern = Regex("[a-f0-9]{64}")
        private val knownAbis = setOf("arm64-v8a", "armeabi-v7a", "x86", "x86_64")

        private fun integer(doc: JSONObject, key: String): Long = when (val value = doc.get(key)) {
            is Int -> value.toLong()
            is Long -> value
            else -> error("expected integer")
        }

        fun parse(doc: JSONObject, installedPackage: String): AndroidRelease {
            require(doc.opt("schema") == 1 && doc.opt("platform") == "android")
            require(installedPackage == PACKAGE && doc.get("package_name") == installedPackage)
            val name = doc.get("version") as String
            val code = integer(doc, "version_code")
            val minSdk = integer(doc, "min_sdk")
            val size = integer(doc, "size")
            require(name.length <= 50 && versionPattern.matches(name))
            require(code in 1..2_100_000_000L && minSdk in 26..100 && size in 1..MAX_BYTES)
            val arr = doc.getJSONArray("abis")
            require(arr.length() in 1..knownAbis.size)
            val abis = (0 until arr.length()).map { arr.get(it) as String }.toSet()
            require(abis.size == arr.length() && abis.all { it in knownAbis })
            val url = doc.get("download_url") as String
            require(url == "$SITE/downloads/SundayM-android-${code}.apk" ||
                url == "https://github.com/Lam-Arc/LamTools/releases/download/android-v${name}-${code}/Sunday-mobile-arm64.apk")
            val hash = doc.get("sha256") as String
            require(digestPattern.matches(hash))
            val notes = (doc.opt("release_notes") as? String).orEmpty().take(800)
            return AndroidRelease(name, code, minSdk.toInt(), abis, url, size, hash, notes)
        }

        fun hashFile(file: File): String = file.inputStream().use { stream ->
            val digest = MessageDigest.getInstance("SHA-256")
            val chunk = ByteArray(128 * 1024)
            while (true) {
                val count = stream.read(chunk)
                if (count < 0) break
                if (count > 0) digest.update(chunk, 0, count)
            }
            hex(digest.digest())
        }

        fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

        fun apkAbis(file: File): Set<String> = ZipFile(file).use { zip ->
            val all = zip.entries()
            val abis = mutableSetOf<String>()
            while (all.hasMoreElements()) {
                val name = all.nextElement().name
                if (name.startsWith("lib/") && name.endsWith(".so")) {
                    val abi = name.substringAfter("lib/").substringBefore('/')
                    require(abi in knownAbis)
                    abis += abi
                }
            }
            abis
        }
    }

    fun compatible(sdk: Int, supported: Array<String>): Boolean =
        sdk >= minSdk && supported.any { it in abis }

    /** Bound writes as well as hashing the full byte stream; mismatches never reach PackageManager. */
    fun copyChecked(stream: InputStream, target: File, proceed: () -> Boolean, progress: (Long) -> Unit) {
        var received = 0L
        val digest = MessageDigest.getInstance("SHA-256")
        target.outputStream().buffered().use { out ->
            val buffer = ByteArray(128 * 1024)
            while (true) {
                check(proceed()) { "cancelled" }
                val count = stream.read(buffer)
                if (count < 0) break
                if (count == 0) continue
                received += count
                require(received <= size)
                out.write(buffer, 0, count)
                digest.update(buffer, 0, count)
                progress(received)
            }
        }
        require(received == size && hex(digest.digest()) == hash)
    }
}
