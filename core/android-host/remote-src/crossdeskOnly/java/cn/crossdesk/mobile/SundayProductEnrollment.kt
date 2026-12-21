package cn.crossdesk.mobile

import android.os.Looper
import com.lamtools.sunday.core.CrossDeskUiOwner
import com.lamtools.sunday.core.MainActivity
import com.lamtools.sunday.core.RemoteVideoSurfaceBridge
import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import java.util.function.Consumer
import org.json.JSONObject

// This implementation exists only in the original-backend source set; the other
// variant cannot prepare a WSS account. All parameters come from the currently
// bound native Iroh RPC reply, never from Vue, an intent, or application prefs.
internal object SundayProductEnrollment {
  private val pending = AtomicReference<SundayBoundCrossDeskOwner.Registration?>(null)
  private val ownsSource: Boolean by lazy {
    SundayBoundCrossDeskOwner.bindEnrollment { selection ->
      val r = pending.get()
      if (r != null && r.selection == selection && pending.compareAndSet(r, null)) r else null
    }
  }
  private val publicKey = Regex("[0-9a-f]{64}")
  private val actorId = Regex("[0-9A-Za-z_-]{1,61}")

  // Called only on a Rust blocking worker. The original controller creates or
  // reads its own separate installation trust identity on its RTC executor.
  fun nativeTrust(controller: String): String? {
    if (Looper.myLooper() === Looper.getMainLooper() || !actorId.matches(controller)) return null
    val app = MainActivity.current()?.applicationContext ?: return null
    val response = CompletableFuture<String?>()
    NativeSession.pairingInfoOnRtc(app, controller) { info ->
      val key = try {
        val pair = JSONObject(info?.getString("pairing") ?: "")
        pair.getString("public_key").takeIf {
          pair.getString("type") == "crossdesk-pairing" && pair.getInt("version") == 1 &&
          pair.getString("device_id") == controller && publicKey.matches(it) && it.any { c -> c != '0' }
        }
      } catch (_: Exception) { null }
      response.complete(key)
    }
    return try { response.get(5, TimeUnit.SECONDS) } catch (_: Exception) { null }
  }

  fun open(lease: Long, epoch: Long, peer: String, session: String, metadata: String): Boolean {
    if (!RemoteVideoSurfaceBridge.crossDeskScopeCurrent(lease, epoch) || !ownsSource || metadata.length > 6144) return false
    val r = try {
      val m = JSONObject(metadata)
      val realm = m.getString("realm")
      val port = m.getInt("port")
      val id = m.getString("registeredControllerId")
      val destination = m.getString("transmissionId")
      val login = m.getString("registeredWssPublicKey")
      val certificate = if (m.isNull("localSignalCertificate")) null else m.getString("localSignalCertificate")
      if (!Regex("[0-9A-Za-z.-]{1,253}").matches(realm) || port !in 1..65535 ||
        !actorId.matches(id) || !actorId.matches(destination) || !publicKey.matches(login) ||
        login.all { it == '0' } || (certificate != null && (realm != "127.0.0.1" || certificate.length > 4096))) return false
      val selection = CrossDeskUiOwner.Selection(lease, epoch, peer, session)
      val grant = object : SundayBoundCrossDeskOwner.Grant {
        override fun isCurrentPairedSelection() = RemoteVideoSurfaceBridge.crossDeskScopeCurrent(lease, epoch)
        override fun signCurrentRegisteredWssTranscript(transcript: ByteArray): ByteArray? =
          if (isCurrentPairedSelection()) RemoteVideoSurfaceBridge.signCrossDesk(lease, epoch, transcript) else null
        override fun takeVerifiedWssIntent(result: Consumer<String?>) {
          if (isCurrentPairedSelection()) RemoteVideoSurfaceBridge.takeCrossDeskIntent(lease, epoch, result)
          else result.accept(null)
        }
      }
      SundayBoundCrossDeskOwner.Registration(selection, realm, port, id, login, destination, certificate, grant)
    } catch (_: Exception) { return false }
    if (!pending.compareAndSet(null, r)) return false
    return try { CrossDeskUiOwner.open(lease, epoch, peer, session) } finally { pending.compareAndSet(r, null) }
  }
}
