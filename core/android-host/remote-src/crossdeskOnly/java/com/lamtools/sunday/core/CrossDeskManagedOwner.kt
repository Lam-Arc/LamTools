package com.lamtools.sunday.core

import android.app.AlertDialog
import android.content.Context
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.os.Handler
import android.os.Looper
import android.view.Surface
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import java.io.ByteArrayInputStream
import androidx.lifecycle.Lifecycle
import cn.crossdesk.mobile.SundayNativeSessionEntry
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import java.util.function.Consumer

// 说明：(只允许一次有明确起止坐标的完整拖动，不接受任意按键状态)。
internal fun SundayNativeSessionEntry.viewerCommand(op:String, data:JSONObject):Boolean {
  if (op != "drag") return command(op,data)
  val start=data.optJSONObject("from") ?: return false
  val end=data.optJSONObject("point") ?: return false
  fun JSONObject.coord(name:String)=(opt(name) as? Number)?.toFloat() ?: Float.NaN
  return crossDeskDrag(start.coord("x"),start.coord("y"),end.coord("x"),end.coord("y")) { x,y,flag ->
    pointer(x,y,flag,0)
  }
}

// An Android owner may consume exactly one successor after an explicit
// original-SDK credential rejection. No retry for timeout, host revocation,
// input admission, cancellation, identity change, or unconfirmed teardown.
internal class SundayJoinAttempts {
  enum class Decision { IGNORE, CLOSE, VERIFY_AGAIN, REJECT }
  private var next = 0
  private var admitted = false
  private var rejected = false
  private var waitingClose = false

  @Synchronized fun current(attempt: Int) = next == attempt && !waitingClose
  @Synchronized fun accepted(attempt: Int) {
    if (current(attempt)) admitted = true
  }
  @Synchronized fun refused(attempt: Int) {
    if (current(attempt) && !admitted) rejected = true
  }
  @Synchronized fun terminal(attempt: Int, active: Boolean): Decision {
    if (!current(attempt)) return Decision.IGNORE
    waitingClose = true
    if (!active || admitted || !rejected) return Decision.CLOSE
    return if (attempt == 0) Decision.VERIFY_AGAIN else Decision.REJECT
  }
  @Synchronized fun closed(attempt: Int, exact: Boolean, active: Boolean): Boolean {
    if (next != attempt || attempt != 0 || !waitingClose || !rejected || admitted) return false
    next = 1
    rejected = false
    if (!exact || !active) return false
    waitingClose = false
    return true
  }
}

/** Stock CrossDesk uses the existing Sunday owner and the existing Surface.
 * Only initial provider consent is interactive; paired admission is scoped to this owner.
 * No server choice, registration, or credential is supplied by WebView. */
internal class CrossDeskManagedOwner private constructor(
  override val selection: CrossDeskUiOwner.Selection,
  private val target: String,
) : CrossDeskUiOwner.PreparedOwner {
  override fun current(): Boolean =
    RemoteVideoSurfaceBridge.crossDeskScopeCurrent(selection.lease, selection.linkEpoch)

  override fun begin(activity: MainActivity, events: CrossDeskUiOwner.Events): CrossDeskUiOwner.Controller? {
    if (!current() || !activeActivity(activity)) return null
    return ManagedController(selection, activity, target, events).let {
      // Do not await authentication, or show a dialog, under CrossDeskUiOwner's lock.
      if (main.post(it::start)) it else null
    }
  }

  companion object {
    private const val POLICY = "https://www.crossdesk.cn/privacy.html"
    // Scope this choice to the actual provider policy and published revision.
    private const val CONSENT_REVISION = "https://www.crossdesk.cn/privacy.html#2026-10-15"
    private const val CONSENT_PREFS = "sunday_crossdesk_managed_privacy"
    private fun isPolicy(uri: Uri): Boolean = uri.scheme == "https" && uri.host == "www.crossdesk.cn" &&
      uri.port in setOf(-1, 443) && uri.encodedUserInfo == null && uri.encodedPath == "/privacy.html" &&
      uri.encodedQuery == null
    private val id = Regex("[0-9]{3,20}")
    private val key = Regex("[0-9a-f]{64}")
    private val peerKey = Regex("[0-9a-f]{64}")
    private val sessionId = Regex("[A-Za-z0-9_-]{22}")
    private val main = Handler(Looper.getMainLooper())

    fun create(selection: CrossDeskUiOwner.Selection, target: String): CrossDeskManagedOwner? =
      if (id.matches(target) && peerKey.matches(selection.peer) && sessionId.matches(selection.parentSession))
        CrossDeskManagedOwner(selection, target) else null

    private fun activeActivity(activity: MainActivity) =
      MainActivity.current() === activity && !activity.isDestroyed && !activity.isFinishing &&
        activity.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)

  }

  private class ManagedController(
    private val selection: CrossDeskUiOwner.Selection,
    private val activity: MainActivity,
    private val target: String,
    private val events: CrossDeskUiOwner.Events,
  ) : CrossDeskUiOwner.Controller {
    private class Holder(val surface: Surface) {
      @Volatile var binding: SundayNativeSessionEntry.HolderBinding? = null
    }

    // Native callbacks can check these without waiting for the UI lock.
    private val disposed = AtomicBoolean(false)
    private val sdkAdmitted = AtomicBoolean(false)
    // Remaining state belongs to main, including the pending Surface placeholder.
    @Volatile private var holder: Holder? = null
    @Volatile private var sdk: SundayNativeSessionEntry? = null
    private val attempts = SundayJoinAttempts()
    private var nativeEpoch = 0L
    private var watchingInput = false
    @Volatile private var granted = false
    private var dialog: AlertDialog? = null
    private var policyDialog: AlertDialog? = null

    private fun consent() = activity.getSharedPreferences(CONSENT_PREFS, Context.MODE_PRIVATE)
    private fun consented() = consent().getBoolean(CONSENT_REVISION, false)

    private fun current() = !disposed.get() &&
      RemoteVideoSurfaceBridge.crossDeskScopeCurrent(selection.lease, selection.linkEpoch)

    fun start() {
      if (!current() || !activeActivity(activity)) { stop(); return }
      if (consented()) startOriginal() else showConsent()
    }

    // 说明：(已授权的扫码用户不再重复输入口令；首次隐私告知和原生输入校验保留)。
    private fun showConsent() {
      if (dialog != null || !current() || !activeActivity(activity)) return
      val margin = (24 * activity.resources.displayMetrics.density).toInt()
      val panel = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(margin, margin / 2, margin, 0)
      }
      val modal = AlertDialog.Builder(activity)
        .setTitle("CrossDesk 隐私政策")
        .setView(android.widget.ScrollView(activity).apply { addView(panel) })
        .setNegativeButton("取消", null)
        .setPositiveButton("同意并继续", null)
        .create()
      dialog = modal
      fun live(): Boolean {
        if (dialog !== modal) return false
        if (current() && activeActivity(activity)) return true
        stop()
        return false
      }
      fun instruction(value: String) = TextView(activity).apply {
        text = value
        setTextAppearance(android.R.style.TextAppearance_Material_Body1)
      }
      panel.addView(instruction("CrossDesk 会处理设备标识、在线状态、认证及 IP 等网络信息，用于登记设备和建立连接。远控画面及键鼠操作在参与设备之间传输，必要时由 CrossDesk 中继实时转发。"))
      panel.addView(android.widget.Button(activity, null, android.R.attr.borderlessButtonStyle).apply {
        text = "查看 CrossDesk 隐私政策"
        setOnClickListener { if (live()) openPolicy() }
      })
      panel.addView(instruction("选择「同意并继续」即表示：我已阅读并同意 CrossDesk 隐私政策。"))
      modal.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      modal.setOnDismissListener {
        if (dialog === modal) {
          dialog = null
          events.passwordStage(CrossDeskUiOwner.PasswordStage.CANCELLED)
          stop()
        }
      }
      modal.show()
      // The existing native-interaction bracket pauses the viewer first-frame deadline.
      events.passwordStage(CrossDeskUiOwner.PasswordStage.PROMPT)
      modal.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      modal.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        if (!live() || policyDialog != null) return@setOnClickListener
        consent().edit().putBoolean(CONSENT_REVISION, true).apply()
        dialog = null
        modal.dismiss()
        events.passwordStage(CrossDeskUiOwner.PasswordStage.SUBMITTED)
        startOriginal()
      }
    }

    private fun openPolicy() {
      if (!current() || !activeActivity(activity) || policyDialog != null) return
      // Deliberate tap only. No scripts, permissions, in-app bridge, extra
      // hosts, redirects or embedded subresources on the pre-consent page.
      val view = WebView(activity)
      view.settings.apply { javaScriptEnabled = false; allowFileAccess = false; allowContentAccess = false }
      view.webViewClient = object : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
          !request.isForMainFrame || !isPolicy(request.url)
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
          if (request.isForMainFrame && request.method == "GET" && isPolicy(request.url)) null
          else WebResourceResponse("text/plain", "UTF-8", ByteArrayInputStream(byteArrayOf()))
      }
      val policy = AlertDialog.Builder(activity).setTitle("CrossDesk 隐私政策")
        .setView(view).setPositiveButton("返回", null).create()
      policyDialog = policy
      policy.setOnDismissListener {
        if (policyDialog === policy) policyDialog = null
        view.stopLoading()
        (view.parent as? android.view.ViewGroup)?.removeView(view)
        view.destroy()
      }
      policy.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      policy.show()
      policy.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      view.loadUrl(POLICY)
    }

    private fun startOriginal(attempt: Int = 0) {
      fun stillActive() = current() && attempts.current(attempt)
      if (!stillActive() || !activeActivity(activity) || !consented() || sdk != null) {
        stop()
        return
      }
      val authority = object : SundayNativeSessionEntry.PairedAuthority {
        override fun current() = stillActive()
        override fun permitsInput() = current() && sdkAdmitted.get() &&
          RemoteVideoSurfaceBridge.crossDeskInputAllowed(selection.lease, selection.linkEpoch)

        override fun bindSealedController(registeredId: String, trustKey: String, joinKey: String, result: Consumer<String?>) {
          if (!current() || !id.matches(registeredId) || registeredId == target ||
              !key.matches(trustKey) || trustKey.all { it == '0' } || !joinKey.matches(Regex("[0-9a-f]{512}"))) {
            result.accept(null)
            return
          }
          RemoteVideoSurfaceBridge.bindPairedCrossDesk(selection.lease, selection.linkEpoch,
            registeredId, trustKey, joinKey, attempt == 1, Consumer { envelope -> result.accept(envelope?.takeIf { current() }) })
        }
      }
      try {
        sdk = SundayNativeSessionEntry.startFromPairedOwner(activity, target, selection.parentSession, authority,
          object : SundayNativeSessionEntry.ViewEvents {
          override fun controllerConnected() = Unit
          override fun submittedDimensions(width: Int, height: Int) {
            if (stillActive()) events.submitted(width, height)
          }
          override fun originalDiagnostic(stage: Int, elapsedMs: Long, values: DoubleArray) {
            if (stillActive()) events.diagnostic(stage, elapsedMs, values)
          }
          override fun nativeHostAdmitted() {
            if (stillActive()) {
              attempts.accepted(attempt)
              sdkAdmitted.set(true)
              main.post { if (stillActive() && sdkAdmitted.get()) beginInputObservation() }
            }
          }
          override fun nativeHostRevoked() {
            if (attempts.current(attempt)) {
              sdkAdmitted.set(false)
              main.post { if (attempts.current(attempt)) endInputObservation() }
            }
          }
          override fun stockCredentialRejected() {
            if (stillActive()) attempts.refused(attempt)
          }
          override fun originalRateBaseline(rate: Int) = events.rateBaseline(rate)
          override fun originalRateResult(ticket: Int, signedRate: Int) = events.rateResult(ticket, signedRate)
          // 说明：(在销毁绘制目标前尝试保留最后一帧，主动退出不触发)。
          override fun ended() {
            if (attempts.current(attempt)) sdkAdmitted.set(false)
            main.post {
              val active = current() && activeActivity(activity)
              when (attempts.terminal(attempt, active)) {
                SundayJoinAttempts.Decision.IGNORE -> return@post
                SundayJoinAttempts.Decision.VERIFY_AGAIN -> {
                  val ending = sdk
                  if (ending == null) { stop(); return@post }
                  holder?.binding = null
                  // The SDK has called close(). Await its RTC executor before
                  // re-attaching the same Surface to a brand-new native owner.
                  ending.observeRtcClose { exact ->
                    main.post rtcClosed@{
                      if (disposed.get() || sdk !== ending) return@rtcClosed
                      sdk = null
                      val usable = current() && activeActivity(activity) && consented()
                      if (attempts.closed(attempt, exact == true, usable)) startOriginal(1)
                      else stop()
                    }
                  }
                  return@post
                }
                SundayJoinAttempts.Decision.REJECT ->
                  events.passwordStage(CrossDeskUiOwner.PasswordStage.REJECTED)
                SundayJoinAttempts.Decision.CLOSE -> Unit
              }
              if (!disposed.get() && holder?.binding != null) RemoteVideoSurfaceBridge.holdBackdrop(selection.lease)
              stop()
            }
          }
        })
        holder?.let { saved ->
          saved.binding = sdk?.attachSurface(saved.surface)
          if (saved.binding == null) stop()
        }
      } catch (_: RuntimeException) {
        stop()
      }
    }

    private fun beginInputObservation() {
      if (watchingInput || !sdkAdmitted.get() || !current() || sdk == null) return
      val epoch = ++nativeEpoch
      watchingInput = true
      val observing = RemoteVideoSurfaceBridge.observeCrossDeskInput(selection.lease, selection.linkEpoch,
        Consumer { accepted -> main.post {
          if (!watchingInput || epoch != nativeEpoch || disposed.get()) return@post
          val permit = accepted && current() && sdkAdmitted.get() &&
            RemoteVideoSurfaceBridge.crossDeskInputAllowed(selection.lease, selection.linkEpoch)
          if (granted != permit) {
            sdk?.stockInputProofChanged(permit)
            granted = permit
            if (!permit) events.nativeInputRevoked()
          }
          // Rust may repeat a live first witness until the exact JNI event
          // has been accepted. A delayed main-thread callback is not proof.
          if (permit) events.nativeInputGranted()
        } })
      if (!observing) endInputObservation()
    }

    private fun endInputObservation() {
      if (!watchingInput) return
      watchingInput = false
      nativeEpoch += 1
      RemoteVideoSurfaceBridge.stopCrossDeskInput(selection.lease, selection.linkEpoch)
      sdk?.stockInputProofChanged(false)
      if (granted) { granted = false; events.nativeInputRevoked() }
    }

    override fun attach(surface: Surface): Any? {
      if (!current() || holder != null || !surface.isValid) return null
      val item = Holder(surface)
      val live = sdk
      if (live != null) item.binding = live.attachSurface(surface) ?: return null
      holder = item
      return item
    }

    override fun detach(binding: Any) {
      val item = holder?.takeIf { it === binding } ?: return
      holder = null
      item.binding?.let { sdk?.detachSurface(it) }
    }

    override fun command(op: String, data: JSONObject): Boolean =
      current() && sdkAdmitted.get() && holder?.binding != null && granted &&
        RemoteVideoSurfaceBridge.crossDeskInputAllowed(selection.lease, selection.linkEpoch) &&
        sdk?.viewerCommand(op, data) == true

    override fun observeRtcClose(done: (Boolean) -> Unit) {
      // Managed mode does not use a Sunday private-WSS retirement receipt.
      done(false)
    }

    override fun close() {
      sdkAdmitted.set(false)
      if (disposed.compareAndSet(false, true)) {
        // CrossDeskUiOwner may close from JNI; Activity and dialog remain main-thread owned.
        if (Looper.myLooper() == Looper.getMainLooper()) release() else main.post { release() }
      }
    }

    private fun stop() {
      if (disposed.get()) return
      close()
      events.ended()
    }

    private fun release() {
      policyDialog?.dismiss()
      policyDialog = null
      val showing = dialog
      dialog = null
      showing?.dismiss()
      endInputObservation()
      holder = null
      val closing = sdk
      sdk = null
      closing?.close()
    }
  }
}
