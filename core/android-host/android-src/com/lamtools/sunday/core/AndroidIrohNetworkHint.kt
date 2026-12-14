package com.lamtools.sunday.core

import android.Manifest
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.os.Handler
import android.os.Looper
import androidx.annotation.Keep
import java.lang.ref.WeakReference

/** An OS default-network edge is a hint to the existing Iroh endpoint only. */
@Keep
internal object AndroidIrohNetworkHint {
  private const val ENTER = 1
  private const val CHANGED = 2
  private const val LEAVE = 3

  private external fun nativeSignal(operation: Int, foreground: Long): Boolean

  private val main = Handler(Looper.getMainLooper())
  private var serial = 0L
  private var active: Registration? = null
  // Kept in memory for one whole process to notice a change while paused.
  // Network is used only as an opaque equality value, never read or transmitted.
  private val previous = DefaultEdge<Network>()

  internal fun start(activity: MainActivity) {
    if (Build.VERSION.SDK_INT < 26 || Looper.myLooper() !== Looper.getMainLooper()) return
    if (active?.owner?.get() === activity) return
    active?.let(::detach)
    if (activity.checkSelfPermission(Manifest.permission.ACCESS_NETWORK_STATE) != PackageManager.PERMISSION_GRANTED) {
      previous.clear()
      return
    }
    val manager = activity.applicationContext.getSystemService(ConnectivityManager::class.java) ?: return
    if (serial == Long.MAX_VALUE) return
    val foreground = ++serial
    // Sample before registration so a newer snapshot cannot overtake older
    // callback messages already queued on the same main Handler. A failed
    // snapshot still permits the ordered Android notifications to work.
    val sample = try { StartupSample(manager.activeNetwork) } catch (_: RuntimeException) { null }
    val lease = Registration(WeakReference(activity), manager, foreground)
    active = lease
    try {
      manager.registerDefaultNetworkCallback(lease, main)
    } catch (_: RuntimeException) {
      detach(lease)
      return
    }
    // JAVA foreground startup and APP/P2pState publication are independent.
    // A cold false ENTER must not disable the registered Android observer.
    lease.nativeEntered = send(ENTER, foreground)
    // On resume there may be no initial onLost for a previously seen default.
    // This snapshot is not a second attempt to establish native ownership:
    // only a later genuine callback edge can retry that cold ENTER.
    sample?.let { publish(lease, previous.replace(it.network), retryOnEdge = false) }
  }

  internal fun stop(activity: MainActivity) {
    if (Looper.myLooper() !== Looper.getMainLooper()) return
    active?.takeIf { it.owner.get() === activity }?.let(::detach)
  }

  private fun detach(lease: Registration) {
    if (active !== lease) return
    active = null
    if (lease.nativeEntered) send(LEAVE, lease.foreground)
    try { lease.manager.unregisterNetworkCallback(lease) } catch (_: RuntimeException) {
      // Fail silently if permission disappeared or Android already removed it.
    }
  }

  private fun publish(lease: Registration, changed: Boolean, retryOnEdge: Boolean) {
    if (active !== lease || !changed) return
    if (!lease.nativeEntered && retryOnEdge) lease.nativeEntered = send(ENTER, lease.foreground)
    if (lease.nativeEntered) send(CHANGED, lease.foreground)
  }

  private fun send(operation: Int, foreground: Long): Boolean =
    try { nativeSignal(operation, foreground) } catch (_: UnsatisfiedLinkError) { false }

  private data class StartupSample(val network: Network?)

  private class Registration(
    val owner: WeakReference<MainActivity>,
    val manager: ConnectivityManager,
    val foreground: Long,
  ) : ConnectivityManager.NetworkCallback() {
    var nativeEntered = false
    override fun onAvailable(network: Network) {
      if (active === this) publish(this, previous.replace(network), retryOnEdge = true)
    }
    override fun onLost(network: Network) {
      if (active === this) publish(this, previous.lose(network), retryOnEdge = true)
    }
  }

  private class DefaultEdge<T> {
    private var known = false
    private var selected: T? = null

    fun replace(next: T?): Boolean {
      val changed = known && selected != next
      known = true
      selected = next
      return changed
    }

    fun lose(old: T): Boolean = known && selected == old && replace(null)
    fun clear() { known = false; selected = null }
  }
}
