
<script setup lang="ts">
import { computed, ref, watch, watchEffect } from 'vue'
import CoreSettings from '@/components/CoreSettings.vue'
import { createCatalogMutations } from './model-catalog-lab-mutations'
import { settingsFixture } from './settings-lab-state'
import { settingsThemeVars } from '@/helpers/settingsTheme'
import { SUNDAY_LIGHT_THEME,SUNDAY_DARK_THEME,DEFAULT_THEME_SCHEDULE,resolveScheduledThemeMode,themeToCSSVars,themeForMode,type ThemeArea,type ThemeData,type ThemeMode,type ThemePreset } from '@/helpers/theme'
import { DEFAULT_MESSAGE_STREAM } from '@/helpers/messageStreamStyle'
import type { CorePermissionPreset, CoreModelCatalogView } from '@/composer/execution'
import type { CoreSettingsModel,CoreSettingsProvider,CoreSettingsModelGroup } from '@/components/model-catalog/types'
import { useThemeStudio } from '@/composables/useThemeStudio'
const props=defineProps<{mobile:boolean}>()
const initialDark=new URLSearchParams(location.search).get('theme')==='dark'
const mode=ref<ThemeMode>(initialDark?'dark':'light')
const schedule=ref({...DEFAULT_THEME_SCHEDULE})
const effective=computed(()=>mode.value==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):mode.value==='scheduled'?resolveScheduledThemeMode(schedule.value):mode.value==='dark'?'dark':'light')
const theme=ref<ThemeData>(structuredClone(initialDark?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME))
const density=ref<'standard'|'compact'|'loose'>('standard'),width=ref(820)
const stream=ref({...DEFAULT_MESSAGE_STREAM})
const permission=ref<CorePermissionPreset>('auto'),outside=ref(false),catalogView=ref<CoreModelCatalogView>('provider')
const models=ref<CoreSettingsModel[]>([{id:'demo-model',provider_id:'demo-provider',model_id:'demo-model',display_name:'示例模型',capability:'multimodal',is_default:true}])
const providers=ref<CoreSettingsProvider[]>([{id:'demo-provider',name:'示例供应商',api_type:'openai',base_url:'https://sunday-demo.invalid/v1',has_api_key:true}])
const groups=ref<CoreSettingsModelGroup[]>([])
const statuses:Record<string,Record<string,unknown>>={'demo-provider':{state:'ok',detail:'隔离模拟，不使用真实密钥'}}
const {persistCatalog,deleteModel,deleteProvider}=createCatalogMutations(models,providers,groups,statuses,settingsFixture.checkFailure)
function setDefault(id:string){models.value=models.value.map(m=>({...m,is_default:m.id===id}))}
function deleteGroup(id:string){groups.value=groups.value.filter(g=>g.id!==id)}
async function rpc(method:string,p:Record<string,unknown>={}){
  if(method==='direct.catalog')return {models:models.value.filter(m=>m.enabled!==false).map(m=>({ ...m, model_record_id:m.id, provider_name:providers.value.find(p=>p.id===m.provider_id)?.name, output_type:'text',has_api_key:providers.value.find(p=>p.id===m.provider_id)?.has_api_key===true })), imagegen:{configured:false}}
  if(method==='config.providers.status'||method==='config.providers.probe')return {providers:statuses}
  if(method==='config.model_groups.list')return {groups:groups.value,revision:1}
  return settingsFixture.rpc(method,p)
}

const section=ref(props.mobile?'':'models')
const {studioOpen}=useThemeStudio()
function resetTheme(){theme.value=structuredClone(effective.value==='dark'?SUNDAY_DARK_THEME:SUNDAY_LIGHT_THEME)}
function setThemeMode(next:ThemeMode){mode.value=next;resetTheme()}
watch(effective,resetTheme)
function edit(area:ThemeArea,field:string,value:unknown){(theme.value as unknown as Record<string,unknown>)[area+field]=value}
function applyPreset(preset:ThemePreset){theme.value={...theme.value,...themeForMode(preset,effective.value)}}
function addStop(area:ThemeArea){const stops=theme.value[(area+'Stops') as keyof ThemeData];if(Array.isArray(stops))edit(area,'Stops',[...stops,{color:'#888888',position:50}])}
function removeStop(area:ThemeArea,index:number){const stops=theme.value[(area+'Stops') as keyof ThemeData];if(Array.isArray(stops))edit(area,'Stops',stops.filter((_,i)=>i!==index))}
function sortStops(area:ThemeArea){const stops=theme.value[(area+'Stops') as keyof ThemeData];if(Array.isArray(stops))edit(area,'Stops',[...stops].sort((a,b)=>a.position-b.position))}
watchEffect(()=>{document.documentElement.dataset.msThemeMode=effective.value;document.documentElement.style.colorScheme=effective.value;for(const[k,v]of Object.entries({...themeToCSSVars(theme.value),...settingsThemeVars(theme.value)}))document.documentElement.style.setProperty(k,String(v))})
function close(){location.href='./ui-lab.html'}
function switchPlatform(){const p=new URLSearchParams(location.search);p.set('platform',props.mobile?'desktop':'mobile');location.search=p.toString()}
</script>
<template>
  <div class="settings-lab" data-settings-lab>
    <header class="lab-head">
      <a href="./coverage.html">‹ 体验目录</a>
      <div><strong>设置 · {{mobile?'手机':'电脑版'}}</strong><small>真实界面 / 模拟配置，不连接本机；刷新即重置</small></div>
      <button data-settings-platform @click="switchPlatform">{{mobile?'桌面':'手机'}}布局</button>
      <button data-settings-fail @click="settingsFixture.failNext()">下次写入失败</button>
    </header>
    <main class="settings-stage core-app-page">
      <CoreSettings :models="models" :providers="providers" :model-groups="groups" :catalog-view="catalogView" :density="density" :content-width="width" :theme="theme" :theme-mode="mode" :theme-schedule="schedule" :effective-theme-mode="effective" :message-stream="stream" :command-shell-platform="mobile?'mobile':'windows'" :permission-preset="permission" :allow-access-outside-workdir="outside" :request-rpc="rpc" :persist-catalog="persistCatalog" :allow-environment-import="false"
        @close="close" @section-change="section=$event" @update:catalog-view="catalogView=$event" @update:density="density=$event" @update:content-width="width=$event" @update:theme-mode="setThemeMode" @update:theme-schedule="schedule=$event" @update:message-stream="stream=$event" @update-permission-preset="permission=$event" @update-allow-outside-workdir="outside=$event" @delete-model="deleteModel" @delete-provider="deleteProvider" @set-default-model="setDefault" @delete-model-group="deleteGroup"
        @reset-theme="resetTheme" @apply-preset="applyPreset" @update-stops="(a,v)=>edit(a,'Stops',v)" @update-angle="(a,v)=>edit(a,'Angle',v)" @update-opacity="(a,v)=>edit(a,'Opacity',v)" @update-text-color="(a,v)=>edit(a,'Text',v)" @update-fill-mode="(a,v)=>edit(a,'Fill',v)" @update-glass-level="(a,v)=>edit(a,'Glass',v)" @update-image="(a,v)=>edit(a,'Image',v)" @update-image-fit="(a,v)=>edit(a,'ImageFit',v)" @update-process-icon-color="theme.processIconColor=$event" @add-stop="addStop" @remove-stop="removeStop" @sort-stops="sortStops" />
    </main>
    <aside v-if="section==='models'||section==='account'||section==='speech'||studioOpen" class="lab-related">
      <a v-if="section==='models'" href="./model-lab.html">完整模型管理体验 →</a><a v-if="section==='models'" href="./local-model-lab.html">本地模型部署体验 →</a>
      <a v-if="section==='account'" href="./pairing-lab.html">完整配对流程 →</a><a v-if="section==='speech'" href="./voice-lab.html">完整语音及工坊流程 →</a>
      <span v-if="studioOpen">可视化编辑器为应用级实验入口；此独立设置页不修改真实应用。<button @click="studioOpen=false">关闭</button></span>
    </aside>
  </div>
</template>
<style scoped>
.settings-lab{height:100dvh;min-height:0;display:flex;flex-direction:column;box-sizing:border-box;color:var(--theme-main-text);background:var(--theme-main-solid)}
.lab-head{flex:none;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 16px;flex-wrap:wrap;border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent)}
.lab-head>div{flex:1;text-align:center;min-width:140px}.lab-head small{display:block;font-size:12px;opacity:.78}
.lab-head a,.lab-head button,.lab-related a,.lab-related button{font:inherit;font-size:13px;color:inherit;border:1px solid color-mix(in srgb,currentColor 16%,transparent);border-radius:12px;corner-shape:superellipse(2);padding:8px 10px;background:none;text-decoration:none;cursor:pointer}
.settings-stage{flex:1;min-width:0;min-height:0;display:flex;overflow:hidden}.settings-stage>:deep(.settings-root){width:100%;height:100%;min-height:0}
.lab-related{flex:none;display:flex;justify-content:center;gap:8px;padding:8px;flex-wrap:wrap}
@media(max-width:600px){.lab-head{padding:9px 12px}.lab-head>div{order:3;flex-basis:100%}.lab-head a,.lab-head button{font-size:12px;padding:7px}}
</style>
