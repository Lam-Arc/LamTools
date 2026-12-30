import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import ManagedDownloads from '@/components/ManagedDownloads.vue'
import OnboardingVoiceSetup from '@/components/OnboardingVoiceSetup.vue'
import { coreUpdateStateKey, useCoreUpdateState } from '@/composables/useCoreUpdateState'

const { native, quit } = vi.hoisted(() => ({ native: vi.fn(), quit: vi.fn() }))
vi.mock('@/split/native', () => ({ hasSplitNative: () => true, splitNative: native }))
vi.mock('@/helpers/update', () => ({ quitApp: quit, getAppVersion: vi.fn(), openUpdatePage: vi.fn() }))
vi.mock('@/helpers/update.ts', () => ({ quitApp: quit, getAppVersion: vi.fn(), openUpdatePage: vi.fn() }))
afterEach(() => { vi.clearAllMocks(); vi.restoreAllMocks(); vi.useRealTimers() })

it('attaches to the one STT transfer started in onboarding and never restarts it on reopen', async () => {
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {})
  let running = false
  native.mockImplementation(async (method, { request }) => {
    if (method !== 'native_dictation') return { trained: { available: true, ready: false, bytes: 5 }, setup: { state: 'ready' } }
    if (request.kind === 'install') { expect(running).toBe(false); running = true }
    return { busy: running, phase: 'download', pack: 'mixed', ready: [], downloads: { mixed: 100_000_000 },
      downloadReceivedBytes: running ? 45_000_000 : 0, downloadTotalBytes: running ? 100_000_000 : 0 }
  })
  const intro = mount(OnboardingVoiceSetup)
  await flushPromises()
  await intro.get('[data-voice-module="recognition"] button').trigger('click')
  await flushPromises()
  intro.unmount()
  const requestRpc = vi.fn().mockResolvedValue({ ok: true, state: 'idle' })
  const panel = mount(ManagedDownloads, { props: { visible: true, requestRpc } })
  try {
    await flushPromises()
    expect(panel.get('[data-download-id="recognition"] progress').attributes('value')).toBe('45000000')
    expect(panel.get('[data-download-id="recognition"] button').text()).toBe('停止')
    await panel.setProps({ visible: false })
    await panel.setProps({ visible: true })
    await flushPromises()
    expect(native.mock.calls.filter(([, args]) => args.request.kind === 'install')).toHaveLength(1)
    expect(requestRpc.mock.calls.every(([name]) => name === 'update.status')).toBe(true)
  } finally { panel.unmount() }
})

it('does not display or cancel training as a download and only cancels workshop preparation', async () => {
  let training = false
  native.mockImplementation(async (_method, { request }) => {
    if (request.kind === 'workshop_cancel_prepare') return { busy: true, setup: { state: 'preparing', phase: 'extract' } }
    return { busy: true, ready: [], setup: training ? { state: 'ready' } : { state: 'preparing', phase: 'extract' } }
  })
  const panel = mount(ManagedDownloads, { props: { visible: true, requestRpc: vi.fn().mockResolvedValue({ ok: true, state: 'idle' }) } })
  try {
    await flushPromises()
    const workshop = panel.get('[data-download-id="workshop"]')
    expect(workshop.text()).toContain('正在解包')
    expect(workshop.find('progress').exists()).toBe(false)
    await workshop.get('button').trigger('click')
    await flushPromises()
    expect(native.mock.calls.filter(([, args]) => args.request.kind.includes('cancel')).map(([, args]) => args.request))
      .toEqual([{ kind: 'workshop_cancel_prepare' }])
    training = true
    await panel.setProps({ visible: false })
    await panel.setProps({ visible: true })
    await flushPromises()
    expect(workshop.text()).toContain('工坊正在训练')
    expect(workshop.find('button').exists()).toBe(false)
  } finally { panel.unmount() }
})

it('reads an in-flight update without starting, and only installs after explicit click and native verification', async () => {
  vi.useFakeTimers()
  native.mockResolvedValue({ ready: [], trained: { available: true, ready: false }, setup: { state: 'ready' } })
  let state = 'downloading'
  const requestRpc = vi.fn().mockImplementation(async (name) => {
    if (name === 'update.status') return { ok: true, state, received: 7, total: 100000000, version: '0.4.3' }
    if (name === 'update.install') return { ok: true, quit: true }
    throw new Error(name)
  })
  quit.mockResolvedValue(true)
  const panel = mount(ManagedDownloads, { props: { visible: true, requestRpc } })
  try {
    await flushPromises()
    const row = panel.get('[data-download-id="update"]')
    expect(row.get('button').text()).toBe('停止')
    expect(requestRpc.mock.calls.some(([name]) => name === 'update.download' || name === 'update.install')).toBe(false)
    state = 'verified'
    await panel.setProps({ visible: false }); await panel.setProps({ visible: true }); await vi.advanceTimersByTimeAsync(410); await flushPromises()
    expect(row.get('button').text()).toBe('安装更新')
    await row.get('button').trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.filter(([name]) => name === 'update.install')).toEqual([['update.install', {}]])
    expect(quit).toHaveBeenCalledOnce()
  } finally { panel.unmount() }
})

it('shares the settings offer and the one transfer poll across the download tab', async () => {
  vi.useFakeTimers()
  native.mockResolvedValue({ ready: [], trained: { available: true, ready: false }, setup: { state: 'ready' } })
  let verified = false
  const requestRpc = vi.fn(async (method: string) => {
    switch (method) {
      case 'update.check': return { status: 'update_available', latest_version: '0.4.3', install_supported: true, offer_id: 'checked-a' }
      case 'update.download': return { ok: true, state: 'downloading', received: 10, total: 100 }
      case 'update.status': return { ok: true, state: verified ? 'verified' : 'downloading', received: 25, total: 100 }
      default: throw new Error(method)
    }
  })
  const shared = useCoreUpdateState(requestRpc)
  await shared.check() // checked in the settings view, before entering the download tab
  const pending = shared.downloadInstaller()
  const panel = mount(ManagedDownloads, {
    props: { visible: true, requestRpc },
    global: { provide: { [coreUpdateStateKey]: shared } },
  })
  try {
    await flushPromises()
    expect(panel.get('[data-download-id="update"] progress').attributes('value')).toBe('25')
    await panel.setProps({ visible: false })
    await panel.setProps({ visible: true })
    await flushPromises()
    expect(requestRpc.mock.calls.filter(([method]) => method === 'update.check')).toHaveLength(1)
    expect(requestRpc.mock.calls.filter(([method]) => method === 'update.status')).toHaveLength(1)
    expect(requestRpc.mock.calls.filter(([method]) => method === 'update.download')).toEqual([['update.download', { offer_id: 'checked-a' }]])
    verified = true
    await vi.advanceTimersByTimeAsync(410)
    expect(await pending).toBe(true)
    expect(shared.hostProgress.value?.state).toBe('verified')
  } finally { panel.unmount() }
})
