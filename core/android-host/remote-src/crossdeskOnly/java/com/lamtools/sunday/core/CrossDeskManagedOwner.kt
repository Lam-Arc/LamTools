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
import android.os.SystemClock
import android.text.InputType
import android.view.Surface
import android.view.View
import android.view.WindowManager
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView
import java.io.ByteArrayInputStream
import androidx.lifecycle.Lifecycle
import cn.crossdesk.mobile.SundayNativeSessionEntry
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean
import java.util.function.Consumer

/** Stock CrossDesk uses the existing Sunday owner and the existing Surface.
 * A one-time native prompt is required only for the original host's password.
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
    private const val HOST = "api.crossdesk.cn"
    private const val PORT = 9099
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

    // Main-thread only. One recently proven credential, for the exact paired
    // peer and target, survives a short reconnect. Nothing goes to disk.
    private class Proven(val peer: String, val target: String, val password: CharArray, val deadline: Long)
    private var proven: Proven? = null
    private const val RECONNECT_MS = 120_000L

    private fun dropProof(proof: Proven) {
      if (proven !== proof) return
      proven = null
      proof.password.fill('\u0000')
    }

    private fun takeProof(peer: String, target: String): CharArray? {
      val old = proven ?: return null
      if (old.deadline <= SystemClock.elapsedRealtime() || old.peer != peer || old.target != target) {
        dropProof(old)
        return null
      }
      return old.password.copyOf()
    }

    private fun remember(peer: String, target: String, value: CharArray) {
      proven?.let(::dropProof)
      val proof = Proven(peer, target, value.copyOf(), SystemClock.elapsedRealtime() + RECONNECT_MS)
      proven = proof
      main.postDelayed({ dropProof(proof) }, RECONNECT_MS)
    }

    private fun forget(peer: String, target: String) {
      proven?.takeIf { it.peer == peer && it.target == target }?.let(::dropProof)
    }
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
    private var nativeEpoch = 0L
    private var watchingInput = false
    @Volatile private var granted = false
    private var password: CharArray? = null
    private var dialog: AlertDialog? = null
    private var passwordField: EditText? = null
    private var policyDialog: AlertDialog? = null

    private fun consent() = activity.getSharedPreferences(CONSENT_PREFS, Context.MODE_PRIVATE)
    private fun consented() = consent().getBoolean(CONSENT_REVISION, false)

    private fun current() = !disposed.get() &&
      RemoteVideoSurfaceBridge.crossDeskScopeCurrent(selection.lease, selection.linkEpoch)

    fun start() {
      if (!current() || !activeActivity(activity)) { stop(); return }
      val known = if (consented()) takeProof(selection.peer, target) else null
      if (known == null) showOriginalPassword() else startOriginal(known)
    }

    private fun showOriginalPassword() {
      if (dialog != null || !current() || !activeActivity(activity)) return
      val margin = (24 * activity.resources.displayMetrics.density).toInt()
      val panel = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(margin, margin / 2, margin, 0)
      }
      val body = android.widget.ScrollView(activity).apply { addView(panel) }
      val needsConsent = !consented()
      val modal = AlertDialog.Builder(activity)
        .setTitle(if (needsConsent) "CrossDesk 隐私政策" else "连接这台电脑")
        .setView(body)
        .setNegativeButton("取消", null)
        .setPositiveButton(if (needsConsent) "同意并继续" else "连接", null)
        .create()
      dialog = modal
      var field: EditText? = null
      // A deliberate tap moves this single dialog forward. Nothing is stored if
      // the owner changes, the user cancels, or a valid password is not submitted.
      var acceptedInThisDialog = false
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
      fun submit() {
        if (!live()) return
        val input = field ?: return
        val source = input.text ?: return
        if (source.length !in 1..128 || source.any(Char::isISOControl)) {
          input.error = "请输入有效的连接密码"
          return
        }
        if (!consented()) {
          if (!acceptedInThisDialog) { stop(); return }
          consent().edit().putBoolean(CONSENT_REVISION, true).apply()
        }
        if (!consented()) { stop(); return }
        val chars = CharArray(source.length) { source[it] }
        source.clear()
        dialog = null
        passwordField = null
        modal.dismiss()
        startOriginal(chars)
      }
      fun displayPassword() {
        if (!live() || field != null || (!consented() && !acceptedInThisDialog)) return
        panel.removeAllViews()
        modal.setTitle("连接这台电脑")
        panel.addView(instruction("输入在电脑端 Sunday 设置的 CrossDesk 连接密码。"))
        val input = EditText(activity).apply {
          isSingleLine = true
          inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
          isSaveEnabled = false
          importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
          setTextIsSelectable(false)
          filters = arrayOf(android.text.InputFilter.LengthFilter(128))
          hint = "连接密码"
          imeOptions = android.view.inputmethod.EditorInfo.IME_ACTION_GO or
            android.view.inputmethod.EditorInfo.IME_FLAG_NO_EXTRACT_UI or
            android.view.inputmethod.EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING
          setOnEditorActionListener { _, action, _ ->
            if (action == android.view.inputmethod.EditorInfo.IME_ACTION_GO) { submit(); true } else false
          }
        }
        field = input
        passwordField = input
        panel.addView(input)
        modal.getButton(AlertDialog.BUTTON_POSITIVE).apply {
          text = "连接"
          setOnClickListener { submit() }
        }
        // AlertDialog inferred "no editor" while displaying the first page.
        modal.window?.clearFlags(WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM)
        modal.window?.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        input.requestFocus()
        input.post {
          if (dialog === modal && current() && activeActivity(activity) && input.isAttachedToWindow)
            (activity.getSystemService(Context.INPUT_METHOD_SERVICE) as? android.view.inputmethod.InputMethodManager)
              ?.showSoftInput(input, android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT)
        }
      }
      if (needsConsent) {
        panel.addView(instruction("CrossDesk 会处理设备标识、在线状态、认证及 IP 等网络信息，用于登记设备和建立连接。远控画面及键鼠操作在参与设备之间传输，必要时由 CrossDesk 中继实时转发。"))
        panel.addView(android.widget.Button(activity, null, android.R.attr.borderlessButtonStyle).apply {
          text = "查看 CrossDesk 隐私政策"
          setOnClickListener { if (live()) openPolicy() }
        })
        panel.addView(instruction("选择「同意并继续」即表示：我已阅读并同意 CrossDesk 隐私政策。"))
      }
      modal.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      modal.setOnDismissListener {
        field?.text?.clear()
        if (dialog === modal) { dialog = null; passwordField = null; stop() }
      }
      modal.show()
      modal.window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
      if (needsConsent) {
        modal.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
          if (!live() || policyDialog != null || acceptedInThisDialog) return@setOnClickListener
          acceptedInThisDialog = true
          displayPassword()
        }
      } else displayPassword()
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

    private fun startOriginal(chars: CharArray) {
      if (!current() || !activeActivity(activity) || !consented() || sdk != null) {
        chars.fill('\u0000'); stop(); return
      }
      password = chars
      val stock = try {
        SundayNativeSessionEntry.StockJoin(HOST, PORT, target, chars.copyOf(),
          object : SundayNativeSessionEntry.StockAuthority {
            override fun current() = this@ManagedController.current()
            override fun permitsInput() = current() && sdkAdmitted.get() &&
              RemoteVideoSurfaceBridge.crossDeskInputAllowed(selection.lease, selection.linkEpoch)

            override fun bindController(registeredId: String, trustKey: String, result: Consumer<Boolean>) {
              if (!current() || !id.matches(registeredId) || registeredId == target ||
                  !key.matches(trustKey) || trustKey.all { it == '0' }) {
                result.accept(false)
                return
              }
              RemoteVideoSurfaceBridge.bindManagedCrossDesk(selection.lease, selection.linkEpoch,
                registeredId, trustKey, Consumer { accepted -> result.accept(accepted && current()) })
            }
          })
      } catch (_: RuntimeException) { stop(); return }

      try {
        sdk = SundayNativeSessionEntry.startFromOwner(activity, stock, object : SundayNativeSessionEntry.ViewEvents {
          override fun controllerConnected() = Unit
          override fun submittedDimensions(width: Int, height: Int) =
            events.submitted(width, height)
          override fun originalDiagnostic(stage: Int, elapsedMs: Long, values: DoubleArray) =
            events.diagnostic(stage, elapsedMs, values)
          override fun nativeHostAdmitted() {
            if (current()) {
              sdkAdmitted.set(true)
              main.post { if (current() && sdkAdmitted.get()) beginInputObservation() }
            }
          }
          override fun nativeHostRevoked() {
            sdkAdmitted.set(false)
            main.post { endInputObservation() }
          }
          override fun stockCredentialRejected() {
            // Native explicit rejection may immediately be followed by close.
            main.post { forget(selection.peer, target) }
          }
          override fun originalRateBaseline(rate: Int) = events.rateBaseline(rate)
          override fun originalRateResult(ticket: Int, signedRate: Int) = events.rateResult(ticket, signedRate)
          override fun ended() { sdkAdmitted.set(false); main.post { stop() } }
        })
        holder?.let { saved ->
          saved.binding = sdk?.attachSurface(saved.surface)
          if (saved.binding == null) stop()
        }
      } catch (_: RuntimeException) {
        stock.discard()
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
            if (permit) {
              password?.let { remember(selection.peer, target, it); it.fill('\u0000') }
              password = null
              events.nativeInputGranted()
            } else events.nativeInputRevoked()
          }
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
        sdk?.command(op, data) == true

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
      // Cache is populated only after real proof; discard a cached password
      // when stock explicitly rejects it, not merely on an unrelated disconnect.
      if (disposed.get()) return
      close()
      events.ended()
    }

    private fun release() {
      policyDialog?.dismiss()
      policyDialog = null
      val showing = dialog
      dialog = null
      passwordField?.text?.clear()
      passwordField = null
      showing?.dismiss()
      password?.fill('\u0000')
      password = null
      endInputObservation()
      holder = null
      val closing = sdk
      sdk = null
      closing?.close()
    }
  }
}
