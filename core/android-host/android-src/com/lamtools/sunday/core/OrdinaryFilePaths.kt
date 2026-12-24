package com.lamtools.sunday.core

import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.Path
import java.nio.file.attribute.BasicFileAttributes

/** Resolves Android's equivalent data-directory names without accepting links inside the transfer cache. */
internal object OrdinaryFilePaths {
  private val dateDirectory = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")
  private val sendDirectory = Regex("[a-f0-9]{32}")

  fun received(cacheDir: File, source: String): File {
    val path = absolute(source)
    val day = path.parent ?: invalidPath()
    val root = day.parent ?: invalidPath()
    if (!dateDirectory.matches(day.fileName.toString())) invalidPath()
    val trusted = checkedRoot(cacheDir, root, "sunday-ordinary-received")
    checkedType(day, directory = true)
    val realDay = day.toRealPath()
    if (realDay != trusted.resolve(day.fileName)) invalidPath()
    checkedType(path, directory = false)
    val realPath = path.toRealPath()
    if (realPath != realDay.resolve(path.fileName)) invalidPath()
    return realPath.toFile()
  }

  fun send(cacheDir: File, directory: String, maxBytes: Long): File {
    if (maxBytes !in 1L..(8L * 1024 * 1024 * 1024)) {
      throw OrdinaryFileFailure("文件大小上限无效 [FILE_LIMIT]")
    }
    val path = absolute(directory)
    val root = path.parent ?: invalidPath()
    if (!sendDirectory.matches(path.fileName.toString())) invalidPath()
    val trusted = checkedRoot(cacheDir, root, "sunday-send")
    checkedType(path, directory = true)
    val realPath = path.toRealPath()
    if (realPath != trusted.resolve(path.fileName)) invalidPath()
    return realPath.toFile()
  }

  private fun absolute(source: String): Path {
    val path = File(source).toPath()
    // Do not normalize away traversal before checking the actual supplied shape.
    if (!path.isAbsolute || path != path.normalize()) invalidPath()
    return path
  }

  private fun checkedRoot(cacheDir: File, supplied: Path, name: String): Path {
    if (supplied.fileName?.toString() != name) invalidPath()
    val expected = File(cacheDir, name).toPath()
    checkedType(expected, directory = true)
    checkedType(supplied, directory = true)
    val trusted = expected.toRealPath()
    if (supplied.toRealPath() != trusted) invalidPath()
    return trusted
  }

  private fun checkedType(path: Path, directory: Boolean) {
    val attr = Files.readAttributes(path, BasicFileAttributes::class.java, NOFOLLOW_LINKS)
    if (attr.isSymbolicLink || if (directory) !attr.isDirectory else !attr.isRegularFile) invalidPath()
  }

  private fun invalidPath(): Nothing = throw OrdinaryFileFailure("文件路径校验失败 [FILE_PATH]")
}

/** A known failure with a safe diagnostic, never the raw exception or a private file path. */
internal class OrdinaryFileFailure(message: String) : IOException(message)

internal enum class OrdinaryPickerStage(val code: String, val description: String) {
  VALIDATE("FILE_VALIDATE", "文件路径检查失败"),
  LAUNCH("FILE_PICKER_LAUNCH", "无法打开系统文件操作"),
  COPY("FILE_COPY", "文件操作失败，原件没有变动"),
}

internal fun ordinaryPickerError(
  stage: OrdinaryPickerStage,
  error: Exception,
  noActivity: Boolean = false,
): String {
  if (error is OrdinaryFileFailure) return error.message ?: stage.description
  val detail = when {
    noActivity -> "设备没有可用的系统文件管理器"
    error is java.nio.file.NoSuchFileException || error is java.io.FileNotFoundException -> "文件或目录不存在"
    error is SecurityException || error is java.nio.file.AccessDeniedException -> "访问被系统拒绝"
    error is IllegalStateException -> "系统文件操作尚未就绪"
    else -> error.javaClass.simpleName.ifEmpty { "未知异常" }
  }
  return "${stage.description}：$detail [${stage.code}]"
}