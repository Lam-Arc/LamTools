
import { createApp } from 'vue'
import { mockIPC } from '@tauri-apps/api/mocks'
import SettingsLab from './SettingsLab.vue'
import { settingsFixture } from './settings-lab-state'
import { setUiLanguage } from '@/i18n'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/app-page.css'
import '@/styles/sunday-controls.css'
if ('__TAURI_INTERNALS__' in window) throw new Error('Settings Lab must never run in a real native bridge')
const mobile = new URLSearchParams(location.search).get('platform') === 'mobile' || (new URLSearchParams(location.search).get('platform') !== 'desktop' && innerWidth < 750)
if (!mobile) {
  Object.defineProperty(navigator, 'platform', { value: 'Win32', configurable: true })
  Object.defineProperty(navigator, 'userAgent', { value: 'Sunday UI Lab Windows simulation', configurable: true })
}
mockIPC((cmd, args) => settingsFixture.invoke(cmd, args as Record<string, unknown>), { shouldMockEvents: true })
setUiLanguage('zh-CN')
window.__LAMTOOLS_APP_VERSION__ = '0.4.14-demo'
createApp(SettingsLab, { mobile }).mount('#app')
