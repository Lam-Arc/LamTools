package com.lamtools.sunday.core

import android.content.ContentResolver
import android.content.Context
import android.net.Uri
import android.content.Intent
import android.os.Build
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import android.util.Log
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.FileProvider
import java.io.File
import java.io.FileNotFoundException
import java.io.FileOutputStream
import java.io.InputStream
import java.io.OutputStream
import java.io.IOException
import java.lang.ref.WeakReference
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.ThreadPoolExecutor
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONArray
import org.json.JSONObject

/** The Android document picker stages files for the existing guest attachment API. */
object FilePickerBridge {
  private const val TAG = "SundayFiles"
  private const val MAX_BYTES = 50L * 1024 * 1024
  private const val MAX_BATCH_BYTES = 100L * 1024 * 1024
  private const val MAX_DOCUMENTS = 32

  @Volatile private var host: WeakReference<MainActivity>? = null
  // Launchers and their request are main-thread only; the worker has no Activity reference.
  private var documents: ActivityResultLauncher<Array<String>>? = null
  private var capture: ActivityResultLauncher<Uri>? = null
  private var pending: Request? = null
  private var ordinaryPending: OrdinaryRequest? = null
  private var ordinaryOpen: ActivityResultLauncher<Array<String>>? = null
  private var ordinarySave: ActivityResultLauncher<String>? = null
  private val importing = AtomicBoolean(false)
  private val worker = ThreadPoolExecutor(
    1, 1, 0, TimeUnit.MILLISECONDS, ArrayBlockingQueue<Runnable>(1),
    { runnable -> Thread(runnable, "sunday-attachment-picker") },
  )

  private data class Request(val id: String, val source: String, var cameraFile: File? = null)
  private sealed class OrdinaryRequest(open val id: String) {
    data class Pick(override val id: String, val directory: File, val maxBytes: Long) : OrdinaryRequest(id)
    data class Save(override val id: String, val source: File) : OrdinaryRequest(id)
  }

  init {
    System.loadLibrary("sunday_android_host_lib")
    nativeRegister()
  }

  @JvmStatic external fun nativeRegister()
  // QR retains its established reply contract. Only attachments hand out staged files.
  @JvmStatic external fun nativeDeliver(requestId: String, payload: String)
  @JvmStatic private external fun nativeAttachmentDeliver(requestId: String, payload: String): Boolean
  @JvmStatic private external fun nativeAttachmentPending(requestId: String): Boolean

  @JvmStatic
  fun attach(activity: MainActivity) {
    host = WeakReference(activity)
    val context = activity.applicationContext
    documents = activity.registerForActivityResult(
      object : ActivityResultContracts.OpenMultipleDocuments() {
        override fun createIntent(context: Context, input: Array<String>): Intent {
          return super.createIntent(context, input).also { intent ->
            // It is a starting location, not a grant to enumerate Android storage.
            if (pending?.source == "downloads" && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
              intent.putExtra(DocumentsContract.EXTRA_INITIAL_URI,
                DocumentsContract.buildRootUri("com.android.providers.downloads.documents", "downloads"))
            }
          }
        }
      },
    ) { uris -> finishDocuments(context, uris) }
    capture = activity.registerForActivityResult(
      ActivityResultContracts.TakePicture(),
    ) { taken -> finishCapture(context, taken) }
    ordinaryOpen = activity.registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
      finishOrdinaryPick(context, uri)
    }
    ordinarySave = activity.registerForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
      finishOrdinarySave(context, uri)
    }
  }

  @JvmStatic
  fun scanQr(requestId: String) {
    QrScanBridge.scan(requestId)
  }

  @JvmStatic
  fun pick(requestId: String, source: String, accept: String) {
    val activity = host?.get()
    if (activity == null) {
      fail(requestId, "应用界面还没有准备好")
      return
    }
    activity.runOnUiThread {
      if (!nativeAttachmentPending(requestId)) return@runOnUiThread
      if (host?.get() !== activity || activity.isFinishing || activity.isDestroyed) {
        fail(requestId, "应用界面已经关闭")
        return@runOnUiThread
      }
      if (pending != null || ordinaryPending != null || importing.get()) {
        fail(requestId, "上一个文件选择或导入尚未结束")
        return@runOnUiThread
      }
      val request = Request(requestId, source)
      pending = request
      try {
        if (source == "camera") {
          val launcher = capture ?: error("相机没有注册")
          val target = File(activity.cacheDir, "capture-$requestId.jpg")
          request.cameraFile = target
          launcher.launch(FileProvider.getUriForFile(activity, "${activity.packageName}.fileprovider", target))
        } else {
          val launcher = documents ?: error("文件选择器没有注册")
          val mime = if (source == "photos") "image/*" else accept.ifEmpty { "*/*" }
          launcher.launch(arrayOf(mime))
        }
      } catch (error: Exception) {
        if (pending === request) pending = null
        request.cameraFile?.delete()
        Log.e(TAG, "cannot open the file picker (${error.javaClass.simpleName})")
        fail(requestId, "无法打开系统文件选择器")
      }
    }
  }

  // Ordinary transfers share the existing Activity, worker and picker slot.
  // They do not use the attachment repository's smaller byte limit.
  @JvmStatic
  fun pickTransfer(requestId: String, directory: String, maxBytes: Long) {
    launchOrdinary(requestId) { activity ->
      val root = File(activity.cacheDir, "sunday-send").canonicalFile
      val target = File(directory)
      require(maxBytes in 1L..(8L * 1024 * 1024 * 1024))
      require(target.name.matches(Regex("[a-f0-9]{32}")) && target.isDirectory)
      require(target.absoluteFile == target.canonicalFile && target.parentFile == root)
      ordinaryPending = OrdinaryRequest.Pick(requestId, target, maxBytes)
      (ordinaryOpen ?: error("系统文件选择器未注册")).launch(arrayOf("*/*"))
    }
  }

  @JvmStatic
  fun saveOrdinaryFile(requestId: String, source: String, name: String) {
    launchOrdinary(requestId) { activity ->
      val root = File(activity.cacheDir, "sunday-ordinary-received").canonicalFile
      val path = File(source)
      require(path.absoluteFile == path.canonicalFile && path.isFile)
      require(path.parentFile?.parentFile == root)
      require(path.parentFile?.name?.matches(Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")) == true)
      ordinaryPending = OrdinaryRequest.Save(requestId, path)
      (ordinarySave ?: error("系统文件保存器未注册")).launch(safeName(name))
    }
  }

  private fun launchOrdinary(requestId: String, launch: (MainActivity) -> Unit) {
    val activity = host?.get()
    if (activity == null) {
      fail(requestId, "应用界面还没有准备好")
      return
    }
    activity.runOnUiThread {
      if (!nativeAttachmentPending(requestId)) return@runOnUiThread
      if (host?.get() !== activity || activity.isFinishing || activity.isDestroyed) {
        fail(requestId, "应用界面已经关闭")
        return@runOnUiThread
      }
      if (pending != null || ordinaryPending != null || importing.get()) {
        fail(requestId, "上一个文件操作尚未结束")
        return@runOnUiThread
      }
      try {
        launch(activity)
      } catch (error: Exception) {
        if (ordinaryPending?.id == requestId) ordinaryPending = null
        Log.e(TAG, "cannot launch ordinary file picker: " + error.javaClass.simpleName)
        fail(requestId, "无法打开系统文件操作")
      }
    }
  }

  private fun finishOrdinaryPick(context: Context, uri: Uri?) {
    val request = ordinaryPending as? OrdinaryRequest.Pick ?: return
    ordinaryPending = null
    if (uri == null) {
      ordinaryReply(request, JSONObject().put("cancelled", true))
      return
    }
    runOrdinary(request) {
      val resolver = context.contentResolver
      val target = File(request.directory, "payload")
      val temporary = File(request.directory, "payload.part")
      var handedOff = false
      var published = false
      try {
        if (!temporary.createNewFile()) throw IOException("暂存文件已存在")
        (resolver.openInputStream(uri) ?: throw IOException("无法打开文件")).use { input ->
          FileOutputStream(temporary).use { output ->
            copyOrdinary(request, input, output, request.maxBytes)
            output.fd.sync()
          }
        }
        if (!nativeAttachmentPending(request.id) || target.exists() || !temporary.renameTo(target)) {
          throw IOException("无法提交文件暂存")
        }
        published = true
        val display = displayName(resolver, uri)?.take(240) ?: "file"
        handedOff = ordinaryReply(request, JSONObject().put("name", display))
      } finally {
        temporary.delete()
        if (published && !handedOff) target.delete()
      }
    }
  }

  private fun finishOrdinarySave(context: Context, uri: Uri?) {
    val request = ordinaryPending as? OrdinaryRequest.Save ?: return
    ordinaryPending = null
    if (uri == null) {
      ordinaryReply(request, JSONObject().put("saved", false))
      return
    }
    val resolver = context.contentResolver
    fun discardUnfinished() {
      // CreateDocument creates a new item; never remove the incoming private original.
      runCatching { DocumentsContract.deleteDocument(resolver, uri) }
    }
    runOrdinary(request, ::discardUnfinished) {
      var committed = false
      try {
        val bytes = request.source.length()
        request.source.inputStream().use { input ->
          (resolver.openOutputStream(uri, "wt") ?: throw IOException("无法打开保存位置")).use { output ->
            if (copyOrdinary(request, input, output, bytes) != bytes) throw IOException("收件内容已变化")
            output.flush()
          }
        }
        // A fully written user-visible copy must not be deleted on a late reply.
        committed = true
        ordinaryReply(request, JSONObject().put("saved", true))
      } finally {
        if (!committed) discardUnfinished()
      }
    }
  }

  private fun runOrdinary(request: OrdinaryRequest, onAbandoned: () -> Unit = {}, operation: () -> Unit) {
    if (!nativeAttachmentPending(request.id) || !importing.compareAndSet(false, true)) {
      onAbandoned()
      if (nativeAttachmentPending(request.id)) fail(request.id, "上一个文件操作尚未结束")
      return
    }
    try {
      worker.execute {
        try {
          operation()
        } catch (error: Exception) {
          Log.e(TAG, "ordinary file copy failed: " + error.javaClass.simpleName)
          fail(request.id, if (error is Limit) error.message ?: "文件超出大小限制" else "文件复制失败，原件没有变更")
        } finally {
          importing.set(false)
        }
      }
    } catch (error: Exception) {
      importing.set(false)
      onAbandoned()
      fail(request.id, "无法启动文件复制")
    }
  }

  private fun copyOrdinary(request: OrdinaryRequest, input: InputStream, output: OutputStream, limit: Long): Long {
    val buffer = ByteArray(256 * 1024)
    var total = 0L
    while (true) {
      if (!nativeAttachmentPending(request.id)) throw IOException("文件请求已取消")
      val read = input.read(buffer)
      if (read == -1) return total
      if (read <= 0) throw IOException("文件没有正常返回")
      if (read.toLong() > limit - total) throw Limit("文件超出大小限制")
      output.write(buffer, 0, read)
      total += read.toLong()
    }
  }

  private fun ordinaryReply(request: OrdinaryRequest, reply: JSONObject): Boolean =
    nativeAttachmentDeliver(request.id, reply.toString())

  private fun claim(camera: Boolean): Request? {
    val request = pending ?: return null
    if ((request.source == "camera") != camera) return null
    pending = null
    return request
  }

  private fun finishDocuments(context: Context, uris: List<Uri>?) {
    val request = claim(camera = false) ?: return
    val chosen = uris.orEmpty()
    if (chosen.isEmpty()) {
      finish(request, JSONArray(), JSONArray())
      return
    }
    if (chosen.size > MAX_DOCUMENTS) {
      fail(request.id, "一次最多导入 $MAX_DOCUMENTS 个文件")
      return
    }
    runImport(context, request) { root, files, failed ->
      val resolver = context.contentResolver
      val budget = ReadBudget()
      for ((index, uri) in chosen.withIndex()) {
        if (!nativeAttachmentPending(request.id)) break
        var name = "第 ${index + 1} 个文件"
        try {
          name = displayName(resolver, uri)?.take(240) ?: name
          val mime = resolver.getType(uri) ?: "application/octet-stream"
          files.put(copyOne(request.id, File(root, index.toString()), name, mime, budget) {
            resolver.openInputStream(uri) ?: throw IOException("无法打开文件")
          })
        } catch (error: Exception) {
          failed.put(failure(name, error))
        }
      }
    }
  }

  private fun finishCapture(context: Context, taken: Boolean) {
    val request = claim(camera = true) ?: return
    val temporary = request.cameraFile
    if (!taken) {
      temporary?.delete()
      finish(request, JSONArray(), JSONArray())
      return
    }
    if (temporary == null || !temporary.isFile) {
      fail(request.id, "相机未返回照片文件")
      return
    }
    runImport(context, request) { root, files, failed ->
      try {
        files.put(copyOne(request.id, root, "photo-${System.currentTimeMillis()}.jpg", "image/jpeg", ReadBudget()) {
          temporary.inputStream()
        })
      } catch (error: Exception) {
        failed.put(failure("照片", error))
      }
    }
  }

  private fun runImport(
    context: Context,
    request: Request,
    importFiles: (File, JSONArray, JSONArray) -> Unit,
  ) {
    if (!nativeAttachmentPending(request.id) || !importing.compareAndSet(false, true)) {
      request.cameraFile?.delete()
      if (nativeAttachmentPending(request.id)) fail(request.id, "上一个文件仍在导入")
      return
    }
    try {
      worker.execute {
        val root = File(context.filesDir, "runtime/userdata/inbox/${request.id}")
        var keep = false
        try {
          if (nativeAttachmentPending(request.id)) {
            val files = JSONArray()
            val failed = JSONArray()
            importFiles(root, files, failed)
            keep = finish(request, files, failed) && files.length() > 0
          }
        } catch (error: Exception) {
          Log.e(TAG, "cannot stage attachments (${error.javaClass.simpleName})")
          fail(request.id, "无法暂存选中的附件")
        } finally {
          if (!keep) root.deleteRecursively()
          request.cameraFile?.delete()
          importing.set(false)
        }
      }
    } catch (error: Exception) {
      importing.set(false)
      request.cameraFile?.delete()
      fail(request.id, "无法启动附件导入")
    }
  }

  private class ReadBudget(var remaining: Long = MAX_BATCH_BYTES) {
    fun consume(count: Int) {
      if (count.toLong() > remaining) {
        remaining = 0L
        throw Limit("本次导入累计超过 100 MB")
      }
      remaining -= count.toLong()
    }
  }

  private class Limit(message: String) : IOException(message)

  private fun copyOne(
    requestId: String,
    directory: File,
    name: String,
    mime: String,
    budget: ReadBudget,
    open: () -> java.io.InputStream,
  ): JSONObject {
    if (budget.remaining == 0L) throw Limit("本次导入累计达到 100 MB")
    if (!directory.mkdirs() && !directory.isDirectory) throw IOException("无法创建暂存目录")
    val target = File(directory, safeName(name))
    val temp = File.createTempFile(".picking-", ".tmp", directory)
    try {
      var total = 0L
      open().use { input ->
        temp.outputStream().use { output ->
          val buffer = ByteArray(64 * 1024)
          while (true) {
            if (!nativeAttachmentPending(requestId)) throw IOException("文件选择请求已结束")
            val read = input.read(buffer)
            if (read == -1) break
            if (read <= 0) throw IOException("文件内容没有正常返回")
            budget.consume(read)
            total += read
            if (total > MAX_BYTES) throw Limit("单个文件超过 50 MB")
            output.write(buffer, 0, read)
          }
        }
      }
      if (target.exists() || !temp.renameTo(target)) throw IOException("无法提交已导入文件")
    } finally {
      temp.delete()
    }
    return JSONObject().put("name", name).put("path", target.absolutePath)
      .put("mime", mime).put("size", target.length())
  }

  private fun displayName(resolver: ContentResolver, uri: Uri): String? = try {
    resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { cursor ->
      val column = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
      if (cursor.moveToFirst() && column >= 0) cursor.getString(column) else null
    } ?: uri.lastPathSegment
  } catch (error: Exception) {
    uri.lastPathSegment
  }

  private fun safeName(name: String): String {
    val cleaned = name.map { character ->
      when {
        character in "/\\:*?\"<>|" -> '_'
        character.isISOControl() -> '_'
        else -> character
      }
    }.joinToString("").trim().trim('.')
    return cleaned.take(80).ifEmpty { "attachment" }
  }

  private fun failure(name: String, error: Exception): JSONObject {
    val reason = when (error) {
      is Limit -> error.message
      is SecurityException -> "未能读取文件权限，可能已过期"
      is FileNotFoundException -> "文件不存在或尚未下载"
      else -> "读取或写入文件失败"
    }
    return JSONObject().put("name", name).put("reason", reason)
  }

  private fun finish(request: Request, files: JSONArray, failed: JSONArray): Boolean =
    nativeAttachmentDeliver(request.id, JSONObject().put("files", files).put("failed", failed).toString())

  private fun fail(requestId: String, reason: String) {
    nativeAttachmentDeliver(requestId, JSONObject().put("error", reason).toString())
  }
}
