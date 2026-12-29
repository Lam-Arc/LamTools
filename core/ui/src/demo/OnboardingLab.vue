<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import type { CoreSettingsProviderPayload } from '@/components/model-catalog/types'
import { type FirstRunAgentPreferences } from '@/firstRun/agentPreferences'
import { setUiLanguage, type UiLanguage } from '@/i18n'
import type { ThemeData } from '@/helpers/theme'

defineProps<{ theme: ThemeData }>()
const active=ref(false), ready=ref(false), outcome=ref(''), failure=ref(true)
const provider=ref(''), model=ref(''), notice=ref('')
const preferences=ref<FirstRunAgentPreferences>({permissionPreset:'auto', instructions:'', memoryEnabled:true})
let providerFail=false, preferenceReadFail=false, preferenceSaveFail=false
let previousRequest:string|undefined
const demoKey='LAB-ONLY'
const pause=()=>new Promise<void>(resolve=>setTimeout(resolve,420))
function start(modelReady:boolean){
  ready.value=modelReady
  provider.value=modelReady?'示例服务':''
  model.value=modelReady?'demo-chat':''
  preferences.value={permissionPreset:'auto', instructions:'', memoryEnabled:true}
  providerFail=failure.value
  preferenceReadFail=failure.value
  preferenceSaveFail=failure.value
  previousRequest=undefined
  outcome.value='';notice.value=''
  setUiLanguage('zh-CN')
  active.value=true
}
async function save(payload:CoreSettingsProviderPayload & {onboarding_request_id?:string}){
  await pause()
  // No network, no storage, no real key. Only the deliberately invalid demo string is accepted.
  if(payload.api_key!==demoKey) throw new Error('请使用示例密钥 LAB-ONLY，不要输入真实 API Key。')
  if (!payload.onboarding_request_id) throw new Error('缺少本次配置编号，请重新开始。')
  if(providerFail){providerFail=false;previousRequest=payload.onboarding_request_id;throw new Error('模拟服务暂时不可用。请直接重试。')}
  notice.value=previousRequest===payload.onboarding_request_id?'同一次配置已安全重试。':'已模拟保存。'
  provider.value=payload.name;model.value=payload.models?.[0]?.model_id||'demo-chat'
}
async function loadPreferences(){
  await pause()
  if(preferenceReadFail){preferenceReadFail=false;throw new Error('模拟读取偏好失败。请重试。')}
  return {...preferences.value}
}
async function savePreferences(next:FirstRunAgentPreferences){
  await pause()
  if(preferenceSaveFail){preferenceSaveFail=false;throw new Error('模拟保存偏好失败。请重试。')}
  preferences.value={...next}
}
async function saveLanguage(locale:UiLanguage){await pause();setUiLanguage(locale)}
function close(type:'skipped'|'finished'){active.value=false;outcome.value=type}
function blockExternal(event:MouseEvent){
  const target=event.target instanceof Element?event.target.closest('.onboarding-links a'):null
  if(!target)return
  event.preventDefault();event.stopImmediatePropagation()
  notice.value='体验站不会打开实际供应商网站。'
}
onMounted(()=>document.addEventListener('click',blockExternal,true))
onBeforeUnmount(()=>document.removeEventListener('click',blockExternal,true))
</script>
<template>
  <main class="onboard-lab" data-onboarding-lab :inert="active || undefined">
    <header><a href="./coverage.html">‹ 返回体验目录</a><span>Sunday UI · 演练</span></header>
    <section class="lab-card">
      <h1>首次使用</h1>
      <p>真实首次使用界面。仅模拟设置，不联网、不保存密钥；请使用 <code>LAB-ONLY</code>，不要输入真实 API Key。</p>
      <div class="lab-options">
        <button data-onboarding-lab-new @click="start(false)">全新安装 <span>语言 / 模型 / 偏好</span></button>
        <button data-onboarding-lab-ready @click="start(true)">已有模型 <span>直接配置偏好</span></button>
      </div>
      <SundaySwitch v-model="failure" label="模拟首次失败">模拟首次失败，体验重试</SundaySwitch>
      <p class="lab-note">本地部署及语音设置使用独立体验页；真实系统权限、接口验证和服务安装需在设备端验收。</p>
      <a href="./local-model-lab.html">本地模型部署体验</a>
    </section>
    <section v-if="outcome" class="lab-card lab-result" data-onboarding-lab-outcome :data-outcome="outcome">
      <h2>{{outcome==='finished'?'设置完成':'直接开始'}}</h2>
      <p>{{outcome==='finished'?'只记录本页模拟结果，未修改真实配置。':'已跳过此轮配置，可随时重新开始。'}}</p>
      <dl v-if="outcome==='finished'"><div><dt>服务</dt><dd>{{provider}}</dd></div><div><dt>模型</dt><dd>{{model}}</dd></div><div><dt>默认授权</dt><dd data-lab-permission>{{preferences.permissionPreset==='auto'?'自动':preferences.permissionPreset==='ask'?'询问':'全权限'}}</dd></div><div><dt>记忆</dt><dd>{{preferences.memoryEnabled?'开启':'关闭'}}</dd></div></dl>
      <p v-if="notice">{{notice}}</p>
      <a class="lab-primary" href="./index.html">进入主界面体验</a>
    </section>
  </main>
  <OnboardingWizard v-if="active" :theme="theme" first-run :model-ready="ready" :save="save"
    :load-preferences="loadPreferences" :save-preferences="savePreferences" :save-language="saveLanguage"
    @skip="close('skipped')" @finish="close('finished')"/>
</template>
<style scoped>
.onboard-lab{box-sizing:border-box;min-height:100dvh;padding:24px 16px 48px;color:var(--theme-main-text);background:var(--theme-main-solid);display:grid;align-content:start;justify-items:center;gap:16px}
header{width:min(100%,650px);display:flex;justify-content:space-between;gap:12px;align-items:center;font-size:13px}a{color:inherit;text-underline-offset:3px}header span{opacity:.65}
.lab-card{box-sizing:border-box;width:min(100%,520px);border:1px solid color-mix(in srgb,currentColor 12%,transparent);border-radius:26px;corner-shape:superellipse(2);padding:24px;text-align:center;display:grid;gap:16px;box-shadow:0 3px 8px #00000006,0 14px 32px #00000008}
h1,h2,p{margin:0}h1{font-size:28px;letter-spacing:-.045em}h2{font-size:22px}p{font-size:14px;line-height:1.6}code{font-size:14px;font-weight:650}.lab-options{display:grid;grid-template-columns:1fr 1fr;gap:10px}.lab-options button,.lab-primary{display:grid;gap:4px;font:inherit;color:inherit;text-decoration:none;cursor:pointer;padding:14px 10px;border:1px solid color-mix(in srgb,currentColor 16%,transparent);background:transparent;border-radius:18px;corner-shape:superellipse(2);transition:background 160ms ease,transform 160ms ease}.lab-options button:hover{background:color-mix(in srgb,currentColor 7%,transparent)}.lab-options button:active{transform:scale(.98)}button span,.lab-note{font-size:12px;opacity:.75}.lab-primary{background:var(--theme-main-text);color:var(--theme-main-solid)}dl{margin:0;display:grid;gap:8px}dl>div{display:grid;grid-template-columns:1fr 1fr;gap:8px;text-align:left}dt,dd{margin:0;overflow-wrap:anywhere}dd{text-align:right;font-weight:600}
@media(max-width:360px){.lab-card{padding:18px}.lab-options{grid-template-columns:1fr}}
</style>
