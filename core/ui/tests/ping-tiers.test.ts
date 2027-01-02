/**
 * Production Ping: custom groups activate on selection; the live outer rings
 * drill down through projects and sessions, not the retired settings editor.
 */
import { describe, expect, it, vi } from 'vitest'
import { createPingRuntime, type PingRuntimeDeps } from '@/pet/ping/usePingRuntime.ts'
import { defaultConfig, type PingSectorConfig } from '@/pet/config.ts'

function deps(overrides: Partial<PingRuntimeDeps> = {}): PingRuntimeDeps {
  return {
    config: defaultConfig(),
    overlay: { x: 0, y: 0, width: 1000, height: 1000, scale: 1 },
    monitors: () => [],
    cursor: { x: 500, y: 500 },
    getHost: () => null,
    getClient: () => null,
    save: vi.fn(),
    report: vi.fn(),
    notify: vi.fn(),
    openSessionPicker: vi.fn(),
    customActions: { openSettings: vi.fn() },
    ...overrides,
  }
}

const sector = (item: Partial<PingSectorConfig> & Pick<PingSectorConfig, 'id' | 'kind'>): PingSectorConfig =>
  ({ color: '#fff', enabled: true, icon: '●', label: item.id, ...item })

function pointAt(ring: { x: number; y: number }, radius: number, angle: number) {
  return { x: ring.x + Math.cos(angle) * radius, y: ring.y + Math.sin(angle) * radius }
}

describe('生产 Ping 环', () => {
  it('悬停自定义组不提交；选择组后只在同一个环内打开子项', async () => {
    const input = deps()
    input.config.ping.sectors = [
      sector({ id: 'tools', kind: 'subring', subring: 'tools' }),
      sector({ id: 'settings', kind: 'custom', group: 'tools', action: 'settings' }),
    ]
    const ping = createPingRuntime(input)
    ping.openRing(500, 500)
    const group = pointAt(ping.ring, input.config.ping.radius, -Math.PI / 2)
    ping.onCursorMoved(group.x, group.y)
    expect(ping.tiers.l2.visible).toBe(false)
    expect(input.customActions.openSettings).not.toHaveBeenCalled()
    await ping.commitRing(group.x, group.y)
    expect(ping.ring.parentId).toBe('tools')
    expect(ping.ring.sectors.map(item => item.id)).toEqual(['settings'])
    const leaf = pointAt(ping.ring, input.config.ping.radius, -Math.PI / 2)
    await ping.commitRing(leaf.x, leaf.y)
    expect(input.customActions.openSettings).toHaveBeenCalledOnce()
    expect(ping.ring.visible).toBe(false)
  })

  it('悬停切换会话，逐层读取项目和会话；提交只更新精确的选中目标', async () => {
    const setPingTarget = vi.fn()
    const input = deps({
      getHost: () => ({ setPingTarget }) as unknown as ReturnType<PingRuntimeDeps['getHost']>,
      listProjects: async () => [{ id: 'p', name: '项目' }],
      listSessions: vi.fn(async () => [{ id: 's', title: '会话' }]),
    })
    input.config.ping.sectors = [sector({ id: 'switch', kind: 'switch' })]
    const ping = createPingRuntime(input)
    ping.openRing(500, 500)
    const parent = pointAt(ping.ring, input.config.ping.radius, Math.PI / 2)
    ping.onCursorMoved(parent.x, parent.y)
    await vi.waitFor(() => expect(ping.tiers.l2.visible).toBe(true))
    expect(ping.tiers.expanded).toBe('switch')
    const { l2 } = ping.tiers
    const project = pointAt(ping.ring, l2.radius, l2.start + l2.slots[0] / 2)
    ping.onCursorMoved(project.x, project.y)
    await vi.waitFor(() => expect(ping.tiers.l3.visible).toBe(true))
    expect(input.listSessions).toHaveBeenCalledWith('p')
    expect(setPingTarget).not.toHaveBeenCalled()
    const { l3 } = ping.tiers
    const session = pointAt(ping.ring, l3.radius, l3.start + l3.slots[0] / 2)
    ping.onCursorMoved(session.x, session.y)
    expect(ping.tiers.l3.hovered).toBe('session:s')
    await ping.commitRing(session.x, session.y)
    expect(setPingTarget).toHaveBeenCalledExactlyOnceWith('p', 's')
    expect(input.save).toHaveBeenCalledOnce()
    expect(ping.ring.visible).toBe(false)
  })

  it('松开切换会话父项只收起，不会选择一个未确认的项目', async () => {
    const input = deps({ listProjects: async () => [{ id: 'p', name: '项目' }] })
    input.config.ping.sectors = [sector({ id: 'switch', kind: 'switch' })]
    const ping = createPingRuntime(input)
    ping.openRing(500, 500)
    const parent = pointAt(ping.ring, input.config.ping.radius, Math.PI / 2)
    ping.onCursorMoved(parent.x, parent.y)
    await vi.waitFor(() => expect(ping.tiers.l2.visible).toBe(true))
    await ping.commitRing(parent.x, parent.y)
    expect(ping.ring.visible).toBe(false)
    expect(ping.tiers.l2.visible).toBe(false)
    expect(input.save).not.toHaveBeenCalled()
    expect(input.openSessionPicker).not.toHaveBeenCalled()
  })
  it('会话子环对齐同侧水平轴，而不是随最上方或最下方项目倾斜', async () => {
    const setPingTarget = vi.fn()
    const input = deps({
      getHost: () => ({ setPingTarget }) as unknown as ReturnType<PingRuntimeDeps['getHost']>,
      listProjects: async () => Array.from({ length: 7 }, (_, i) => ({ id: 'p' + i, name: '项目' + i })),
      listSessions: async projectId => Array.from({ length: 6 }, (_, i) => ({ id: projectId + 's' + i, title: '会话' + i })),
    })
    input.config.ping.sectors = [sector({ id: 'switch', kind: 'switch' })]
    for (let i = 0; i < 7; i++) {
      const ping = createPingRuntime(input)
      ping.openRing(500, 500)
      const parent = pointAt(ping.ring, input.config.ping.radius, Math.PI / 2)
      ping.onCursorMoved(parent.x, parent.y)
      await vi.waitFor(() => expect(ping.tiers.l2.visible).toBe(true))
      const { l2, l3 } = ping.tiers
      const a = l2.start + l2.slots.slice(0, i).reduce((sum, v) => sum + v, 0) + l2.slots[i] / 2
      const project = pointAt(ping.ring, l2.radius, a)
      ping.onCursorMoved(project.x, project.y)
      await vi.waitFor(() => expect(l3.projectId).toBe('p' + i))
      expect(Math.sin(l3.start + l3.span / 2)).toBeCloseTo(0, 8)
      expect(l3.radius - l3.width / 2).toBeCloseTo(l2.radius + l2.width / 2 + 8, 8)
      // Actual ray hit-testing and selected target, including edge projects.
      const session = pointAt(ping.ring, l3.radius, l3.start + l3.slots[0] / 2)
      ping.onCursorMoved(session.x, session.y)
      expect(l3.hovered).toBe('session:p' + i + 's0')
      await ping.commitRing(session.x, session.y)
      expect(setPingTarget).toHaveBeenLastCalledWith('p' + i, 'p' + i + 's0')
    }
    expect(setPingTarget).toHaveBeenCalledTimes(7)
  })

  it('快速切换项目时，较旧请求不得覆盖水平会话环或已关闭的轮盘', async () => {
    const waiting = new Map<string, (s: {id: string, title: string}[]) => void>()
    const input = deps({
      listProjects: async () => [{id: 'a', name: 'A'}, {id: 'b', name: 'B'}],
      listSessions: id => new Promise(resolve => waiting.set(id, resolve)),
    })
    input.config.ping.sectors = [sector({ id: 'switch', kind: 'switch' })]
    const ping = createPingRuntime(input)
    ping.openRing(500,500)
    const parent = pointAt(ping.ring, input.config.ping.radius, Math.PI/2)
    ping.onCursorMoved(parent.x,parent.y)
    await vi.waitFor(() => expect(ping.tiers.l2.visible).toBe(true))
    const {l2,l3} = ping.tiers
    for (let i=0;i<2;i++) {
      const p = pointAt(ping.ring,l2.radius,l2.start+l2.slots[0]*i+l2.slots[i]/2)
      ping.onCursorMoved(p.x,p.y)
    }
    waiting.get('b')!([{id:'bs',title:'B session'}])
    await vi.waitFor(() => expect(l3.projectId).toBe('b'))
    waiting.get('a')!([{id:'as',title:'A session'}])
    await Promise.resolve()
    expect(l3.projectId).toBe('b')
    ping.cancelRing()
    expect(l3.visible).toBe(false)
  })

})
