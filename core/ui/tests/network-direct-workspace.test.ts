import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount as mountVue } from '@vue/test-utils'
import plugin from '../../src/lamtools_core/plugins/bundled/network-exploration/plugin.json'
import { mount } from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/page.mjs'
import NetworkApp from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/NetworkApp.vue'
import { setUiLanguage } from '../src/i18n/index.ts'
import { EASYNET_DIRECT_PAGES, easyNetPageTitle, isEasyNetPage, legacyEasyNetTarget } from '../src/split/easyNetPage.ts'
import { pluginPageKey } from '../src/plugins/pages.ts'

const snapshot = {
  revision: 18,
  settings: { mode: 'local', sample_seconds: 5, download: {} },
  proxy: { running: false, config_saved: true },
  subscriptions: [{ id: 'saved', active: true, host: 'Existing subscription' }],
  downloads: [{ gid: 'old', filename: 'existing-download.zip', status: 'complete', totalLength: '512', completedLength: '512' }],
  reports: [], history: [], events: [], transactions: [], rules: [], automations: [],
}
const windows: Array<() => void> = []
afterEach(() => {
  for (const dispose of windows.splice(0)) dispose()
  sessionStorage.clear()
  setUiLanguage('zh-CN')
  document.body.replaceChildren()
})

function readOnlyBackend() {
  const permitted = new Set(['easynet.status', 'easynet.system.inspect', 'easynet.interfaces', 'easynet.lan', 'easynet.connections'])
  return vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'easynet.proxy.subscription_job' && params?.action === 'status') return {}
    if (!permitted.has(method)) throw Error('Unexpected request: '+method)
    return method === 'easynet.status' ? snapshot : {}
  })
}

describe('standalone EasyNet workspace pages', () => {
  it('resolves all nine features from the published catalog without a new overview entry', () => {
    expect(plugin.ui.pages.slice(1).map(({ id, title }) => [id, title])).toEqual(EASYNET_DIRECT_PAGES.map(({ id, label }) => [id, label]))
    expect(plugin.ui.pages[0]).toMatchObject({ id: 'network', navigation: false })
    expect(plugin.ui.pages.every(page => page.entry === './ui/index.html')).toBe(true)
    for (const page of plugin.ui.pages) {
      const tab = { kind: 'plugin' as const, resource: pluginPageKey(plugin.name, page.id) }
      expect(isEasyNetPage(tab)).toBe(true)
    }
    expect(legacyEasyNetTarget('network')?.id).toBe('network-dns')
    expect(legacyEasyNetTarget('traffic')?.id).toBe('connections')
    expect(legacyEasyNetTarget('settings')?.id).toBe('acceleration')
    expect(legacyEasyNetTarget('ordinary-tab')).toBeUndefined()
    for (const lang of ['en', 'ja', 'zh-TW'] as const) {
      setUiLanguage(lang)
      expect(easyNetPageTitle({ plugin: plugin.name, id: 'proxy' }, '代理')).toBe({ en: 'Proxy', ja: 'プロキシ', 'zh-TW': '代理' }[lang])
      expect(easyNetPageTitle({ plugin: plugin.name, id: 'proxy' }, 'My caption')).toBe('My caption')
      expect(easyNetPageTitle({ plugin: 'unrelated', id: 'proxy' }, '代理')).toBe('代理')
    }
  })

  it('shows all nine real bundled views directly and retains the same backend data on reentry', async () => {
    const rpc = readOnlyBackend()
    const render = async (id: string) => {
      const host = document.createElement('div'); document.body.append(host)
      const controller = new AbortController()
      const dispose = mount(host, { pageId: id, rpc, visible: true, signal: controller.signal })
      windows.push(dispose)
      await flushPromises()
      const body = host.querySelector(id === 'proxy' ? '.px-main' : '.nx2-body')!
      expect(body.textContent!.length).toBeGreaterThan(10)
      expect(host.querySelector('[data-easynet-page]')!.getAttribute('data-easynet-page')).toBe(id)
      expect(host.querySelector('.nx2-rail, .nx2-settings-tabs')).toBeNull()
      return { host, dispose }
    }
    async function assertHistory(host: HTMLElement) {
      const completed = [...host.querySelectorAll<HTMLButtonElement>('.download-file-toolbar [role=radio]')]
        .find(button => button.textContent?.includes('已完成'))
      expect(completed?.textContent).toContain('1')
      completed!.click()
      await flushPromises()
      expect(host.textContent).toContain('existing-download.zip')
    }
    for (const { id, label } of EASYNET_DIRECT_PAGES) {
      const { host, dispose } = await render(id)
      expect(host.querySelector('h1')?.textContent).toBe(label)
      if (id === 'proxy') {
        expect(host.textContent).toContain('Existing subscription')
        expect(host.querySelector('[data-proxy-switch]')?.getAttribute('aria-checked')).toBe('false')
      }
      if (id === 'transfer') await assertHistory(host)
      if (id === 'network-dns') expect(host.querySelector('[data-easynet-section]')?.getAttribute('data-easynet-section')).toBe('network')
      dispose(); await flushPromises()
    }
    const { host } = await render('transfer')
    await assertHistory(host)
    expect(rpc.mock.calls.map(([method]) => method)).not.toEqual([])
    expect(rpc.mock.calls.filter(([method, params]) =>
      !/^(easynet\.(status|system\.inspect|interfaces|lan|connections))$/.test(method)
      && !(method === 'easynet.proxy.subscription_job' && params?.action === 'status'))).toEqual([])
  })

  it('uses the workspace navigation for a cross-link, and old tabs still resolve legacy routes', async () => {
    const rpc = readOnlyBackend(), openPage = vi.fn()
    const direct = mountVue(NetworkApp, { props: { context: { pageId: 'acceleration', rpc, visible: true, openPage } } })
    windows.push(() => direct.unmount())
    await flushPromises()
    expect(direct.find('[data-easynet-section="acceleration"]').exists()).toBe(true)
    const records = direct.findAll('button').find(button => button.text().includes('查看记录'))!
    await records.trigger('click')
    expect(openPage).toHaveBeenCalledWith('advanced')
    expect(direct.get('h1').text()).toBe('加速')
    expect(direct.get('.en-heading p').text()).toContain('Windows')
    direct.unmount()
    sessionStorage.setItem('easynet:page', 'proxy')
    const legacy = mountVue(NetworkApp, { props: { context: { pageId: 'network', rpc, visible: true } } })
    windows.push(() => legacy.unmount())
    await flushPromises()
    expect(legacy.find('[data-easynet-page="network"]').find('.nx2-rail').exists()).toBe(true)
    expect(legacy.find('[data-easynet-section="proxy"]').exists()).toBe(true)
    expect(sessionStorage.getItem('easynet:page')).toBeNull()
  })
})
