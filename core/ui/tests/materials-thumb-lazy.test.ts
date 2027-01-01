import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import MaterialsView from '../src/components/MaterialsView.vue'
import type { TransportHttpRequest, TransportHttpResponse } from '../src/transport'

/**
 * user:“把这个做成按需加载”+(资料库只给滚进视野的卡片取封面)。
 * user:“当库这种资源消耗极大的页面分屏哪怕处于隐藏状态，也在不停的消耗资源”
 * +(分屏用 v-show 保活，隐藏的库页不能继续跟着成果信号重载)。
 */

class FakeIntersectionObserver {
  static instances: FakeIntersectionObserver[] = []
  observed: Element[] = []
  private callback: IntersectionObserverCallback

  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback
    FakeIntersectionObserver.instances.push(this)
  }

  observe(element: Element): void { this.observed.push(element) }
  unobserve(element: Element): void { this.observed = this.observed.filter(item => item !== element) }
  disconnect(): void { this.observed = [] }
  takeRecords(): IntersectionObserverEntry[] { return [] }
  root = null
  rootMargin = ''
  thresholds = []

  emit(element: Element, visible: boolean): void {
    this.callback([{ isIntersecting: visible, target: element } as IntersectionObserverEntry], this as never)
  }
}

const settle = async () => { for (let i = 0; i < 15; i += 1) await Promise.resolve() }
const wait = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

function imageArtifacts(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    artifact_id: `a${index}`,
    name: `shot${index}.png`,
    kind: 'image',
    mime_type: 'image/png',
    path: `workspace://shot${index}.png`,
    role: 'deliverable',
    source: 'agent_generated',
    availability: 'available',
  }))
}

function setup(artifacts = imageArtifacts(6)) {
  // user:“优化现有的，但是不加新功能”+(缩略图参数与延迟回包均按实际传输接口检查。)
  const request = vi.fn(async (_input: TransportHttpRequest): Promise<TransportHttpResponse> => ({
    status: 200,
    headers: { 'content-type': 'image/jpeg' },
    body: new Uint8Array([1, 2, 3]),
  }))
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'artifact.list') return { artifacts }
    if (method === 'artifact.stats') return { count: artifacts.length, bytes: 0 }
    return {}
  })
  const wrapper = mount(MaterialsView, {
    props: { projectId: 'p', requestRpc, transport: { request } } as never,
  })
  const listCalls = () => requestRpc.mock.calls.filter(([method]) => method === 'artifact.list').length
  return { wrapper, request, requestRpc, listCalls }
}

describe('MaterialsView lazy thumbnails', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    FakeIntersectionObserver.instances = []
  })

  it('only requests a cover after its card scrolls into view', async () => {
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:thumb'), revokeObjectURL: vi.fn() }))

    const { wrapper, request } = setup()
    await settle()

    const cards = wrapper.findAll('[data-material]')
    expect(cards).toHaveLength(6)
    // 没有任何卡片进入视野时，一张封面都不该取。
    expect(request).not.toHaveBeenCalled()

    const cardObserver = FakeIntersectionObserver.instances.find(item => item.observed.some(node => node.matches?.('[data-material]')))
    expect(cardObserver).toBeTruthy()
    cardObserver!.emit(cards[2].element, true)
    await settle()

    expect(request).toHaveBeenCalledTimes(1)
    const sent = request.mock.calls[0][0]
    expect(sent.path).toContain('thumb=1')
    expect(sent.path).toContain('a2')

    wrapper.unmount()
  })

  it('pauses reloads while the pane is hidden and catches up once shown', async () => {
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:thumb'), revokeObjectURL: vi.fn() }))

    const { wrapper, listCalls } = setup()
    await settle()
    const afterMount = listCalls()

    const rootObserver = FakeIntersectionObserver.instances.find(item => item.observed.some(node => node.matches?.('[data-materials-view]')))
    expect(rootObserver).toBeTruthy()
    const root = wrapper.get('[data-materials-view]').element

    // 分屏把这一页 v-show 藏起来：成果信号不该再触发取数。
    rootObserver!.emit(root, false)
    await wrapper.setProps({ artifactSignal: { method: 'core/runItem', payload: { artifacts: [{ artifact_id: 'a1' }] } } })
    await wait(500)
    await settle()
    expect(listCalls()).toBe(afterMount)

    // 重新出现：补一次刷新，且只补一次。
    rootObserver!.emit(root, true)
    await settle()
    expect(listCalls()).toBe(afterMount + 1)

    wrapper.unmount()
  })

  it('refreshes only the changed cover after artifact content is updated', async () => {
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    let counter = 0
    const revoked = vi.fn()
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => `blob:thumb-${++counter}`), revokeObjectURL: revoked }))
    const artifacts = imageArtifacts(2)
    Object.assign(artifacts[0], { updated_at: 'before' })
    const { wrapper, request } = setup(artifacts)
    try {
      await settle()
      const cards = wrapper.findAll('[data-material]')
      const observer = FakeIntersectionObserver.instances.find(item => item.observed.includes(cards[0].element))!
      observer.emit(cards[0].element, true)
      observer.emit(cards[1].element, true)
      await settle()
      expect(request).toHaveBeenCalledTimes(2)
      Object.assign(artifacts[0], { updated_at: 'after' })
      await wrapper.setProps({ artifactSignal: { method: 'artifact.changed', payload: { artifact_id: 'a0' } } })
      await wait(500)
      await settle()
      const revised = wrapper.findAll('[data-material]')
      expect(observer.observed).toContain(revised[0].element)
      expect(observer.observed).not.toContain(revised[1].element)
      expect(revoked).toHaveBeenCalledTimes(1)
      observer.emit(revised[0].element, true)
      await settle()
      expect(request).toHaveBeenCalledTimes(3)
      const sent = request.mock.calls[2][0]
      expect(sent.path).toContain('a0')
      expect(sent.cache).toBe('no-cache')
    } finally { wrapper.unmount() }
  })

  it('does not publish an older thumbnail request after a newer version arrives', async () => {
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver)
    const create = vi.fn(() => 'blob:new')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: create, revokeObjectURL: vi.fn() }))
    const artifacts = imageArtifacts(1)
    Object.assign(artifacts[0], { updated_at: 'before' })
    const { wrapper, request } = setup(artifacts)
    let finishOld!: (value: TransportHttpResponse) => void
    request.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve }))
    try {
      await settle()
      const card = wrapper.get('[data-material]').element
      const observer = FakeIntersectionObserver.instances.find(item => item.observed.includes(card))!
      observer.emit(card, true)
      await settle()
      Object.assign(artifacts[0], { updated_at: 'after' })
      await wrapper.setProps({ artifactSignal: { method: 'artifact.changed', payload: { artifact_id: 'a0' } } })
      await wait(500)
      await settle()
      const revised = wrapper.get('[data-material]').element
      expect(observer.observed).toContain(revised)
      observer.emit(revised, true)
      await settle()
      expect(create).toHaveBeenCalledTimes(1)
      finishOld({ status: 200, headers: { 'content-type': 'image/jpeg' }, body: new Uint8Array([9]) })
      await settle()
      expect(create).toHaveBeenCalledTimes(1)
    } finally {
      finishOld?.({ status: 404, headers: {}, body: new Uint8Array() })
      wrapper.unmount()
    }
  })

})
