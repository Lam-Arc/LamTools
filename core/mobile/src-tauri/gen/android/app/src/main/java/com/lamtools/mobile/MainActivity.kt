package com.lamtools.mobile

import android.content.Context
import android.os.Bundle
import android.webkit.WebView
import androidx.activity.OnBackPressedCallback
import androidx.activity.enableEdgeToEdge

private object RustTlsVerifier {
  init {
    System.loadLibrary("sunday_mobile_lib")
  }

  external fun initialize(context: Context)
}

class MainActivity : TauriActivity() {
  override fun onCreate(savedInstanceState: Bundle?) {
    // Rust must be loaded before Tauri's onCreate starts the native runtime.
    RustTlsVerifier.initialize(applicationContext)
    enableEdgeToEdge()
    super.onCreate(savedInstanceState)
  }

  override fun onWebViewCreate(webView: WebView) {
    super.onWebViewCreate(webView)
    // user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(系统返回先关闭弹窗或回上一页)。
    onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
      override fun handleOnBackPressed() {
        webView.evaluateJavascript("!window.dispatchEvent(new CustomEvent('sunday:back', { cancelable: true }))") { handled ->
          if (isFinishing || isDestroyed) return@evaluateJavascript
          if (handled != "true") {
            if (webView.canGoBack()) webView.goBack() else moveTaskToBack(true)
          }
        }
      }
    })
  }
}
