import { createApp } from 'vue'
import ArrangeLab from './ArrangeLab.vue'
import { settingsThemeVars } from '@/helpers/settingsTheme'
import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme'
import { setUiLanguage } from '@/i18n'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/app-page.css'
import '@/styles/sunday-controls.css'

if ('__TAURI_INTERNALS__' in window) throw new Error('仅限独立浏览器')
const dark = new URLSearchParams(location.search).get('theme') === 'dark'
const theme = dark ? SUNDAY_DARK_THEME : SUNDAY_LIGHT_THEME
setUiLanguage('zh-CN')
document.documentElement.dataset.msThemeMode = dark ? 'dark' : 'light'
document.documentElement.style.colorScheme = dark ? 'dark' : 'light'
for (const [key, value] of Object.entries({ ...themeToCSSVars(theme), ...settingsThemeVars(theme) })) {
  document.documentElement.style.setProperty(key, String(value))
}
createApp(ArrangeLab).mount('#app')

