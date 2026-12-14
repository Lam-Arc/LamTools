// Native-only Sunday owner seam. No JavascriptInterface and no WSS input from UI.
package com.lamtools.sunday.core

import android.os.Handler
import android.os.Looper
import android.view.Surface
import org.json.JSONObject

internal object CrossDeskUiOwner {
  internal interface Controller : AutoCloseable {
    // Exactly one Original NativeSession adapter. The opaque binding never enters IPC.
    fun attach(surface: Surface): Any?
    fun detach(binding: Any)
    fun command(op: String, data: JSONObject): Boolean
    override fun close()
    fun observeRtcClose(done: (Boolean) -> Unit)
  }
  // 说明：(只报告密码框阶段，不传递输入内容)。
  internal enum class PasswordStage(val code: Int) { PROMPT(9), SUBMITTED(10), REJECTED(11), CANCELLED(12) }
  internal interface Events {
    fun passwordStage(stage: PasswordStage)
    fun diagnostic(stage: Int, ms: Long, values: DoubleArray) {}
    fun submitted(width: Int, height: Int)
    // The provider's current trusted native input witness; not signaling or mere submit.
    fun nativeInputGranted()
    fun nativeInputRevoked()
    fun rateBaseline(rate: Int)
    fun rateResult(ticket: Int, signedRate: Int)
    fun ended()
  }
  internal data class Selection(val lease: Long, val linkEpoch: Long, val peer: String, val parentSession: String)
  internal fun interface RegisteredSource {
    // Call on the already authenticated native selector, never getting accounts
    // or one-time authorities from the existing WebView. This is an
    // in-memory handoff; any WSS work takes place outside the owner lock.
    fun takeCurrent(selection: Selection): PreparedOwner?
  }

  internal interface PreparedOwner {
    val selection: Selection
    // Cheap read of the current native Iroh/registration authorization. No JS state.
    fun current(): Boolean
    fun begin(activity: MainActivity, events: Events): Controller?
  }
  private class Active(val id: Long, val owner: PreparedOwner) {
    var controller: Controller? = null
    var holder: Any? = null
    var holderEpoch = 0L
    var submitted = false
    var input = false
  }
  private val ui = Handler(Looper.getMainLooper())
  private var prepared: PreparedOwner? = null
  private var active: Active? = null
  private var registeredSource: RegisteredSource? = null

  // The process has one original CrossDesk identity source. Only a privileged
  // build/runtime enrollment implementation calls this; there is no IPC path.
  @Synchronized internal fun bindRegisteredSource(source: RegisteredSource): Boolean {
    if (registeredSource != null || prepared != null || active != null) return false
    registeredSource = source
    return true
  }

  // Called only by the eventual trusted native owner. No invocation exists in JS.
  @Synchronized private fun installPrepared(owner: PreparedOwner): Boolean {
    if (!owner.current() || active != null) return false
    // Spending time away from this view can expire an unused preparation.
    // A strictly current owner is never displaced, but a stale one must not
    // hold the sole preparation slot until the entire Activity is cleared.
    if (prepared?.current() == true) return false
    prepared = owner
    return true
  }

  @Synchronized internal fun open(lease: Long, linkEpoch: Long, peer: String, session: String): Boolean {
    if (lease <= 0 || linkEpoch <= 0 || active != null ||
        !RemoteVideoSurfaceBridge.crossDeskScopeCurrent(lease, linkEpoch)) return false
    val expected = Selection(lease, linkEpoch, peer, session)
    val source = registeredSource ?: return false
    // No ordinary P2P pairing result alone creates a WSS owner.
    val offered = try { source.takeCurrent(expected) } catch (_: Exception) { null } ?: return false
    if (offered.selection != expected) return false
    return openPrepared(offered, privateOwner = true)
  }

  @Synchronized internal fun openManaged(lease: Long, linkEpoch: Long, peer: String, session: String, target: String): Boolean {
    if (lease <= 0 || linkEpoch <= 0 || active != null ||
        !RemoteVideoSurfaceBridge.crossDeskScopeCurrent(lease, linkEpoch)) return false
    val selection = Selection(lease, linkEpoch, peer, session)
    val owner = CrossDeskManagedOwner.create(selection, target) ?: return false
    return openPrepared(owner, privateOwner = false)
  }

  // Both deployments consume the same one owner, holder and native viewport.
  private fun openPrepared(offered: PreparedOwner, privateOwner: Boolean): Boolean {
    val (lease, linkEpoch) = offered.selection
    if (!offered.current() || !installPrepared(offered)) return false
    val owner = prepared ?: return false
    prepared = null // one native prepare is consumed into one original renderer
    val selected = Active(lease, owner)
    active = selected
    notify(lease, 0, 0, 0)
    val queued = ui.post {
      val activity = MainActivity.current()
      synchronized(this) {
        if (active !== selected) return@post
        // 说明：(新会话开始前清除前一次恢复背景)。
        RemoteVideoSurfaceBridge.discardBackdrop()
        if (activity == null || activity.isFinishing || activity.isDestroyed || !owner.current() ||
            !RemoteVideoSurfaceBridge.crossDeskScopeCurrent(lease, linkEpoch) || !activity.lifecycle.currentState.isAtLeast(androidx.lifecycle.Lifecycle.State.RESUMED)) {
          close(lease); return@post
        }
        selected.controller = try { owner.begin(activity, object : Events {
          override fun passwordStage(stage: PasswordStage) = uiEvent(selected) {
            if (!privateOwner && !submitted) notify(id, stage.code, 0, 0)
          }
          // Off the control path. Capture the immutable native lease/epoch; Rust verifies
          // it again. No Activity/Handler delay can reorder close versus its own last row.
          override fun diagnostic(stage: Int, ms: Long, values: DoubleArray) =
            RemoteVideoSurfaceBridge.reportCrossDeskDiagnostic(lease, linkEpoch, stage, ms, values)
          override fun submitted(width: Int, height: Int) = uiEvent(selected) {
            if (holder != null && width in 1..16384 && height in 1..16384) {
              submitted = true
              notify(id, 1, width, height)
            }
          }
          override fun nativeInputGranted() = uiEvent(selected) {
            // Viewed/submitted is never interpreted as input permission.
            input = true
            notify(id, 2, 0, 0)
          }
          override fun nativeInputRevoked() = uiEvent(selected, requireCurrent = false) {
            input = false
            notify(id, 4, 0, 0)
          }
          override fun rateBaseline(rate: Int) = uiEvent(selected) {
            if (rate in setOf(0, 30, 60, 120, 144)) notify(id, 5, rate, 0)
          }
          override fun rateResult(ticket: Int, signedRate: Int) = uiEvent(selected) {
            if (input && submitted && holder != null && ticket > 0 && signedRate in setOf(0, 30, 60))
              notify(id, 6, ticket, signedRate)
          }
          override fun ended() = uiEvent(selected, requireCurrent = false) {
            if (privateOwner) {
              if (submitted) RemoteVideoSurfaceBridge.holdBackdrop(id)
              finishOriginal(id)
            } else close(id)
          }
        }) } catch (_: Exception) { null }
        if (selected.controller == null) close(lease)
      }
    }
    if (!queued) { close(lease); return false }
    return true
  }

  private fun uiEvent(selection: Active, requireCurrent: Boolean = true, action: Active.() -> Unit) {
    ui.post {
      synchronized(this) {
        if (active === selection && (!requireCurrent || selection.owner.current())) selection.action()
      }
    }
  }

  @Synchronized internal fun owns(lease: Long): Boolean = active?.let { it.id == lease && it.owner.current() } == true

  @Synchronized internal fun surfaceCreated(lease: Long, epoch: Long, surface: Surface): Boolean {
    val item = active?.takeIf { it.id == lease && it.owner.current() && it.holder == null } ?: return false
    val token = item.controller?.attach(surface) ?: return false
    item.holder = token
    item.holderEpoch = epoch
    return true
  }

  @Synchronized internal fun surfaceDestroyed(lease: Long, epoch: Long) {
    val item = active?.takeIf { it.id == lease && it.holderEpoch == epoch } ?: return
    val holder = item.holder
    item.holder = null
    item.holderEpoch = 0
    item.submitted = false
    item.input = false
    if (holder != null) item.controller?.detach(holder)
    // One current lease ends on loss of its exact drawing target.
    close(lease)
  }

  @Synchronized internal fun command(lease: Long, op: String, body: String): Boolean {
    val item = active?.takeIf { it.id == lease && it.owner.current() &&
        it.holder != null && it.submitted && it.input } ?: return false
    // 说明：(拖动和普通点击使用相同的可见画面与授权检查)。
    if (op !in setOf("move", "scroll", "mouse", "drag", "keys", "text", "frame-rate") || body.length > 32768) return false
    return try { item.controller?.command(op, JSONObject(body)) ?: false } catch (_: Exception) { false }
  }

  @Synchronized internal fun clear() {
    prepared = null
    active?.let { close(it.id) }
  }

  @Synchronized internal fun close(lease: Long) {
    val item = active?.takeIf { it.id == lease } ?: return
    active = null
    // Original close serializes native Surface detach before nDestroy. The
    // wrapper must not enqueue an ordinary, cancellable detach before close.
    try { item.controller?.close() } finally {
      RemoteVideoSurfaceBridge.unbind(lease)
      notify(lease, 3, 0, 0)
    }
  }

  // These private JNI opcodes are reachable only for the exact app-owned SDK
  // callback. Generic Activity/Surface/explicit exits still report kind 3.
  private const val ORIGINAL_ENDING = 7
  private const val ORIGINAL_CLOSED = 8

  private fun finishOriginal(lease: Long) {
    val item = active?.takeIf { it.id == lease } ?: return
    val activity = MainActivity.current()
    val controller = item.controller
    if (controller == null || activity == null || !item.submitted ||
        !RemoteVideoSurfaceBridge.ownsClosedCrossDeskActivity(activity)) {
      close(lease)
      return
    }
    active = null
    // No media/input remains callable through this Android owner. Notify the
    // same view immediately so it can send only the existing exact STOP.
    notify(lease, ORIGINAL_ENDING, 0, 0)
    var uiDetached = false
    try {
      controller.close()
      uiDetached = RemoteVideoSurfaceBridge.releaseClosedCrossDeskOnUi(lease, activity)
      if (uiDetached) {
        controller.observeRtcClose { rtcClosed ->
          synchronized(this) {
            val confirmed = rtcClosed && active == null &&
              RemoteVideoSurfaceBridge.ownsClosedCrossDeskActivity(activity)
            notify(lease, if (confirmed) ORIGINAL_CLOSED else 3, 0, 0)
          }
        }
      }
    } catch (_: RuntimeException) {
      uiDetached = false
    } finally {
      if (!uiDetached) {
        RemoteVideoSurfaceBridge.unbind(lease)
        notify(lease, 3, 0, 0)
      }
    }
  }

  private fun notify(lease: Long, kind: Int, w: Int, h: Int) =
    RemoteVideoSurfaceBridge.reportCrossDesk(lease, kind, w, h)
}
