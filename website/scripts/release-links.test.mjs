// user:“优化现有的，但是不加新功能”+(核对下载按钮的实际地址和预览版本，不下载任何安装包。)
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

const root = fileURLToPath(new URL('../', import.meta.url))
const html = await readFile(new URL('../preview.html', import.meta.url), 'utf8')
const desktop = JSON.parse(await readFile(new URL('../../core/desktop/package.json', import.meta.url), 'utf8'))

async function inspect(overrides, run) {
  const keys = ['VITE_SUNDAY_VERSION', 'VITE_WINDOWS_DOWNLOAD_URL', 'VITE_ANDROID_DOWNLOAD_URL',
    'VITE_LINUX_VERSION', 'VITE_LINUX_APPIMAGE_URL', 'VITE_LINUX_DEB_URL']
  const saved = keys.map(name => [name, process.env[name]])
  for (const name of keys) process.env[name] = ''
  Object.assign(process.env, overrides)
  let site
  try {
    site = await createServer({
      root, appType: 'custom', logLevel: 'error', envDir: false,
      server: { middlewareMode: true, hmr: false, ws: false, watch: null },
      optimizeDeps: { noDiscovery: true, include: [] },
    })
    await run(site)
  } finally {
    await site?.close()
    for (const [name, value] of saved) {
      if (value === undefined) delete process.env[name]
      else process.env[name] = value
    }
  }
}

async function links(site) {
  const { default: Download } = await site.ssrLoadModule('/src/components/Download.vue')
  const content = await renderToString(createSSRApp(Download, { theme: 'ivory' }))
  return Array.from(content.matchAll(/href="([^"]+)"/g), m => m[1])
}

test('both Linux assets belong to their versioned release, independently of the Windows release', () =>
  inspect({}, async site => {
    const urls = await links(site)
    for (const ext of ['AppImage', 'deb']) {
      const url = urls.find(value => value.endsWith('.' + ext))
      const tag = /Sunday_([^/]+)_amd64\./.exec(url)?.[1]
      assert.ok(tag)
      assert.equal(url, `https://github.com/Lam-Arc/LamTools/releases/download/v${tag}/Sunday_${tag}_amd64.${ext}`)
    }
    assert.ok(urls.includes('/downloads/Sunday-latest-x64-setup.exe'))
    assert.ok(urls.includes('https://github.com/Lam-Arc/LamTools/releases/download/android-latest/Sunday-mobile-arm64.apk'))
  }))

test('Linux version and direct asset overrides remain independent', () =>
  inspect({ VITE_LINUX_VERSION: '1.2.3', VITE_LINUX_DEB_URL: '/custom.deb' }, async site => {
    const urls = await links(site)
    assert.ok(urls.includes('https://github.com/Lam-Arc/LamTools/releases/download/v1.2.3/Sunday_1.2.3_amd64.AppImage'))
    assert.ok(urls.includes('/custom.deb'))
  }))

for (const [source, env, expected] of [
  ['source tree', {}, desktop.version],
  ['deployment', { VITE_SUNDAY_VERSION: '1.2.3' }, '1.2.3'],
]) {
  test(`preview metadata and the offline demo agree on the ${source} version`, () =>
    inspect(env, async site => {
      const output = await site.transformIndexHtml('/preview.html', html)
      assert.equal(output.match(/name="sunday-version" content="([^"]+)"/)?.[1], expected)
      const { createWebsiteMockRuntime } = await site.ssrLoadModule('/src/mock/runtime.ts')
      const runtime = createWebsiteMockRuntime()
      try {
        const { serverInfo } = await runtime.transport.request({ kind: 'rpc', method: 'initialize' })
        assert.equal(serverInfo.version, expected)
        const update = await runtime.requestRpc('update.check')
        assert.equal(update.current_version, expected)
        assert.equal(update.latest_version, expected)
      } finally { runtime.close() }
    }))
}
