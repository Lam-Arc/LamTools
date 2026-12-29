import { createApp, h, ref } from 'vue'
import { mockIPC } from '@tauri-apps/api/mocks'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import type { CoreSettingsModel, CoreSettingsProvider, CoreSettingsProviderPayload } from '@/components/model-catalog/types'
import { settingsThemeVars } from '@/helpers/settingsTheme'
import { SUNDAY_LIGHT_THEME, SUNDAY_DARK_THEME, themeToCSSVars } from '@/helpers/theme.ts'
import { setUiLanguage } from '@/i18n'
import { createLocalModelLab } from './local-model-lab-state'
import '@/styles/variables.css'
import '@/styles/base.css'
import '@/styles/layout.css'
import '@/styles/sunday-controls.css'

// Dedicated browser-only entry: never invoke a real native service.
if ('__TAURI_INTERNALS__' in window) throw new Error('体验站仅限独立浏览器')
const fixture = createLocalModelLab()
const failed = ref(false)
const notice = ref('')
const models = ref<CoreSettingsModel[]>([])
const providers = ref<CoreSettingsProvider[]>([])
mockIPC(async (command, args) => {
  if (command !== 'native_local_models') throw new Error('体验站不提供此原生服务')
  try {
    return await fixture.call(args as Record<string, unknown>, () => {
      if (!failed.value) return false
      failed.value = false
      return true
    })
  } catch (e) {
    notice.value = e instanceof Error ? e.message : String(e)
    throw e
  }
}, { shouldMockEvents: true })
async function save(payload: CoreSettingsProviderPayload, existingId?: string) {
  const id = existingId || 'fixture-provider-' + (providers.value.length + 1)
  const provider: CoreSettingsProvider = { id, name:payload.name, api_type:payload.api_type,
    base_url:payload.base_url, has_api_key:false, extra:payload.extra || {} }
  providers.value = [...providers.value.filter(p => p.id !== id), provider]
  for (const model of payload.models || []) {
    const recordId = models.value.find(m => m.provider_id === id && m.model_id === model.model_id)?.id || id + '/' + model.model_id
    models.value = [...models.value.filter(m => m.id !== recordId), {
      ...model, id:recordId, provider_id:id, provider_name:provider.name,
    } as CoreSettingsModel]
  }
  notice.value = '已加入示例模型目录：' + payload.name
}
window.addEventListener('sunday:local-model-chat', (event: Event) => {
  event.preventDefault()
  const detail = (event as CustomEvent).detail
  notice.value = '已选择示例模型：' + detail.item.model + '。此处不进行真实推理。'
  detail.resolve()
})
const light = new URLSearchParams(location.search).get('theme') !== 'dark'
const theme = light ? SUNDAY_LIGHT_THEME : SUNDAY_DARK_THEME
setUiLanguage('zh-CN')
document.documentElement.dataset.msThemeMode = light ? 'light' : 'dark'
document.documentElement.style.colorScheme = light ? 'light' : 'dark'
for (const [key, value] of Object.entries({ ...themeToCSSVars(theme), ...settingsThemeVars(theme) })) {
  document.documentElement.style.setProperty(key, String(value))
}
createApp({
  render: () => h('main', {class:'local-model-lab'}, [
    h('header', {class:'model-lab-chrome'}, [
      h('a', {href:'./coverage.html'}, '‹ 返回体验站'),
      h('div', [h('strong','本地模型'),h('small','真实桌面组件 · 仅内存模拟，不访问 GPU、磁盘或网络')]),
      h('button', {'aria-pressed':failed.value,'data-model-lab-fail':'',onClick:()=>failed.value=!failed.value},failed.value?'下次操作失败':'模拟失败'),
    ]),
    h('div', {class:'local-model-stage'}, [h(DesktopLocalModels, {
      embedded:true, models:models.value, providers:providers.value, save,
    })]),
    notice.value ? h('p', {class:'local-model-notice',role:'status'}, notice.value) : null,
  ]),
}).mount('#app')
