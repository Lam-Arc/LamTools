<script setup lang="ts">
import { onMounted, onBeforeUnmount, provide, ref } from 'vue'
import CoreArrangeManager from '@/components/CoreArrangeManager.vue'
import type { CoreArrangeJob } from '@/durable/types'
import type { CoreArrangeOccurrence, CoreDurableRequest } from '@/durable/api'
import { errorFeedbackKey } from '@/helpers/errorFeedback'
const mobile=ref(innerWidth<750), failNext=ref(false), generation=ref(0), feedback=ref('')
const stamp='2026-12-27T01:00:00Z'
const projects=[{id:'study',name:'学习资料',work_root:'demo:/study'},{id:'life',name:'生活计划',work_root:'demo:/life'}]
const models=[{id:'demo-model',model_id:'demo-chat',display_name:'示例模型',provider_name:'示例服务'}]
const sessions=[{id:'study-session',title:'每日学习回顾'},{id:'life-session',title:'生活计划'}]
function fixture(id:string,title:string,status:CoreArrangeJob['status'],trigger:Record<string,unknown>,runs:number,extra:Partial<CoreArrangeJob>={}):CoreArrangeJob{
 return {id,title,status,trigger,run_count:runs,revision:1,created_at:stamp,updated_at:stamp,thread_id:'',source_thread_id:'',project_id:projects[0].id,work_root:projects[0].work_root,kind:'routine',operation:'turn.start',payload:{message:title+'；汇总结果，不修改原始资料。'},session_strategy:'new',model_id:models[0].id,...extra}
}
const daily={type:'calendar',frequency:'daily',time:'09:00',timezone:'Asia/Shanghai'}
const initial=()=>[
 fixture('daily','每日学习摘要','scheduled',daily,2,{thread_id:sessions[0].id,session_strategy:'fixed'}),
 fixture('event','资料更新提醒','waiting',{type:'event',event_type:'artifact.changed'},0),
 fixture('running','定期检查项目','running',{type:'interval',every_seconds:3600},1),
 fixture('paused','每月学习回顾','paused',{type:'calendar',frequency:'monthly',day:1,time:'18:00',timezone:'Asia/Shanghai'},1),
 fixture('done','整理本周笔记','completed',{type:'once',date:'2026-12-27',time:'09:00:00',timezone:'Asia/Shanghai',run_at:stamp},1),
 fixture('failed','整理下载资料','failed',daily,1,{last_error:'示例文件暂不可用。'}),
 fixture('cancelled','检查旧资料','cancelled',daily,1),
]
let jobs=initial(), serial=0, history:Record<string,CoreArrangeOccurrence[]>={}
function seedHistory(){
 history={}
 for(const job of jobs){
  history[job.id]=Array.from({length:job.run_count},(_,i)=>({id:job.id+'-'+i,job_id:job.id,status:job.status==='failed'?'failed':job.status==='cancelled'?'cancelled':'completed',scheduled_at:stamp,attempt_count:job.status==='failed'?2:1,...(job.last_error?{last_error:job.last_error}:{})}))
  if(job.status==='running') history[job.id].push({id:'running-now',job_id:job.id,status:'running',scheduled_at:stamp,attempt_count:1})
 }
}
seedHistory()
function reset(empty=false){jobs=empty?[]:initial();serial=0;seedHistory();failNext.value=false;feedback.value='';generation.value++}
const copy=<T,>(value:T):T=>structuredClone(value)
const stateFor=(trigger:Record<string,unknown>):CoreArrangeJob['status']=>trigger.type==='event'?'waiting':'scheduled'
const requestRpc:CoreDurableRequest=async(method,params={})=>{
 await new Promise<void>(resolve=>setTimeout(resolve,180))
 if(failNext.value&&method.startsWith('arrange.')){failNext.value=false;throw new Error('模拟请求失败，请重试。')}
 if(method==='arrange.list')return {jobs:copy(jobs),scheduler_notice:'体验数据 · 不执行真实任务'}
 if(method==='project.list')return {projects:copy(projects)}
 if(method==='project.sessions.list')return {sessions:copy(sessions.filter(s=>s.id.startsWith(String(params.project_id)+'-')))}
 if(method==='config.models.list')return {models:copy(models),default_model_id:models[0].id}
 if(method==='arrange.create'){
  const trigger=copy(params.trigger as Record<string,unknown>), payload=copy(params.payload as Record<string,unknown>), work_root=String(params.work_root||'')
  const job=fixture('new-'+(++serial),String(params.title||payload.message),stateFor(trigger),trigger,0,{
    payload,work_root,project_id:projects.find(p=>p.work_root===work_root)?.id||'',thread_id:String(params.thread_id||''),session_strategy:params.session_strategy==='fixed'?'fixed':'new',model_id:String(params.model_id||''),max_runs:typeof params.max_runs==='number'?params.max_runs:null,updated_at:new Date().toISOString(),
  })
  jobs.unshift(job);history[job.id]=[];return {job:copy(job)}
 }
 const job=jobs.find(j=>j.id===params.job_id)
 if(!job)throw new Error('示例任务不存在。')
 if(method==='arrange.occurrence.list')return {occurrences:copy(history[job.id]||[])}
 if(method==='arrange.update'){
  if(typeof params.title==='string')job.title=params.title
  if(typeof params.instruction==='string')job.payload.message=params.instruction
  if(params.trigger)job.trigger=copy(params.trigger as Record<string,unknown>)
  if(params.session_strategy==='new'||params.session_strategy==='fixed')job.session_strategy=params.session_strategy
  if(typeof params.model_id==='string')job.model_id=params.model_id
 }else if(method==='arrange.pause')job.status='paused'
 else if(method==='arrange.resume')job.status=stateFor(job.trigger)
 else if(method==='arrange.cancel'){job.status='cancelled';job.next_run_at=null;for(const occ of history[job.id]||[])if(['queued','running'].includes(occ.status))occ.status='cancelled'}
 else throw new Error('不支持的模拟操作：'+method)
 job.revision++;job.updated_at=new Date().toISOString();return {job:copy(job)}
}
provide(errorFeedbackKey,(draft:string)=>{feedback.value=draft})
function resize(){mobile.value=innerWidth<750}
onMounted(()=>window.addEventListener('resize',resize))
onBeforeUnmount(()=>window.removeEventListener('resize',resize))
</script>
<template>
 <div class="arrange-lab" data-arrange-lab>
  <header class="lab-bar"><a href="./coverage.html">‹ 返回体验目录</a><div><strong>定时任务</strong><small>真实任务界面 · 独立模拟，不执行任务</small></div><button data-arrange-fail :aria-pressed="failNext" @click="failNext=!failNext">{{failNext?'下次请求失败':'模拟失败'}}</button></header>
  <div class="lab-controls"><button data-arrange-reset @click="reset()">重置示例</button><button data-arrange-empty-reset @click="reset(true)">空白状态</button></div>
  <div class="core-app-page"><CoreArrangeManager :key="generation" :request-rpc="requestRpc" :mobile="mobile" @back="reset()"/></div>
  <section v-if="feedback" aria-label="模拟反馈"><p>反馈草稿（未发送）</p><pre>{{feedback}}</pre></section>
 </div>
</template>
<style scoped>
.arrange-lab{min-height:100dvh;box-sizing:border-box;color:var(--theme-main-text);background:var(--theme-main-solid);padding:16px 16px 48px}
.lab-bar{width:min(100%,760px);margin:auto;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.lab-bar>div{text-align:center;flex:1;min-width:160px}.lab-bar small{display:block;font-size:12px;opacity:.75}
.lab-bar a,.lab-bar button,.lab-controls button{font:inherit;font-size:13px;border:1px solid color-mix(in srgb,currentColor 18%,transparent);border-radius:14px;corner-shape:superellipse(2);padding:9px 12px;color:inherit;background:none;cursor:pointer;text-decoration:none}
.lab-controls{display:flex;gap:8px;justify-content:center;margin:12px 0}.lab-bar button[aria-pressed=true]{background:var(--theme-main-text);color:var(--theme-main-solid)}
.arrange-lab :deep(.arrange-page){max-width:760px;margin-inline:auto}.arrange-lab pre{white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:600px){.arrange-lab{padding:12px 12px 32px}.lab-bar>div{order:3;flex-basis:100%}}
</style>
