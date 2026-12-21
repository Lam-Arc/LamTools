import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const read = (path: string) => readFileSync(resolve(import.meta.dirname, '..', path), 'utf8')

// user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(验证导航归位、空项目主操作和配对入口)。
describe('Sunday M mobile interface', () => {
  it('resolves shared Vue styles in production', () => {
    expect(read('vite.config.ts')).toMatch(/'@': resolve\(uiRoot, 'src'\)/)
    expect(JSON.parse(read('tsconfig.json')).compilerOptions.paths['@/*']).toEqual(['../ui/src/*'])
  })

  it('places mobile utilities inside the conversation header', () => {
    const host = read('src/App.vue')
    expect(host).toMatch(/#mobile-chat-tools[\s\S]*?<MobileTopBar[\s\S]*?embedded[\s\S]*?@open-diagnostics/)
    expect(host).not.toContain('mobile-diagnostics-trigger')
    expect(read('../ui/src/components/MobileChatList.vue')).toContain('<slot name="tools" />')
  })

  it('presents one primary action when the device has no projects', () => {
    const list = read('../ui/src/components/MobileChatList.vue')
    expect(list).toContain('class="mobile-chat-list__welcome"')
    expect(list).toMatch(/v-if="props.groups.length"[\s\S]*?data-mobile-chat-new/)
    expect(list.match(/data-mobile-chat-create-project/g)).toHaveLength(1)
  })

  it('keeps legacy numeric pairing in advanced settings and labels account inputs', () => {
    const pairing = read('src/pairing/PairingScreen.vue')
    expect(pairing).toMatch(/<details class="pairing-screen__advanced">[\s\S]*?旧版六位配对码/)
    expect(pairing).toContain('for="pairing-username"')
    expect(pairing).toContain('for="pairing-password"')
  })

  it('offers QR and long-code pairing in device settings', () => {
    const device = read('../ui/src/components/RemoteConnectionPanel.vue')
    expect(device).toContain('data-remote-scan')
    expect(device).toContain('粘贴长码')
    expect(device).toContain('sunday3:…')
    expect(device).not.toContain('data-remote-numeric-pairing')
  })

  it('starts mobile settings with a list and allows back to that list', () => {
    const settings = read('../ui/src/components/CoreSettings.vue')
    expect(settings).toContain('v-if="mobileSettingsOverview"')
    expect(settings).toContain('handleMobileBack')
    expect(read('../ui/src/app/LamToolsApp.vue')).toContain('settingsRef.value?.handleMobileBack()')
  })

  it('routes Android Back through the active UI before leaving the app', () => {
    const host = read('src-tauri/gen/android/app/src/main/java/com/lamtools/mobile/MainActivity.kt')
    expect(host).toContain('onBackPressedDispatcher.addCallback')
    expect(host).toContain("CustomEvent('sunday:back', { cancelable: true })")
    expect(host).toContain("if (handled != \"true\")")
  })

  it('starts the mobile create-project form with only the required fields expanded', () => {
    expect(read('../ui/src/components/CoreProjectCreate.vue')).toContain('v-show="!compact || visualExpanded"')
  })

  it('supplies an empty command list when standalone mobile has no catalog', () => {
    expect(read('src/standalone/StandaloneTransport.ts')).toContain("if (method === 'command.catalog') return { commands: [] }")
  })
})
