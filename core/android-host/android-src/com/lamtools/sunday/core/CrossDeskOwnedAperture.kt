package com.lamtools.sunday.core

import android.annotation.TargetApi
import android.app.Activity
import android.graphics.PixelFormat
import android.graphics.Rect
import android.hardware.SyncFence
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Surface
import android.view.SurfaceControl
import android.view.SurfaceView
import android.view.View
import android.view.ViewTreeObserver
import android.view.WindowInsets
import java.util.concurrent.Executor

/**
 * Dormant native viewport adapter. No WebView entry or setting; no runtime enable switch.
 * A compositor aperture/child is NOT selected without a different, explicitly qualified build.
 * Never changes the SurfaceView's system-owned parent or processes producer buffers itself.
 */
@TargetApi(35)
internal class CrossDeskOwnedAperture private constructor(
  private val activity: Activity,
  private val root: View,
  private val web: View,
  private val anchor: SurfaceView,
  private val lease: Long,
  private val holderEpoch: Long,
  private val aperture: SurfaceControl,
  private val video: SurfaceControl,
  val output: Surface,
  private val ui: Handler,
  private val ownerCurrent: () -> Boolean,
) : AutoCloseable {
  // Source-level qualification guard. API version != a passing composition test; no JS/config
  // can select this. Keep false until exact host hole/capture/fence and producer checks pass.
  companion object {
    private const val VERIFIED_CHROME_AND_PRESENT_FENCE = false
    fun selected(): Boolean = VERIFIED_CHROME_AND_PRESENT_FENCE && Build.VERSION.SDK_INT >= 35

    fun open(
      activity: Activity, root: View, web: View, anchor: SurfaceView,
      lease: Long, holderEpoch: Long, ui: Handler, ownerCurrent: () -> Boolean,
    ): CrossDeskOwnedAperture? {
      if (!selected() || !mainThread() || lease <= 0 || holderEpoch <= 0 || !ownerCurrent() ||
          snapshot(activity, root, web, anchor) == null) return null
      val parent = anchor.surfaceControl?.takeIf { it.isValid } ?: return null
      var outer: SurfaceControl? = null
      var child: SurfaceControl? = null
      var out: Surface? = null
      return try {
        // Only the original renderer will receive a Surface. Its producer chooses buffer size.
        outer = SurfaceControl.Builder().setName("SundayOriginalAperture")
          .setParent(parent).setHidden(true).build()
        child = SurfaceControl.Builder().setName("SundayOriginalViewport")
          .setFormat(PixelFormat.RGBA_8888).setParent(outer).setHidden(true).build()
        out = Surface(child)
        check(out.isValid)
        CrossDeskOwnedAperture(activity, root, web, anchor, lease, holderEpoch,
          outer, child, out, ui, ownerCurrent).also { it.watch() }
      } catch (_: RuntimeException) {
        destroy(outer, child, out)
        null
      }
    }

    private fun mainThread() = Looper.myLooper() === Looper.getMainLooper()
    private fun snapshot(activity: Activity, root: View, web: View, anchor: SurfaceView): Host? {
      val decor = activity.window.decorView
      if (activity.isFinishing || activity.isDestroyed || anchor.parent !== root ||
          !decor.isAttachedToWindow || !anchor.holder.surface.isValid) return null
      val token = decor.windowToken ?: return null
      for (v in listOf(root, web, anchor)) {
        if (v.windowToken != token || !v.isAttachedToWindow || !v.isShown ||
            v.width <= 0 || v.height <= 0 || !v.matrix.isIdentity || v.alpha != 1f) return null
        // Require this exact decor ancestry, no scroll/scale/rotation/alpha offset in between.
        var ancestor = v
        while (ancestor !== decor) {
          val p = ancestor.parent as? View ?: return null
          if (!p.matrix.isIdentity || p.alpha != 1f || p.scrollX != 0 || p.scrollY != 0) return null
          ancestor = p
        }
      }
      val bounds = anchor.holder.surfaceFrame
      if (anchor.paddingTop != 0 || anchor.paddingLeft != 0 || anchor.paddingRight != 0 ||
          anchor.paddingBottom != 0 || bounds.width() != anchor.width || bounds.height() != anchor.height)
        return null // no fixed-size/translated buffer-driven scaling of the parent
      val webVisible = Rect()
      if (!web.getLocalVisibleRect(webVisible)) return null
      val insets = decor.rootWindowInsets ?: return null
      // Until full-edge optical qualification exists, not even a floating IME may show this child.
      if (insets.isVisible(WindowInsets.Type.ime())) return null
      val cut = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
      val pos = IntArray(2); val wp = IntArray(2); val dp = IntArray(2)
      anchor.getLocationInWindow(pos); web.getLocationInWindow(wp); decor.getLocationInWindow(dp)
      val shell = Box(dp[0] + cut.left, dp[1] + cut.top,
        dp[0] + decor.width - cut.right, dp[1] + decor.height - cut.bottom)
      val webBox = Box(wp[0] + webVisible.left, wp[1] + webVisible.top,
        wp[0] + webVisible.right, wp[1] + webVisible.bottom)
      val apertureBox = Box(pos[0], pos[1], pos[0] + anchor.width, pos[1] + anchor.height)
      return if (apertureBox.safe() && shell.covers(apertureBox) && webBox.covers(apertureBox))
        Host(apertureBox, shell, webBox) else null
    }

    // Caller owns the original renderer's detach and calls close() afterward. Removing the
    // actual child hierachy explicitly matters: freeing Java wrappers alone is not a hide.
    private fun destroy(aperture: SurfaceControl?, video: SurfaceControl?, output: Surface?): Boolean {
      var unlinked = false
      try {
        SurfaceControl.Transaction().use { tx ->
          if (video?.isValid == true) tx.setVisibility(video, false).reparent(video, null)
          if (aperture?.isValid == true) tx.setVisibility(aperture, false).reparent(aperture, null)
          tx.apply()
          unlinked = true
        }
      } catch (_: RuntimeException) {
        // Parent SurfaceView removal by the same owner is the final containment fallback.
      } finally {
        try { output?.release() } finally {
          try { video?.release() } finally { aperture?.release() }
        }
      }
      return unlinked
    }
  }

  internal data class Box(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    val width get() = right - left
    val height get() = bottom - top
    fun safe() = left in -131072..131072 && top in -131072..131072 &&
      right in -131072..131072 && bottom in -131072..131072 && right > left && bottom > top
    fun covers(other: Box) = left <= other.left && top <= other.top &&
      right >= other.right && bottom >= other.bottom
  }
  // All bounds passed to Crop are physical pixels relative to the stable anchor.
  internal data class Crop(val revision: Long, val picture: Box, val clip: Box,
    val bufferWidth: Int, val bufferHeight: Int)
  internal data class Receipt(val lease: Long, val holderEpoch: Long, val revision: Long,
    val presentNs: Long, val picture: Box, val clip: Box, val bufferWidth: Int, val bufferHeight: Int)
  private data class Host(val anchor: Box, val shell: Box, val web: Box)
  private data class Pending(val crop: Crop, val host: Host)
  private var watched: ViewTreeObserver? = null
  private var activeHost: Host? = null
  private var pending: Pending? = null
  private var lastRevision = 0L
  private var closed = false
  private val mainExecutor = Executor { r -> ui.post(r) }
  private val watcher = ViewTreeObserver.OnPreDrawListener {
    val expected = pending?.host ?: activeHost
    if (expected != null && (!ownerCurrent() || snapshot(activity, root, web, anchor) != expected)) {
      block() // Doesn't delay or consume Android layout, and doesn't close the RTC session.
    }
    true
  }
  private fun watch() {
    watched = anchor.viewTreeObserver
    watched?.addOnPreDrawListener(watcher)
  }

  internal fun block(): Boolean {
    check(mainThread())
    pending = null; activeHost = null
    if (closed || !aperture.isValid) return false
    return try {
      SurfaceControl.Transaction().use { tx ->
        tx.setVisibility(aperture, false).apply()
      }
      true // hide requested, NOT evidence a changed UI may yet be exposed
    } catch (_: RuntimeException) { false }
  }

  /**
   * Apply only from the actual Android owner thread when it can prove the UI aperture is bounded
   * and static. Changing panels/IME/rotation must block first and account for presentation.
   * bufferWidth/Height are the current producer buffer extent, NOT guesses or fields from JS.
   * Result is scheduling only. Receipt is a *layout* witness, not frame/video/input authorization.
   */
  internal fun stage(crop: Crop, report: (Receipt?) -> Unit): Boolean {
    check(mainThread())
    if (closed || !selected() || crop.revision <= lastRevision) return false
    lastRevision = crop.revision
    val host = snapshot(activity, root, web, anchor)
    val b = crop.picture; val c = crop.clip
    if (host == null || !ownerCurrent() || !b.safe() || !c.safe() ||
        crop.bufferWidth !in 1..16384 || crop.bufferHeight !in 1..16384 ||
        !b.covers(c) || !Box(0, 0, host.anchor.width, host.anchor.height).covers(c) ||
        b.width > 4L * host.anchor.width + 2 || b.height > 4L * host.anchor.height + 2 ||
        kotlin.math.abs(b.width.toLong() * crop.bufferHeight - b.height.toLong() * crop.bufferWidth) >
          2L * (crop.bufferWidth + crop.bufferHeight)) {
      block(); return false
    }
    val request = Pending(crop, host)
    pending = request
    activeHost = null
    return try {
      SurfaceControl.Transaction().use { tx ->
        tx.setLayer(aperture, 1).setLayer(video, 0)
          .setPosition(aperture, c.left.toFloat(), c.top.toFloat())
          .setCrop(aperture, Rect(0, 0, c.width, c.height))
          .setPosition(video, (b.left - c.left).toFloat(), (b.top - c.top).toFloat())
          .setScale(video, b.width.toFloat() / crop.bufferWidth, b.height.toFloat() / crop.bufferHeight)
          .setVisibility(video, true).setVisibility(aperture, true)
        tx.addTransactionCompletedListener(mainExecutor) { stats ->
          if (closed || pending !== request) return@addTransactionCompletedListener
          val signal = try {
            stats.presentFence.use { f -> if (f.isValid) f.signalTime else 0L }
          } catch (_: RuntimeException) { 0L }
          // Nonblocking. A pending/missing fence is not a receipt, no wait on UI.
          if (!ownerCurrent() || snapshot(activity, root, web, anchor) != host ||
              signal <= 0 || signal == SyncFence.SIGNAL_TIME_PENDING ||
              signal == SyncFence.SIGNAL_TIME_INVALID) {
            block(); report(null)
          } else {
            pending = null; activeHost = host
            report(Receipt(lease, holderEpoch, crop.revision, signal,
              b, c, crop.bufferWidth, crop.bufferHeight))
          }
        }
        tx.apply()
      }
      // Feature-flag/driver timeout. Never interpret it as a successful crop or retry on loop.
      ui.postDelayed({
        if (!closed && pending === request) { block(); report(null) }
      }, 250)
      true
    } catch (_: RuntimeException) { block(); false }
  }

  override fun close() {
    check(mainThread())
    if (closed) return
    closed = true; pending = null; activeHost = null
    watched?.takeIf { it.isAlive }?.removeOnPreDrawListener(watcher)
    watched = null
    destroy(aperture, video, output)
  }
}