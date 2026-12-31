import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import AppRail from '../src/components/AppRail.vue'
import CoreAppPage from '../src/components/CoreAppPage.vue'
import CoreArrangeManager from '../src/components/CoreArrangeManager.vue'
import SearchShell from '../src/components/SearchShell.vue'
import { coreSettingsSectionsForPlatform } from '../src/components/settingsSections'

enableAutoUnmount(afterEach)

const read = (relativePath: string): string => readFileSync(resolve(import.meta.dirname, '..', relativePath), 'utf8')
const appSource = read('src/app/LamToolsApp.vue')
const shellCss = read('src/styles/layout.css')

/**
 * 搜索、资料库与定时任务复用页面外壳，桌面工作区可在标签中打开整版页面。
 */
describe('full-area views (搜索 / 资料库 / 定时任务)', () => {
  it('switches one full-area view at a time and hides the composer while open', () => {
    // user:“优化现有的，但是不加新功能”+(绑定现行页面清单，插件独占入口，独立委派面板已经移除。)
    const pages = ['library', 'direct', 'search', 'arrange', 'settings', 'plugins', 'account', 'project', 'remote-desktop']
    const viewIds = appSource.match(/type FullAreaViewId = (.+)/)?.[1].split(' | ').map(id => id.replaceAll("'", ''))
    expect(viewIds?.sort()).toEqual([...pages, 'plugin'].sort())
    expect(appSource).toMatch(/const fullAreaView = ref<FullAreaViewId \| null>\(null\)/)
    expect(appSource).toMatch(/function openFullArea\(view: FullAreaViewId\): void \{[\s\S]*?fullAreaView\.value = fullAreaView\.value === view \? null : view/)
    expect(appSource).toMatch(/function closeFullArea\(\): void \{\s*requestSettingsNavigation\(\(\) => \{ fullAreaView\.value = null \}\)/)
    expect(appSource).toMatch(/function requestSettingsNavigation[\s\S]*?showSettings\.value && settingsRef\.value[\s\S]*?settingsRef\.value\.requestNavigation\(proceed\)[\s\S]*?showProjectView\.value && projectSettingsRef\.value[\s\S]*?projectSettingsRef\.value\.requestNavigation\(proceed\)/)

    // 所有整版页面共用一层路由壳：一个 ref 决定当前页，页面按 key 懒加载。
    expect(appSource).toContain('<CoreSplitPluginPage v-if="fullAreaView === \'plugin\' && mainPluginTab"')
    expect(appSource).toContain('<CoreAppPage v-else-if="fullAreaView" :page="fullAreaView" :bindings="primaryPageBindings" />')
    expect(appSource).toMatch(/const primaryPageBindings = computed\([\s\S]*?const bindings = pageBindings\.value[\s\S]*?return bindings/)
    const pageShell = read('src/components/CoreAppPage.vue')
    const registered = [...pageShell.matchAll(/^\s*'?([\w-]+)'?: defineAsyncComponent\(/gm)].map(match => match[1])
    expect(registered.sort()).toEqual(pages.sort())
    // 返回路径由绑定统一下发：整版页面的回退都指向 closeFullArea。
    expect(read('src/app/useCorePageBindings.ts')).toMatch(/'onBack': unref\(closeFullArea\)/)

    // A full-area view owns the area: the composer and plugin surface step aside.
    expect(appSource).toMatch(/shouldHideComposer = computed\(\(\) => Boolean\(fullAreaView\.value\) \|\|/)
    expect(appSource).toMatch(/v-show="!pluginUsesCoreThread && !fullAreaView"/)
    expect(appSource).toMatch(/v-if="!fullAreaView && !activePluginMode && showCoreStartPage"/)
    expect(shellCss).toMatch(/\.full-area-view \{[\s\S]*?overflow-y: auto;/)
  })

  it('keeps the desktop utility buttons separate from the browser workspace shortcuts', async () => {
    expect(appSource).toMatch(/#root-utilities>[\s\S]*?<AppRail\s[^>]*utilities-only[^>]*@open="openRemoteDesktopFromRail"/)
    const rail = mount(AppRail, { props: { utilitiesOnly: true, updateAvailable: true } })
    expect(rail.findAll('[data-rail-entry]').map(item => item.attributes('data-rail-entry'))).toEqual(['account'])
    await rail.get('[data-rail-entry="account"]').trigger('click')
    await rail.get('[data-rail-update]').trigger('click')
    expect(rail.emitted('open')).toEqual([['account']])
    expect(rail.emitted('update')).toHaveLength(1)
    expect(appSource).toMatch(/function openRemoteDesktopFromRail\(\)[\s\S]*?commandShellPlatform === 'windows'\) openBrowserAppPage\('remote-desktop'\)\s+else openAccount\(\)/)
    expect(appSource).toContain("openFullArea(appRuntime.platform === 'desktop' ? 'remote-desktop' : 'account')")
    expect(appSource).toContain("if (appRuntime.platform !== 'mobile' && isBrowserAppPage(view))")
    expect(appSource).toMatch(/function openBrowserAppPage\([\s\S]*?requestSettingsNavigation\([\s\S]*?changeDesktopWorkspace\('browser'[\s\S]*?fullAreaView\.value = null\s+workspace\.openBrowserTab\('page', view, t\(browserPageTitles\[view\]\)\)/)
    const shortcuts = appSource.slice(appSource.indexOf('const browserHomeShortcuts'), appSource.indexOf('const browserWorkspaceMenu'))
    for (const page of ['arrange', 'settings', 'plugins', 'library']) {
      expect(shortcuts).toContain("{ id: '" + page + "', icon:")
    }
    expect(shortcuts).toContain('action: () => openBrowserAppPage(id)')
  })

  it('routes the mobile entries to the full-area openers', () => {
    // user:“一级入口收敛为四项，底部常驻”+(手机的工作区入口改由底部导航触发 openLibrary)。
    expect(appSource).toMatch(/function onMobileNavSelect[\s\S]*?key === 'workspace'[\s\S]*?openLibrary\(\)/)
    expect(appSource).toContain("if (key === 'task') { if (fullAreaView.value !== 'arrange') openArrange(); return }")
    expect(appSource).toContain("if (fullAreaView.value !== 'settings') openSettings()")
    expect(appSource).toMatch(/function openSettings\(section\?: string, pairOnOpen = false\): void \{[\s\S]*?settingsRef\.value\?\.requestSection\(section\)[\s\S]*?requestSettingsNavigation\(\(\) => \{[\s\S]*?fullAreaView\.value = fullAreaView\.value === 'settings' \? null : 'settings'/)
    expect(appSource).toMatch(/function openPlugins\(section\?: string\): void \{[\s\S]*?openFullArea\('plugins'\)/)
  })

  it('switches the page shell without leaving the previous page mounted or closing its parent', async () => {
    const onBack = vi.fn()
    const requestRpc = async () => ({ jobs: [] })
    const page = mount(CoreAppPage, { props: {
      page: 'arrange', auxiliary: true, browserTab: true,
      bindings: { arrange: { requestRpc, onBack }, search: { requestRpc, sessions: [], onJump: vi.fn(), onClose: onBack } },
    } })
    await vi.waitFor(() => expect(page.find('.arrange-view').exists()).toBe(true))
    await page.setProps({ page: 'search' })
    await vi.waitFor(() => expect(page.find('.search-view').exists()).toBe(true))
    expect(page.find('.arrange-view').exists()).toBe(false)
    await page.get('.search-back').trigger('click')
    expect(page.emitted('close')).toHaveLength(1)
    expect(onBack).not.toHaveBeenCalled()
  })

  it('imports every icon the rail and the dock render', () => {
    // 一个未导入的图标会渲染成空组件：入口在 DOM 里、但完全看不见。
    const lucideBlock = appSource.slice(0, appSource.indexOf("} from 'lucide-vue-next'"))
    const searchEntry = appSource.slice(
      appSource.indexOf('data-sidebar-search-entry'),
      appSource.indexOf('</button>', appSource.indexOf('data-sidebar-search-entry')),
    )
    const searchIcons = [...searchEntry.matchAll(/<([A-Z][A-Za-z0-9]*)\s+:size=/g)].map(match => match[1])
    expect(searchIcons).toEqual(['Search'])
    for (const icon of searchIcons) {
      expect(lucideBlock, `${icon} is rendered in the sidebar top row but not imported`).toMatch(
        new RegExp(`(^|\r?\n)  ${icon},(\r?\n|$)`),
      )
    }

    // 竖栏自带图标：渲染用到的每一个都要在它自己的导入里。
    // 竖栏现在跨两家图标库（lucide 的线性 + IconPark 的 book-one），所以两边都要查。
    const appRailSource = read('src/components/AppRail.vue')
    const railImports = appRailSource.slice(0, appRailSource.indexOf('export type AppRailView'))
    const railEntryIcons = [...appRailSource.matchAll(/\{ id: '[a-z]+'[\s\S]*?icon: ([A-Z][A-Za-z0-9]*)/g)].map(match => match[1])
    expect(railEntryIcons).toEqual(expect.arrayContaining(['House', 'CalendarClock', 'BookOne', 'Receive', 'Settings']))
    for (const icon of [...railEntryIcons, 'MonitorSmartphone']) {
      expect(railImports.includes(icon), `${icon} is used in AppRail but not imported`).toBe(true)
    }
  })

  it('carries the view title and the back button in the header band', () => {
    // 顶部标题跟着界面走（不再停留在会话标题上），返回键就在标题原来的位置。
    // 设置 / 插件例外：页名与会话栏里的分区列表已经说明一切，不再重复标题条；
    // 整版界面这一层仍然独占顶部，不会被插件自带的头部顶替。
    expect(appSource).toMatch(/v-if="appRuntime\.platform !== 'mobile' && fullAreaView"[\s\S]*?v-if="!sidebarNavView"[\s\S]*?data-full-area-header/)
    expect(appSource).toMatch(/data-full-area-back[\s\S]*?@click="onFullAreaBack"/)
    expect(appSource).toMatch(/data-full-area-title/)
    expect(appSource).toMatch(/case 'search':[\s\S]*?get title\(\) \{ return t\("搜索"\)/)
    expect(appSource).toMatch(/case 'library':[\s\S]*?get title\(\) \{ return t\("资料库"\)/)
    expect(appSource).toMatch(/case 'arrange':[\s\S]*?get title\(\) \{ return t\("定时任务"\)/)

    // 桌面不再在界面内部重复标题与返回键（手机没有顶部条，保留内部的）。
    expect(read('src/components/CoreArrangeManager.vue')).toMatch(/@container app-page \(min-width: 641px\) \{[\s\S]*?\.arrange-mobile-head/)
    expect(read('src/components/SearchShell.vue')).toMatch(/@container app-page \(min-width: 641px\) \{[\s\S]*?\.search-back/)
    // 远程连接页不再自带标题与返回键：整版页面的顶部条统一提供，页面内只放面板。
    const accountSource = read('src/components/AccountShell.vue')
    expect(accountSource).toContain('RemoteConnectionPanel')
    expect(accountSource).not.toMatch(/account-back|account-head/)
    expect(appSource).toMatch(/case 'account':[\s\S]*?get title\(\) \{ return t\("远程连接"\)/)
    expect(read('src/components/PlanLibraryView.vue')).toContain('FullAreaActions')
  })

  it('no longer teleports the arrange manager or the search shell as overlays', () => {
    const arrangeSource = read('src/components/CoreArrangeManager.vue')
    const searchSource = read('src/components/SearchShell.vue')
    for (const source of [arrangeSource, searchSource]) {
      expect(source).not.toContain('<Teleport')
      expect(source).not.toContain('useOutsidePointerDismiss')
      expect(source).not.toContain('settings-overlay')
    }
    // 各自的页内返回键：定时任务是返回（子页先回列表），搜索是返回会话。
    expect(arrangeSource).toContain(':aria-label="t(\'返回\')"')
    expect(searchSource).toContain('返回会话')
    // 各自的退出键：安排是文档级 Esc，搜索是输入框上的 Esc。
    expect(arrangeSource).toContain("key === 'Escape'")
    expect(searchSource).toContain('@keydown.esc')
  })

  it('closes the arrange view with Esc and keeps the search input inside the page', async () => {
    const arrange = mount(CoreArrangeManager, {
      props: { requestRpc: async () => ({ jobs: [], scheduler_notice: '' }) },
      global: { stubs: { UiSelect: true } },
    })
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    expect(arrange.emitted('back')).toHaveLength(1)

    const search = mount(SearchShell, {
      props: {
        requestRpc: async () => ({}),
        sessions: [],
        onJump: () => {},
        commands: [],
      },
    })
    // 输入框在页内，而不是悬浮卡片里；返回按钮同排。
    expect(search.find('.search-view').exists()).toBe(true)
    expect(search.get('input').attributes('placeholder')).toContain('搜索')
    await search.get('.search-back').trigger('click')
    expect(search.emitted('close')).toHaveLength(1)
  })
})

describe('settings/plugins/project borrow the session drawer as their left nav', () => {
  it('keeps the drawer open for settings/plugins/project and hosts the vertical section nav there', () => {
    // 会话栏只在搜索/资料库/定时任务/账号时收起；这三个页面让给它当侧栏。
    expect(appSource).toContain(':collapse-left-sidebar="appRuntime.platform === \'mobile\' || Boolean(fullAreaView && !sidebarNavView)"')
    expect(appSource).toContain(':require-left-sidebar="Boolean(sidebarNavView)"')
    expect(appSource).toMatch(/const sidebarNavView = computed<'settings' \| 'plugins' \| 'project' \| null>\(\(\) => \{[\s\S]*?return null[\s\S]*?\}\)/)
    // 页名顶替模式下拉的位置；搜索入口与新建项目行同时让位。
    expect(appSource).toMatch(/data-sidebar-nav-title[\s\S]*?>\{\{ sidebarNavTitle \}\}<\/span>/)
    expect(appSource).toMatch(/const sidebarNavTitle = computed\(\(\) => \{[\s\S]*?case 'settings':[\s\S]*?return t\("设置"\)[\s\S]*?case 'plugins':[\s\S]*?return t\("插件"\)[\s\S]*?case 'project':[\s\S]*?return t\("项目"\)/)
    expect(appSource).toMatch(/v-if="!sidebarNavView && appRuntime.platform !== 'mobile'"[\s\S]*?class="core-sidebar-search-entry"/)
    expect(appSource).toContain('<div v-if="!sidebarNavView" class="core-project-primary-row">')
    // 会话栏主体换成竖排分区导航（同一份分区清单，不带描述小字）。
    expect(appSource).toMatch(/<FullAreaSidebarNav[\s\S]*?v-if="sidebarNavView === 'settings'"[\s\S]*?:sections="coreSettingsSectionsForPlatform\(commandShellPlatform\)"[\s\S]*?:active-id="settingsSection"[\s\S]*?@select="settingsRef\?\.requestSection\(\$event\)"/)
    expect(appSource).toMatch(/<FullAreaSidebarNav[\s\S]*?v-else-if="sidebarNavView === 'plugins'"[\s\S]*?:sections="PLUGIN_SHELL_SECTIONS"[\s\S]*?:active-id="pluginsSection"/)
    expect(appSource).toMatch(/<FullAreaSidebarNav[\s\S]*?v-else-if="sidebarNavView === 'project'"[\s\S]*?:sections="PROJECT_SETTINGS_SECTIONS"[\s\S]*?:active-id="projectSettingsSection"[\s\S]*?@select="projectSettingsRef\?\.requestSection\(\$event\)"/)
  })

  it('drives the shells from one shared section list and hides their built-in nav on desktop', () => {
    const shellSource = read('src/components/SettingsShell.vue')
    const settingsSource = read('src/components/CoreSettings.vue')
    const pluginsSource = read('src/components/PluginsShell.vue')
    const projectSource = read('src/components/CoreProjectSettings.vue')
    const registrySource = read('src/components/settingsSections.ts')
    // 唯一权威清单：三套壳与导航组件同源。
    expect(registrySource).toMatch(/export const CORE_SETTINGS_SECTIONS: SettingsSection\[\]/)
    expect(registrySource).toMatch(/export const PLUGIN_SHELL_SECTIONS: SettingsSection\[\]/)
    expect(registrySource).toMatch(/export const PROJECT_SETTINGS_SECTIONS: SettingsSection\[\]/)
    // 设置页仍以同一份清单为底；手机宿主给了插件入口时才多出一节（桌面不变）。
    expect(settingsSource).toContain('coreSettingsSectionsForPlatform(props.commandShellPlatform)')
    expect(settingsSource).toContain('...visibleSections.value')
    const windows = coreSettingsSectionsForPlatform('windows').map(section => section.id)
    const mobile = coreSettingsSectionsForPlatform('mobile').map(section => section.id)
    expect(windows).toEqual(expect.arrayContaining(['speech', 'pet', 'account']))
    expect(mobile).toEqual(windows.filter(id => id !== 'speech' && id !== 'pet'))
    expect(settingsSource).toContain('props.onOpenPlugins')
    expect(settingsSource).toContain("draftGuard.requestNavigation(() => props.onOpenPlugins?.('plugins')")
    expect(pluginsSource).toContain('const sections = PLUGIN_SHELL_SECTIONS')
    expect(projectSource).toContain('const sections = PROJECT_SETTINGS_SECTIONS')
    // 桌面上内置导航退场，分区状态与宿主会话栏双向同步。
    expect(shellSource).toMatch(/<aside v-if="!props.hideNav" class="settings-sidebar">/)
    expect(shellSource).toMatch(/watch\(\(\) => props\.activeSection, \(id\) => \{[\s\S]*?activeSection\.value = id/)
    expect(shellSource).toMatch(/if \(activeSection\.value\) emit\('section-change', activeSection\.value\)/)
    expect(settingsSource).toContain(':hide-nav="isMobileSettings || props.hideNav"')
    for (const pageSource of [pluginsSource, projectSource]) {
      expect(pageSource).toContain(':hide-nav="props.hideNav"')
    }
    expect(pluginsSource).toContain("@section-change=\"$emit('section-change', $event)\"")
    for (const pageSource of [settingsSource, projectSource]) {
      expect(pageSource).toContain(':before-section-change="beforeSectionChange"')
      expect(pageSource).toContain('@section-change="onSectionChange"')
      expect(pageSource).toMatch(/function onSectionChange\(id: string\) \{[\s\S]*?emit\('section-change', id\)/)
    }
    // 主卡不再为标题条留那条高度：内容直接顶到页面顶部（只留一点上沿留白）。
    expect(appSource).toContain(':hide-main-header="Boolean(sidebarNavView)"')
    expect(read('src/styles/layout.css')).toMatch(/\.workspace-main--no-header \{\s*padding-top: var\(--space-4\);\s*\}/)
    expect(read('src/components/WorkspaceShell.vue')).toContain("'workspace-main--no-header': hideMainHeader")
    // 打开一页 / 换分区都回到顶部：滚动容器保留的旧位置会让人以为内容被裁掉了。
    expect(shellSource).toContain('ref="settingsMainEl"')
    expect(shellSource).toMatch(/function resetScrollPosition\(\) \{[\s\S]*?scrollTop = 0[\s\S]*?\}/)
    expect(shellSource).toMatch(/watch\(activeSection, async \(\) => \{[\s\S]*?resetScrollPosition\(\)/)
    expect(shellSource).toMatch(/onMounted\(async \(\) => \{[\s\S]*?resetScrollPosition\(\)[\s\S]*?await nextTick\(\)[\s\S]*?resetScrollPosition\(\)/)
    // 导航行只有名称与图标，没有描述小字。
    const navSource = read('src/components/FullAreaSidebarNav.vue')
    expect(navSource).toContain('data-nav-section')
    expect(navSource).not.toMatch(/description/)
  })

  it('opens 项目设置 as a full-area page instead of a floating window', () => {
    const projectSource = read('src/components/CoreProjectSettings.vue')
    // 浮窗的皮全部剥掉：没有传送、没有遮罩卡片、没有点外关闭。
    expect(projectSource).not.toContain('<Teleport')
    expect(projectSource).not.toContain('settings-overlay')
    expect(projectSource).not.toContain('useOutsidePointerDismiss')
    expect(projectSource).toContain('class="full-area-column full-area-surface"')
    // 入口变成整版界面：不再有独立的浮窗开关，打开即切走整个界面。
    expect(read('src/components/CoreAppPage.vue')).toContain("project: defineAsyncComponent(() => import('./CoreProjectSettings.vue'))")
    expect(appSource).not.toContain('showProjectSettings')
    expect(appSource).toMatch(/function openProjectActions\(projectId: string\) \{\s*requestSettingsNavigation\(\(\) => \{[\s\S]*?selectedProjectId\.value = project\.id[\s\S]*?fullAreaView\.value = 'project'/)
    // 项目设置是聊天项目的内页，返回操作只关闭当前项目设置。
    expect(appSource).toContain(":active=\"fullAreaView === 'account' || fullAreaView === 'remote-desktop' ? 'account' : undefined\"")
    expect(read('src/app/useCorePageBindings.ts')).toContain("'onClose': unref(closeProjectSettings)")
    expect(appSource).toMatch(/function closeProjectSettings\(\) \{\s*if \(fullAreaView\.value === 'project'\) closeFullArea\(\)/)
  })
})
