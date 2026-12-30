<script lang="ts">
export type Recommendation = { id:string; name:string; repo:string; quant:string; purpose:string; context:number; contextNative?:number; backend:string; bytes:number; filename:string; revision:string }
export type CatalogRow = { provider:string; repo:string; name:string; url:string; downloads?:number; nativeContext?:number; revision?:string; icon?:string; gated?:boolean|string }
export type CatalogFile = { path:string; bytes?:number|null; format?:string|null; role?:string; sha256?:string|null }
export type CatalogDetail = CatalogRow & { revision:string; files:CatalogFile[] }
export type LibraryAsset = { path:string; repositoryPath?:string; bytes?:number; gid?:string; status?:string; completedBytes?:number|string; totalBytes?:number|string; bytesPerSecond?:number|string; error?:string; reused?:boolean }
export type LibraryRecord = { ref:string; name:string; path?:string; engine:string; bytes?:number; configured:boolean; acquisition?:string; runtimeState:string; context?:number; contextNative?:number; contextMax?:number; backend?:string; port?:number; model?:string; files:LibraryAsset[]; assetFiles?:LibraryAsset[]; transferUnknown?:boolean; issue?:string; migration?:{state:string;completedBytes:number;totalBytes:number;issue?:string;retainedCopies?:string[]}; source?:{provider:string;repo:string;revision:string;url:string} }
</script>
<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import UiSelect from '@/components/UiSelect.vue'
// user:“在线模型库信息可以依赖联网获取，不强制本地索引，轻量、快速、全面”+(每个平台独立分页，详情按实际版本加载)
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import { ArrowLeft, ArrowRight, Download, FolderOpen, FileBox, FolderSearch, Link2, Monitor, Search, RefreshCw, LoaderCircle, Check, PackageOpen } from 'lucide-vue-next'
import { t } from '@/i18n/index'
import { splitNative } from '@/split/native'
import { requestLocalModelDownload } from '@/transfer/downloadHandoff'
import { modelFamily as family, modelArt as art } from '@/components/model-catalog/localModelArtwork'
import { retryAdmissionRequest } from '@/components/model-catalog/localModelAdmission'
const props=defineProps<{recommendations:Recommendation[]; library:LibraryRecord[]; preview?:boolean; device?:{gpu?:string;ramMiB?:number;vramMiB?:number}}>()
const emit=defineEmits<{acquired:[string[]]; refresh:[]; connect:[number,string[],Record<string,"text"|"multimodal">?]; storage:[]}>()
type Screen='home'|'catalog'|'link'|'import'|'discover'|'connect'|'detail'|'download'
const screen=ref<Screen>('home'), previous=ref<Screen>('catalog')
const providers=['huggingface','modelscope']
const labels:Record<string,string>={huggingface:'Hugging Face',modelscope:'ModelScope'}
const query=ref(''), searchTerm=ref(''), source=ref('all')
const results=ref<Record<string,CatalogRow[]>>({huggingface:[],modelscope:[]})
const cursors=ref<Record<string,string|number|null>>({huggingface:null,modelscope:null})
const sourceError=ref<Record<string,string>>({}), sourcePending=ref<Record<string,boolean>>({})
const sourceRetryNext=ref<Record<string,boolean>>({})
const detail=ref<CatalogDetail>(), link=ref(''), primary=ref(''), chosen=ref<string[]>([])
const failedDetail=ref<{row:CatalogRow;initial?:string}>()
const showAllFiles=ref(false), fileSearch=ref(''), versions=ref<{name:string;revision:string;kind:string}[]>([]), versionIssue=ref('')
const autoPrimaryFiles=ref<string[]>([])
const busy=ref(false), issue=ref(''), discovered=ref<string[]>([]), selected=ref<string[]>([])
const port=ref('11434'), services=ref<string[]>([]), servicePorts=ref<Record<string,string[]>>({})
const downloadRef=ref(''), runningDownload=computed(()=>props.library.find(x=>x.ref===downloadRef.value))
const downloadAssets=computed(()=>runningDownload.value?.files?.length?runningDownload.value.files:runningDownload.value?.assetFiles||[])
const downloadPercent=computed(()=>{
  const a=downloadAssets.value
  if(!a.length||runningDownload.value?.transferUnknown||a.some(x=>!(Number(x.totalBytes||x.bytes)>0)||x.completedBytes==null))return null
  const total=a.reduce((v,x)=>v+Number(x.totalBytes||x.bytes),0)
  const done=a.reduce((v,x)=>v+Math.min(Number(x.completedBytes),Number(x.totalBytes||x.bytes)),0)
  return Math.floor(done*100/total)
})
const formatted=(n?:number|string|null)=>n==null?t('未知'):Number(n)>=1e9?(Number(n)/1e9).toFixed(2)+' GB':Number(n)>=1e6?(Number(n)/1e6).toFixed(1)+' MB':Math.ceil(Number(n)/1024)+' KB'
const dark=ref(typeof document!=='undefined'&&document.documentElement.getAttribute('data-ms-theme-mode')==='dark')
const reduce=ref(typeof window!=='undefined'&&typeof window.matchMedia==='function'&&window.matchMedia('(prefers-reduced-motion: reduce)').matches)
let themeObserver:MutationObserver|undefined
let motionQuery:MediaQueryList|undefined
function motionChange(e:MediaQueryListEvent){reduce.value=e.matches}
onMounted(()=>{
 if(typeof MutationObserver!=='undefined'){
  themeObserver=new MutationObserver(()=>{dark.value=document.documentElement.getAttribute('data-ms-theme-mode')==='dark'})
  themeObserver.observe(document.documentElement,{attributes:true,attributeFilter:['data-ms-theme-mode']})
 }
 if(typeof window.matchMedia==='function'){motionQuery=window.matchMedia('(prefers-reduced-motion: reduce)');motionQuery.addEventListener('change',motionChange)}
})
const artSuffix=computed(()=>'-'+(dark.value?'dark':'light')+(reduce.value?'-dots.png':'.webp'))
const ctx=(n?:number)=>n?((n%1024===0?n/1024+'K':n.toLocaleString())):t('未知')
const sourceOptions=computed(()=>[{value:'all',label:t('全部来源')},...providers.map(value=>({value,label:labels[value]}))])
const revisionOptions=computed(()=>detail.value?[
  {value:'current',label:t('当前版本')+' · '+detail.value.revision.slice(0,9)},
  ...versions.value.map((v,index)=>({value:String(index),label:v.name+' · '+v.kind})),
]:[])
function changeRevision(value:string){
  const revision=versions.value[Number(value)]?.revision
  if(detail.value&&revision&&revision!==detail.value.revision)void chooseDetail({...detail.value,revision})
}
const providerList=computed(()=>source.value==='all'?providers:[source.value])
const rows=computed(()=>providerList.value.flatMap(p=>results.value[p]||[]))
const files=computed(()=> (detail.value?.files||[]).filter(x=>(showAllFiles.value||x.role!=='companion'&&x.format||chosen.value.includes(x.path))&&(!fileSearch.value||x.path.toLowerCase().includes(fileSearch.value.toLowerCase()))))
let searchSeq=0, actionSeq=0
// Results and selections describe the probed port, never an edited address.
watch(port,(next,old)=>{
  if(String(next)===String(old))return
  services.value=[];selected.value=[]
},{flush:'sync'})
const assetStatus=(status?:string)=>t(({waiting:'等待中',active:'下载中',paused:'已暂停',recoverable:'可继续',complete:'已完成',error:'下载失败',removed:'已取消',missing:'文件缺失',unknown:'状态待刷新'} as Record<string,string>)[status||'']||'准备中')
const errorText=(e:unknown)=>e instanceof Error?e.message:String(e)
const api=<T>(action:string,data:Record<string,unknown>={})=>splitNative<T>('native_local_models',{action,requestData:data})
function route(next:Screen){if(props.preview)return;actionSeq++;issue.value='';failedDetail.value=undefined;busy.value=false;screen.value=next}
function back(){route(screen.value==='detail'?previous.value:'home')}
async function fetchSource(p:string,next=false){
  if(sourcePending.value[p])return
  const seq=searchSeq
  sourcePending.value[p]=true
  sourceError.value[p]=''
  try{
    const x=await api<{catalog:{items:CatalogRow[];next:string|number|null}}>('catalog_search',{provider:p,query:searchTerm.value,cursor:next?cursors.value[p]:null})
    if(seq!==searchSeq)return
    const merged=next?[...results.value[p],...x.catalog.items]:x.catalog.items
    results.value[p]=Array.from(new Map(merged.map(r=>[r.repo,r])).values())
    cursors.value[p]=x.catalog.next
    delete sourceRetryNext.value[p]
  }catch(e){if(seq===searchSeq){sourceError.value[p]=errorText(e);sourceRetryNext.value[p]=next}}
  finally{if(seq===searchSeq)sourcePending.value[p]=false}
}
function search(){
  searchSeq++;searchTerm.value=query.value.trim()
  results.value={huggingface:[],modelscope:[]};cursors.value={huggingface:null,modelscope:null};sourceError.value={};sourcePending.value={};sourceRetryNext.value={}
  void Promise.allSettled(providerList.value.map(p=>fetchSource(p)))
}
function browse(){if(props.preview)return;route('catalog');search()}
watch(source,()=>{if(screen.value==='catalog')search()})
async function chooseDetail(row:CatalogRow, initial?:string){
  const old=screen.value==='detail'?previous.value:screen.value
  previous.value=old; route('detail'); detail.value=undefined;primary.value='';chosen.value=[];fileSearch.value='';showAllFiles.value=false;versions.value=[];versionIssue.value=''
  const seq=++actionSeq;busy.value=true
  try{
    const r=await api<{catalog:CatalogDetail}>('catalog_detail',{provider:row.provider,repo:row.repo,revision:row.revision})
    if(seq!==actionSeq)return
    setDetail(r.catalog,initial)
  }catch(e){if(seq===actionSeq){issue.value=errorText(e);failedDetail.value={row,initial}}}
  finally{if(seq===actionSeq)busy.value=false}
}
function retryDetail(){
  const request=failedDetail.value
  if(request&&!busy.value)void chooseDetail(request.row,request.initial)
}
async function loadVersions(){
  if(!detail.value)return
  const row=detail.value;const seq=actionSeq;versionIssue.value=''
  try{
    const r=await api<{revisions:{name:string;revision:string;kind:string}[]}>('catalog_revisions',{provider:row.provider,repo:row.repo})
    if(seq===actionSeq)versions.value=r.revisions
  }catch(e){if(seq===actionSeq)versionIssue.value=errorText(e)}
}
function setDetail(row:CatalogDetail,initial?:string){
  // user:“任何地方都不要出错”+(每次解析新的仓库/版本都重新建立选择，不能沿用前一个仓库的权重路径。)
  detail.value=row;primary.value='';chosen.value=[];autoPrimaryFiles.value=[];fileSearch.value='';showAllFiles.value=false;versions.value=[];versionIssue.value=''
  if(initial&&row.files.some(x=>x.path===initial&&x.format)){selectPrimary(row.files.find(x=>x.path===initial)!)}
  else if(row.files.filter(x=>x.format&&x.role!=='companion').length===1){selectPrimary(row.files.find(x=>x.format&&x.role!=='companion')!)}
}
function recommend(row:Recommendation){if(props.preview)return;void chooseDetail({provider:'huggingface',repo:row.repo,name:row.name,url:'',revision:row.revision},row.filename)}
async function resolveLink(){
  const seq=++actionSeq;busy.value=true;issue.value=''
  try{
    const r=await api<{catalog:CatalogDetail;selectedFile?:string}>('catalog_link',{link:link.value})
    if(seq!==actionSeq)return
    previous.value='link';screen.value='detail';setDetail(r.catalog,r.selectedFile)
  }catch(e){if(seq===actionSeq)issue.value=errorText(e)}
  finally{if(seq===actionSeq)busy.value=false}
}
function selectPrimary(file:CatalogFile){
  if(file.role==='companion')return
  chosen.value=chosen.value.filter(path=>!autoPrimaryFiles.value.includes(path))
  autoPrimaryFiles.value=[file.path]
  primary.value=file.path
  const match=file.path.match(/^(.*)-([0-9]+)-of-([0-9]+)\.gguf$/i)
  if(match){
    const group=(detail.value?.files||[]).filter(f=>f.path.startsWith(match[1]+'-')&&f.path.endsWith('-of-'+match[3]+'.gguf')).sort((a,b)=>a.path.localeCompare(b.path))
    if(group.length){primary.value=group[0].path;autoPrimaryFiles.value=group.map(f=>f.path);chosen.value=[...new Set([...chosen.value,...group.map(f=>f.path)])];return}
  }
  if(!chosen.value.includes(file.path))chosen.value=[...chosen.value,file.path]
}
function toggleFile(file:CatalogFile){if(chosen.value.includes(file.path)){chosen.value=chosen.value.filter(x=>x!==file.path);if(primary.value===file.path)primary.value=''}else chosen.value=[...chosen.value,file.path]}
async function enqueue(){
  if(!detail.value||!primary.value||busy.value)return
  const seq=++actionSeq;busy.value=true;issue.value=''
  try{
    const row=detail.value
    const r=await api<{download:{ref:string;files:LibraryAsset[]}}>('library_download',{source:{provider:row.provider,repo:row.repo,revision:row.revision},primary:primary.value,files:chosen.value})
    if(seq===actionSeq){downloadRef.value=r.download.ref;route('download')}
    emit('refresh')
  }catch(e){if(seq===actionSeq)issue.value=errorText(e)}
  finally{if(seq===actionSeq)busy.value=false}
}
async function importFiles(action:string, paths?:string[]){
  if(busy.value)return
  const seq=++actionSeq;busy.value=true;issue.value=''
  try{
    const r=await api<{cancelled?:boolean;imported?:string[];errors?:{path:string;message:string}[]}>(action,paths?{paths}:{})
    if(r.cancelled)return
    if(seq!==actionSeq){if(r.imported?.length)emit('refresh');return}
    if(r.errors?.length)issue.value=r.errors.map(x=>x.path+': '+x.message).join('\n')
    if(r.imported?.length){emit('refresh');if(!issue.value)emit('acquired',r.imported)}
    else if(!issue.value)issue.value=t('未找到可导入的模型文件')
  }catch(e){if(seq===actionSeq)issue.value=errorText(e)}
  finally{if(seq===actionSeq)busy.value=false}
}
async function discover(custom=false){
  if(busy.value)return
  const seq=++actionSeq;busy.value=true;issue.value='';selected.value=[]
  try{
    const r=await api<{cancelled?:boolean;files?:string[]}>(custom?'library_scan_folder':'library_discover')
    if(seq===actionSeq&&!r.cancelled)discovered.value=r.files||[]
  }catch(e){if(seq===actionSeq)issue.value=errorText(e)}
  finally{if(seq===actionSeq)busy.value=false}
}
function selectPath(path:string){selected.value=selected.value.includes(path)?selected.value.filter(x=>x!==path):[...selected.value,path]}
async function probe(p=port.value){
  if(busy.value)return
  const seq=++actionSeq;busy.value=true;issue.value='';services.value=[];selected.value=[];port.value=p
  try{
    const r=await splitNative<{items:string[]}>('native_local_models',{action:'discover',port:Number(p)})
    if(seq!==actionSeq||Number(port.value)!==Number(p))return
    services.value=r.items;servicePorts.value[p]=r.items
  }catch(e){if(seq===actionSeq)issue.value=errorText(e)}
  finally{if(seq===actionSeq)busy.value=false}
}
async function probeKnown(){
  if(busy.value)return
  const seq=++actionSeq;busy.value=true;issue.value='';servicePorts.value={}
  try{
    const all=await Promise.allSettled(['8080','1234','11434'].map(async p=>({p,items:(await splitNative<{items:string[]}>('native_local_models',{action:'discover',port:Number(p)})).items})))
    if(seq!==actionSeq)return
    for(const r of all)if(r.status==='fulfilled'&&r.value.items.length)servicePorts.value[r.value.p]=r.value.items
    if(!Object.keys(servicePorts.value).length)issue.value=t('未在常用端口发现服务，可输入端口进行检测。')
  }finally{if(seq===actionSeq)busy.value=false}
}
async function connect(){
  if(busy.value||!selected.value.length)return
  const p=Number(port.value),ids=[...selected.value]
  busy.value=true;issue.value='';try{
  const connected=await api<{capabilities?:Record<string,'text'|'multimodal'>}>('library_connect',{port:p,models:ids});emit('connect',p,ids,connected.capabilities);emit('refresh')
}catch(e){issue.value=errorText(e)}finally{busy.value=false}}
async function retryAdmission(){
  const data=retryAdmissionRequest(runningDownload.value)
  if(!data||busy.value||runningDownload.value?.transferUnknown)return
  busy.value=true;issue.value=''
  try{
    await api('library_download',data)
    emit('refresh')
  }catch(e){issue.value=errorText(e)}finally{busy.value=false}
}
async function transfer(asset:LibraryAsset,operation:string){
  if(!asset.gid)return
  try{await api('library_transfer',{ref:downloadRef.value,gid:asset.gid,operation});emit('refresh')}catch(e){issue.value=errorText(e)}
}
function drop(){void importFiles('library_drop_zone')}
onUnmounted(()=>{searchSeq++;actionSeq++;themeObserver?.disconnect();motionQuery?.removeEventListener('change',motionChange)})
</script>
<template>
  <section class="acq" data-local-acquisition>
    <header v-if="screen!=='home'" class="acq-bar">
      <button class="btn btn--quiet" @click="back"><ArrowLeft :size="16"/>{{ t('返回') }}</button>
      <span>{{ t(({catalog:'全部模型',link:'链接下载',import:'导入模型',discover:'发现模型',connect:'连接服务',detail:'模型详情',download:'下载模型'} as Record<string,string>)[screen]) }}</span>
    </header>
    <template v-if="screen==='home'">
      <header class="acq-heading"><p class="acq-kicker">LOCAL INTELLIGENCE / 01</p><h1>{{ t('获取模型') }}</h1><p>{{ t('找到适合你的模型，或从已有文件与服务开始。') }}</p></header>
      <div class="acq-recs-head"><h2>{{ t('为这台电脑推荐') }}</h2><small>{{ device?.gpu || 'CPU' }}<template v-if="device?.ramMiB"> · {{ Math.round(device.ramMiB/1024) }} GB RAM</template></small></div>
      <div v-if="recommendations.length" class="acq-recs">
        <button v-for="(m,i) in recommendations" :key="m.id" type="button" class="acq-recommend" :class="'acq-recommend--'+i" :data-family="family(m.repo)" @click="recommend(m)">
          <span v-if="family(m.repo)" aria-hidden="true" class="acq-art" :data-model-art="family(m.repo)">
            <img :src="art(m.repo,artSuffix)" alt=""/>
          </span>
          <span class="acq-rank">0{{ i+1 }} / {{ i===0?t('首选'):m.purpose==='code'?t('编程'):m.purpose==='reasoning'?t('推理'):t('本机推荐') }}</span>
          <span class="acq-rec-title">{{ m.name }}</span><span>{{ m.quant }} · {{ctx(m.context)}} {{t('建议上下文')}} · {{m.backend==='vulkan'?'GPU':m.backend==='tide'?'Tide':'CPU'}}</span>
          <span class="acq-rec-footer">{{ formatted(m.bytes) }} · {{t('主文件')}} <ArrowRight :size="19"/></span>
        </button>
      </div>
      <p v-else>{{ t('没有符合当前硬件及 Agent 上下文要求的已验证推荐。仍可浏览所有模型。') }}</p>
      <div class="acq-rows">
        <button class="acq-row" @click="browse"><Search/><span><b>{{t('全部模型')}}</b><small>{{t('在线搜索官方、社区与不同版本')}}</small></span><ArrowRight/></button>
        <button class="acq-row" @click="route('link')"><Link2/><span><b>{{t('链接下载')}}</b><small>Hugging Face / ModelScope</small></span><ArrowRight/></button>
        <button class="acq-row" @click="route('import')"><FolderOpen/><span><b>{{t('导入模型')}}</b><small>{{t('选择本机模型文件或文件夹')}}</small></span><ArrowRight/></button>
        <button class="acq-row" @click="route('discover')"><FolderSearch/><span><b>{{t('发现模型')}}</b><small>{{t('查找本机已有模型')}}</small></span><ArrowRight/></button>
        <button class="acq-row" @click="route('connect')"><Monitor/><span><b>{{t('连接服务')}}</b><small>Ollama / LM Studio / OpenAI compatible</small></span><ArrowRight/></button>
      </div>
    </template>
    <template v-else-if="screen==='catalog'">
      <header class="acq-heading"><h1>{{t('全部模型')}}</h1><p>{{t('在线目录 · 官方与社区版本')}}</p></header>
      <form class="acq-inputrow" @submit.prevent="search"><Search :size="18"/><input v-model="query" :placeholder="t('搜索任意模型或仓库')" :aria-label="t('搜索模型')"/><button class="btn btn--primary">{{t('搜索')}}</button></form>
      <div class="acq-bar"><label>{{t('来源')}} <UiSelect v-model="source" class="acq-select" :options="sourceOptions" :aria-label="t('来源')" :menu-min-width="160" /></label><small>{{rows.length}} {{t('个已加载结果')}}</small></div>
      <section v-for="p in providerList" :key="p" class="acq-source">
        <div class="acq-bar"><h3>{{labels[p]}}</h3><span v-if="sourcePending[p]" role="status"><LoaderCircle :size="15" class="sunday-spin"/> {{t('正在获取')}}</span><button v-if="sourceError[p] || (sourcePending[p] && sourceRetryNext[p] !== undefined)" class="btn btn--quiet" :disabled="sourcePending[p]" @click="fetchSource(p,sourceRetryNext[p]===true)">{{t('重试')}}</button></div>
        <p v-if="sourceError[p]" role="alert">{{t('此来源暂不可用')}} · {{sourceError[p]}} <ErrorFeedback area="Local models / Search" :error="sourceError[p]" /></p>
        <button v-for="r in results[p]" :key="r.repo" class="acq-row" @click="chooseDetail(r)">
          <img v-if="art(r.repo,'.svg')" class="acq-original" :src="art(r.repo,'.svg')" width="26" height="26" alt=""/><FileBox v-else :size="22"/><span><b>{{r.name}}</b><small>{{r.repo}} · {{ctx(r.nativeContext)}} {{t('上下文')}}</small></span><ArrowRight/>
        </button>
        <p v-if="!sourcePending[p]&&!sourceError[p]&&!results[p]?.length">{{t('未找到匹配模型')}}</p>
        <button v-if="cursors[p] && !sourceError[p] && sourceRetryNext[p] === undefined" class="btn btn--quiet" :disabled="sourcePending[p]" @click="fetchSource(p,true)">{{t('加载更多')}}</button>
      </section>
    </template>
    <template v-else-if="screen==='detail'">
      <p v-if="busy" role="status">{{t('正在获取版本与文件…')}}</p>
      <template v-if="detail">
        <header class="acq-paper"><p>{{labels[detail.provider]}} · {{detail.repo}}</p><h1>{{detail.name}}</h1><p>{{t('版本')}} {{detail.revision}} · {{ctx(detail.nativeContext)}} {{t('原生上下文')}}</p><p v-if="detail.gated">{{t('访问此仓库可能需要平台授权。')}}</p></header>
        <div class="acq-bar"><button class="btn btn--quiet" @click="loadVersions">{{t('查看分支与版本')}}</button><UiSelect v-if="versions.length" class="acq-select" model-value="current" :options="revisionOptions" :aria-label="t('查看分支与版本')" :menu-min-width="180" @update:model-value="changeRevision" /><small v-if="versionIssue" role="alert">{{versionIssue}}</small></div>
        <div class="acq-bar"><h2>{{t('选择文件')}}</h2><button class="btn btn--quiet" @click="showAllFiles=!showAllFiles">{{showAllFiles?t('仅显示模型文件'):t('显示所有文件')}}</button></div>
        <input v-model="fileSearch" :placeholder="t('搜索文件')" :aria-label="t('搜索文件')"/>
        <div v-for="f in files" :key="f.path" class="acq-file"><input type="checkbox" :checked="chosen.includes(f.path)" :aria-label="f.path" @change="toggleFile(f)"/><div><b>{{f.path}}</b><small>{{f.format||t('配套文件')}} · {{formatted(f.bytes)}}</small></div><button v-if="f.format&&f.role!=='companion'" class="btn btn--quiet" :aria-pressed="primary===f.path" @click="selectPrimary(f)">{{primary===f.path?'✓ '+t('主文件'):t('设为主文件')}}</button></div>
        <div class="acq-bar"><small>{{chosen.length}} {{t('个文件')}} · {{chosen.some(p=>detail?.files.find(f=>f.path===p)?.bytes==null)?t('大小部分未知'):formatted(detail.files.filter(f=>chosen.includes(f.path)).reduce((sum,f)=>sum+(f.bytes||0),0))}}</small><button class="btn btn--primary" :disabled="!primary||busy" @click="enqueue"><Download :size="16"/>{{t('加入下载')}}</button></div>
        <p>{{t('获取模型不会自动启动。运行兼容性由模型文件和实际引擎确认。')}}</p>
      </template>
    </template>
    <template v-else-if="screen==='link'">
      <header class="acq-heading"><h1>{{t('通过链接获取')}}</h1><p>{{t('粘贴仓库或具体文件链接，识别实际版本与文件。')}}</p></header>
      <form class="acq-paper" @submit.prevent="resolveLink"><label>{{t('模型链接')}}<input v-model="link" type="url" placeholder="https://huggingface.co/…" required/></label><button class="btn btn--primary" :disabled="busy||!link.trim()">{{busy?t('正在识别'):t('识别链接')}}<ArrowRight :size="16"/></button></form>
    </template>
    <template v-else-if="screen==='import'">
      <header class="acq-heading"><h1>{{t('导入模型')}}</h1><p>{{t('使用本机原文件，不重复下载或复制。')}}</p></header>
      <div class="acq-paper acq-drop"><FolderOpen :size="46"/><h2>{{t('拖入模型文件或文件夹')}}</h2><p>GGUF / Strata / Safetensors / ONNX</p><button class="btn btn--primary" :disabled="busy" @click="drop">{{t('打开拖放区')}}</button><div class="acq-inline"><button class="btn btn--secondary" :disabled="busy" @click="importFiles('library_pick_files')">{{t('选择文件')}}</button><button class="btn btn--quiet" :disabled="busy" @click="importFiles('library_pick_folder')">{{t('选择文件夹')}}</button></div></div>
    </template>
    <template v-else-if="screen==='discover'">
      <header class="acq-heading"><h1>{{t('发现模型')}}</h1><p>{{t('扫描常见模型目录，也可以选择任意文件夹。')}}</p></header>
      <div class="acq-bar"><button class="btn btn--primary" :disabled="busy" @click="discover()"><FolderSearch :size="16"/>{{busy?t('正在扫描'):t('扫描本机')}}</button><button class="btn btn--quiet" :disabled="busy" @click="discover(true)">{{t('选择扫描目录')}}</button></div>
      <div v-for="f in discovered" :key="f" class="acq-file"><input type="checkbox" :checked="selected.includes(f)" :aria-label="f" @change="selectPath(f)"/><div>{{f.split(/[\\/]/).pop()}}<small>{{f}}</small></div></div>
      <div v-if="discovered.length" class="acq-bar"><small>{{selected.length}} / {{discovered.length}}</small><button class="btn btn--primary" :disabled="busy||!selected.length" @click="importFiles('library_import',selected)">{{t('导入所选')}}</button></div>
    </template>
    <template v-else-if="screen==='connect'">
      <header class="acq-heading"><h1>{{t('连接本机服务')}}</h1><p>{{t('接入正在运行的推理服务，无需重新下载权重。')}}</p></header>
      <div class="acq-paper"><div class="acq-bar"><h2>{{t('服务地址')}}</h2><button class="btn btn--quiet" :disabled="busy" @click="probeKnown">{{t('发现常用服务')}}</button></div><form class="acq-inputrow" @submit.prevent="probe()"><span>127.0.0.1 :</span><input v-model="port" :disabled="busy" type="number" min="1024" max="65535" required aria-label="Port"/><button class="btn btn--primary" :disabled="busy">{{t('检测')}}</button></form><div class="acq-inline"><button v-for="p in ['11434','1234','8080']" :key="p" class="btn btn--quiet" :disabled="busy" @click="probe(p)">{{p==='11434'?'Ollama':p==='1234'?'LM Studio':'llama.cpp / Strata'}}<template v-if="servicePorts[p]"> · ✓</template></button></div></div>
      <div v-for="m in services" :key="m" class="acq-file"><input type="checkbox" :checked="selected.includes(m)" :aria-label="m" @change="selectPath(m)"/><div>{{m}}<small>{{t('本机服务')}}</small></div></div>
      <button v-if="services.length" class="btn btn--primary" :disabled="busy||!selected.length" @click="connect">{{t('连接所选模型')}}</button>
    </template>
    <template v-else-if="screen==='download'">
      <header class="acq-progress" :style="{'--acq-progress':(downloadPercent??0)+'%'}" :class="{'acq-progress--unknown':downloadPercent==null&&runningDownload?.acquisition==='downloading'}"><div class="acq-progress-fill"/><div class="acq-progress-content"><p>{{t('Easy Net · 统一下载')}}</p><h1>{{runningDownload?.acquisition==='ready'?t('获取完成'):t('下载模型')}}</h1><h2>{{runningDownload?.name||t('读取任务状态')}}</h2><div v-if="downloadPercent!=null" class="acq-percent">{{downloadPercent}}%</div><p v-else-if="runningDownload?.acquisition!=='ready'">{{runningDownload?.transferUnknown?t('下载状态待刷新'):t('等待实际进度')}}</p><button v-if="runningDownload?.acquisition==='ready'" class="btn btn--primary" @click="emit('acquired',[downloadRef])">{{t('进入模型库')}}<ArrowRight :size="16"/></button></div></header>
      <div v-for="f in downloadAssets" :key="f.path" class="acq-file"><FileBox :size="20"/><div>{{f.repositoryPath||f.path}}<small>{{formatted(f.completedBytes)}} / {{formatted(f.totalBytes||f.bytes)}} · {{f.reused?t('本机已有'):assetStatus(f.status)}} <span v-if="f.error"> · {{f.error}}</span></small></div><div class="acq-inline"><button v-if="f.gid&&['active','waiting'].includes(f.status||'')" class="btn btn--quiet" @click="transfer(f,'pause')">{{t('暂停')}}</button><button v-if="f.gid&&['paused','recoverable'].includes(f.status||'')" class="btn btn--quiet" @click="transfer(f,'resume')">{{t('继续')}}</button><button v-if="f.gid&&['error','removed'].includes(f.status||'')" class="btn btn--quiet" @click="transfer(f,'retry')">{{t('重试')}}</button><button v-if="f.gid&&['active','waiting','paused','recoverable'].includes(f.status||'')" class="btn btn--quiet" @click="transfer(f,'cancel')">{{t('取消')}}</button><button v-if="!f.gid&&!f.reused&&f.status==='error'&&!runningDownload?.transferUnknown&&retryAdmissionRequest(runningDownload)" class="btn btn--quiet" :disabled="busy" @click="retryAdmission">{{t('重新加入')}}</button><button v-if="f.gid" class="btn btn--quiet" @click="requestLocalModelDownload(f.gid)">{{t('查看下载')}}</button></div></div>
    </template>
    <p v-if="issue" class="acq-error" role="alert">{{issue}} <ErrorFeedback area="Local models / Acquisition" :error="issue" /></p>
    <button v-if="screen==='detail' && failedDetail" type="button" data-acq-retry-detail class="btn btn--primary acq-retry" :disabled="busy" @click="retryDetail">{{t('重试')}}</button>
  </section>
</template>
<style scoped>
.acq{display:grid;gap:22px;min-width:0;container-type:inline-size;color:var(--mc-text,var(--theme-main-text,currentColor));--a-edge:color-mix(in srgb,currentColor 16%,transparent);--a-paper:var(--theme-model-ink-base,#f9f6f0);--a-paperText:var(--theme-model-ink-text,#30242b);--a-ink:var(--theme-model-ink-accent,#74415c)}
.acq h1,.acq h2,.acq h3,.acq p{margin:0}.acq h1{font-size:clamp(30px,5cqi,54px);letter-spacing:-.045em;font-weight:560;line-height:1.12;overflow-wrap:anywhere}.acq h2{font-size:20px;font-weight:550}.acq p,.acq small{opacity:.76;line-height:1.5;overflow-wrap:anywhere}.acq small{display:block;font-size:12px}.acq-heading{display:grid;gap:9px}.acq-kicker{font-size:11px;letter-spacing:.14em}.acq-recs-head,.acq-bar,.acq-inline{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.acq-recs-head,.acq-bar{justify-content:space-between}.acq-recs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.acq-recommend{position:relative;isolation:isolate;display:flex;flex-direction:column;align-items:flex-start;gap:12px;overflow:hidden;text-align:left;padding:22px;min-height:342px;min-width:0;border:0;border-radius:36px;corner-shape:var(--sunday-g2-corner,superellipse(2));background:var(--a-paper);color:var(--a-paperText);cursor:pointer}.acq-recommend--0{background:var(--a-paper)}.acq-recommend[data-family=qwen]{background:#eee9f1;color:#3d2e4d}.acq-recommend[data-family=meta]{background:#e5edf0;color:#233b49}.acq-recommend[data-family=deepseek]{background:#e4e9f4;color:#2a395c}:global([data-ms-theme-mode=dark] .acq-recommend[data-family=qwen]){background:#352c41;color:#f3edf8}:global([data-ms-theme-mode=dark] .acq-recommend[data-family=meta]){background:#23333e;color:#e2f0f6}:global([data-ms-theme-mode=dark] .acq-recommend[data-family=deepseek]){background:#242e45;color:#e6edfe}.acq-rank{font-size:12px;letter-spacing:.07em}.acq-art{position:absolute;inset:0;pointer-events:none;z-index:-1;overflow:hidden;mask-image:linear-gradient(to bottom,#000 40%,transparent 90%)}.acq-art img{position:absolute;right:-90px;top:-82px;width:340px;height:340px;object-fit:contain;mask-image:linear-gradient(to right,transparent 0%,#000 39%);opacity:.87}.acq-original{object-fit:contain}:global([data-ms-theme-mode=dark] .acq-original){filter:invert(1)}.acq-rec-title{font-size:clamp(21px,3.4cqi,34px);line-height:1.13;letter-spacing:-.045em;font-weight:650;overflow-wrap:anywhere;margin-top:auto}.acq-rec-footer{display:flex;align-items:center;justify-content:space-between;width:100%;font-size:14px}.acq-rows,.acq-source{display:grid;gap:0}.acq-row{display:grid;grid-template-columns:26px minmax(0,1fr) 20px;gap:14px;align-items:center;min-width:0;border:0;border-bottom:1px solid var(--a-edge);padding:15px 4px;background:transparent;color:inherit;text-align:left;cursor:pointer}.acq-row:hover{background:color-mix(in srgb,currentColor 5%,transparent)}.acq-row b,.acq-file b{font-weight:550;overflow-wrap:anywhere}.acq-row small{margin-top:4px}.acq-inputrow{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.acq input:not([type=checkbox]){min-width:0;background:transparent;color:inherit;border:1px solid var(--a-edge);border-radius:12px;corner-shape:var(--sunday-g2-corner,superellipse(2));padding:10px 12px;font:inherit}.acq-inputrow input{flex:1;min-width:120px!important}.acq-paper,.acq-progress{background:var(--a-paper);color:var(--a-paperText);border-radius:42px;corner-shape:var(--sunday-g2-corner,superellipse(2));padding:clamp(22px,4cqi,42px);display:grid;gap:16px;min-width:0}.acq-paper label{display:grid;gap:10px}.acq-paper .btn--primary,.acq-progress .btn--primary{background:var(--a-ink);color:var(--a-paper);border-color:transparent}.acq-paper .btn--quiet,.acq-paper .btn--secondary{color:inherit}.acq-drop{border:1px dashed var(--a-edge);justify-items:center;text-align:center;padding-block:50px}.acq-file{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center;border-bottom:1px solid var(--a-edge);padding:12px 0;overflow-wrap:anywhere}.acq-progress{position:relative;isolation:isolate;overflow:clip}.acq-progress-fill{position:absolute;inset:0;background:var(--theme-model-ink-fill,#e8bccc);clip-path:inset(0 calc(100% - var(--acq-progress)) 0 0);transition:clip-path .42s;pointer-events:none;z-index:-1}.acq-progress-content{display:grid;gap:13px}.acq-progress h1{font:400 clamp(28px,5cqi,48px)/1.2 SimSun,serif}.acq-progress p,.acq-progress .btn{font-family:"Microsoft YaHei UI",sans-serif}.acq-percent{font:400 clamp(48px,8cqi,82px)/.9 "Times New Roman",serif;letter-spacing:-.05em}.acq-progress--unknown .acq-progress-fill{clip-path:none;background:linear-gradient(100deg,transparent,var(--theme-model-ink-fill,#e8bccc),transparent);opacity:.5;animation:acq-shift 5s ease-in-out infinite alternate}@keyframes acq-shift{from{transform:translateX(-80%)}to{transform:translateX(80%)}}.acq-error{white-space:pre-wrap}.acq button:focus-visible,.acq input:focus-visible{outline:2px solid currentColor;outline-offset:3px}
@container(max-width:650px){.acq-recs{grid-template-columns:1fr}.acq-recommend{min-height:190px}.acq-file{grid-template-columns:auto minmax(0,1fr)}.acq-file>.btn,.acq-file>.acq-inline{grid-column:2;justify-self:start}}
@media(prefers-reduced-motion:reduce){.acq-progress-fill{animation:none!important;transition:none!important}}
.acq-select{display:inline-block;vertical-align:middle;min-width:min(155px,100%);max-width:100%}.acq-select :deep(.ui-select-trigger){min-height:38px;font:inherit}
.acq-retry{justify-self:start}
</style>
