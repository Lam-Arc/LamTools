package com.lamtools.sunday.core

import android.graphics.Color
import android.graphics.Bitmap
import android.view.PixelCopy
import android.widget.ImageView
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaCodecList
import android.media.MediaFormat
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.View
import android.widget.FrameLayout
import java.nio.ByteBuffer
import java.util.ArrayDeque
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicLong
import java.util.function.Consumer

/**
 * Same Sunday session, Android output target. The current authorized Rust media slot
 * is the only producer. This bridge has no WebView JS interface or network permission
 * of its own, and it never forwards decoded buffers back through the WebView.
 */
object RemoteVideoSurfaceBridge {
  private const val AVC = "video/avc"
  private const val MAX_FRAME = 2 * 1024 * 1024
  private const val MAX_WAITING_FRAMES = 3
  private const val MAX_CSD = 4096
  private val ui = Handler(Looper.getMainLooper())
  private val ids = AtomicLong()
  private val requestedLease = AtomicLong()
  private var deferredFirstCrossDesk = 0L // main thread
  // 说明：(只在原生会话意外结束时尝试一次本地复制，不写文件、不传到网页、不延迟关闭)。
  private var backdrop: ImageView? = null
  private var backdropOwner: MainActivity? = null
  private val clearBackdrop = Runnable { discardBackdrop() }

  internal fun discardBackdrop() {
    val image = backdrop ?: return
    val activity = backdropOwner
    backdrop = null
    backdropOwner = null
    ui.removeCallbacks(clearBackdrop)
    image.setImageDrawable(null)
    (image.parent as? FrameLayout)?.removeView(image)
    if (current == null && activity != null && !activity.isDestroyed) activity.restoreRemoteVideoBacking()
  }

  internal fun holdBackdrop(lease: Long) {
    if (Looper.myLooper() !== Looper.getMainLooper() || android.os.Build.VERSION.SDK_INT < 26) return
    val slot = current?.takeIf { it.crossDesk && it.lease == lease && it.usable && !it.viewportParked } ?: return
    val activity = slot.activity
    val root = slot.root ?: return
    val source = slot.view ?: return
    if (!ownsClosedCrossDeskActivity(activity) || !source.holder.surface.isValid || !source.isShown) return
    val size = recoverySize(source.width, source.height) ?: return
    val layout = source.layoutParams as? FrameLayout.LayoutParams ?: return
    discardBackdrop()
    try {
      val bitmap = Bitmap.createBitmap(size[0], size[1], Bitmap.Config.ARGB_8888)
      val image = ImageView(activity).apply {
        scaleType = ImageView.ScaleType.FIT_CENTER
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        isClickable = false
        isFocusable = false
      }
      backdrop = image
      backdropOwner = activity
      ui.postDelayed(clearBackdrop, 4000L)
      PixelCopy.request(source, bitmap, { result ->
        if (result == PixelCopy.SUCCESS && allowRecoveryFrame(backdrop === image, ownsClosedCrossDeskActivity(activity),
            root.isAttachedToWindow, current != null && current !== slot)) {
          image.setImageBitmap(bitmap)
          root.addView(image, 0, FrameLayout.LayoutParams(layout))
        } else {
          bitmap.recycle()
          if (backdrop === image) discardBackdrop()
        }
      }, ui)
    } catch (_: RuntimeException) { discardBackdrop() }
      catch (_: OutOfMemoryError) { discardBackdrop() }
  }
  private val decode by lazy {
    val thread = HandlerThread("sunday-remote-codec")
    thread.start()
    Handler(thread.looper)
  }
  @Volatile private var current: Target? = null

  private external fun nativeSurfaceState(lease: Long, epoch: Long, state: Int)
  private external fun nativeFrameRendered(lease: Long, epoch: Long, ptsUs: Long, apiNanoTime: Long)
  private external fun nativeRegister()
  private external fun nativeAllowsOutput(lease: Long, sdk: Boolean): Boolean
  private external fun nativeCrossDeskDiagnostic(lease: Long, epoch: Long, stage: Int, ms: Long, values: DoubleArray)
  internal fun reportCrossDeskDiagnostic(lease: Long, epoch: Long, stage: Int, ms: Long, values: DoubleArray) =
    nativeCrossDeskDiagnostic(lease, epoch, stage, ms, values)
  private external fun nativeCrossDeskEvent(lease: Long, kind: Int, width: Int, height: Int)
  internal fun reportCrossDesk(lease: Long, kind: Int, width: Int, height: Int) =
    nativeCrossDeskEvent(lease, kind, width, height)

  private external fun nativeCrossDeskScopeCurrent(lease: Long, epoch: Long): Boolean
  private external fun nativeApproveCrossDeskIntent(lease: Long, intent: String, completion: Consumer<Boolean>): Boolean

  @Volatile private var originalBridgeRegistered = false
  @Volatile private var resumedOwner: MainActivity? = null
  private external fun nativeCrossDeskSuspend()
  internal fun crossDeskScopeCurrent(lease: Long, epoch: Long): Boolean =
    resumedOwner != null && nativeCrossDeskScopeCurrent(lease, epoch)
  internal fun approveExactNativeCrossDeskIntent(lease: Long, intent: String, completion: Consumer<Boolean>) {
    if (!nativeApproveCrossDeskIntent(lease, intent, completion)) completion.accept(false)
  }

  // Fixed, typed JVM seam only. No JavascriptInterface, no Tauri commands.
  @JvmStatic fun logCrossDeskStage(stage: String) {
    android.util.Log.i("SundayRemote", stage)
  }
  @JvmStatic fun crossDeskSigningDirectory(): String? =
    resumedOwner?.applicationContext?.noBackupFilesDir?.absolutePath
  @JvmStatic fun crossDeskOriginalTrust(lease: Long, epoch: Long, controller: String): String? =
    if (crossDeskScopeCurrent(lease, epoch)) cn.crossdesk.mobile.SundayProductEnrollment.nativeTrust(controller) else null
  @JvmStatic fun openEnrolledCrossDesk(lease: Long, epoch: Long, peer: String, session: String, registration: String): Boolean =
    cn.crossdesk.mobile.SundayProductEnrollment.open(lease, epoch, peer, session, registration)

  private external fun nativeCrossDeskInputAllowed(lease: Long, epoch: Long): Boolean
  private external fun nativeObserveCrossDeskInput(lease: Long, epoch: Long, observer: Consumer<Boolean>): Boolean
  private external fun nativeStopCrossDeskInput(lease: Long, epoch: Long)
  internal fun crossDeskInputAllowed(lease: Long, epoch: Long): Boolean =
    resumedOwner != null && nativeCrossDeskInputAllowed(lease, epoch)
  internal fun observeCrossDeskInput(lease: Long, epoch: Long, observer: Consumer<Boolean>): Boolean =
    resumedOwner != null && nativeObserveCrossDeskInput(lease, epoch, observer)
  internal fun stopCrossDeskInput(lease: Long, epoch: Long) = nativeStopCrossDeskInput(lease, epoch)

  private external fun nativeCrossDeskSign(lease: Long, epoch: Long, transcript: ByteArray): ByteArray?
  internal fun signCrossDesk(lease: Long, epoch: Long, transcript: ByteArray): ByteArray? =
    nativeCrossDeskSign(lease, epoch, transcript)
  private external fun nativeCrossDeskTakeIntent(lease: Long, epoch: Long, result: Consumer<String?>): Boolean
  internal fun takeCrossDeskIntent(lease: Long, epoch: Long, result: Consumer<String?>) {
    if (!nativeCrossDeskTakeIntent(lease, epoch, result)) result.accept(null)
  }

  // Called only by Rust after a current paired native owner verifies the
  // stock host. No WSS URL, certificate or credential crosses this seam.
  @JvmStatic fun openManagedCrossDesk(lease: Long, epoch: Long, peer: String, session: String, targetId: String): Boolean =
    CrossDeskUiOwner.openManaged(lease, epoch, peer, session, targetId)

  // 说明：(只收当前受信连接上的单次密文，原生 SDK 校验输入，网页、日志和磁盘不接触凭据)。
  private external fun nativeBindPairedCrossDesk(lease: Long, epoch: Long, controllerId: String,
                                                trustKey: String, joinKey: String, retry: Boolean, completion: Consumer<String?>): Boolean
  internal fun bindPairedCrossDesk(lease: Long, epoch: Long, controllerId: String,
                                   trustKey: String, joinKey: String, retry: Boolean, completion: Consumer<String?>) {
    if (!crossDeskScopeCurrent(lease, epoch) ||
        !nativeBindPairedCrossDesk(lease, epoch, controllerId, trustKey, joinKey, retry, completion)) completion.accept(null)
  }

  @JvmStatic fun openCrossDesk(lease: Long, epoch: Long, peer: String, session: String): Boolean =
    CrossDeskUiOwner.open(lease, epoch, peer, session)
  @JvmStatic fun closeCrossDesk(lease: Long) = CrossDeskUiOwner.close(lease)
  @JvmStatic fun clearCrossDesk() = CrossDeskUiOwner.clear()
  @JvmStatic fun commandCrossDesk(lease: Long, op: String, body: String): Boolean {
    val slot = current?.takeIf { it.crossDesk && it.lease == lease && !it.viewportParked } ?: return false
    // 说明：(遵守系统触觉反馈设置，仅在本机触发，不向电脑转发)。
    if (op == "haptic") return ui.post {
      if (current === slot && resumedOwner === slot.activity && slot.usable)
        slot.view?.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
    }
    return CrossDeskUiOwner.command(lease, op, body)
  }

  // 说明：(裁切只改变已有画面的显示，旋转和平移不重建解码器)。
  @JvmStatic fun bindCrossDesk(lease: Long, left: Double, top: Double, width: Double, height: Double,
                              x: Double, y: Double, visibleX: Double, visibleY: Double): Boolean {
    if (!CrossDeskUiOwner.owns(lease) || listOf(left, top, width, height).any { !it.isFinite() } ||
        left < 0 || top < 0 || width <= 0 || height <= 0) return false
    // Read WebView scale only in the existing Activity's main-thread bind.
    return bindOutput(lease, 0, 0, 0, 0, sdk = false,
      css = doubleArrayOf(left, top, width, height), crop = doubleArrayOf(x,y,visibleX,visibleY))
  }
  // Called only by the ARM64 original SDK mode. Its result means reference
  // acquired by the current Rust lease, not first-frame presentation.
  private external fun nativeSdkSurfaceCreated(lease: Long, epoch: Long, surface: android.view.Surface): Boolean
  fun register() { nativeRegister(); originalBridgeRegistered = true }


  private data class Frame(val bytes: ByteArray, val seq: Long, val key: Boolean)
  private data class CodecSpec(val width: Int, val height: Int, val sps: ByteArray, val pps: ByteArray)
  // All codec/available fields are confined to the dedicated decoder thread.
  private class Target(val activity: MainActivity, val lease: Long, val sdk: Boolean, val crossDesk: Boolean) {
    // UI-thread layout changes; only the deny flag is read from the native input path.
    @Volatile var viewportParked = false
    var pendingViewport: IntArray? = null
    var root: FrameLayout? = null
    var view: SurfaceView? = null
    @Volatile var epoch: Long = 0
    @Volatile var usable = false
    @Volatile var configured = false
    val frames = ArrayDeque<Frame>()
    val wakeQueued = AtomicBoolean()
    val available = ArrayDeque<Int>()
    var codec: MediaCodec? = null
    var spec: CodecSpec? = null
  }

  @JvmStatic fun supportsAvc(): Boolean = try {
    MediaCodecList(MediaCodecList.REGULAR_CODECS).codecInfos.any {
      !it.isEncoder && it.supportedTypes.any { type -> type.equals(AVC, ignoreCase = true) }
    }
  } catch (_: Exception) { false }

  /**
   * Pixels relative to the existing WebView. No separate overlay activity or user route.
   * The existing web viewer supplies a transparent backing for its video slot only.
   */
  @JvmStatic fun bind(lease: Long, left: Int, top: Int, width: Int, height: Int): Boolean =
    bindOutput(lease, left, top, width, height, false)
  @JvmStatic fun bindSdk(lease: Long, left: Int, top: Int, width: Int, height: Int): Boolean =
    bindOutput(lease, left, top, width, height, true)

  private fun bindOutput(lease: Long, left: Int, top: Int, width: Int, height: Int,
                         sdk: Boolean, css: DoubleArray? = null, crop: DoubleArray? = null): Boolean {
    val crossDesk = css != null
    if (lease <= 0 || (!crossDesk && (width <= 0 || height <= 0)) ||
        ((sdk || crossDesk) && android.os.Build.VERSION.SDK_INT < 26)) return false
    val activity = MainActivity.current() ?: return false
    while (true) {
      val old = requestedLease.get()
      if (old > lease) return false
      if (requestedLease.compareAndSet(old, lease)) break
    }
    return ui.post {
      if (requestedLease.get() != lease ||
          !(if (crossDesk) CrossDeskUiOwner.owns(lease) else nativeAllowsOutput(lease, sdk))) return@post
      // If this is the very first bind, fail a pending SDK sink explicitly.
      // A stale/mismatched epoch cannot terminate a newer view or lease.
      fun unavailable() {
        if (crossDesk) { CrossDeskUiOwner.close(lease); return }
        if (sdk) nativeSurfaceState(lease, current?.takeIf { it.lease == lease }?.epoch?.takeIf { it > 0 } ?: ids.incrementAndGet(), -2)
      }
      if (MainActivity.current() !== activity || activity.isFinishing || activity.isDestroyed ||
          ((sdk || crossDesk) && !activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED))) {
        unavailable(); return@post
      }
      val root = activity.findViewById<FrameLayout>(android.R.id.content) ?: run { unavailable(); return@post }
      val web = activity.remoteVideoWebView() ?: run { unavailable(); return@post }
      val w = web.width
      val h = web.height
      @Suppress("DEPRECATION")
      val cssScale = if (css == null) 1f else
        web.scale.takeIf { it.isFinite() && it > 0f } ?: activity.resources.displayMetrics.density
      val (pxLeft, pxTop, pxWidth, pxHeight) = if (css == null) {
        intArrayOf(left, top, width, height)
      } else {
        crossDeskSurfacePixels(css[0], css[1], css[2], css[3], cssScale.toDouble())
      }
      // Web CSS was measured before this main-thread hop. During IME resize it can be
      // a valid rectangle for the previous window size. Layout freshness isn't a revoke.
      if (crossDesk && !crossDeskRectFits(pxLeft, pxTop, pxWidth, pxHeight, w, h)) {
        val prior = current?.takeIf { it.crossDesk && it.lease == lease && it.activity === activity && it.root === root }
        val v = prior?.view
        // 说明：(首次布局尚未稳定时等待当前窗口的新尺寸)。
        if (prior == null) {
          if (deferredFirstCrossDesk != lease) {
            deferredFirstCrossDesk = lease
            android.util.Log.i("SundayRemote", "surface-first-layout-deferred")
          }
          return@post
        }
        if (v == null || !v.isAttachedToWindow || v.parent !== root) { unavailable(); return@post }
        val at = IntArray(2); val webAt = IntArray(2); val rootAt = IntArray(2)
        v.getLocationInWindow(at); web.getLocationInWindow(webAt); root.getLocationInWindow(rootAt)
        val lp = v.layoutParams as FrameLayout.LayoutParams
        val nextX = rootAt[0] + root.paddingLeft + lp.leftMargin - webAt[0]
        val nextY = rootAt[1] + root.paddingTop + lp.topMargin - webAt[1]
        if (!prior.viewportParked &&
            crossDeskRectFits(at[0] - webAt[0], at[1] - webAt[1], v.width, v.height, w, h) &&
            crossDeskRectFits(nextX, nextY, lp.width, lp.height, w, h)) {
          // Both what is currently visible and any already-queued layout fit.
          return@post
        }
        val windowWidth = activity.window.decorView.width
        if (windowWidth <= 0) { unavailable(); return@post }
        val parkX = crossDeskOffWindowLeft(windowWidth, rootAt[0], root.paddingLeft)
        prior.pendingViewport = null
        prior.viewportParked = true
        // Move the SAME attached surface beyond the outer window, not a parent clip.
        // IME animation must not revoke its session or leave a mispositioned input target.
        val gravity = android.view.Gravity.LEFT or android.view.Gravity.TOP
        if (lp.leftMargin != parkX || lp.gravity != gravity) {
          v.layoutParams = FrameLayout.LayoutParams(lp).apply { this.gravity = gravity; leftMargin = parkX }
        }
        return@post
      }
      if (w <= 0 || h <= 0 || pxLeft < 0 || pxTop < 0 || pxLeft >= w || pxTop >= h ||
          pxWidth <= 0 || pxHeight <= 0) { unavailable(); return@post }
      val visibleWidth = pxWidth.coerceAtMost(w - pxLeft)
      val visibleHeight = pxHeight.coerceAtMost(h - pxTop)
      val cropped = if (crop != null) cropPixels(visibleWidth,visibleHeight,crop) ?: return@post else null
      fun transform(view: SurfaceView) {
        if (cropped == null) return
        val (l,t,r,b)=cropped
        view.pivotX=0f
        view.pivotY=0f
        view.scaleX=visibleWidth.toFloat()/(r-l)
        view.scaleY=visibleHeight.toFloat()/(b-t)
        view.translationX= -l * view.scaleX
        view.translationY= -t * view.scaleY
        view.clipBounds = if (l==0 && t==0 && r==visibleWidth && b==visibleHeight) null else android.graphics.Rect(l,t,r,b)
      }
      val onScreen = IntArray(2)
      val parentOnScreen = IntArray(2)
      web.getLocationOnScreen(onScreen)
      root.getLocationOnScreen(parentOnScreen)
      val lp = FrameLayout.LayoutParams(visibleWidth, visibleHeight).apply {
        if (crossDesk) gravity = android.view.Gravity.LEFT or android.view.Gravity.TOP
        leftMargin = onScreen[0] - parentOnScreen[0] + pxLeft - (if (crossDesk) root.paddingLeft else 0)
        topMargin = onScreen[1] - parentOnScreen[1] + pxTop - (if (crossDesk) root.paddingTop else 0)
      }
      val previous = current
      if (previous?.lease == lease && previous.activity === activity) {
        if (previous.sdk != sdk || previous.crossDesk != crossDesk) return@post  // never switch decoders within one lease
        if (crossDesk && previous.viewportParked) {
          // Don't release the input gate merely because a layout was queued.
          val x = lp.leftMargin + root.paddingLeft; val y = lp.topMargin + root.paddingTop
          previous.pendingViewport = intArrayOf(x, y, x + visibleWidth, y + visibleHeight)
          previous.view?.let { v -> finishViewportRestore(previous, v.left, v.top, v.right, v.bottom) }
        }
        previous.view?.let { view ->
          transform(view)
          val old = view.layoutParams as? FrameLayout.LayoutParams
          if (old == null || old.width != lp.width || old.height != lp.height ||
              old.leftMargin != lp.leftMargin || old.topMargin != lp.topMargin) view.layoutParams = lp
        }
        return@post
      }
      if (previous != null && previous.lease > lease) return@post
      if (previous != null) releaseOnUi(previous)
      discardBackdrop()
      val target = Target(activity, lease, sdk, crossDesk)
      val view = SurfaceView(activity).apply {
        // 说明：(只让前台远控画面保持亮屏，移除画面即交还系统)。
        keepScreenOn = true
        isClickable = false
        isFocusable = false
        importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
      }
      transform(view)
      if (crossDesk) view.addOnLayoutChangeListener { _, l, t, r, b, _, _, _, _ ->
        if (current === target) finishViewportRestore(target, l, t, r, b)
      }
      target.view = view
      target.root = root
      view.holder.addCallback(object : SurfaceHolder.Callback {
        override fun surfaceCreated(holder: SurfaceHolder) {
          if (current !== target || !holder.surface.isValid) return
          val epoch = ids.incrementAndGet()
          target.epoch = epoch
          target.usable = true
          if (target.crossDesk) {
            if (!CrossDeskUiOwner.surfaceCreated(target.lease, epoch, holder.surface)) {
              target.usable = false
              android.util.Log.i("SundayRemote", "surface-holder-rejected")
              CrossDeskUiOwner.close(target.lease)
            } else {
              android.util.Log.i("SundayRemote", "surface-holder-accepted")
            }
          } else if (target.sdk) {
            if (!nativeSdkSurfaceCreated(target.lease, epoch, holder.surface)) {
              // Avoid recursively detaching a SurfaceView in its creation callback.
              target.usable = false
              nativeSurfaceState(target.lease, epoch, -2)
              ui.post { releaseOnUi(target) }
            }
          } else nativeSurfaceState(target.lease, epoch, 1)
        }
        override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {}
        override fun surfaceDestroyed(holder: SurfaceHolder) {
          invalidate(target)
        }
      })
      current = target
      web.setBackgroundColor(Color.TRANSPARENT)
      root.addView(view, 0, lp)
    }
  }

  private fun finishViewportRestore(target: Target, l: Int, t: Int, r: Int, b: Int) {
    val box = target.pendingViewport ?: return
    if (!crossDeskMatchesLayout(box, l, t, r, b)) return
    target.pendingViewport = null
    target.viewportParked = false
  }

  @JvmStatic fun unbind(lease: Long) {
    requestedLease.compareAndSet(lease, 0)
    ui.post { current?.takeIf { it.lease == lease }?.let(::releaseOnUi) }
  }

  // These checks belong to the exact original closure, not ordinary unbind.
  internal fun ownsClosedCrossDeskActivity(activity: MainActivity): Boolean =
    Looper.myLooper() === Looper.getMainLooper() && resumedOwner === activity &&
      MainActivity.current() === activity && !activity.isFinishing && !activity.isDestroyed &&
      activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)

  internal fun releaseClosedCrossDeskOnUi(lease: Long, activity: MainActivity): Boolean {
    if (!ownsClosedCrossDeskActivity(activity)) return false
    val target = current?.takeIf { it.lease == lease }
    if (target != null && (!target.crossDesk || target.activity !== activity)) return false
    requestedLease.compareAndSet(lease, 0)
    if (target != null) releaseOnUi(target)
    return current?.lease != lease
  }

  fun onActivityResumed(activity: MainActivity) {
    if (MainActivity.current() === activity) resumedOwner = activity
  }
  fun onActivityPaused(activity: MainActivity) {
    if (backdropOwner === activity) discardBackdrop()
    if (resumedOwner === activity) {
      resumedOwner = null
      CrossDeskUiOwner.clear()
      // Also cancel a private registration still waiting for either Iroh RPC;
      // it has not reached the view owner yet and must not survive a fresh resume.
      if (originalBridgeRegistered) nativeCrossDeskSuspend()
    }
    // Preserve ordinary Java-decoder/PiP behavior. For the SDK branch the
    // resumed Activity is the only eligible surface owner.
    current?.takeIf { it.activity === activity && (it.sdk || it.crossDesk) }?.let(::releaseOnUi)
  }

  fun onActivityStopped(activity: MainActivity) {
    if (backdropOwner === activity) discardBackdrop()
    current?.takeIf { it.activity === activity }?.let(::releaseOnUi)
  }

  fun hasOutput(activity: MainActivity): Boolean = current?.activity === activity || backdropOwner === activity

  @JvmStatic fun configure(
    lease: Long, epoch: Long, width: Int, height: Int, sps: ByteArray, pps: ByteArray,
  ): Boolean {
    val slot = current?.takeIf { !it.sdk && it.lease == lease && it.epoch == epoch && it.usable } ?: return false
    if (width !in 16..8192 || height !in 16..8192 || sps.size !in 5..MAX_CSD || pps.size !in 5..MAX_CSD) return false
    decode.post {
      if (!valid(slot, epoch)) return@post
      val spec = CodecSpec(width, height, sps, pps)
      val steady = slot.spec?.let {
        it.width == width && it.height == height && it.sps.contentEquals(sps) && it.pps.contentEquals(pps)
      }
      if (steady == true && slot.configured) return@post
      if (slot.codec != null) {
        // Kotlin cannot rebind authorization after a decoder reset. Rust must
        // recover, discard prior paint proofs, and await an independent key.
        failDecoder(slot, epoch)
        return@post
      }
      startCodec(slot, epoch, spec)
    }
    return true
  }

  @JvmStatic fun offer(lease: Long, epoch: Long, bytes: ByteArray, ptsUs: Long, keyFrame: Boolean): Int {
    val slot = current?.takeIf { !it.sdk && it.lease == lease && it.epoch == epoch && it.usable } ?: return -1
    if (bytes.isEmpty() || bytes.size > MAX_FRAME || ptsUs < 0) return -1
    synchronized(slot.frames) {
      if (!valid(slot, epoch)) return -1
      if (slot.frames.size >= MAX_WAITING_FRAMES) return 0
      slot.frames.addLast(Frame(bytes, ptsUs, keyFrame))
    }
    if (slot.wakeQueued.compareAndSet(false, true)) {
      decode.post {
        slot.wakeQueued.set(false)
        feed(slot, epoch)
      }
    }
    return 1
  }

  private fun valid(target: Target, epoch: Long): Boolean =
    current === target && target.usable && target.epoch == epoch

  private fun releaseOnUi(target: Target) {
    if (current !== target) return
    current = null
    requestedLease.compareAndSet(target.lease, 0)
    invalidate(target)
    target.view?.let { target.root?.removeView(it) }
    target.activity.restoreRemoteVideoBacking()
  }

  private fun invalidate(target: Target) {
    val generation = target.epoch
    if (!target.usable) return
    target.usable = false
    target.configured = false
    synchronized(target.frames) { target.frames.clear() }
    if (target.crossDesk) {
      if (generation > 0) CrossDeskUiOwner.surfaceDestroyed(target.lease, generation)
      return
    }
    if (!target.sdk) decode.post { releaseCodec(target) }
    if (generation > 0) nativeSurfaceState(target.lease, generation, 0)
  }

  private fun releaseCodec(target: Target) {
    val old = target.codec
    target.codec = null
    target.spec = null
    target.configured = false
    target.available.clear()
    if (old != null) {
      try { old.stop() } catch (_: Exception) {}
      try { old.release() } catch (_: Exception) {}
    }
  }

  private fun failDecoder(target: Target, epoch: Long) {
    if (!valid(target, epoch)) return
    target.usable = false
    synchronized(target.frames) { target.frames.clear() }
    releaseCodec(target)
    nativeSurfaceState(target.lease, epoch, -1)
  }

  private fun startCodec(target: Target, epoch: Long, spec: CodecSpec) {
    val surface = target.view?.holder?.surface ?: return failDecoder(target, epoch)
    if (!surface.isValid) return failDecoder(target, epoch)
    try {
      val format = MediaFormat.createVideoFormat(AVC, spec.width, spec.height).apply {
        setByteBuffer("csd-0", ByteBuffer.wrap(spec.sps))
        setByteBuffer("csd-1", ByteBuffer.wrap(spec.pps))
      }
      val list = MediaCodecList(MediaCodecList.REGULAR_CODECS)
      val name = list.findDecoderForFormat(format) ?: return failDecoder(target, epoch)
      val codec = MediaCodec.createByCodecName(name)
      target.codec = codec
      codec.setCallback(object : MediaCodec.Callback() {
        override fun onInputBufferAvailable(c: MediaCodec, index: Int) {
          if (!valid(target, epoch) || target.codec !== c) return
          target.available.addLast(index)
          feed(target, epoch)
        }
        override fun onOutputBufferAvailable(c: MediaCodec, index: Int, info: MediaCodec.BufferInfo) {
          if (target.codec !== c) return
          val picture = (info.flags and (MediaCodec.BUFFER_FLAG_CODEC_CONFIG or MediaCodec.BUFFER_FLAG_END_OF_STREAM)) == 0
          try { c.releaseOutputBuffer(index, picture && valid(target, epoch)) }
          catch (_: Exception) { failDecoder(target, epoch) }
        }
        override fun onOutputFormatChanged(c: MediaCodec, newFormat: MediaFormat) {}
        override fun onError(c: MediaCodec, failure: MediaCodec.CodecException) {
          if (target.codec === c) failDecoder(target, epoch)
        }
      }, decode)
      codec.configure(format, surface, null, 0)
      codec.setOnFrameRenderedListener({ c, ptsUs, apiNanoTime ->
        // The renderer's timestamp clock can be virtualized. PTS alone proves
        // the particular picture; Rust times arrival on the process clock.
        if (target.codec === c && valid(target, epoch)) {
          nativeFrameRendered(target.lease, epoch, ptsUs, apiNanoTime)
        }
      }, decode)
      target.spec = spec
      target.configured = true
      codec.start()
      feed(target, epoch)
    } catch (_: Exception) { failDecoder(target, epoch) }
  }

  private fun feed(target: Target, epoch: Long) {
    val codec = target.codec ?: return
    if (!target.configured || !valid(target, epoch)) return
    try {
      while (target.available.isNotEmpty() && valid(target, epoch)) {
        val frame = synchronized(target.frames) { target.frames.pollFirst() } ?: break
        val index = target.available.removeFirst()
        val input = codec.getInputBuffer(index) ?: return failDecoder(target, epoch)
        input.clear()
        if (input.remaining() < frame.bytes.size) return failDecoder(target, epoch)
        input.put(frame.bytes)
        codec.queueInputBuffer(index, 0, frame.bytes.size, frame.seq,
          if (frame.key) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0)
      }
    } catch (_: Exception) { failDecoder(target, epoch) }
  }
}
