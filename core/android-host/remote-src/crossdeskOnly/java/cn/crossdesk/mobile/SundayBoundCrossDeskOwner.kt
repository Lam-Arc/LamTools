// Privileged host glue for the one staged native AAR. There is no JS registration.
package cn.crossdesk.mobile

import android.view.Surface
import com.lamtools.sunday.core.CrossDeskUiOwner
// 说明：(两种已授权原生查看器共享同一套拖动处理)。
import com.lamtools.sunday.core.viewerCommand
import com.lamtools.sunday.core.MainActivity
import com.lamtools.sunday.core.RemoteVideoSurfaceBridge
import java.util.concurrent.atomic.AtomicBoolean
import java.util.function.Consumer
import org.json.JSONObject

internal class SundayBoundCrossDeskOwner private constructor(
  override val selection: CrossDeskUiOwner.Selection,
  private val realm: String,
  private val port: Int,
  private val registeredControllerId: String,
  private val registeredWssPublicKey: String,
  private val transmissionId: String,
  private val localSignalCertificate: String?,
  private val grant: Grant,
) : CrossDeskUiOwner.PreparedOwner {
  /** Issued only by the authenticated native workbench/WSS provisioning flow. */
  internal interface Grant {
    fun isCurrentPairedSelection(): Boolean
    fun signCurrentRegisteredWssTranscript(transcript: ByteArray): ByteArray?
    // Only after the original signed WSS callback. The enrolled actor
    // returns a one-use intent for the exact live sockets; the Rust link,
    // not the actor, sends it on the current already paired Iroh transport.
    fun takeVerifiedWssIntent(result: Consumer<String?>)
  }

  internal data class Registration(
    val selection: CrossDeskUiOwner.Selection,
    val realm: String,
    val port: Int,
    val controller: String,
    val loginPublicKey: String,
    val transmission: String,
    val localSignalCertificate: String?,
    val grant: Grant,
  )

  internal fun interface Enrollment {
    // The enrolled device's signing actor and registered Windows target
    // must already exist in the true original WSS. Nothing is seeded here.
    fun takeCurrent(selection: CrossDeskUiOwner.Selection): Registration?
  }

  companion object {
    internal fun bindEnrollment(enrollment: Enrollment): Boolean =
      CrossDeskUiOwner.bindRegisteredSource { selection ->
        val r = enrollment.takeCurrent(selection) ?: return@bindRegisteredSource null
        if (r.selection != selection || !r.grant.isCurrentPairedSelection()) return@bindRegisteredSource null
        SundayBoundCrossDeskOwner(selection, r.realm, r.port, r.controller, r.loginPublicKey, r.transmission, r.localSignalCertificate, r.grant)
      }
  }

  override fun current(): Boolean = grant.isCurrentPairedSelection() &&
    RemoteVideoSurfaceBridge.crossDeskScopeCurrent(selection.lease, selection.linkEpoch)

  override fun begin(activity: MainActivity, events: CrossDeskUiOwner.Events): CrossDeskUiOwner.Controller? {
    if (!current()) return null
    val open = AtomicBoolean(true)
    val lease = selection.lease
    val epoch = selection.linkEpoch
    fun stopInput() {
      if (open.compareAndSet(true, false)) RemoteVideoSurfaceBridge.stopCrossDeskInput(lease, epoch)
    }
    val join = SundayNativeSessionEntry.RegisteredJoin(realm, port, registeredControllerId, transmissionId,
      registeredWssPublicKey, localSignalCertificate, object : SundayNativeSessionEntry.Authority {
        override fun current() = this@SundayBoundCrossDeskOwner.current()
        override fun permitsInput() = open.get() && current() && RemoteVideoSurfaceBridge.crossDeskInputAllowed(lease, epoch)
        override fun signRegisteredWss(transcript: ByteArray) =
          if (current()) grant.signCurrentRegisteredWssTranscript(transcript) else null
        override fun authorizeVerifiedWss(completion: Consumer<Boolean>) {
          if (!current()) { completion.accept(false); return }
          grant.takeVerifiedWssIntent { intent ->
            if (intent == null || !current()) completion.accept(false)
            else RemoteVideoSurfaceBridge.approveExactNativeCrossDeskIntent(selection.lease, intent) { accepted ->
              completion.accept(accepted && current())
            }
          }
        }
      })
    val entry = SundayNativeSessionEntry.startFromOwner(activity, join,
      object : SundayNativeSessionEntry.ViewEvents {
        override fun originalDiagnostic(stage: Int, elapsedMs: Long, values: DoubleArray) =
          events.diagnostic(stage, elapsedMs, values)
        override fun controllerConnected() { /* transport alone is never input or visible proof */ }
        override fun originalRateBaseline(rate: Int) = events.rateBaseline(rate)
        override fun originalRateResult(ticket: Int, signedRate: Int) = events.rateResult(ticket, signedRate)
        override fun submittedDimensions(width: Int, height: Int) = events.submitted(width, height)
        // Original media host_info is not input authority. The already paired
        // control link must obtain the live, exact original host trust result.
        override fun ended() {
          stopInput()
          events.ended()
        }
      })
    RemoteVideoSurfaceBridge.observeCrossDeskInput(lease, epoch) { granted ->
      if (open.get() && current()) {
        entry.nativeInputProofChanged()
        val admitted = granted && RemoteVideoSurfaceBridge.crossDeskInputAllowed(lease, epoch)
        entry.observeInputAdmission(admitted)
        if (admitted) events.nativeInputGranted()
        else events.nativeInputRevoked()
      }
    }
    return object : CrossDeskUiOwner.Controller {
      override fun attach(surface: Surface): Any? = entry.attachSurface(surface)
      override fun detach(binding: Any) {
        if (binding is SundayNativeSessionEntry.HolderBinding) entry.detachSurface(binding)
      }
      override fun command(op: String, data: JSONObject): Boolean = entry.viewerCommand(op, data)
      override fun observeRtcClose(done: (Boolean) -> Unit) =
        entry.observeRtcClose { done(it == true) }
      override fun close() {
        stopInput()
        entry.nativeInputProofChanged()
        entry.close()
      }
    }
  }
}
