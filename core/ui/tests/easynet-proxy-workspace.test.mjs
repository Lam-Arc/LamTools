import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import ProxyWorkspace from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/ProxyWorkspaceView.vue'
import { buildWave, localAddress, namedRegion, nodeDelay, readProxyTraffic, routeView, selectorGroups } from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/proxyPresentation.mjs'

const mounted = []
afterEach(() => { for (const v of mounted.splice(0)) v.unmount() })
const proxies = {
  GLOBAL: { type: 'Selector', all: ['DIRECT', 'Group'], now: 'Group' },
  Group: { type: 'Selector', all: ['日本 · 东京 01', '美国 · 洛杉矶 01', 'No region'], now: '日本 · 东京 01' },
  '日本 · 东京 01': { type: 'VLESS', history: [{ delay: 32 }] },
  '美国 · 洛杉矶 01': { type: 'VLESS', history: [{ delay: 168 }] },
}
function render(overrides = {}) {
  const session = reactive({
    state: { proxy: { running: true, config_saved: true, started_at: '1', traffic: { down: 0, up: 32768 } },
      traffic: { download: 999_000_000, upload: 999_000_000 },
      subscriptions: [
        { id: 'A', host: 'demo.invalid', active: true, saved_at: '2026-12-21T08:00:00Z' },
        { id: 'B', host: 'older.invalid', active: false },
      ] },
    interfaces: [{ ipv4: ['127.0.0.1'] }, { ipv4: ['192.0.2.10'], gateway: ['192.0.2.1'] }],
    interfacesReady: true, proxy: { mode: 'rule', proxies }, busy: '', error: '', notice: '', connectionError: '',
    toggleProxy: vi.fn(), setMode: vi.fn(), selectNode: vi.fn(), optimizeNode: vi.fn(async () => ({ candidates: [] })),
    refresh: vi.fn(), subscriptionJobReady: true, subscriptionJob: null, subscriptionJobRunning: false,
    activateSubscription: vi.fn(async () => ({ state: 'running' })), cancelSubscriptionJob: vi.fn(), retrySubscriptionJob: vi.fn(),
    submitSubscription: vi.fn(async () => ({ state: 'running' })), run: vi.fn(async () => ({})), loadProxy: vi.fn(), ...overrides,
  })
  const view = mount(ProxyWorkspace, { props: { session } })
  mounted.push(view)
  return { view, session }
}
describe('Easy Net reference proxy workspace', () => {
  it('displays only actual proxy samples; literal zero is not missing and no address is guessed', async () => {
    const {view,session}=render()
    expect(view.get('[data-proxy-local-address]').text()).toBe('192.0.2.10')
    expect(view.get('[data-proxy-down]').text()).toBe('0 B/s')
    expect(view.get('[data-proxy-up]').text()).toBe('32.0 KB/s')
    expect(view.find('[data-proxy-wave]').exists()).toBe(false)
    expect(view.get('[data-proxy-route-sub]').text()).toBe('连接按目标地址选择线路')
    expect(view.text()).not.toContain('999')
    expect(session.run).not.toHaveBeenCalled()
    expect(session.toggleProxy).not.toHaveBeenCalled()
    session.state={...session.state, proxy:{...session.state.proxy,traffic:{down:12000,up:1000}}}
    await flushPromises()
    expect(view.find('[data-proxy-wave]').exists()).toBe(true)
    session.state={...session.state, proxy:{running:false, config_saved:true}}
    await flushPromises()
    expect(view.get('[data-proxy-down]').text()).toBe('—')
    expect(view.find('[data-proxy-wave]').exists()).toBe(false)
    expect(view.get('[data-route-kind]').attributes('data-route-kind')).toBe('offline')
  })
  it('retains application-only control, actual groups and removes duplicate navigation', async () => {
    const {view,session}=render()
    await view.get('[data-proxy-switch]').trigger('click')
    expect(session.toggleProxy).toHaveBeenCalledTimes(1)
    await view.get('[data-proxy-route-mode="global"]').trigger('click')
    expect(session.setMode).toHaveBeenCalledWith('global')
    await view.get('[data-proxy-region="america"]').trigger('click')
    expect(view.findAll('[data-node]').map(x=>x.attributes('data-node'))).toEqual(['美国 · 洛杉矶 01'])
    await view.get('[data-node="美国 · 洛杉矶 01"]').trigger('click')
    expect(session.selectNode).toHaveBeenCalledWith('Group','美国 · 洛杉矶 01')
    await view.get('[data-optimize]').trigger('click')
    expect(session.optimizeNode).toHaveBeenCalledWith('Group')
    await view.get('button[aria-label="测试 美国 · 洛杉矶 01 的延迟"]').trigger('click')
    expect(session.run).toHaveBeenCalledWith('proxy.delay',{name:'美国 · 洛杉矶 01'})
    expect(view.find('.px-rail').exists()).toBe(false)
    expect(view.find('[data-proxy-go]').exists()).toBe(false)
    expect(view.get('[data-route-kind]').attributes('data-route-kind')).toBe('rule')
    const modeArea=view.get('[data-proxy-mode]')
    session.state={...session.state, proxy:{running:false,config_saved:true}}
    await flushPromises()
    expect(modeArea.get('[data-proxy-route-mode="rule"]').attributes('disabled')).toBeDefined()
  })
  it('preserves import and existing subscription switch/remove, only when explicitly invoked', async () => {
    const {view,session}=render()
    expect(view.get('[data-active-subscription]').text()).toBe('demo.invalid')
    const sub=view.get('[data-proxy-subscription]')
    const switcher=sub.findAll('button').find(b=>b.text()==='切换')
    await switcher.trigger('click')
    const old=sub.findAll('li').find(x=>x.text().includes('older.invalid'))
    await old.findAll('button').find(b=>b.text()==='切换').trigger('click')
    expect(session.activateSubscription).toHaveBeenCalledWith('B')
    await view.get('[data-proxy-import]').trigger('click')
    expect(view.find('[data-profile-import]').exists()).toBe(true)
    expect(session.run).not.toHaveBeenCalled()
  })
  it('renders genuine count, cancellation and retry without faking a total or completion', async () => {
    const {view,session}=render({
      subscriptionJob: { id: 'job', state: 'running', stage: 'receiving', received_bytes: 4096, total_bytes: null, can_cancel: true },
      subscriptionJobRunning: true,
    })
    expect(view.get('[data-subscription-bytes]').text()).toBe('已接收 4.0 KB，总量未知')
    expect(view.get('progress').attributes('value')).toBeUndefined()
    await view.findAll('button').find(b=>b.text()==='取消任务').trigger('click')
    expect(session.cancelSubscriptionJob).toHaveBeenCalledWith('job')
    session.subscriptionJob = { ...session.subscriptionJob, total_bytes: 8192 }
    await flushPromises()
    expect(view.get('progress').attributes('value')).toBe('4096')
    expect(view.get('[data-subscription-bytes]').text()).toBe('4.0 KB / 8.0 KB · 50%')
    session.subscriptionJob = { id:'job', state:'failed', stage:'starting', saved: true, error: {message:'代理未启动'}, can_retry: true }
    session.subscriptionJobRunning = false
    await flushPromises()
    expect(view.get('[data-subscription-job]').text()).toContain('订阅已保存，代理启动失败')
    expect(view.get('[data-subscription-job] [role="alert"]').text()).toBe('代理未启动')
    await view.findAll('button').find(b=>b.text()==='重试').trigger('click')
    expect(session.retrySubscriptionJob).toHaveBeenCalledWith('job')
    expect(session.run).not.toHaveBeenCalled()
  })
  it('reports unhealthy proxy and does not claim a connected outlet', () => {
    const {view}=render({state:{proxy:{running:true, healthy:false, config_saved:true}}})
    expect(view.get('[data-proxy-switch]').text()).toBe('代理未就绪')
    expect(view.get('[data-route-kind]').attributes('data-route-kind')).toBe('offline')
  })
  it('does not auto-start on an empty profile and does not invent route mode', async () => {
    const {view,session}=render({state:{proxy:{running:false,config_saved:false}},proxy:null,interfaces:[]})
    expect(view.get('[data-proxy-switch]').attributes('disabled')).toBeDefined()
    expect(view.get('[data-proxy-local-address]').text()).toBe('暂无地址')
    expect(view.find('[aria-pressed="true"][data-proxy-route-mode]').exists()).toBe(false)
    expect(view.find('[data-proxy-wave]').exists()).toBe(false)
    expect(session.run).not.toHaveBeenCalled()
  })
  it('handles nested groups, unknown regions, broken series and true DIRECT without fabricating measurements', () => {
    expect(selectorGroups(proxies,'rule').map(([key])=>key)).toEqual(['Group','GLOBAL'])
    expect(selectorGroups(proxies,'global').map(([key])=>key)).toEqual(['GLOBAL','Group'])
    expect(routeView({running:true,mode:'direct',proxies,selectedGroup:'Group'})).toEqual({type:'direct',name:'DIRECT'})
    expect(routeView({running:true,mode:'global',proxies,selectedGroup:'other'}).name).toBe('日本 · 东京 01')
    expect(routeView({running:true,mode:'rule',proxies,selectedGroup:'Group'})).toEqual({type:'rule',name:null})
    expect(nodeDelay(proxies,'GLOBAL')).toBe(32)
    expect(nodeDelay({foo:{now:'foo'}},'foo')).toBeNull()
    expect(namedRegion('private line')).toEqual({flag:null,region:null})
    expect(localAddress([{ipv4:['169.254.0.1'],ipv6:['::1']}])).toBeNull()
    expect(readProxyTraffic({running:true,traffic:{down:0,up:null}})).toEqual({down:0,up:null})
    expect(buildWave([0,null,0])).toBeNull()
    expect(buildWave([8,0,null,0,4])).toHaveLength(2)
  })
})
