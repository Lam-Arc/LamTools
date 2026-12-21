package com.lamtools.sunday.core

import android.content.Context
import org.json.JSONObject
import java.io.File

/**
 * Copies the packaged Linux runtime out of the APK's assets into the app's own files.
 *
 * [Why this is Kotlin and not Rust] Assets are not files. They live inside the APK and are
 * only reachable through `AssetManager`, whose C counterpart (`AAssetManager`) is reached
 * over JNI; a 200 MB archive cannot be read as `ByteArray` because the app would have to
 * hold all of it in memory, which an Android process will not survive. Streaming the copy
 * on the platform side, with the same buffers the platform already uses, is the shortest
 * path that also has a bounded memory footprint.
 *
 * [Why the manifest is compared, not merely checked] An earlier version returned as soon
 * as a manifest existed, so a new APK with a fixed image kept running the old one on every
 * device that had already installed: the file was there, and nothing ever compared what it
 * said. The packaged manifest's `runtimeVersion` is the only signal that the image changed.
 *
 * [Why it is written last] Its presence means "the archive is here". Copying the archive
 * first and the manifest second means a killed copy leaves the old manifest, and the next
 * launch simply tries again.
 */
object RuntimeAssets {
  private const val BUFFER = 256 * 1024

  // Published synchronously before Tauri can decide that an older staged manifest is ready.
  fun prepare(context: Context): String? = try {
    val raw = context.assets.open("runtime/manifest.json").bufferedReader().use { it.readText() }
    val dir = File(context.filesDir, "runtime")
    dir.mkdirs()
    publishText(File(dir, "runtime-stage-request.json"), raw)
    raw
  } catch (error: Exception) {
    android.util.Log.e("SundayRuntime", "无法读取随包运行时清单：${error.message}")
    null
  }

  private var stagedInThisProcess: String? = null

  /** Copies only on a background thread. A verified install can reuse its existing root. */
  @Synchronized
  @JvmStatic
  fun ensure(context: Context, packagedText: String) {
    val dir = File(context.filesDir, "runtime")
    val manifest = File(dir, "runtime-manifest.json")
    try {
      val packaged = JSONObject(packagedText)
      val version = packaged.getString("runtimeVersion")
      val abi = packaged.getString("abi")
      val digest = packaged.getString("rootfsSha256").trim().lowercase()
      val name = packaged.getString("rootfs")
      require(name.matches(Regex("[A-Za-z0-9][A-Za-z0-9._-]*")))
      require(digest.matches(Regex("[a-f0-9]{64}")))
      val assetId = "$version:$abi:$digest"
      val archive = File(dir, name)
      val expectedBytes = packaged.optLong("rootfsBytes")
      val marker = runCatching { JSONObject(File(dir, "installed.json").readText()) }.getOrNull()
      val installedRoot = marker?.optString("rootfsDir").orEmpty()
      val installed = marker != null && marker.optInt("format") == 2 &&
        marker.optString("runtimeVersion") == version && marker.optString("abi") == abi &&
        marker.optString("sha256") == digest && installedRoot.matches(Regex("rootfs-[A-Za-z0-9_-]+")) &&
        File(dir, "$installedRoot/opt/sunday/start_core.py").isFile &&
        File(dir, "$installedRoot/opt/sunday/python/bin/python3.14").isFile &&
        File(dir, "$installedRoot/opt/sunday/app/src/lamtools_core/__init__.py").isFile &&
        File(dir, "$installedRoot/opt/sunday/pylib/certifi/cacert.pem").isFile
      val cachedArchive = stagedInThisProcess == assetId && archive.isFile &&
        (expectedBytes == 0L || archive.length() == expectedBytes)
      if (!installed && !cachedArchive) {
        val temporary = File.createTempFile(".runtime-", ".part", dir)
        try {
          copy(context, "runtime/$name", temporary)
          if (expectedBytes > 0L && temporary.length() != expectedBytes) error("随包运行时长度不符")
          if (!temporary.renameTo(archive)) error("无法放入随包运行时")
        } finally {
          temporary.delete()
        }
      }
      publishText(manifest, packagedText)
      stagedInThisProcess = assetId
      android.util.Log.i("SundayRuntime", "runtime staged: $version")
    } catch (error: Exception) {
      android.util.Log.e("SundayRuntime", "could not stage the runtime: ${error.message}")
    }
  }

  private fun publishText(target: File, text: String) {
    val temporary = File.createTempFile(".manifest-", ".part", target.parentFile)
    try {
      temporary.writeText(text)
      if (!temporary.renameTo(target)) error("无法发布运行时清单")
    } finally {
      temporary.delete()
    }
  }

  private fun copy(context: Context, asset: String, dest: File) {
    context.assets.open(asset).use { source ->
      dest.outputStream().buffered(BUFFER).use { sink ->
        val buffer = ByteArray(BUFFER)
        while (true) {
          val read = source.read(buffer)
          if (read <= 0) break
          sink.write(buffer, 0, read)
        }
        sink.flush()
      }
    }
  }
}
