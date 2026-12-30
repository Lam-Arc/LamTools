import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { applyOverlayAction } from '@/core-app/overlayAction'

const host = () => ({ fillComposer: vi.fn(), openChat: vi.fn(), openSessions: vi.fn() })

describe('mobile Ping action routing', () => {
  it.each(['question', 'exclamation', 'note'])('preserves the %s draft without submitting any turn', action => {
    const h = host()
    applyOverlayAction({ action, text: 'prompt' }, h)
    expect(h.fillComposer).toHaveBeenCalledExactlyOnceWith('prompt')
    expect(h.openChat).not.toHaveBeenCalled()
    expect(h.openSessions).not.toHaveBeenCalled()
  })

  it('opens the current chat rather than doing nothing on chat', () => {
    const h = host()
    applyOverlayAction({ action: 'chat' }, h)
    expect(h.openChat).toHaveBeenCalledOnce()
    expect(h.fillComposer).not.toHaveBeenCalled()
  })

  it.each(['../src/app/LamToolsApp.vue', '../android/app/LamToolsApp.vue'])('opens the session list in %s instead of an unavailable mobile drawer', path => {
    const h = host()
    applyOverlayAction({ action: 'switch' }, h)
    expect(h.openSessions).toHaveBeenCalledOnce()
    const src = readFileSync(resolve(__dirname, path), 'utf8')
    const route = src.slice(src.indexOf('function navigateOverlayChat('), src.indexOf('function handleStudyOpenSearch('))
    expect(route).toContain('requestSettingsNavigation(() => {')
    expect(route).toContain('fullAreaView.value = null')
    expect(route).toContain("mobileChatSurface.value = surface === 'detail' && activeSessionId.value ? 'detail' : 'list'")
    expect(route).toContain("openSessions: () => navigateOverlayChat('list')")
    expect(route).not.toContain('openLeftSidebar')
    expect(route).toContain('leaveMobilePage()')
    expect(route).toContain('onReady?.()')
    expect(route).toContain('createOverlayDraftHandoff({')
    expect(route).toContain('fillOverlayDraft(text)')
    expect(route).toContain("workspace: () => appRuntime.workspaceControl?.activeId.value ?? ''")
  })
})
