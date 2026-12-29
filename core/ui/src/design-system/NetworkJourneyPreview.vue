<script setup>
// Full Easy Net product navigation, using its actual mount and session controller.
// Only the RPC boundary is simulated: no network requests, real paths or settings.
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { mount } from '../../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/page.mjs'
import SundaySwitch from '@/components/SundaySwitch.vue'
defineProps({fullPage:Boolean})
const host=ref(null),fail=ref(false), last=ref('')
let dispose, timer, job=null, jobStart=0, serial=0
const state={
 revision:1, traffic:{download:0,upload:0,received:0,sent:0}, history:[], events:[], reports:[], rules:[], automations:[], transactions:[], subscriptions:[], downloads:[],
 routes:{automatic:'direct'}, accelerator:{running:false,port:7891}, proxy:{config_saved:false,running:false,healthy:false}, download_default:'C:\\示例\\Downloads',
 settings:{sample_seconds:5,download:{concurrency:3,max_tries:5,bytes_per_second:0,directory:''}}
}
const system={enabled:0,server:''}
const proxies={mode:'rule',proxies:{Auto:{type:'Selector',all:['示例线路 A','示例线路 B'],now:'示例线路 A'},'示例线路 A':{history:[{delay:54}]},'示例线路 B':{history:[{delay:42}]}}}
const interfaces=[{index:1,name:'示例网络',ipv4:['192.0.2.5'],gateway:['192.0.2.1'],dns:['192.0.2.1']}]
const copy=x=>JSON.parse(JSON.stringify(x))
const abort=new AbortController()
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
function startJob(){job={id:'preview-job-'+(++serial),state:'running',stage:'receiving',received_bytes:0,total_bytes:4096,can_cancel:true};jobStart=Date.now();return {job:copy(job)}}
function advanceJob(){if(job?.state!=='running')return;const age=Date.now()-jobStart;job.received_bytes=Math.min(4096,Math.floor(age*2));if(age>2200){if(fail.value){job={...job,state:'failed',can_retry:true,can_cancel:false,error:{message:'模拟订阅接收失败'}}}else{state.proxy.config_saved=true;state.subscriptions=[{id:'sample',host:'example.invalid',active:true,saved_at:new Date().toISOString()}];job={...job,state:'completed',saved:true,can_cancel:false}}}}
function advanceDownloads(){for(const task of state.downloads){if(task.status!=='active')continue;task.completedLength=Math.min(task.totalLength,task.completedLength+262144);if(task.completedLength===task.totalLength){task.status='complete';task.downloadSpeed=0;task.path=state.download_default+'\\'+task.filename}}state.traffic.download=state.downloads.reduce((n,t)=>n+t.downloadSpeed,0)}
async function rpc(name,p={}){
 if(!name.startsWith('easynet.'))throw new Error('体验站不提供真实服务')
 const m=name.slice(8)
 if(abort.signal.aborted)throw new Error('页面已关闭')
 if(m==='status'){advanceJob();return copy(state)}
 if(m==='interfaces')return {interfaces:copy(interfaces)}
 if(m==='system.inspect')return copy(system)
 if(m==='proxy.inspect')return copy(proxies)
 if(m==='proxy.subscription_job'){advanceJob();if(p.action==='retry')return startJob();if(p.action==='cancel'&&job?.state==='running')job={...job,state:'cancelled',can_cancel:false};return {job:copy(job)}}
 if(m==='connections')return {connections:[],total:0}
 if(m==='lan')return {devices:[{IPAddress:'192.0.2.10',state:'示例'}]}
 last.value=m; await sleep(350)
 if(abort.signal.aborted)throw new Error('页面已关闭')
 switch(m){
 case 'proxy.config':return startJob()
 case 'proxy.subscriptions':if(p.action==='activate')return startJob();if(p.action==='remove')state.subscriptions=state.subscriptions.filter(x=>x.id!==p.id);break
 case 'proxy.start':if(!state.proxy.config_saved)throw Error('请先添加示例订阅');state.proxy.running=true;state.proxy.healthy=true;break
 case 'proxy.stop':state.proxy.running=false;state.proxy.healthy=false;for(const t of state.downloads)if(t.route==='proxy'&&t.status==='active'){t.status='paused';t.downloadSpeed=0}break
 case 'proxy.mode':proxies.mode=p.mode;break
 case 'proxy.select':if(proxies.proxies[p.group])proxies.proxies[p.group].now=p.name;break
 case 'proxy.delay':return {delay:42}
 case 'proxy.optimize':proxies.proxies.Auto.now='示例线路 B';return {selected:'示例线路 B',delay:42,candidates:[{name:'示例线路 B',delay:42}]}
 case 'accelerator.start':state.accelerator.running=true;state.routes.automatic='accelerator';break
 case 'accelerator.stop':state.accelerator.running=false;state.routes.automatic='direct';break
 case 'system.apply':if(p.kind!=='proxy')throw Error('此系统操作尚未接入体验');system.enabled=1;system.server=p.server;state.transactions=[{id:'sample-system',request:{kind:'proxy',server:p.server},status:'applied'}];break
 case 'system.restore':system.enabled=0;system.server='';state.transactions=[];break
 case 'transfer.add':{let filename=p.filename||'示例文件.zip';try{filename=p.filename||new URL(p.url).pathname.split('/').pop()||filename}catch{throw Error('请输入有效的下载链接')}const t={gid:'demo-'+(++serial),filename,status:fail.value?'error':'active',route:p.route||'auto',totalLength:4194304,completedLength:0,downloadSpeed:fail.value?0:262144,canRetry:true,errorText:'模拟下载失败，请重试'};state.downloads.unshift(t);return copy(t)}
 case 'transfer.action':{const t=state.downloads.find(x=>x.gid===p.gid);if(!t)throw Error('示例任务不存在');if(p.action==='pause'){t.status='paused';t.downloadSpeed=0}else if(p.action==='resume'||p.action==='retry'){t.status='active';t.downloadSpeed=262144}else if(p.action==='cancel'){t.status='removed';t.downloadSpeed=0}else if(p.action==='limit'){t.bytes_per_second=p.bytes_per_second}break}
 case 'transfer.verify':return {verified:!fail.value}
 case 'transfer.recover':break
 case 'settings.update':{const patch=p.settings||{};state.settings={...state.settings,...patch,download:{...state.settings.download,...patch.download}};state.download_default=state.settings.download.directory||'C:\\示例\\Downloads';state.revision++;break}
 case 'diagnose':{const report={target:p.target,failures:fail.value?1:0,time:new Date().toISOString(),checks:[{stage:'DNS',ok:!fail.value,evidence:fail.value?'模拟解析失败':'192.0.2.1',ms:12}]};state.reports.push(report);return {report}}
 case 'dns.query':return {domain:p.domain,addresses:['192.0.2.1'],ms:12}
 case 'rules.save':state.rules=copy(p.rules||[]);break
 case 'rules.test':return {matched:null,outbound:'DIRECT'}
 case 'automation.save':state.automations=copy(p.automations||[]);break
 case 'automation.run':return {would_execute:{target:'示例网站'}}
 default:throw Error('该操作尚未接入模拟：'+m)
 }
 return {ok:true}
}
onMounted(()=>{dispose=mount(host.value,{rpc,signal:abort.signal,visible:true,pickDirectory:async()=> 'D:\\示例\\Downloads',openFile:()=>{last.value='模拟打开已下载文件'}});timer=setInterval(advanceDownloads,1000)})
onBeforeUnmount(()=>{clearInterval(timer);abort.abort();dispose?.()})
</script>
<template>
 <div class="network-journey" :class="{'network-journey--page':fullPage}" data-network-journey>
  <div class="network-journey__toolbar"><span>完整操作 · 本地模拟，不访问任何网络或系统</span><SundaySwitch v-model="fail" label="模拟失败"/><span>模拟失败</span></div>
  <div ref="host" class="network-journey__host"/>
  <p v-if="last" class="network-journey__last" role="status">最近操作：{{ last }}</p>
 </div>
</template>
<style scoped>
.network-journey{display:grid;gap:12px;width:100%;min-width:0}
.network-journey__toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:13px}
.network-journey__toolbar>span:first-child{flex:1 1 220px}
.network-journey__host{height:680px;min-width:0;overflow:auto}
.network-journey__host :deep(.nx-mount){height:100%}
.network-journey--page{grid-template-rows:auto minmax(0,1fr) auto}.network-journey--page .network-journey__host{height:100%;min-height:0}
.network-journey__last{font-size:12px;opacity:.75;overflow-wrap:anywhere}
</style>
