<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, FileBox, FolderOpen, Power, RefreshCw, Settings2, Trash2, Download, Monitor, Check } from 'lucide-vue-next'
import { t } from '@/i18n/index'
import { splitNative } from '@/split/native'
import { requestLocalModelDownload } from '@/transfer/downloadHandoff'
import { modelArt } from '@/components/model-catalog/localModelArtwork'
import type { LibraryRecord, LibraryAsset } from './DesktopLocalAcquisition.vue'
import { retryAdmissionRequest } from '@/components/model-catalog/localModelAdmission'
const props=defineProps<{items:LibraryRecord[]; loading:boolean; error:string; activeRef?:string; busy:boolean; managedRefs:string[]; selectedRef?:string}>()
const emit=defineEmits<{start:[LibraryRecord]; configure:[LibraryRecord]; acquire:[]; refresh:[]; connect:[LibraryRecord]}>()
const query=ref(''), details=ref(''), pending=ref(false), issue=ref(''), confirm=ref<'remove'|'delete'|null>(null)
const visible=computed(()=>props.items.filter(x=>x.name.toLowerCase().includes(query.value.toLowerCase())))
const featured=computed(()=>!props.activeRef&&!props.busy ? props.items.find(x=>x.ref===props.selectedRef)||props.items.find(x=>x.configured&&x.runtimeState==='stopped')||props.items[0] : undefined)
const selected=computed(()=>props.items.find(x=>x.ref===details.value))
const status=(x:LibraryRecord)=>x.migration?.state==='moving'?t('正在移动'):x.transferUnknown?t('下载状态待刷新'):x.acquisition==='interrupted'?t('下载中断'):x.acquisition==='downloading'?t('下载中'):x.acquisition==='error'?t('获取失败'):t(({running:'运行中',loading:'正在加载',stopped:'已停止',unconfigured:'未配置',missing:'文件缺失',external:'本机服务'} as Record<string,string>)[x.runtimeState]||'未知')
const size=(x?:number)=>x==null?t('未知'):x>=1e9?(x/1e9).toFixed(2)+' GB':(x/1e6).toFixed(1)+' MB'
const ctx=(x?:number)=>x?((x%1024===0?x/1024+'K':x.toLocaleString())+' '+t('上下文')):t('上下文未知')
const action=(x:LibraryRecord)=>x.engine==='external'?emit('connect',x):x.configured?emit('start',x):emit('configure',x)
const assetStatus=(status?:string)=>t(({waiting:'等待中',active:'下载中',paused:'已暂停',recoverable:'可继续',complete:'已完成',error:'下载失败',removed:'已取消',missing:'文件缺失',unknown:'状态待刷新'} as Record<string,string>)[status||'']||'准备中')
const label=(x:LibraryRecord)=>x.engine==='external'?t('使用服务'):x.configured?props.activeRef?t('切换'):t('启动'):t('部署配置')
const disabled=(x:LibraryRecord)=>props.busy||x.migration?.state==='moving'||['downloading','interrupted'].includes(x.acquisition||'')||x.runtimeState==='running'||x.runtimeState==='missing'||x.engine==='unconfigured'
function open(x:LibraryRecord){details.value=x.ref;confirm.value=null;issue.value=''}
async function act(operation:string, data:Record<string,unknown>={}){
  if(!selected.value)return
  pending.value=true;issue.value=''
  try{
    const r=await splitNative<{cancelled?:boolean;retainedCopies?:string[]}>('native_local_models',{action:operation,reference:selected.value.ref,requestData:{ref:selected.value.ref,...data}})
    if(!r.cancelled){
      emit('refresh');confirm.value=null
      if(operation==='library_remove')details.value=''
      if(r.retainedCopies?.length)issue.value=t(operation==='library_remove'?'已移除记录；以下文件未能删除':'已移动模型；原位置仍有副本')+': '+r.retainedCopies.join(', ')
    }
  }catch(e){issue.value=e instanceof Error?e.message:String(e)}
  finally{pending.value=false}
}
function transfer(asset:LibraryAsset,operation:string){if(asset.gid)void act('library_transfer',{gid:asset.gid,operation})}
async function retryAdmission(){
  const data=retryAdmissionRequest(selected.value)
  if(!data||pending.value||selected.value?.transferUnknown)return
  pending.value=true;issue.value=''
  try{
    await splitNative('native_local_models',{action:'library_download',requestData:data})
    emit('refresh')
  }catch(e){issue.value=e instanceof Error?e.message:String(e)}
  finally{pending.value=false}
}
</script>
<template>
<section class="local-library" data-local-library>
  <header class="ll-heading"><div><p>LOCAL INTELLIGENCE / 02</p><h1>{{t('模型库')}}</h1><p>{{t('管理已有模型和部署配置。')}}</p></div><button class="btn btn--primary" @click="emit('acquire')">{{t('获取模型')}} <ArrowRight :size="16"/></button></header>
  <p v-if="error" role="alert">{{t('模型库状态待刷新')}} · {{error}} <button class="btn btn--quiet" @click="emit('refresh')">{{t('重试')}}</button></p>
  <p v-if="loading&&!items.length" role="status">{{t('正在读取模型库')}}</p>
  <div v-else-if="!items.length" class="ll-empty"><FileBox :size="44"/><h2>{{t('你的模型库还是空的')}}</h2><p>{{t('下载、导入、发现或连接模型后，即可在这里管理。')}}</p><button class="btn btn--primary" @click="emit('acquire')">{{t('获取模型')}}</button></div>
  <article v-if="featured" class="ll-hero" :class="{'ll-hero--long':featured.name.length>35}">
    <p>{{status(featured)}}</p><h2>{{featured.name}}</h2><p>{{featured.engine==='strata'?'Tide / Strata':featured.engine==='llama'?'llama.cpp':featured.engine==='external'?'OpenAI compatible':t('未配置引擎')}} · {{ctx(featured.context||featured.contextNative)}}</p>
    <div class="ll-actions"><button class="btn btn--primary" :disabled="disabled(featured)" @click="action(featured)"><Power :size="16"/>{{label(featured)}}</button><button class="btn btn--quiet" @click="open(featured)">{{t('管理文件')}}<ArrowRight :size="14"/></button></div>
  </article>
  <div v-if="items.length" class="ll-bar"><h3>{{t('全部模型')}} · {{items.length}}</h3><input v-model="query" :placeholder="t('搜索模型')" :aria-label="t('搜索模型')"/></div>
  <div v-for="m in visible" :key="m.ref" class="ll-row">
    <img v-if="modelArt(m.source?.repo||m.name,'.svg')" class="ll-original" :src="modelArt(m.source?.repo||m.name,'.svg')" width="22" height="22" alt=""/><component v-else :is="m.engine==='external'?Monitor:FileBox" :size="22"/>
    <div class="ll-name"><strong>{{m.name}}</strong><small>{{m.engine}} · {{status(m)}} · {{ctx(m.context||m.contextNative)}}</small></div>
    <span class="ll-row-status">{{size(m.bytes)}}</span>
    <div class="ll-actions"><button class="btn btn--quiet" @click="open(m)">{{t('详情')}}</button><button v-if="m.runtimeState!=='running'" class="btn btn--secondary" :disabled="disabled(m)" @click="action(m)">{{label(m)}}</button></div>
  </div>
  <section v-if="selected" class="ll-detail">
    <div class="ll-bar"><h2>{{selected.name}}</h2><button class="btn btn--quiet" @click="details='';confirm=null">{{t('关闭')}}</button></div>
    <p>{{status(selected)}} · {{ctx(selected.context||selected.contextNative)}} <span v-if="selected.source"> · {{selected.source.repo}} @ {{selected.source.revision}}</span></p>
    <p v-if="selected.issue" role="alert">{{selected.issue}}</p>
    <div v-if="selected.migration" role="status">
      <p>{{selected.migration.state==='moving'?t('正在移动文件'):selected.migration.state==='complete'?t('移动完成'):t('移动失败')}} · {{size(selected.migration.completedBytes)}} / {{size(selected.migration.totalBytes)}}</p>
      <progress v-if="selected.migration.state==='moving'" :value="selected.migration.completedBytes" :max="selected.migration.totalBytes"/>
      <p v-if="selected.migration.issue">{{selected.migration.issue}}</p>
      <p v-if="selected.migration.retainedCopies?.length">{{t(selected.migration.state==='error'?'以下文件已保留':'原位置仍有副本')}} · {{selected.migration.retainedCopies.join(', ')}}</p>
    </div>
    <template v-if="['downloading','interrupted'].includes(selected.acquisition||'')">
      <h3>{{t('统一下载')}}</h3>
      <div v-for="asset in selected.files?.length?selected.files:selected.assetFiles" :key="asset.path" class="ll-row ll-asset"><Download :size="18"/><div>{{asset.repositoryPath||asset.path}}<small>{{asset.completedBytes??t('未知')}} / {{asset.totalBytes??asset.bytes??t('未知')}} B · {{assetStatus(asset.status)}} <span v-if="asset.error"> · {{asset.error}}</span></small></div><div class="ll-actions"><button v-if="asset.gid&&['active','waiting'].includes(asset.status||'')" class="btn btn--quiet" @click="transfer(asset,'pause')">{{t('暂停')}}</button><button v-if="asset.gid&&['paused','recoverable'].includes(asset.status||'')" class="btn btn--quiet" @click="transfer(asset,'resume')">{{t('继续')}}</button><button v-if="asset.gid&&['error','removed'].includes(asset.status||'')" class="btn btn--quiet" @click="transfer(asset,'retry')">{{t('重试')}}</button><button v-if="asset.gid&&['active','waiting','paused','recoverable'].includes(asset.status||'')" class="btn btn--quiet" @click="transfer(asset,'cancel')">{{t('取消')}}</button><button v-if="!asset.gid&&!asset.reused&&asset.status==='error'&&!selected.transferUnknown&&retryAdmissionRequest(selected)" data-local-retry-admission class="btn btn--quiet" :disabled="pending" @click="retryAdmission">{{t('重新加入')}}</button><button v-if="asset.gid" class="btn btn--quiet" @click="requestLocalModelDownload(asset.gid)">{{t('查看下载')}}</button></div></div>
      <div v-if="selected.acquisition==='interrupted'&&!selected.transferUnknown" class="ll-actions"><button data-local-remove-interrupted class="btn btn--quiet" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'||managedRefs.includes(selected.ref)" @click="confirm='remove'">{{t('仅移除记录')}}</button><button v-if="selected.path&&(selected.files?.length?selected.files:selected.assetFiles)?.some(asset=>asset.gid&&!asset.reused)" data-local-delete-interrupted class="btn btn--quiet" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'||managedRefs.includes(selected.ref)" @click="confirm='delete'"><Trash2 :size="15"/>{{t('删除模型文件')}}</button></div>
    </template>
    <template v-else>
      <h3>{{t('模型文件')}}</h3><p v-if="selected.path">{{selected.path}}</p><p v-else>{{t('由运行引擎或外部服务管理')}}</p>
      <div v-for="asset in selected.assetFiles||[]" :key="asset.path" class="ll-bar"><span>{{asset.repositoryPath||asset.path}}</span><small>{{size(asset.bytes)}}</small></div>
      <div class="ll-actions">
        <button v-if="selected.path" type="button" class="btn btn--secondary" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'" @click="act('library_move')"><FolderOpen :size="15"/>{{t('移动文件')}}</button>
        <button v-if="selected.engine!=='external'&&selected.path" class="btn btn--quiet" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'" @click="emit('configure',selected)"><Settings2 :size="15"/>{{t('部署配置')}}</button>
        <button class="btn btn--quiet" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'||managedRefs.includes(selected.ref)" @click="confirm='remove'">{{t('仅移除记录')}}</button>
        <button v-if="selected.path" class="btn btn--quiet" :disabled="pending||busy||selected.migration?.state==='moving'||selected.runtimeState==='running'||managedRefs.includes(selected.ref)" @click="confirm='delete'"><Trash2 :size="15"/>{{t('删除模型文件')}}</button>
      </div>
      <p v-if="managedRefs.includes(selected.ref)">{{t('此模型已加入供应商，请先从供应商移除后再删除模型记录。')}}</p>
    </template>
      <div v-if="confirm" class="ll-confirm" role="alert"><strong>{{confirm==='delete'?t('永久删除此模型的文件？'):t('仅从库中移除这条记录？')}}</strong><p>{{confirm==='delete'?t('共有配套与其他模型的文件将保留。'):t('原始文件不会删除。')}}</p><div class="ll-actions"><button class="btn btn--quiet" @click="confirm=null">{{t('取消')}}</button><button class="btn btn--primary" :disabled="pending" @click="act('library_remove',{deleteFiles:confirm==='delete'})">{{t('确认')}}</button></div></div>
  </section>
  <p v-if="issue" role="alert">{{issue}}</p>
</section>
</template>
<style scoped>
.local-library{display:grid;gap:20px;min-width:0;container-type:inline-size;--ll-edge:color-mix(in srgb,currentColor 15%,transparent);--ll-paper:var(--theme-model-ink-base,#f9f6f0);--ll-text:var(--theme-model-ink-text,#30242b);--ll-accent:var(--theme-model-ink-accent,#74415c)}
.local-library h1,.local-library h2,.local-library h3,.local-library p{margin:0}.local-library p,.local-library small{opacity:.76;line-height:1.5;overflow-wrap:anywhere}.local-library small{display:block;font-size:12px;margin-top:4px}.ll-original{object-fit:contain}:global([data-ms-theme-mode=dark] .ll-original){filter:invert(1)}.ll-heading,.ll-bar,.ll-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.ll-heading,.ll-bar{justify-content:space-between}.ll-heading>div{display:grid;gap:9px}.ll-heading h1{font-size:clamp(30px,5cqi,54px);letter-spacing:-.045em;font-weight:560;line-height:1.12}.ll-heading>div>p:first-child{font-size:11px;letter-spacing:.14em}.ll-empty,.ll-hero{border-radius:42px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--ll-paper);color:var(--ll-text);padding:clamp(22px,4cqi,42px);display:grid;gap:14px}.ll-empty{justify-items:center;text-align:center}.ll-hero h2{font-size:clamp(28px,4.5cqi,49px);letter-spacing:-.04em;line-height:1.12;overflow-wrap:anywhere}.ll-hero--long h2{font-size:clamp(23px,3.2cqi,37px);text-wrap:balance}.ll-hero .btn--primary,.ll-empty .btn--primary{background:var(--ll-accent);color:var(--ll-paper);border-color:transparent}.ll-hero .btn--quiet{color:inherit}.ll-row{display:grid;grid-template-columns:26px minmax(0,1fr) auto auto;gap:12px;align-items:center;padding:13px 0;border-bottom:1px solid var(--ll-edge);min-width:0;overflow-wrap:anywhere}.ll-asset{grid-template-columns:26px minmax(0,1fr) auto}.ll-name strong{font-weight:550}.ll-detail{border-top:1px solid var(--ll-edge);padding-top:18px;display:grid;gap:15px}.ll-confirm{display:grid;gap:10px;border:1px solid var(--ll-edge);border-radius:18px;padding:18px}.ll-bar input{max-width:100%;padding:8px 10px;background:transparent;color:inherit;font:inherit;border:1px solid var(--ll-edge);border-radius:12px;corner-shape:var(--sunday-g2-corner,superellipse(2))}
/* Local model names and repository filenames are opaque identifiers. Their
   min-content widths must never enlarge the entire model library. */
.local-library,.ll-detail { grid-template-columns: minmax(0,1fr); }
.ll-detail { min-width: 0; }
.ll-detail > .ll-bar > :is(h2,span) {
  flex: 1 1 0;
  min-width: 0;
  overflow-wrap: anywhere;
}
.ll-detail > .ll-bar > :is(button,small) { flex: none; }
.ll-detail > .ll-bar > small { white-space: nowrap; }
@container(max-width:520px){.ll-row{grid-template-columns:26px minmax(0,1fr)}.ll-row>.ll-actions,.ll-row-status{grid-column:2}.ll-row-status{font-size:12px}}
</style>
