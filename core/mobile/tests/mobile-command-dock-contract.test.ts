import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

const appSource = readFileSync(resolve(import.meta.dirname, '../src/App.vue'), 'utf8')
const shellSource = readFileSync(resolve(import.meta.dirname, '../../ui/src/app/LamToolsApp.vue'), 'utf8')
const topBarSource = readFileSync(resolve(import.meta.dirname, '../../ui/src/components/MobileTopBar.vue'), 'utf8')

describe('mobile command dock host contract', () => {
  it('routes mode selection and utility actions through the embedded menu', () => {
    expect(appSource).toContain(':mode-options="mobileModeState.options"')
    expect(appSource).toContain(':active-mode-id="mobileModeState.activeId"')
    expect(appSource).toContain('@select-mode="lamToolsAppRef?.selectAppModeByKey($event)"')
    expect(appSource).toContain('@open-search="lamToolsAppRef?.openSearch()"')
    expect(appSource).toContain('@open-account="accessPanelOpen = true"')
    expect(appSource).toContain('@open-diagnostics="diagnosticsOpen = true"')
    expect(appSource).not.toContain('@open-settings=')
    expect(appSource).not.toContain('@open-plugins=')
    expect(appSource).not.toContain('@open-arrange=')
  })

  it('inserts mobile utilities in the chat header and keeps desktop utilities on desktop', () => {
    expect(shellSource).toContain('<slot name="mobile-chat-tools" />')
    expect(shellSource).toMatch(/v-if="appRuntime.platform !== 'mobile'" #root-utilities>[\s\S]*?<AppRail\b[^>]*utilities-only/)
  })

  it('keeps the embedded trigger in its header layout at any width', () => {
    expect(appSource).not.toContain('useMobileCommandDockAvailability')
    expect(topBarSource).toMatch(/\.mobile-top-bar\.is-embedded \{\s*position: relative;/)
  })

  it('shows the active account identity without making login mandatory', () => {
    expect(appSource).toContain("accountClient.value?.session?.username || '登录 / 账号'")
    expect(appSource).toContain('accessPanelOpen.value = false')
  })

  it('refreshes server-provided modes when the runtime changes', () => {
    expect(appSource).toContain('await lamToolsAppRef.value?.refreshPluginModes()')
  })

  it('opens project synchronization from the selected device, without duplicating it in the shared rail', () => {
    expect(appSource).toMatch(/<PairingScreen\b[^>]*@select-device="openDeviceSync"/)
    expect(appSource).toMatch(/<MobileSyncPanel\b[^>]*v-if="syncPanelOpen"[^>]*@confirm="confirmProjectSync"/)
    expect(shellSource).not.toContain('data-sidebar-sync-project')
  })

  it('removes the desktop main-card frame on the mobile viewport', () => {
    expect(appSource).toMatch(/\.mobile-host \.workspace-main \{[\s\S]*?border: 0;[\s\S]*?border-radius: 0;[\s\S]*?box-shadow: none;/)
  })

  it('disables the desktop right rail and preserves the full-height left drawer', () => {
    expect(shellSource).toMatch(/<WorkspaceShell[\s\S]*?:show-right-panel="false"/)
    expect(appSource).toMatch(/\.mobile-host \.drawer-left \{[\s\S]*?height: 100dvh;/)
  })
})
