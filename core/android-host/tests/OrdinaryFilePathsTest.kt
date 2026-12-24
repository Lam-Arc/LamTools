package com.lamtools.sunday.core

import java.io.IOException
import java.nio.file.Files
import java.nio.file.NoSuchFileException
import java.nio.file.Path

fun main() {
  val temp = Files.createTempDirectory("ordinary-picker-paths")
  var checks = 0
  fun checkResult(ok: Boolean) {
    check(ok)
    checks++
  }
  fun reject(block: () -> Unit) {
    val failure = runCatching(block).exceptionOrNull()
    checkResult(failure is OrdinaryFileFailure || failure is NoSuchFileException)
  }
  try {
    val cache = Files.createDirectory(temp.resolve("real-cache"))
    val recv = Files.createDirectory(cache.resolve("sunday-ordinary-received"))
    val send = Files.createDirectory(cache.resolve("sunday-send"))
    val day = Files.createDirectory(recv.resolve("2026-12-24"))
    val file = Files.write(day.resolve("file.txt"), byteArrayOf(1, 2, 3))
    val staged = Files.createDirectory(send.resolve("1".repeat(32)))

    checkResult(OrdinaryFilePaths.received(cache.toFile(), file.toString()).toPath() == file.toRealPath())
    checkResult(OrdinaryFilePaths.send(cache.toFile(), staged.toString(), 1).toPath() == staged.toRealPath())
    reject { OrdinaryFilePaths.received(cache.toFile(), "relative/file.txt") }
    reject { OrdinaryFilePaths.received(cache.toFile(), day.resolve("../2026-12-24/file.txt").toString()) }
    reject { OrdinaryFilePaths.received(cache.toFile(), day.resolve("missing.txt").toString()) }
    reject { OrdinaryFilePaths.received(cache.toFile(), day.toString()) }
    reject { OrdinaryFilePaths.send(cache.toFile(), staged.toString(), 0) }
    reject { OrdinaryFilePaths.send(cache.toFile(), staged.toString(), Long.MAX_VALUE) }

    val outsider = Files.createDirectory(temp.resolve("other-cache"))
    val otherRecv = Files.createDirectory(outsider.resolve("sunday-ordinary-received"))
    val otherDay = Files.createDirectory(otherRecv.resolve("2026-12-24"))
    val otherFile = Files.write(otherDay.resolve("file.txt"), byteArrayOf(1))
    reject { OrdinaryFilePaths.received(cache.toFile(), otherFile.toString()) }

    // Actual filesystem links, not string-only path substitutions.
    val alias = Files.createSymbolicLink(temp.resolve("android-data-alias"), cache)
    checkResult(OrdinaryFilePaths.received(cache.toFile(), alias.resolve("sunday-ordinary-received/2026-12-24/file.txt").toString()).toPath() == file.toRealPath())
    checkResult(OrdinaryFilePaths.received(alias.toFile(), file.toString()).toPath() == file.toRealPath())
    checkResult(OrdinaryFilePaths.send(cache.toFile(), alias.resolve("sunday-send/${staged.fileName}").toString(), 1).toPath() == staged.toRealPath())

    val linkedDay = Files.createSymbolicLink(recv.resolve("2026-12-23"), day)
    reject { OrdinaryFilePaths.received(cache.toFile(), linkedDay.resolve("file.txt").toString()) }
    val linkedFile = Files.createSymbolicLink(day.resolve("symlink.txt"), file)
    reject { OrdinaryFilePaths.received(cache.toFile(), linkedFile.toString()) }
    val linkedStage = Files.createSymbolicLink(send.resolve("2".repeat(32)), staged)
    reject { OrdinaryFilePaths.send(cache.toFile(), linkedStage.toString(), 1) }
    val linkedRoot = Files.createDirectory(temp.resolve("root-alias-cache"))
    val rootSymlink = Files.createSymbolicLink(linkedRoot.resolve("sunday-ordinary-received"), recv)
    reject { OrdinaryFilePaths.received(cache.toFile(), rootSymlink.resolve("2026-12-24/file.txt").toString()) }

    val privatePath = "private-path-must-not-appear"
    val failedPath = ordinaryPickerError(OrdinaryPickerStage.VALIDATE, NoSuchFileException(privatePath))
    checkResult("FILE_VALIDATE" in failedPath && privatePath !in failedPath)
    val noPicker = ordinaryPickerError(OrdinaryPickerStage.LAUNCH, RuntimeException(privatePath), noActivity = true)
    checkResult("FILE_PICKER_LAUNCH" in noPicker && "系统文件管理器" in noPicker && privatePath !in noPicker)
    val launcherNotReady = ordinaryPickerError(OrdinaryPickerStage.LAUNCH, IllegalStateException(privatePath))
    checkResult("FILE_PICKER_LAUNCH" in launcherNotReady && "尚未就绪" in launcherNotReady && privatePath !in launcherNotReady)
    val denied = ordinaryPickerError(OrdinaryPickerStage.LAUNCH, SecurityException(privatePath))
    checkResult("FILE_PICKER_LAUNCH" in denied && "拒绝" in denied && privatePath !in denied)
    val copyError = ordinaryPickerError(OrdinaryPickerStage.COPY, IOException(privatePath))
    checkResult("FILE_COPY" in copyError && "原件没有变动" in copyError && privatePath !in copyError)
    println("OrdinaryFilePaths: $checks checks passed")
  } finally {
    Files.walk(temp).use { paths ->
      paths.sorted(Comparator.reverseOrder<Path>()).forEach { Files.deleteIfExists(it) }
    }
  }
}