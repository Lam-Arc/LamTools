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
})
