<template>
  <section class="sunday-api-settings" data-ui-id="settings.sunday-api">
    <header>
      <div>
        <h2>Sunday API</h2>
        <p>使用一个 API Key 从外部调用 Sunday 的能力和已启用的模型。</p>
      </div>
      <span class="api-availability" role="status">
        <SundayStatusMark :kind="base ? 'success' : messageError ? 'error' : 'loading'" :size="16" />
        {{ base ? t('已就绪') : messageError ? t('连接异常') : t('正在连接') }}
      </span>
    </header>
    <div v-if="base" class="api-endpoints">
      <label>模型接口 <code>{{ base }}/v1</code></label>
      <label>能力接口 <code>{{ base }}/api/sunday/v1</code></label>
      <label>API Key <input readonly :value="key || '••••••••••••••••••••••••'" aria-label="Sunday API Key" /></label>
      <div class="api-actions">
        <button type="button" :disabled="busy" @click="showKey">{{ key ? '隐藏 Key' : '显示 Key' }}</button>
        <button type="button" :disabled="busy" @click="copyKey">复制 Key</button>
        <button type="button" :disabled="busy" @click="rotateArmed = true">更换 Key</button>
      </div>
      <div v-if="rotateArmed" class="api-rotate">
        <span>更换后，原有 Key 立即失效。</span>
        <button type="button" :disabled="busy" @click="rotate">确认更换</button>
        <button type="button" @click="rotateArmed = false">取消</button>
      </div>
      <label>Skill 入口 <code>{{ base }}/api/sunday/v1/skills/</code></label>
      <div class="api-actions">
        <button type="button" :disabled="busy" @click="copySetup">复制 Shell 接入方式</button>
        <button type="button" :disabled="busy" @click="exportSkills">导出全部 Skills</button>
      </div>
    </div>
    <p v-if="message" :role="messageError ? 'alert' : 'status'" class="api-message" :class="{ 'api-message--error': messageError }">{{ message }}</p>
    <div v-if="!base && statusAttempted" class="api-actions">
      <button type="button" data-api-retry :disabled="busy" @click="refreshStatus">{{ busy ? t('正在连接') : t('重试') }}</button>
    </div>
  </section>
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { splitNative } from '@/split/native'
import { t } from '@/i18n/index'
type Result = { base_url?: string; key_file?: string; api_key?: string; saved?: string; cancelled?: boolean }
const base = ref('')
const keyFile = ref('')
const key = ref('')
const busy = ref(false)
const rotateArmed = ref(false)
const message = ref('')
const messageError = ref(false)
const statusAttempted = ref(false)
let alive = true
async function request(action: 'status' | 'reveal' | 'rotate' | 'export_skills') {
  const result = await splitNative<Result>('native_sunday_api', { action })
  if (!alive) return result
  if (result.base_url) base.value = result.base_url.replace(/\/$/, '')
  if (result.key_file) keyFile.value = result.key_file
  return result
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  message.value = ''
  messageError.value = false
  try { await action() }
  catch (error) { if (alive) { message.value = String(error); messageError.value = true } }
  finally { busy.value = false }
}
function refreshStatus() {
  if (busy.value) return
  void run(async () => {
    await request('status')
    if (alive && !base.value) throw Error('Sunday API 地址不可用')
  }).finally(() => { if (alive) statusAttempted.value = true })
}
function showKey() {
  if (key.value) { key.value = ''; return }
  void run(async () => { const result = await request('reveal'); if (alive) key.value = result.api_key || '' })
}
function copyKey() {
  void run(async () => {
    const result = await request('reveal')
    if (!result.api_key) throw Error('API Key 不可用')
    await navigator.clipboard.writeText(result.api_key)
    if (alive) message.value = '已复制'
  })
}
function rotate() {
  void run(async () => {
    const result = await request('rotate')
    if (!alive) return
    key.value = result.api_key || ''
    rotateArmed.value = false
    message.value = '已更换 API Key'
  })
}
function copySetup() {
  void run(async () => {
    const code = '$env:SUNDAY_API_MANIFEST = ' + "'" + keyFile.value.replace(/sunday-api\.key$/, 'sunday-api.json').replace(/'/g, "''") + "'\n$manifest = Get-Content -Raw -LiteralPath $env:SUNDAY_API_MANIFEST | ConvertFrom-Json\n" +
      '$key = (Get-Content -Raw -LiteralPath $manifest.key_file).Trim()\n' +
      '$headers = @{ Authorization = "Bearer " + $key }\n' +
      'if ($manifest.requires_core_bearer) {\n' +
      '    if (-not $env:LAMTOOLS_CORE_API_TOKEN) { throw "Core LAN authentication requires a separately authorized Core token." }\n' +
      '    $headers = @{ Authorization = "Bearer " + $env:LAMTOOLS_CORE_API_TOKEN; "X-Sunday-API-Key" = $key }\n' +
      '}\n' +
      'Invoke-RestMethod ($manifest.capability_base_url + "/capabilities") -Headers $headers'
    await navigator.clipboard.writeText(code)
    if (alive) message.value = '已复制 Shell 接入方式'
  })
}
function exportSkills() {
  void run(async () => {
    const result = await request('export_skills')
    if (alive && result.saved) message.value = '已导出：' + result.saved
  })
}
onMounted(refreshStatus)
onBeforeUnmount(() => { alive = false; key.value = '' })
</script>
<style scoped>
.sunday-api-settings{margin-top:28px;padding-top:26px;border-top:1px solid var(--border-color,#7774);display:grid;gap:20px}
.sunday-api-settings header{display:flex;justify-content:space-between;gap:20px;align-items:flex-start}
h2{margin:0 0 6px;font-size:22px;font-weight:650;letter-spacing:-.02em}p{margin:0;font-size:13px;opacity:.76}
.api-availability{display:flex;align-items:center;gap:6px;white-space:nowrap;font-size:12px}
.api-endpoints{display:grid;gap:13px}.api-endpoints label{display:grid;gap:6px;font-size:13px}
code,input{display:block;box-sizing:border-box;width:100%;font:inherit;font-family:monospace;font-size:13px;background:var(--surface-muted, #8881);color:inherit;border:1px solid var(--border-color,#7774);border-radius:10px;padding:12px;overflow-wrap:anywhere}
.api-actions,.api-rotate{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
button{font:inherit;font-size:13px;color:inherit;border:1px solid var(--border-color,#7774);background:var(--surface-muted,#8881);padding:9px 14px;border-radius:10px;cursor:pointer}
button:disabled{opacity:.5;cursor:default}.api-rotate{font-size:13px}.api-message{font-size:13px}
/* Export paths and diagnostic identifiers can be longer than the settings pane. */
.sunday-api-settings,.api-endpoints,.api-endpoints label { grid-template-columns: minmax(0,1fr); min-width: 0; }
.sunday-api-settings header > div,code,input { min-width: 0; }
.sunday-api-settings header > div,.api-message,code { overflow-wrap: break-word; overflow-wrap: anywhere; }
.api-availability { flex: none; }
.api-message { white-space: pre-wrap; }
.api-message--error {
  opacity: 1;
  color: color-mix(in srgb,var(--red) 35%,var(--settings-main-text,var(--theme-main-text)));
}
</style>
