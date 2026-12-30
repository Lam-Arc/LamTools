<template>
  <div v-if="open" class="mobile-context" data-mobile-context-picker>
    <button type="button" class="mobile-context__backdrop" :aria-label="t('关闭')" :disabled="!!changing" @click="emit('close')" />
    <section class="mobile-context__sheet" role="dialog" aria-modal="true" :aria-label="t('运行环境')">
      <header class="mobile-context__head">
        <strong>{{ t('运行环境') }}</strong>
        <button type="button" class="mobile-context__close" :aria-label="t('关闭')" :disabled="!!changing" data-mobile-context-close @click="emit('close')"><X :size="18" /></button>
      </header>
      <button v-for="device in rows" :key="device.id" type="button" class="mobile-context__row" :class="{'is-active':activeId===device.id}" :aria-current="activeId===device.id ? 'true': undefined" :disabled="!!changing || activeId===device.id" :data-device-switch="device.id" @click="select(device.id)">
        <Smartphone v-if="device.id==='local'" :size="20" :stroke-width="1.7" /><Monitor v-else :size="20" :stroke-width="1.7" />
        <span class="mobile-context__row-body">
          <span class="mobile-context__row-title">{{ device.name }}<small v-if="device.identity"> · {{ device.identity }}</small></span>
          <span class="mobile-context__row-sub">{{ changing===device.id ? t('正在切换…') : activeId===device.id ? (device.id==='local' || remoteConnected ? t('当前使用') : t('当前使用 · 离线')) : device.id==='local' || device.saved ? t('切换到此设备') : t('缺少连接记录，需重新配对') }}</span>
        </span>
        <Check v-if="activeId===device.id" :size="17" /><LoaderCircle v-else-if="changing===device.id" :size="17" class="switch-spinner" /><ChevronRight v-else :size="16" />
      </button>
      <p v-if="error" class="mobile-context__error" role="alert">{{ error }}</p>
      <button type="button" class="mobile-context__row manage-row" data-mobile-context-connect :disabled="!!changing" @click="emit('connect')">
        <Link2 :size="18" :stroke-width="1.8" /><span class="mobile-context__row-body"><span class="mobile-context__row-title">{{ t('管理连接') }}</span><span class="mobile-context__row-sub">{{ t('添加设备、修改别名、远程桌面') }}</span></span><ChevronRight :size="16" />
      </button>
    </section>
  </div>
</template>
<script setup lang="ts">
import { Check, ChevronRight, Link2, Smartphone, Monitor, LoaderCircle, X } from 'lucide-vue-next'
import { computed, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import { listRuntimeDevices, mergeRuntimeDevices, readDevices, readDeviceAliases, switchRuntimeDevice, type RuntimeDevice } from '@/app/remoteSession.ts'
import { t } from '@/i18n/index.ts'
const props = defineProps<{ open:boolean; activeId:string; environmentName?:string; remoteConnected?:boolean }>()
const emit = defineEmits<{ close:[]; connect:[] }>()
const devices=ref<RuntimeDevice[]>([])
const error=ref('')
const changing=ref('')
const rows=computed<RuntimeDevice[]>(()=>[{ id:'local', name:t('本机 Android'), hostname:'Android' }, ...devices.value])
let refreshRevision=0
async function refresh(){
  const rev=++refreshRevision
  devices.value=mergeRuntimeDevices([],[],readDevices(),readDeviceAliases())
  try { const value=await listRuntimeDevices(); if(rev===refreshRevision) devices.value=value }
  catch(cause){ if(rev===refreshRevision) error.value=t('无法读取全部设备：')+String(cause) }
}
watch(()=>props.open, open=>{ if(open){ error.value=''; void refresh() } })
function onDeviceChange(){ if(props.open) void refresh() }
onMounted(()=>window.addEventListener('sunday:paired-devices-changed',onDeviceChange))
onBeforeUnmount(()=>window.removeEventListener('sunday:paired-devices-changed',onDeviceChange))
async function select(id:string){
  if(changing.value || id===props.activeId) return
  changing.value=id; error.value=''
  try { await switchRuntimeDevice(id); window.location.reload() }
  catch(cause){ error.value=String(cause) }
  finally{ changing.value='' }
}
</script>
<style scoped>
.mobile-context {
  position: fixed;
  inset: 0;
  z-index: var(--z-popover);
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
}

.mobile-context__backdrop {
  position: absolute;
  inset: 0;
  border: 0;
  padding: 0;
  background: rgba(0, 0, 0, .48);
}

.mobile-context__sheet {
  /* user:“pad 的 sunday M 是不是 UI 不正常，该修修该适配适配”+(横屏底部面板按内容限宽，背景仍挡住整屏)。 */
  box-sizing: border-box;
  inline-size: min(100%, 560px);
  margin-inline: auto;
  position: relative;
  z-index: 1;
  max-height: 78vh;
  overflow-y: auto;
  /* user:“这里中间没有对齐，改一下”+(这张面板在 .workspace-shell 之外，拿不到壳里定义的
     --safe-area-bottom；整个 padding 简写会因为一个未定义变量被判无效、全部退成 0，
     标题于是贴着屏幕左缘被裁掉。这里给每个变量兜底，底部再多留一档避开系统手势条)。 */
  padding: var(--space-3) var(--space-4) calc(var(--space-5) + var(--safe-area-bottom, 0px));
  border-radius: var(--radius-lg) var(--radius-lg) 0 0;
  background: var(--theme-main-background);
  color: var(--theme-main-text);
  box-shadow: var(--shadow-md);
}

.mobile-context__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 44px;
}

.mobile-context__head > strong {
  font-size: 20px;
}

.mobile-context__close {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: inherit;
}

.mobile-context__row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  width: 100%;
  box-sizing: border-box;
  min-height: 56px;
  padding: 6px var(--space-2);
  border: 0;
  border-radius: var(--radius);
  background: transparent;
  color: inherit;
  text-align: left;
  font: inherit;
  -webkit-tap-highlight-color: transparent;
}

button.mobile-context__row { cursor: pointer; }

.mobile-context__row.is-active {
  background: color-mix(in srgb, var(--theme-main-text) var(--alpha-hover), transparent);
}

.mobile-context__row-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.mobile-context__row-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 15px;
}

.mobile-context__row-sub {
  font-size: 12px;
  color: color-mix(in srgb, var(--theme-main-text) 55%, transparent);
}


.mobile-context__row:disabled { cursor:default; opacity:1; }
.mobile-context__row-title small { font-size:12px; opacity:.55; }
.manage-row { border-top:1px solid color-mix(in srgb,var(--theme-main-text) 10%,transparent); margin-top:8px; }
.mobile-context__error { padding:10px 8px; font-size:13px; color:var(--theme-main-text); overflow-wrap:anywhere; }
.switch-spinner { animation:device-switch-spin 1s linear infinite; }
@keyframes device-switch-spin { to { transform:rotate(360deg) } }
@media (prefers-reduced-motion:reduce) { .switch-spinner { animation:none } }
</style>
