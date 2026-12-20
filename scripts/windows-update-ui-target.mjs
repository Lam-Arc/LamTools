/** Tauri launches auxiliary surfaces before and alongside the main WebView. */
export function mainWebViewTarget(rows) {
  if (!Array.isArray(rows)) return null
  for (const tab of rows) {
    if (tab?.type !== 'page' || typeof tab.webSocketDebuggerUrl !== 'string') continue
    try {
      const url = new URL(tab.url)
      if (['http:', 'https:'].includes(url.protocol)
        && url.hostname === 'tauri.localhost'
        && ['/', '/index.html'].includes(url.pathname)) return tab
    } catch { /* Startup targets can temporarily lack an address. */ }
  }
  return null
}
