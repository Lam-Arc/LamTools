import { createApp } from 'vue'
import { mockIPC } from '@tauri-apps/api/mocks'
import VoiceLab from './VoiceLab.vue'
import { speechFixture } from './voice-lab-state'
import { settingsThemeVars } from '@/helpers/settingsTheme'
import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme'
import { setUiLanguage } from '@/i18n'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/app-page.css'
import '@/styles/sunday-controls.css'

if ('__TAURI_INTERNALS__' in window) throw new Error('The voice lab must not run inside a real native bridge.')
// This isolated web entry mirrors the desktop settings even on a phone.
// No platform override is used anywhere in the production renderer.
Object.defineProperty(navigator, 'platform', { value: 'Win32', configurable: true })
Object.defineProperty(navigator, 'userAgent', { value: 'Sunday UI Lab Windows simulation', configurable: true })
mockIPC((cmd, args) => speechFixture.invoke(cmd, args as Record<string, unknown>))
const dark = new URLSearchParams(location.search).get('theme') === 'dark'
const theme = dark ? SUNDAY_DARK_THEME : SUNDAY_LIGHT_THEME
setUiLanguage('zh-CN')
document.documentElement.dataset.msThemeMode = dark ? 'dark' : 'light'
document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
for (const [key, value] of Object.entries({ ...themeToCSSVars(theme), ...settingsThemeVars(theme) })) {
  document.documentElement.style.setProperty(key, String(value))
}
createApp(VoiceLab).mount('#app')
