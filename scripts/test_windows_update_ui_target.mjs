import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mainWebViewTarget } from './windows-update-ui-target.mjs'

const page = (url) => ({ type: 'page', url, webSocketDebuggerUrl: 'ws://127.0.0.1:12345/devtools/page/synthetic' })
test('Windows update driver ignores subtitle, playback and tray surfaces that start first', () => {
  const root = page('http://tauri.localhost/')
  const other = ['/desktop-text.html', '/desktop-play.html', '/ping.html', '/tray.html'].map(p => page('http://tauri.localhost' + p))
  assert.equal(mainWebViewTarget(other), null)
  assert.equal(mainWebViewTarget([...other, root]), root)
})
test('explicit packaged index is valid, lookalike origin and webviews not ready are not', () => {
  const root = page('https://tauri.localhost/index.html?window=main')
  const other = [null, page('about:blank'), page('https://tauri.localhost.invalid/'), page('broken'), { url: root.url, type: 'page' }]
  assert.equal(mainWebViewTarget(other), null)
  assert.equal(mainWebViewTarget([...other, root]), root)
})
