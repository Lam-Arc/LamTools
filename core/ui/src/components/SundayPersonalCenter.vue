<template>
  <SundayAppDialog :open="open" center-surface :content-only="page === 'ledger' || page === 'history'" keep-open-on-cancel keep-open-on-confirm :busy="busy" mode="notice" variant="ledger" ledger-detail
    :title="page === 'home' ? name : pageTitle" :confirm-label="t('delegationBack')"
    @confirm="back" @cancel="back">
    <template v-if="page === 'home'" #heading-prefix>
      <span class="profile-portrait" aria-hidden="true"><img v-if="appearance.avatar" :src="appearance.avatar" alt="" /><span v-else>{{ name.slice(0,1) }}</span></span>
    </template>
    <template #content>
      <div class="personal-center" :data-sunday-center-page="page">
        <template v-if="page === 'home'">
          <p class="personal-state">{{ status }}</p>
          <button class="personal-profile" data-center-profile type="button" @click="navigate('profile')">
            <span>{{ t('sundayCenterProfile') }}</span><span class="personal-chevron" aria-hidden="true">›</span>
          </button>
          <button type="button" class="personal-board" data-center-ledger @click="navigate('ledger')">
            <div class="personal-board-copy"><span>{{ t('delegationBoard') }}</span><strong>{{ runningCount }} <small>{{ t('sundayCenterActive') }}</small></strong></div>
            <span class="board-open" aria-hidden="true">›</span>
          </button>
          <div class="personal-menu">
            <button data-center-prompt type="button" @click="navigate('prompt')"><span>{{ t('sundayCenterInstructions') }}</span><span aria-hidden="true">›</span></button>
            <button data-center-devices type="button" @click="navigate('devices')"><span>{{ t('设备连接') }}</span><span aria-hidden="true">›</span></button>
            <button data-center-history type="button" @click="navigate('history')"><span>{{ t('sundayHistoryArchives') }}</span><span aria-hidden="true">›</span></button>
          </div>
        </template>
        <template v-else-if="page === 'profile'">
          <div class="personal-editor">
            <label class="personal-field"><span>{{ t('显示名称') }}</span><input data-center-name v-model="draftName" maxlength="40" :placeholder="'Sunday'" :disabled="loading || busy" /></label>
            <AssistantAvatarField :avatar="draftAvatar" :fallback="(draftName.trim() || 'Sunday').slice(0,1)" :size="64" :roundness="appearance.avatarRoundness" :disabled="loading || busy" @change="draftAvatar=$event" />
            <button class="personal-save" data-center-save type="button" :disabled="loading || busy || !ready" @click="save">{{ t('保存') }}</button>
          </div>
        </template>
        <template v-else-if="page === 'prompt'">
          <div class="personal-editor">
            <p class="personal-explanation">{{ t('sundayCenterInstructionsHint') }}</p>
            <textarea data-center-instructions v-model="draftPrompt" rows="10" maxlength="16000" :disabled="loading || busy" :aria-label="t('sundayCenterInstructions')" :placeholder="t('sundayCenterInstructionsPlaceholder')" />
            <button class="personal-save" data-center-save type="button" :disabled="loading || busy || !ready" @click="save">{{ t('保存') }}</button>
          </div>
        </template>
        <SundayDelegationPanel v-else-if="page === 'ledger'" ref="ledgerPanel" embedded :open="true" :tasks="tasks" :active-tasks="activeTasks" :ledger-error="ledgerError" :remote-offline="remoteOffline" :has-more="hasMore" @close="navigate('home')" @open="emit('open',$event)" @refresh="emit('refresh')" @more="emit('more')" />
        <SundayHistoryPanel v-else-if="page === 'history' && transport" ref="historyPanel" embedded mode="archives" :thread-id="historyThreadId || ''" :request-rpc="requestRpc" :transport="transport" :project-id="projectId" :work-root="workRoot" @close="navigate('home')" />
        <RemoteConnectionPanel ref="devicesPanel" embedded v-else-if="page === 'devices'" :platform="platform" hide-title :desktop-bento="false" />
        <p v-if="loading" class="personal-note" role="status">{{ t('sundayHistoryLoading') }}</p>
        <p v-if="error" class="personal-error" role="alert">{{ error }} <button type="button" v-if="!ready" @click="load">{{ t('sundayHistoryRetry') }}</button></p>
        <p v-if="saved" class="personal-note" role="status">{{ t('已保存') }}</p>
      </div>
    </template>
  </SundayAppDialog>
</template>
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SundayAppDialog from './SundayAppDialog.vue'
import SundayDelegationPanel from './SundayDelegationPanel.vue'
import SundayHistoryPanel from './SundayHistoryPanel.vue'
import type {SundayDelegation} from '@/composables/useSundayDelegations'
import type {LamToolsTransport} from '@/transport'
import AssistantAvatarField from './AssistantAvatarField.vue'
import RemoteConnectionPanel from './RemoteConnectionPanel.vue'
import { t } from '@/i18n'
import { assistantDisplayPreferences as appearance, ASSISTANT_DISPLAY_NAMESPACE, normalizeAssistantDisplayPreferences, setAssistantDisplayPreferences } from '@/composables/useAssistantDisplayPreferences'
const props=defineProps<{open:boolean,status:string,runningCount:number,platform:'mobile'|'desktop'|'web',tasks?:SundayDelegation[];activeTasks?:SundayDelegation[];ledgerError?:boolean;remoteOffline?:boolean;hasMore?:boolean;historyThreadId?:string;transport?:LamToolsTransport;projectId?:string|null;workRoot?:string|null;requestRpc:(method:string,params?:Record<string,unknown>)=>Promise<Record<string,unknown>>}>()
const emit=defineEmits<{close:[],refresh:[],more:[],open:[threadId:string]}>()
type Page='home'|'profile'|'prompt'|'devices'|'ledger'|'history'
const ledgerPanel=ref<InstanceType<typeof SundayDelegationPanel>>()
const historyPanel=ref<InstanceType<typeof SundayHistoryPanel>>()
const devicesPanel=ref<InstanceType<typeof RemoteConnectionPanel>>()
const page=ref<Page>('home')
const name=computed(()=>appearance.name.trim() || 'Sunday')
const pageTitle=computed(()=>t(page.value==='profile'?'sundayCenterProfile':page.value==='prompt'?'sundayCenterInstructions':page.value==='ledger'?'delegationBoard':page.value==='history'?'sundayHistoryArchives':'设备连接'))
const draftName=ref(''),draftAvatar=ref(''),draftPrompt=ref('')
const hasLoadedProfile=ref(false),hasLoadedPrompt=ref(false)
const loading=ref(false),busy=ref(false),ready=ref(false),saved=ref(false),error=ref('')
let revision=0
function reset(){++revision; loading.value=false; busy.value=false; ready.value=false; saved.value=false; error.value=''}
watch(()=>props.open,open=>{if(!open){reset();page.value='home';hasLoadedProfile.value=false;hasLoadedPrompt.value=false}})
function navigate(target:Page){reset();page.value=target;if(target==='ledger')emit('refresh');if(target==='profile'&&hasLoadedProfile.value||target==='prompt'&&hasLoadedPrompt.value)ready.value=true;else if(target==='profile'||target==='prompt')void load()}
function back(){if(busy.value)return; if(page.value==='home')emit('close'); else if(page.value==='ledger'&&ledgerPanel.value?.goBack()||page.value==='history'&&historyPanel.value?.goBack()||page.value==='devices'&&devicesPanel.value?.goBack?.())return; else navigate('home')}
async function load(){
  const requested=page.value; const id=++revision; loading.value=true;ready.value=false;error.value=''
  try{
    const namespace=requested==='profile'?ASSISTANT_DISPLAY_NAMESPACE:'core.sundayPersonal'
    const result=await props.requestRpc('settings.get',{namespace})
    if(id!==revision)return
    if(!result.value||typeof result.value!=='object'||Array.isArray(result.value)) throw new Error(t('sundayHistoryUnavailable'))
    const value=result.value as Record<string,unknown>
    if(requested==='profile'){setAssistantDisplayPreferences(normalizeAssistantDisplayPreferences(value));draftName.value=appearance.name;draftAvatar.value=appearance.avatar;hasLoadedProfile.value=true}
    else { draftPrompt.value=typeof value.prompt==='string'?value.prompt:'';hasLoadedPrompt.value=true }
    ready.value=true
  }catch(e){if(id===revision)error.value=e instanceof Error?e.message:String(e)}finally{if(id===revision)loading.value=false}
}
async function save(){
  if(busy.value||!ready.value)return
  const requested=page.value,id=revision;busy.value=true;error.value='';saved.value=false
  const namespace=requested==='profile'?ASSISTANT_DISPLAY_NAMESPACE:'core.sundayPersonal'
  const value=requested==='profile'?{name:draftName.value.trim(),avatar:draftAvatar.value}:{prompt:draftPrompt.value}
  try{
    const r=await props.requestRpc('settings.update',{namespace,value})
    if(id!==revision)return
    if(!r.value||typeof r.value!=='object'||Array.isArray(r.value))throw new Error(t('保存失败，请重试。'))
    if(requested==='profile'){setAssistantDisplayPreferences(normalizeAssistantDisplayPreferences(r.value));draftName.value=appearance.name;draftAvatar.value=appearance.avatar}
    else if(typeof (r.value as Record<string,unknown>).prompt==='string')draftPrompt.value=String((r.value as Record<string,unknown>).prompt)
    saved.value=true
  }catch(e){if(id===revision)error.value=e instanceof Error?e.message:String(e)}finally{if(id===revision)busy.value=false}
}
</script>
<style scoped>
.personal-center{display:grid;gap:15px;min-width:0;width:100%;max-width:450px;margin-inline:auto;color:inherit;}
.profile-portrait{display:grid;place-items:center;width:78px;height:78px;overflow:hidden;border-radius:27px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb,currentColor 7%,transparent);font:500 34px/1 Georgia,serif;box-shadow:0 3px 8px color-mix(in srgb,currentColor 6%,transparent)}
.profile-portrait img{width:100%;height:100%;object-fit:cover}
.personal-state{margin:-12px 0 4px;text-align:center;font-size:14px;color:color-mix(in srgb,currentColor 64%,transparent)}
.personal-profile,.personal-menu button{width:100%;display:flex;align-items:center;justify-content:space-between;gap:12px;color:inherit;background:transparent;border:0;font:500 16px/1.4 system-ui,sans-serif;min-height:52px;padding:12px 18px;text-align:start;cursor:pointer;border-radius:16px;corner-shape:var(--sunday-g2-corner,superellipse(2))}
.personal-profile{justify-content:center;gap:9px;background:color-mix(in srgb,currentColor 6%,transparent);border-radius:20px;}
.personal-chevron,.personal-menu button span:last-child{font-size:22px;line-height:1;color:color-mix(in srgb,currentColor 48%,transparent);}
.personal-board{width:100%;text-align:start;color:inherit;background:transparent;cursor:pointer;display:grid;grid-template-columns:1fr auto;align-items:center;gap:14px;padding:23px 22px;border:1px solid color-mix(in srgb,currentColor 9%,transparent);border-radius:26px;corner-shape:var(--sunday-g2-corner,superellipse(2));box-shadow:0 2px 4px color-mix(in srgb,currentColor 4%,transparent),0 10px 24px color-mix(in srgb,currentColor 4%,transparent);}
.personal-board-copy{display:grid;gap:9px;min-width:0}.personal-board-copy>span{font-size:15px;color:color-mix(in srgb,currentColor 74%,transparent)}.personal-board-copy strong{font:400 39px/1.05 Georgia,serif;letter-spacing:-.04em}.personal-board-copy small{font:500 14px/1.4 system-ui,sans-serif;letter-spacing:0}
.board-open{display:grid;place-items:center;width:48px;height:48px;border:0;border-radius:18px;corner-shape:var(--sunday-g2-corner,superellipse(2));color:inherit;background:color-mix(in srgb,currentColor 7%,transparent);font-size:28px;cursor:pointer;}
.personal-menu{display:grid;gap:4px;padding:6px;border-radius:24px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:color-mix(in srgb,currentColor 3%,transparent)}
.personal-menu button:hover,.personal-profile:hover,.personal-board:hover{background:color-mix(in srgb,currentColor 10%,transparent)}
.personal-editor{display:grid;gap:20px;min-width:0;padding-top:12px}.personal-field{display:grid;gap:8px;font-size:15px;font-weight:500}
.personal-editor input,.personal-editor textarea{box-sizing:border-box;width:100%;min-width:0;border:1px solid color-mix(in srgb,currentColor 14%,transparent);border-radius:18px;corner-shape:var(--sunday-g2-corner,superellipse(2));padding:14px;color:inherit;background:color-mix(in srgb,currentColor 4%,transparent);font:400 16px/1.5 system-ui,sans-serif;resize:vertical}
.personal-explanation{font-size:14px;line-height:1.6;margin:0;color:color-mix(in srgb,currentColor 72%,transparent)}
.personal-save{min-height:48px;border:0;border-radius:18px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--theme-control-solid,#262626);color:var(--theme-control-text,#fff);font:600 15px/1.3 system-ui,sans-serif;cursor:pointer}.personal-save:disabled{opacity:.45;cursor:default}
.personal-note,.personal-error{font-size:13px;margin:0;text-align:center}.personal-error{color:var(--red,#b44)}
.personal-center :deep(.device-page__refresh){min-width:max-content;white-space:nowrap!important;word-break:normal;overflow-wrap:normal;flex-shrink:0}
.personal-center :deep(.is-inline .delegation-ledger),.personal-center :deep(.is-inline .sunday-history-archive){max-height:none;overflow:visible}
.personal-center :focus-visible{outline:2px solid currentColor;outline-offset:2px}
</style>
