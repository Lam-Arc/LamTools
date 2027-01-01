import { describe, expect, it } from 'vitest'
import { effectScope, ref } from 'vue'
import { mount } from '@vue/test-utils'
import CoreWorkspaceTabDrawer from '../src/components/CoreWorkspaceTabDrawer.vue'
import { useWorkspace } from '../src/workspace/useWorkspace'
import {
  browserProfileKey,
  isTemporaryProfile,
  permissionLabel,
  permissionPromptTitle,
  permissionResultText,
  profileBadge,
  profileOptions,
  profileRestoreNote,
  restoresOnRestart,
  siteDataHost,
  siteDataKindsArg,
  SITE_DATA_CACHE_TARGETS,
  SITE_DATA_STORAGE_TARGETS,
  siteDataSummary,
  downloadApprovalText,
  downloadStateLabel,
  downloadSummary,
} from '../src/split/browserSession'
import { areasOf, createWorkspace, type WorkspaceModel } from '../src/workspace/model'
import { parseWorkspace, serializeWorkspace } from '../src/workspace/persist'
import { browserTabIcon, browserTabInitial, forgetBrowserTabIcon, setBrowserTabIcon } from '../src/split/browserIcons'

// user:“会话三态与恢复策略”+(前端只做显示与选择；这里盯住「临时标签不恢复」和「同址不同会话不合并」两条)。
describe('browser session profiles', () => {
  it('treats a missing profile as normal', () => {
    expect(browserProfileKey({})).toBe('normal')
    expect(browserProfileKey({ profile: '   ' })).toBe('normal')
    expect(browserProfileKey({ profile: 'incognito' })).toBe('incognito')
  })

  it('never restores temporary tabs but restores normal and custom ones', () => {
    expect(isTemporaryProfile('incognito')).toBe(true)
    expect(restoresOnRestart('incognito')).toBe(false)
    expect(restoresOnRestart(undefined)).toBe(true)
    expect(restoresOnRestart('normal')).toBe(true)
    // 自定义目录是命名 profile：会持久化，按 URL 恢复，并标注目录
    expect(restoresOnRestart('custom:webview2/temp-7')).toBe(true)
    expect(profileRestoreNote('custom:webview2/temp-7')).toBe('webview2/temp-7')
    expect(profileRestoreNote('normal')).toBeNull()
  })

  it('shows a badge only for non-normal sessions', () => {
    expect(profileBadge(undefined)).toBe('')
    expect(profileBadge('normal')).toBe('')
    expect(profileBadge('incognito')).toBe('临时')
    expect(profileBadge('custom:webview2/temp-7')).toBe('目录 temp-7')
  })

  it('greys out the temporary entry when it is unavailable', () => {
    const available = profileOptions(true)
    expect(available.map(option => option.kind)).toEqual(['normal', 'incognito'])
    expect(available.every(option => option.available)).toBe(true)
    const unavailable = profileOptions(false)
    expect(unavailable[1].available).toBe(false)
    expect(unavailable[1].hint).toContain('不可用')
  })

  it('keeps same-url tabs apart when their sessions differ', () => {
    const base = { id: 'a', profile: undefined, kind: 'browser' as const, title: 'A', resource: 'https://example.com/' }
    // user:“临时标签与普通标签互不影响”+(同一个地址、不同会话必须是两个标签)
    const other = { ...base, id: 'b' }
    const temporary = { ...other, profile: 'incognito' }
    expect(browserProfileKey(base)).toBe(browserProfileKey(other))
    expect(browserProfileKey(base)).not.toBe(browserProfileKey(temporary))
    expect(browserProfileKey({ ...base, profile: 'incognito' })).toBe(browserProfileKey(temporary))
  })
})

// user:“临时标签与普通标签互不影响”+(从真实的工作区入口验证同址复用，包含尚未导航的空白标签。)
describe('browser tab reuse across profiles', () => {
  const url = 'https://example.com/'
  function workspace() {
    const controller = useWorkspace(ref('session-reuse'), undefined, undefined, { persist: false })
    controller.setBounds({ x: 0, y: 0, width: 1400, height: 900 })
    return controller
  }

  it.each(['incognito', 'custom:webview2/temp-7'])('keeps profile %s separate when reusing a normal tab by URL', profile => {
    const controller = workspace()
    const existing = controller.add('browser', url, 'existing')!
    existing.profile = profile
    const normal = controller.openBrowserTab('browser', url, 'normal', {}, true)!
    expect(normal.id).not.toBe(existing.id)
    expect(browserProfileKey(normal)).toBe('normal')
    expect(controller.openBrowserTab('browser', url, 'again', {}, true)).toBe(normal)
    expect(controller.state.mainTab?.id).toBe(normal.id)
    expect(existing.profile).toBe(profile)
    expect(controller.tabs.value.filter(entry => entry.tab.kind === 'browser')).toHaveLength(2)
  })

  it('leaves a temporary split in place and reuses its normal counterpart in the main area', () => {
    const controller = workspace()
    const side = controller.split('main', 'right')!
    const temporary = controller.add('browser', url, 'temporary', side)!
    temporary.profile = 'incognito'
    controller.openInMain('browser', url, 'normal')
    const normal = controller.state.mainTab!
    expect(normal.id).not.toBe(temporary.id)
    expect(browserProfileKey(normal)).toBe('normal')
    controller.openInMain('browser', url, 'again')
    expect(controller.state.mainTab?.id).toBe(normal.id)
    expect(controller.placementOf(temporary.id)).toMatchObject({ kind: 'area', areaId: side })
    const child = controller.addAgentBrowserTab(url, 'child', temporary.id)!
    expect(child.profile).toBe('incognito')
    expect(controller.placementOf(child.id)).toMatchObject({ kind: 'area', areaId: side })
  })

  it('does not promote a temporary float to the main area during normal URL reuse', () => {
    const controller = workspace()
    const temporary = controller.add('browser', url, 'temporary')!
    temporary.profile = 'incognito'
    controller.setSurfaceMode(temporary.id, 'float')
    const normal = controller.openBrowserTab('browser', url, 'normal', {}, true)!
    expect(normal.id).not.toBe(temporary.id)
    expect(controller.state.mainTab?.id).toBe(normal.id)
    expect(controller.floatOrder.value).toEqual([temporary.id])
  })

  it('opens a normal blank float from the drawer without moving the temporary blank tab', async () => {
    const controller = workspace()
    const temporary = controller.add('browser', '', 'temporary')!
    temporary.profile = 'incognito'
    const drawer = mount(CoreWorkspaceTabDrawer, { props: { controller } })
    try {
      await drawer.get('[data-ws2-tab-drawer-trigger]').trigger('click')
      await drawer.get('[data-ws2-drawer-new-float]').trigger('click')
      expect(drawer.find('[data-ws2-tab-drawer]').exists()).toBe(false)
    } finally { drawer.unmount() }
    expect(controller.floats.value).toHaveLength(1)
    const normal = controller.floats.value[0].tab
    expect(normal.id).not.toBe(temporary.id)
    expect(browserProfileKey(normal)).toBe('normal')
    expect(controller.placementOf(temporary.id)).toMatchObject({ kind: 'area', areaId: 'main' })
    controller.openFloat('browser', '', '新标签')
    expect(controller.floatOrder.value).toEqual([normal.id])
    expect(controller.openBrowserTab('browser', '', 'normal', {}, true)).toBe(normal)
    expect(controller.floatOrder.value).toEqual([])
    expect(temporary.profile).toBe('incognito')
  })
})

// user:“重启恢复：临时标签不恢复”+(布局模型是恢复的唯一入口；浏览器标签挂在辅助分屏里，主区不带标签)。
describe('split layout restore with sessions', () => {
  function stateWith(ids: Array<{ id: string; profile?: string }>): string {
    return JSON.stringify({
      version: 1,
      tree: {
        type: 'split',
        id: 'split-root',
        direction: 'columns',
        ratio: 0.6,
        first: { type: 'pane', id: 'main' },
        second: { type: 'pane', id: 'p1' },
      },
      panes: {
        p1: {
          id: 'p1',
          activeTab: ids[0]?.id ?? '',
          tabs: ids.map(tab => ({
            id: tab.id,
            kind: 'browser',
            title: tab.id,
            resource: `https://example.com/${tab.id}`,
            ...(tab.profile ? { profile: tab.profile } : {}),
          })),
        },
      },
      activePane: 'p1',
      hidden: false,
      focused: null,
    })
  }

  function restore(raw: string) {
    return parseWorkspace(raw, createWorkspace([], '')).model
  }

  function browserTabIds(state: WorkspaceModel): string[] {
    return areasOf(state).find(area => area.id === 'p1')?.tabs ?? []
  }

  // user:“优化现有的，但是不加新功能”+(当前存档、旧版迁移和损坏条目都要遵守临时会话约定。)
  it('removes temporary pages from saved tabs, floats and unused surface records without changing the live model', () => {
    const model = restore(stateWith([{ id: 'keep' }, { id: 'temp' }]))
    model.surfaces.temp.profile = 'incognito'
    const secret = { ...model.surfaces.temp, id: 'private', resource: 'https://example.com/private' }
    model.surfaces.private = secret
    model.surfaces.unused = { ...secret, id: 'unused' }
    const rect = { x: 0, y: 0, width: 400, height: 300 }
    model.floats.push({ id: 'private', rect, yieldEnabled: false })
    model.floatFocus = 'private'
    model.lastFloatRect.private = rect
    const before = JSON.stringify(model)
    const saved = serializeWorkspace(model)
    expect(saved).not.toContain('https://example.com/temp')
    expect(saved).not.toContain('private')
    expect(saved).not.toContain('unused')
    expect(JSON.stringify(model)).toBe(before)
    for (const snapshot of [saved, before]) {
      const restored = restore(snapshot)
      expect(browserTabIds(restored)).toEqual(['keep'])
      expect(restored.floats).toEqual([])
      expect(restored.floatFocus).toBeNull()
      expect(restored.lastFloatRect).toEqual({})
      expect(Object.keys(restored.surfaces)).toEqual(['keep'])
    }
  })

  it('uses the live profile of a new tab and a native popup before navigation sends any metadata', () => {
    const key = 'browser-session-test'
    const scope = effectScope()
    try {
      const controller = scope.run(() => useWorkspace(ref(key)))!
      const normal = controller.add('browser', 'https://example.com/keep', 'normal')!
      const temporary = controller.add('browser', '', 'temporary')!
      temporary.profile = 'incognito'
      const popup = controller.add('browser', 'https://example.com/secret', 'popup')!
      popup.profile = 'incognito'
      const sameUrl = controller.add('browser', normal.resource, 'temporary with matching address')!
      sameUrl.profile = 'incognito'
      expect(controller.tabs.value.filter(entry => entry.tab.resource === normal.resource).map(entry => entry.tab.id)).toEqual([normal.id, sameUrl.id])
      window.dispatchEvent(new Event('pagehide'))
      const saved = localStorage.getItem(key)!
      expect(saved).not.toContain('secret')
      expect(saved).not.toContain('temporary')
      expect(restore(saved).surfaces[normal.id]).toMatchObject({ resource: normal.resource, title: normal.title })
      expect(controller.model.value.surfaces[popup.id].resource).toBe(popup.resource)
      controller.updateTabMetadata(temporary.id, { resource: 'https://example.com/secret' })
      controller.updateTabMetadata(normal.id, { title: 'new title' })
      window.dispatchEvent(new Event('pagehide'))
      const current = localStorage.getItem(key)!
      expect(current).not.toContain('secret')
      expect(restore(current).surfaces[normal.id].title).toBe('new title')
      expect(localStorage.getItem(key + '.prev')).toBe(saved)
    } finally {
      scope.stop()
      localStorage.removeItem(key)
      localStorage.removeItem(key + '.prev')
    }
  })

  it('drops temporary tabs and keeps the rest', () => {
    const restored = restore(stateWith([{ id: 'keep' }, { id: 'temp', profile: 'incognito' }, { id: 'custom', profile: 'custom:webview2/temp-2' }]))
    expect(browserTabIds(restored)).toEqual(['keep', 'custom'])
    // 活动标签是临时标签时，恢复后要落回第一个可恢复的标签
    const activeTemporary = restore(stateWith([{ id: 'temp', profile: 'incognito' }, { id: 'keep' }]))
    expect(areasOf(activeTemporary).find(area => area.id === 'p1')?.active).toBe('keep')
  })

  it('drops every temporary tab instead of keeping an empty pane', () => {
    const restored = restore(stateWith([{ id: 'temp', profile: 'incognito' }]))
    expect(browserTabIds(restored)).toEqual([])
    expect(areasOf(restored).map(area => area.id)).toEqual(['main'])
  })

  it('rejects a corrupted profile field instead of restoring it', () => {
    const raw = stateWith([{ id: 'a' }]).replace('"resource":"https://example.com/a"', '"resource":"https://example.com/a","profile":42')
    const restored = restore(raw)
    // 不把不明会话降级成普通标签后重新打开。
    expect(browserTabIds(restored)).toEqual([])
    expect(areasOf(restored).find(area => area.id === 'p1')).toBeUndefined()
  })
})

describe('site data clearing', () => {
  it('extracts the host from the address bar value', () => {
    expect(siteDataHost('https://Example.COM:8443/login?x=1')).toBe('example.com')
    expect(siteDataHost('http://localhost:5173/')).toBe('localhost')
    expect(siteDataHost('')).toBe('')
    expect(siteDataHost('not a url')).toBe('')
  })

  it('clears only storage targets and never cache targets', () => {
    // user:“站数据清理只清存储，缓存不动”+(清理请求里不允许出现任何缓存类目标)。
    const kinds = siteDataKindsArg()
    expect(kinds).toEqual(['cookies', 'storage'])
    for (const cache of SITE_DATA_CACHE_TARGETS) {
      expect(kinds).not.toContain(cache)
      expect(SITE_DATA_STORAGE_TARGETS).not.toContain(cache)
    }
    expect(SITE_DATA_STORAGE_TARGETS).toEqual(['cookies', 'local_storage', 'indexed_db', 'service_worker'])
  })

  it('says out loud that cache is left untouched', () => {
    const text = siteDataSummary('example.com')
    expect(text).toContain('example.com')
    expect(text).toContain('Service Worker')
    expect(text).toContain('缓存资源未清理')
    expect(text).not.toContain('与缓存，')
  })
})

describe('permission prompts', () => {
  it('names the permission in Chinese and never shows a raw key', () => {
    expect(permissionLabel('camera')).toBe('摄像头')
    expect(permissionLabel('clipboard_read')).toBe('剪贴板内容')
    expect(permissionLabel('something_new')).toBe('未知权限')
  })

  it('says who wants what', () => {
    const request = { host: 'example.com', kind: 'geolocation', message: 'raw' }
    expect(permissionPromptTitle(request)).toBe('example.com 想要使用位置信息')
  })

  it('keeps a visible result for both allow and deny', () => {
    const request = { host: 'example.com', kind: 'microphone', message: 'raw' }
    expect(permissionResultText(request, 'deny', 'once')).toContain('已拒绝')
    expect(permissionResultText(request, 'allow', 'once')).toContain('本次')
    expect(permissionResultText(request, 'allow', 'site')).toContain('长期')
  })
})

// user:“favicon 进标签栏”+(图标 store 与首字母占位都是纯逻辑，这里直接断言退化顺序的最后一级)。
describe('tab strip icons', () => {
  it('stores and clears a tab icon', () => {
    setBrowserTabIcon('tab-a', 'data:image/png;base64,AAA')
    expect(browserTabIcon('tab-a')).toBe('data:image/png;base64,AAA')
    // 换到没有图标的站点时不能残留上一个站点的图标
    setBrowserTabIcon('tab-a', null)
    expect(browserTabIcon('tab-a')).toBeUndefined()
    setBrowserTabIcon('tab-b', 'data:image/png;base64,BBB')
    forgetBrowserTabIcon('tab-b')
    expect(browserTabIcon('tab-b')).toBeUndefined()
  })

  it('falls back to the first letter of the title', () => {
    expect(browserTabInitial('example.com')).toBe('E')
    expect(browserTabInitial('  知乎')).toBe('知')
    expect(browserTabInitial('')).toBe('•')
    expect(browserTabInitial('!!!')).toBe('•')
  })
})

// user:“下载只做开始/完成/失败三态”+(文案里不能出现进度、暂停、继续这些我们并不支持的说法)。
describe('download list wording', () => {
  const base = { id: 'd1', tab: 't1', url: 'https://example.com/a.zip', filename: 'a.zip', path: 'C:/Downloads/Sunday/a.zip', needsApproval: false, startedAt: '2026-11-16T00:00:00Z' }

  it('labels exactly the three states', () => {
    expect(downloadStateLabel('started')).toBe('下载中')
    expect(downloadStateLabel('finished')).toBe('已完成')
    expect(downloadStateLabel('failed')).toBe('失败')
    for (const state of ['started', 'finished', 'failed'] as const) {
      const label = downloadStateLabel(state)
      for (const banned of ['%', '暂停', '继续']) expect(label).not.toContain(banned)
    }
  })

  it('summarises the list without inventing progress', () => {
    expect(downloadSummary([])).toBe('还没有下载')
    expect(downloadSummary([{ ...base, state: 'finished' }])).toBe('1 个已完成')
    expect(downloadSummary([{ ...base, state: 'started' }, { ...base, id: 'd2', state: 'finished' }])).toBe('1 个正在下载，1 个已完成')
  })

  it('explains why a dangerous file needs confirmation', () => {
    const text = downloadApprovalText({ ...base, filename: 'setup.exe', needsApproval: true, state: 'finished' })
    expect(text).toContain('setup.exe')
    expect(text).toContain('可执行')
  })
})
