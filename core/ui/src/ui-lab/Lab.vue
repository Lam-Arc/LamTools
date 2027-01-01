<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, provide, ref, watchEffect } from 'vue'
import { Moon, Sun, Settings2, Search, X } from 'lucide-vue-next'
import WorkspaceShell from '@/components/WorkspaceShell.vue'
import InlineFileComposer from '@/components/InlineFileComposer.vue'
import { showToast } from '@/composables/useCoreToast'
import ChatThread from '@/components/ChatThread.vue'
import SundayPersonalStatusCard from '@/components/SundayPersonalStatusCard.vue'
import { personalCenterRpc } from './personalCenterFixture'
import MobileChatHeader from '@/components/MobileChatHeader.vue'
import CoreWorkspace from '@/components/CoreWorkspace.vue'
import CorePendingDecisionPanel from '@/components/CorePendingDecisionPanel.vue'
import QuickAnswerCard from '@/pet/ui/QuickAnswerCard.vue'
import PingCaptureSandbox from '@/components/PingCaptureSandbox.vue'
import RealtimeModeEntry from '@/components/RealtimeModeEntry.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
const mobileLabEnabled = import.meta.env.VITE_SUNDAY_MOBILE_LAB === '1'
const LibraryJourneyPreview = defineAsyncComponent(() => import('@/design-system/LibraryJourneyPreview.vue'))
const NetworkJourneyPreview = defineAsyncComponent(() => import('@/design-system/NetworkJourneyPreview.vue'))
import { realtimeModeControllerKey, type RealtimeModeState } from '@/speech/realtimeModeController'
import SundayAppDialog from '@/components/SundayAppDialog.vue'
import { themeToCSSVars } from '@/helpers/theme'
import { artDirections, artisticTheme, type ArtDirection } from './art-directions'
import './art-directions.css'
import './art-symbols.css'
import './cinematic-themes.css'
import { mountMaterialSurface } from './material-surface'
import { useWorkspace } from '@/workspace/useWorkspace'
import type { CoreMessage, CoreAttachment } from '@/types'
import AttachmentTray from '@/components/AttachmentTray.vue'
import AttachmentSourceMenu from '@/components/AttachmentSourceMenu.vue'
import CoreQueuedInputTray, { type CoreQueuedInputTrayItem } from '@/components/CoreQueuedInputTray.vue'
import CoreSubmissionStatus from '@/components/CoreSubmissionStatus.vue'
import type { CoreComposerSubmission } from '@/composables/useCoreComposerSubmissions'
import type { CoreGoal } from '@/durable/types'
import PreviewLightbox from '@/preview/PreviewLightbox.vue'
import { openInLightbox } from '@/preview/usePreviewLightbox'
import { filePreviewTarget } from '@/preview/target'
import { PREVIEW_COMPOSER_KEY } from '@/preview/composerBridge'
import { demoTransport, demoResolver, registerDemoFile, sampleFiles, clearDemoUrls } from './demoFiles'

import type { SundayDelegation, SundayOutcome } from '@/composables/useSundayDelegations'
import type { CorePendingDecision } from '@/appServer/pendingDecisions'
declare const __SUNDAY_UI_REVISION__: string
const revision = __SUNDAY_UI_REVISION__
const realEditor = new URLSearchParams(location.search).get('editor') === 'production'
const previewTabs = Number(new URLSearchParams(location.search).get('tabs') || '0')
const initialQuery = new URLSearchParams(location.search)
const art = ref(artDirections.find(x=>x.id===initialQuery.get('art')) ?? artDirections[0])
const mobile = ref(innerWidth <= 720), dark = ref(initialQuery.has('theme')?initialQuery.get('theme')==='dark':art.value.dark), mode = ref<'personal'|'project'|'ping'|'realtime'|'capture'|'network'|'library'>('personal')
const options = ref(false), shell = ref<InstanceType<typeof WorkspaceShell> | null>(null), geometry = ref({}), draft = ref(''), running = ref(false), typing = ref(false), attached = ref<CoreAttachment[]>([]), file = ref<HTMLInputElement|null>(null)
const theme = computed(()=>artisticTheme(art.value,dark.value))
// user:“优化现有的，但是不加新功能”+(实验页沿用主题变量，使用可直接绑定到 Vue 样式的对象)。
const labThemeStyle = computed(() => ({ ...themeToCSSVars(theme.value) }))
const materialSamples = [
  {id:'none',name:'原版',url:''},
  {id:'paper',name:'纸纤维',url:new URL('./materials/paper.png',import.meta.url).href},
  {id:'ceramic',name:'微晶陶瓷',url:new URL('./materials/ceramic.png',import.meta.url).href},
  {id:'linen',name:'亚麻织物',url:new URL('./materials/linen.png',import.meta.url).href},
  {id:'brushed',name:'缎面拉丝',url:new URL('./materials/brushed.png',import.meta.url).href},
] as const
const material = ref(materialSamples.find(x=>x.id===(initialQuery.get('texture')??art.value.material)) ?? materialSamples[0])
function selectMaterial(value:typeof materialSamples[number]){
  material.value=value;options.value=false
  const url=new URL(location.href)
  if(value.id==='none'&&art.value.id==='none')url.searchParams.delete('texture');else url.searchParams.set('texture',value.id)
  history.replaceState(history.state,'',url)
}
function chooseArt(value:ArtDirection){
  art.value=value;dark.value=value.dark
  const url=new URL(location.href)
  if(value.id==='none')url.searchParams.delete('art');else url.searchParams.set('art',value.id)
  url.searchParams.set('theme',dark.value?'dark':'light')
  history.replaceState(history.state,'',url)
  selectMaterial(materialSamples.find(x=>x.id===value.material)??materialSamples[0])
}
function toggleDark(){
  dark.value=!dark.value
  const url=new URL(location.href);url.searchParams.set('theme',dark.value?'dark':'light')
  history.replaceState(history.state,'',url)
}
watchEffect(()=>{
  const root=document.documentElement
  root.dataset.labDark=String(dark.value)
  if(art.value.id==='none')root.removeAttribute('data-lab-art');else root.dataset.labArt=art.value.id
  if(material.value.id==='none'){root.removeAttribute('data-lab-texture');root.style.removeProperty('--lab-material-image')}
  else {root.dataset.labTexture=material.value.id;root.style.setProperty('--lab-material-image', 'url("'+material.value.url+'")')}
})
let disposeMaterial=()=>{}
let materialEpoch=0
const renderMaterial=async()=>{
  const epoch=++materialEpoch;disposeMaterial();await nextTick()
  if(epoch!==materialEpoch)return
  const parent=document.querySelector<HTMLElement>('.workspace-main')
  if(!parent||material.value.id==='none'||['nocturne','atelier'].includes(art.value.id))return
  const solid=getComputedStyle(parent).getPropertyValue('--theme-main-solid').trim()
  disposeMaterial=mountMaterialSurface(parent,material.value.id,solid,dark.value)
}
onMounted(()=>{void renderMaterial()})
watchEffect(()=>{void [material.value.id,art.value.id,dark.value,mode.value,mobile.value];void renderMaterial()})
onBeforeUnmount(()=>{++materialEpoch;disposeMaterial()})
onBeforeUnmount(()=>{document.documentElement.removeAttribute('data-lab-art');document.documentElement.removeAttribute('data-lab-dark');document.documentElement.removeAttribute('data-lab-texture');document.documentElement.style.removeProperty('--lab-material-image')})

const transport = demoTransport
const msg=(role:'user'|'assistant',content:string):CoreMessage=>({id:crypto.randomUUID(),role,content,timestamp:new Date().toISOString()})
const personal = ref([msg('user','把这周的学习资料整理一下。'),msg('assistant','我会在整理完成后通知你。')])
const project = ref([msg('user','整理这周的学习资料，并生成复习提纲。'),msg('assistant','我已按课程归类资料，正在生成复习提纲。')])
const messages = computed(()=>mode.value==='project'?project.value:personal.value)
const tasks = ref<SundayDelegation[]>([{id:'1',thread_id:'study',title:'学习资料',summary:'整理本周学习资料',status:'running',mode:'work',turn_id:'1',queue_item_id:'',created_at:personal.value[0].timestamp},{id:'2',thread_id:'study',title:'生活',summary:'汇总本周日程',status:'completed',mode:'work',turn_id:'2',queue_item_id:''}])
const approvals = ref<CorePendingDecision[]>([]), offline=ref(false), expanded=ref(new Set<string>())
const queue=ref<CoreQueuedInputTrayItem[]>([]), goal=ref<CoreGoal|null>(null), editId=ref<string|null>(null), queueDraft=ref(''), submissions=ref<CoreComposerSubmission[]>([])
const activeTurn=ref('')
const journey=ref<'off'|'input'|'question'|'approval'|'working'|'done'>('off')
let delegationTimer:ReturnType<typeof setTimeout>|undefined
function beginJourney(){
  stop();if(delegationTimer)clearTimeout(delegationTimer);switchMode('personal')
  personal.value=[];project.value=[];tasks.value=[];approvals.value=[];attached.value=[];queue.value=[];goal.value=null;submissions.value=[]
  journey.value='input';draft.value='请整理本周学习资料，生成复习安排。';sampleAttachments()
}
function sampleDelegationReceipt(){
  stop(); if(delegationTimer)clearTimeout(delegationTimer); switchMode('personal')
  const request=msg('user','把这周的学习资料整理一下。')
  personal.value=[request,msg('assistant','好，交给项目会话处理。')]
  const task:SundayDelegation={id:'receipt-demo',thread_id:'study',title:'学习资料',summary:'整理本周学习资料',status:'unconfirmed',mode:'',turn_id:'',queue_item_id:'',created_at:request.timestamp}
  tasks.value=[task]; options.value=false; scrollEnd()
  delegationTimer=setTimeout(()=>{tasks.value=tasks.value.map(row=>row.id===task.id?{...row,status:'running',mode:'started',turn_id:'receipt-demo-turn'}:row)},1800)
}
function sampleOutcomeReceipt(){
  stop(); if(delegationTimer)clearTimeout(delegationTimer); switchMode('personal')
  const request=msg('user','整理这周的学习资料，生成复习提纲。')
  personal.value=[request,msg('assistant','好，我让项目会话来整理。')]
  const task:SundayDelegation={id:'outcome-demo',thread_id:'study',title:'学习资料',summary:'整理本周学习资料',status:'running',mode:'started',turn_id:'outcome-demo-turn',queue_item_id:'',created_at:request.timestamp,outcome_status:'pending',outcomes:[]}
  const stage:SundayOutcome={id:'outcome-stage',delegation_id:task.id,thread_id:task.thread_id,title:task.summary,kind:'stage_completed',stage:'资料归类',summary:'已按 4 门课程归档 18 份资料。',created_at:new Date().toISOString()}
  tasks.value=[{...task,outcome_status:'stage_completed',outcomes:[stage]}]; options.value=false; scrollEnd()
  delegationTimer=setTimeout(()=>{
    const final:SundayOutcome={...stage,id:'outcome-final',kind:'completed',stage:'',summary:'复习提纲与 7 天复习安排已整理完成。',created_at:new Date().toISOString()}
    tasks.value=[{...task,status:'completed',outcome_status:'confirmed',outcomes:[stage,final]}];scrollEnd()
  },1800)
}
function sampleDeletedDelegation(){
  stop(); if(delegationTimer)clearTimeout(delegationTimer); switchMode('personal')
  const request=msg('user','检查我的学习资料任务。')
  personal.value=[request,msg('assistant','已交给项目会话处理。')]
  const task:SundayDelegation={id:'deleted-active',thread_id:'study',title:'学习资料',summary:'整理学习资料',status:'running',mode:'started',turn_id:'deleted-active-turn',queue_item_id:'',created_at:request.timestamp,outcome_status:'pending'}
  const final:SundayOutcome={id:'deleted-final-receipt',delegation_id:'deleted-final',thread_id:'study',title:'复习提纲',kind:'completed',stage:'',summary:'复习提纲已交付',created_at:new Date().toISOString()}
  tasks.value=[task,{...task,id:'deleted-final',summary:'复习提纲',title:final.title,status:'completed',outcome_status:'confirmed',outcomes:[final]}]
  options.value=false;scrollEnd()
  // Synthetic Core update: the target N project has been removed.
  delegationTimer=setTimeout(()=>{tasks.value=tasks.value.map(row=>({...row,target_available:false,status:row.outcome_status==='confirmed'?'completed':'cancelled',outcomes:row.outcomes?.map(receipt=>({...receipt,target_available:false}))}));scrollEnd()},2200)
}
function sampleChecklist(){
  stop(); if(delegationTimer)clearTimeout(delegationTimer); switchMode('personal')
  personal.value=[msg('user','今天的事情安排得怎么样？'),msg('assistant','我把进展整理到清单里了。')]
  const now=new Date().toISOString()
  const row=(id:string,summary:string,title:string,status:string,outcome_status?:string):SundayDelegation=>({id,thread_id:'study',summary,title,status,outcome_status,mode:'started',turn_id:id,queue_item_id:'',created_at:now})
  tasks.value=[row('checklist-1','整理本周学习资料','学习资料','running','stage_completed'),row('checklist-2','明天的行程与待办','个人安排','running','pending'),row('checklist-3','把实验报告导出为 PDF','课程设计','completed','confirmed'),row('checklist-4','整理旧照片','个人资料','completed','pending'),row('checklist-5','确认周末聚餐地点','个人安排','queued','pending')]
  tasks.value[0].outcomes=[
    {id:'stage-1',delegation_id:'checklist-1',thread_id:'study',title:'学习资料',kind:'stage_completed',stage:'资料归类',summary:'已按 4 门课程归档 18 份资料。',created_at:now},
    {id:'stage-2',delegation_id:'checklist-1',thread_id:'study',title:'学习资料',kind:'stage_completed',stage:'提纲整理',summary:'已整理知识点与重点例题，正在生成复习安排。',created_at:now}
  ]
  options.value=false; scrollEnd()
}
const realtimeSelection={id:'preview-model',label:'示例本地模型',external:false}
const rtState=ref<RealtimeModeState>({phase:'idle',enabled:true})
const rtListeners=new Set<(state:RealtimeModeState)=>void>()
let rtGeneration=0
const rtFail=ref(false)
function rtPatch(patch:Partial<RealtimeModeState>){rtState.value={...rtState.value,...patch};for(const cb of rtListeners)cb(rtState.value)}
const pause=(ms:number)=>new Promise<void>(resolve=>setTimeout(resolve,ms))
provide(realtimeModeControllerKey,{
  getState:()=>rtState.value,
  subscribe(cb){rtListeners.add(cb);return()=>rtListeners.delete(cb)},
  async start(selection){const generation=++rtGeneration;rtPatch({phase:'starting',modelLabel:selection.label,error:undefined,status:'正在准备共享屏幕'});await pause(550);if(generation!==rtGeneration)return
    rtPatch(rtFail.value?{phase:'error',error:'模拟错误：未收到屏幕第一帧',status:'连接失败'}:{phase:'active',status:'正在聆听',micMuted:false,speechStopped:false})
  },
  async stop(){const generation=++rtGeneration;rtPatch({phase:'stopping'});await pause(350);if(generation===rtGeneration)rtPatch({phase:'idle',status:undefined,error:undefined})},
  setMicMuted(muted){rtPatch({micMuted:muted,status:muted?'麦克风已静音':'正在聆听'})},
  async controlSpeech(command){rtPatch({speechStopped:command==='stop',status:command==='skip'?'已跳过播报':command==='stop'?'播报已停止':'正在聆听'})}
})
function closeRealtime(){++rtGeneration;rtPatch({phase:'idle',error:undefined});switchMode('personal')}

function scrollEnd(){void nextTick(()=>document.querySelector('.thread')?.scrollTo({top:99999,behavior:'smooth'}))}
function addFiles(files:File[]){attached.value.push(...files.map(f=>registerDemoFile(f)))}
function selectFiles(source:string){ if(!file.value)return; file.value.accept=source==='file'?'':'image/*'; if(source==='camera')file.value.setAttribute('capture','environment');else file.value.removeAttribute('capture'); file.value.click() }
function sampleAttachments(){attached.value.push(...sampleFiles());options.value=false}
function attachmentError(){const sample=sampleFiles()[1]; attached.value.push({...sample,status:'failed',error:'模拟上传失败，请重试'});options.value=false}
function retryAttachment(id:string){attached.value=attached.value.map(a=>a.id===id?{...a,status:'uploaded',error:undefined}:a)}
function removeAttachment(id:string){attached.value=attached.value.filter(a=>a.id!==id)}
function previewAttachment(id:string){const a=attached.value.find(x=>x.id===id);if(a?.path)openInLightbox(filePreviewTarget(a.path))}
provide(PREVIEW_COMPOSER_KEY,{canAttach:()=>true,async attach(items){addFiles(items.filter((i):i is File=>i instanceof File))}})
function sampleDeliverable(){const examples=sampleFiles();const m=msg('assistant','已整理好学习资料，可以查看或保存。');m.parts=[{id:crypto.randomUUID(),partType:'tool_result',status:'completed',toolName:'library',artifacts:examples.map(a=>({kind:a.preview_type==='image'?'image':'file_change',artifact_id:a.id,path:a.path,mime_type:a.mime_type,metadata:{name:a.filename,size:a.size,path:a.path}})),metadata:{metadata:{artifact_id:examples[1].id,path:examples[1].path}}}];messages.value.push(m);options.value=false;scrollEnd()}
function sampleQuestion(){const m=msg('assistant','你希望采用哪种复习安排？');m.parts=[{id:crypto.randomUUID(),partType:'questionGroup',status:'pending',metadata:{question_group_id:crypto.randomUUID(),questions:[{id:'schedule',title:'复习时段',type:'single',required:true,options:[{label:'上午',description:'精力充足时集中学习'},{label:'晚上',description:'课后复习'}]},{id:'subjects',title:'优先科目',type:'multiple',required:false,options:[{label:'高等数学'},{label:'英语'},{label:'专业课'}]}]}}];messages.value.push(m);options.value=false;scrollEnd()}
function answerQuestion(payload:{partId:string;text?:string;answers?:Record<string,string>}){const updated=messages.value.map(m=>m.parts?.some(p=>p.id===payload.partId)?{...m,parts:m.parts.map(p=>p.id===payload.partId?{...p,status:'completed' as const,metadata:{...p.metadata,answers:payload.answers||{},response:payload.text||'已跳过'}}:p)}:m);messages.value.splice(0,messages.value.length,...updated);messages.value.push(msg('assistant',payload.text?'收到你的选择。':'已跳过。'));if(journey.value==='question'){journey.value='approval';requestConfirmation()}scrollEnd()}
function sampleQueue(){switchMode('project');const now=new Date().toISOString();goal.value={id:'goal',thread_id:'study',objective:'整理本周课程资料，完成复习大纲',status:'active',created_at:now,updated_at:now};queue.value=[{id:'q1',text:'增加习题解析',status:'queued'},{id:'q2',text:'整理英语单词',status:'queued'}]}
function editQueue(item:CoreQueuedInputTrayItem){editId.value=item.id;queueDraft.value=item.text}
function saveQueue(item:CoreQueuedInputTrayItem){queue.value=queue.value.map(q=>q.id===item.id?{...q,text:queueDraft.value}:q);editId.value=null}
function deleteQueue(item:CoreQueuedInputTrayItem){queue.value=queue.value.filter(q=>q.id!==item.id)}
function guideQueue(item:CoreQueuedInputTrayItem){deleteQueue(item);messages.value.push(msg('user',item.text));messages.value.push(msg('assistant','已收到引导。'));scrollEnd()}
function sampleError(){submissions.value=[{id:'send-failed',threadId:'study',text:'整理学习资料',attachments:[],state:'failed',error:'示例：连接断开，消息尚未接收。'}];options.value=false}
function retrySubmission(id:string){submissions.value=submissions.value.map(x=>x.id===id?{...x,state:'sending',error:''}:x);setTimeout(()=>{submissions.value=submissions.value.filter(x=>x.id!==id);messages.value.push(msg('assistant','重试成功（模拟）。'));scrollEnd()},650)}
function editSubmission(id:string){draft.value=submissions.value.find(x=>x.id===id)?.text||'';submissions.value=submissions.value.filter(x=>x.id!==id)}
function sampleProcess(){switchMode('project');const m=msg('assistant','已查找资料并整理完成。');m.parts=[{id:crypto.randomUUID(),partType:'reasoning',content:'分析任务目标与已有资料。',status:'completed'},{id:crypto.randomUUID(),partType:'tool_call',toolName:'shell',toolArgs:{command:'list demo files'},status:'completed'},{id:crypto.randomUUID(),partType:'tool_result',toolName:'shell',toolResult:'2 files found',status:'completed'},{id:crypto.randomUUID(),partType:'error',label:'一次读取失败',content:'示例：文件不存在，已改用另一份资料。',status:'error'}];messages.value.push(m);expanded.value=new Set([...expanded.value,m.id]);scrollEnd()}
function toggleProcess(id:string){const next=new Set(expanded.value);next.has(id)?next.delete(id):next.add(id);expanded.value=next}

const demoDialog = ref<'confirm'|'prompt'|null>(null), demoName = ref('学习资料')
function openDemoDialog(kind:'confirm'|'prompt'){demoDialog.value=kind;options.value=false}
const workspace=useWorkspace(ref('sunday-ui-lab'),undefined,undefined,{persist:false})
workspace.setBounds({x:0,y:0,width:innerWidth,height:innerHeight})
const floats = computed(()=>workspace.floats.value.length)
function addFloat(){ if(mobile.value){ mode.value='project'; return }; workspace.addAgentBrowserTab('https://example.invalid/search','资料搜索 '+(floats.value+1),undefined,'float') }
function switchMode(value:'personal'|'project'|'ping'|'realtime'|'capture'|'network'|'library') { if(value!=='personal') workspace.enterPersonalLayout(); mode.value=value; options.value=false; shell.value?.closeLeftDrawer() }
const ping=ref({visible:true,busy:false,text:'傅里叶变换将信号从时域映射到频域，便于分析频率成分。',error:''})
let pingTimer: ReturnType<typeof setTimeout>|undefined
function startPing(error=false){switchMode('ping');if(pingTimer)clearTimeout(pingTimer);ping.value={visible:true,busy:true,text:'',error:''};let n=0;const answer='傅里叶变换将信号从时域映射到频域，便于分析频率成分。';function step(){if(mode.value!=='ping')return;if(error){ping.value={visible:true,busy:false,text:'',error:'模拟错误：模型未能回答，请重试。'};return}n+=2;ping.value={visible:true,busy:n<answer.length,text:answer.slice(0,n),error:''};if(n<answer.length)pingTimer=setTimeout(step,100)}pingTimer=setTimeout(step,550)}
let timer: ReturnType<typeof setTimeout>|undefined
function stop() { if(timer)clearTimeout(timer);running.value=false;typing.value=false;activeTurn.value='' }
function submit(){ if(running.value){stop();return}; const value=draft.value.trim();if(!value&&!attached.value.length)return; if(attached.value.some(a=>a.status==='failed'))return;
 const m=msg('user',value);m.parts=attached.value.map(a=>({id:crypto.randomUUID(),partType:'attachment',status:'completed',metadata:{attachment:a}}));messages.value.push(m);draft.value='';attached.value=[];running.value=true;typing.value=true;
 const target=messages.value; const reply=msg('assistant','');const turn=crypto.randomUUID();activeTurn.value=turn;reply.metadata={turn_id:turn,live:true};target.push(reply);const idx=target.length-1;const phrase=journey.value==='input'?'收到，我先确认一下复习安排。':'收到，这是 UI 体验站的模拟回复。';let count=0;function stream(){if(!running.value)return;count+=2;target[idx]={...reply,metadata:{...reply.metadata,live:count<phrase.length},content:phrase.slice(0,count)};if(count>=phrase.length){stop();if(journey.value==='input'){journey.value='question';sampleQuestion()}scrollEnd()}else timer=setTimeout(stream,90)}timer=setTimeout(stream,300);scrollEnd() }
function requestConfirmation(){ approvals.value=[{partId:'demo',requestId:'demo',isQuestion:false,kindLabel:'审批',subject:'将学习资料移动至归档目录',title:'确认操作',detail:'不删除原始资料。',facts:[],options:[{id:'approve',label:'确认',description:'',wireResponse:'approve'},{id:'deny',label:'拒绝',description:'',wireResponse:'deny'}],status:'pending',submitting:false,canGuide:false,subAgentName:'',subAgentSessionId:'',decisionId:'demo',sequence:1,lifecycle:'appearing',deliveredBy:'',projectId:''} as CorePendingDecision]; options.value=false; if(mode.value==='personal') void nextTick(()=>document.querySelector('.thread')?.scrollTo({top:99999,behavior:'instant'})) }
function resolveApproval(p:{response:string}){approvals.value=[];messages.value.push(msg('assistant',p.response==='approve'?'已确认。':'已取消。'));if(journey.value!=='approval')return
 if(p.response!=='approve'){journey.value='done';scrollEnd();return}
 journey.value='working';tasks.value=[{id:'journey',thread_id:'study',title:'学习资料',summary:'生成本周复习安排',status:'running',mode:'work',turn_id:'journey',queue_item_id:'',created_at:new Date().toISOString()}]
 personal.value.push(msg('assistant','你可以继续和我聊天。'))
 project.value=[msg('user','生成本周复习安排'),{...msg('assistant','正在整理资料。'),parts:[{id:'journey-tool',partType:'tool_call',toolName:'library',status:'running',toolArgs:{query:'示例课程资料'}}]}]
 delegationTimer=setTimeout(()=>{const original=mode.value;tasks.value=tasks.value.map(t=>({...t,status:'completed',outcome_status:'confirmed',outcomes:[{id:crypto.randomUUID(),delegation_id:t.id,thread_id:t.thread_id,title:t.summary,kind:'completed',stage:'',summary:'复习安排已经整理完成。',created_at:new Date().toISOString()}]}));project.value=project.value.map(m=>({...m,parts:m.parts?.map(p=>p.id==='journey-tool'?{...p,status:'completed' as const}:p)}));project.value.push(msg('assistant','复习安排已完成。'));journey.value='done';const m=msg('assistant','复习安排已完成，资料可以查看或保存。');const examples=sampleFiles();m.parts=[{id:crypto.randomUUID(),partType:'tool_result',status:'completed',toolName:'library',artifacts:examples.map(a=>({kind:a.preview_type==='image'?'image':'file_change',artifact_id:a.id,path:a.path,mime_type:a.mime_type,metadata:{name:a.filename,size:a.size,path:a.path}}))}];personal.value.push(m);if(original==='personal')scrollEnd()},4500)
 scrollEnd()
}
function resize(){mobile.value=innerWidth<=720;if(mobile.value)workspace.enterPersonalLayout()}
window.addEventListener('resize',resize)
onMounted(()=>{ const q=new URLSearchParams(location.search); const scenario=q.get('scenario'); const surface=q.get('mode'); if(surface==='project'||surface==='ping'||surface==='capture'||surface==='realtime'||surface==='network'||surface==='library')switchMode(surface); if(q.get('theme')==='dark')dark.value=true; const actions:Record<string,()=>void>={toast:()=>showToast('notice','引导已发送',15000),journey:beginJourney,'delegation-transition':sampleDelegationReceipt,'outcome-receipt':sampleOutcomeReceipt,'deleted-delegation':sampleDeletedDelegation,checklist:sampleChecklist,delegation:()=>{const now=new Date().toISOString();tasks.value.push({id:'unconfirmed',thread_id:'study',title:'一份超长的学习资料整理工作任务名称，用于检查手机屏幕内的排版及截断',summary:'等待目标确认',status:'unconfirmed',mode:'',turn_id:'',queue_item_id:'',created_at:now})},'ping-stream':()=>startPing(),'ping-error':()=>startPing(true), 'realtime-error':()=>{switchMode('realtime');rtFail.value=true},attachments:sampleAttachments,'attachment-error':attachmentError,deliverable:sampleDeliverable,question:sampleQuestion,approval:requestConfirmation,queue:sampleQueue,process:sampleProcess,'send-error':sampleError,offline:()=>{offline.value=true},dialog:()=>openDemoDialog('confirm'),prompt:()=>openDemoDialog('prompt'),float:()=>{addFloat();addFloat()},stream:()=>{draft.value='整理本周学习资料';submit()}}; if(scenario)actions[scenario]?.() })
onBeforeUnmount(()=>{stop();if(pingTimer)clearTimeout(pingTimer);if(delegationTimer)clearTimeout(delegationTimer);++rtGeneration;clearDemoUrls();window.removeEventListener('resize',resize)})
</script>
<template>
<WorkspaceShell v-if="mode==='personal'||mode==='project'" ref="shell" :key="mobile?'mobile':'desktop'" :platform="mobile?'mobile':'desktop'" :theme="theme" :class="{'workspace-shell--personal-layout':mode==='personal'&&!mobile,'workspace-shell--mobile-chat-detail':mobile,'workspace-shell--desktop-chat':!mobile}" :style="geometry" product-name="Sunday" storage-key="sunday.ui.lab" compact-chrome hide-app-rail :show-right-panel="false" :collapse-left-sidebar="true" :show-sidebar-header="false" :show-sidebar-settings-action="false" :show-sidebar-plugins-action="false" :show-sidebar-search-action="false" :show-drawer-toggle="false" :composer-has-value="Boolean(draft.trim()) || attached.length > 0" :composer-send-disabled="!draft.trim()&&!attached.length || attached.some(a=>a.status==='failed')" :composer-action-mode="running?'stop':'send'" :composer-placeholder="'给 Sunday 发消息'" @composer-submit="submit" @composer-terminate="stop">
  <template #main-header>
    <MobileChatHeader v-if="mobile" :title="mode==='personal'?'Sunday':'学习资料'" device-label="预览" device-state="local" :tabs-count="previewTabs" @back="options=true" @tabs="options=true" @more="options=true"><template v-if="mode==='personal'" #personal-status><SundayPersonalStatusCard :status="approvals.length?'waiting':running?'running':'idle'" :remote-offline="offline" :typing="typing" :tasks="tasks" :request-rpc="personalCenterRpc" :transport="demoTransport" history-thread-id="preview-personal" platform="web" @open="switchMode('project')"/></template></MobileChatHeader>
    <div v-else-if="mode==='personal'" class="core-personal-status-band"><SundayPersonalStatusCard :status="approvals.length?'waiting':running?'running':'idle'" :remote-offline="offline" :typing="typing" :tasks="tasks" :request-rpc="personalCenterRpc" :transport="demoTransport" history-thread-id="preview-personal" platform="web" @open="switchMode('project')"/></div>
    <div v-else class="thread-header" data-session-header><strong>学习资料 / 复习提纲</strong></div>
  </template>
  <template #thread-content><ChatThread :messages="messages" :transport="transport" :personal-assistant="mode==='personal'" :delegations="tasks" @open-delegation="switchMode('project')" :turn-active="running" :active-turn-id="activeTurn" :process-expanded-ids="expanded" project-id="demo" message-actions @toggle-process="toggleProcess" @question-submit="answerQuestion" @question-skip="answerQuestion"><template #tail><CorePendingDecisionPanel v-if="mode==='personal'&&approvals.length" personal :items="approvals" :channel-ready="!offline" @decision-select="resolveApproval"/></template></ChatThread><div v-if="messages.length" class="thread-bottom-sentinel" aria-hidden="true"></div></template>
  <template #composer-preamble><CorePendingDecisionPanel v-if="mode==='project'&&approvals.length" compact :items="approvals" :channel-ready="!offline" @decision-select="resolveApproval"/></template>
  <template #composer-textarea><InlineFileComposer v-if="realEditor" v-model="draft" placeholder="Send a message" /><textarea v-else v-model="draft" rows="1" placeholder="给 Sunday 发消息" aria-label="消息" @keydown.enter.exact.prevent="submit" /></template>
  <template #composer-attach-button><AttachmentSourceMenu :categorized="mobile" @select="selectFiles"/><input ref="file" type="file" multiple hidden @change="addFiles(Array.from(($event.target as HTMLInputElement).files || [])); ($event.target as HTMLInputElement).value=''"/></template>
  <template #composer-attachments><AttachmentTray :attachments="attached" :transport="transport" @remove="removeAttachment" @retry="retryAttachment" @preview="previewAttachment" @open="previewAttachment"/></template>
  <template #composer-queue-panel><CoreSubmissionStatus :submissions="submissions" :can-edit="!draft.trim()&&!attached.length" @retry="retrySubmission" @edit="editSubmission" @dismiss="id=>submissions=submissions.filter(x=>x.id!==id)"/><CoreQueuedInputTray v-if="mode==='project'" :items="queue" :goal="goal" :editing-id="editId" v-model:draft="queueDraft" can-guide @edit="editQueue" @save="saveQueue" @cancel="editId=null" @delete="deleteQueue" @guide="guideQueue" @reorder="queue=$event" @cancel-goal="goal=null"/></template>
  <template #modals><div v-if="!mobile" class="split-slot" :class="{ 'split-slot--open': floats>0 }"><CoreWorkspace v-show="floats>0" :controller="workspace" work-root="" :personal-layout="mode==='personal'" @geometry="geometry=$event"><template #default="{tab,visible}"><div v-if="visible && tab.kind !== 'agent'" class="lab-browser"><div class="lab-browser-search"><Search :size="16"/> {{tab.title}}</div><h3>学习资料</h3><p>高等数学 · 知识点与复习提纲</p><hr><p>数字信号处理 · 学习资料</p><hr><p>往年课程资料 · 示例结果</p><small>本地模拟内容，不会访问网站。</small></div></template></CoreWorkspace></div></template>
</WorkspaceShell>
<div v-else-if="mode==='ping'" class="lab-ping" :class="{dark}" :style="labThemeStyle"><QuickAnswerCard :state="ping" @close="switchMode('personal')"/><div class="lab-special-actions"><button @click="startPing()">重新问答</button><button @click="startPing(true)">模拟异常</button><button @click="switchMode('capture')">截图标注</button></div></div>
<div v-else-if="mode==='capture'" class="lab-special-page" :class="{dark}" :style="labThemeStyle"><button @click="switchMode('ping')">‹ 返回 Ping</button><PingCaptureSandbox preview-fixtures/></div>
<div v-else-if="mode==='library'" class="lab-special-page lab-network" :class="{dark}" :style="labThemeStyle"><button @click="switchMode('personal')">‹ 返回体验站</button><LibraryJourneyPreview :mobile="mobile"/></div>
<div v-else-if="mode==='network'" class="lab-special-page lab-network" :class="{dark}" :style="labThemeStyle"><button @click="switchMode('personal')">‹ 返回体验站</button><NetworkJourneyPreview full-page/></div>
<div v-else class="lab-special-page lab-realtime" :class="{dark}" :style="labThemeStyle"><button @click="closeRealtime">‹ 返回体验站</button><h2>实时模式</h2><p>使用正式实时控制条，模拟启动、运行、退出和异常；不访问屏幕、麦克风或语音设备。</p><RealtimeModeEntry :selection="realtimeSelection"/><p role="status">{{rtState.status||'等待启动'}}</p><SundaySwitch v-model="rtFail" label="模拟首帧接收失败" :disabled="rtState.phase==='active'">模拟首帧接收失败</SundaySwitch></div>
<PreviewLightbox :transport="transport" :resolver="demoResolver"/>
<SundayAppDialog :open="demoDialog!==null" :mode="demoDialog==='prompt'?'prompt':'confirm'" :title="demoDialog==='prompt'?'重命名':'停止接受连接'" :detail="demoDialog==='confirm'?'已连接的设备将断开。':''" :danger="demoDialog==='confirm'" v-model:input-value="demoName" @confirm="demoDialog=null" @cancel="demoDialog=null"/>
<div class="lab-controls" :class="{ 'lab-controls--float': !mobile && floats>0 }"><button class="lab-open" aria-label="预览控制" title="预览控制" @click="options=!options"><Settings2 :size="18"/></button><div v-if="options" class="lab-menu" :class="{dark}"><div class="lab-menu-title"><strong>Sunday UI 体验站</strong><button aria-label="关闭" @click="options=false"><X :size="17"/></button></div><small>版本 {{revision}} · 模拟数据 / 不连接本机</small>
<section class="lab-materials" aria-label="艺术主题"><strong>艺术主题</strong><div class="lab-art-grid"><button v-for="direction in artDirections" :key="direction.id" :data-art="direction.id" :aria-pressed="art.id===direction.id" @click="chooseArt(direction)"><span class="lab-art-swatch" :data-art-swatch="direction.id" aria-hidden="true">{{ ['nocturne','atelier'].includes(direction.id) ? '' : 'S' }}</span>{{direction.label}}</button></div></section><section class="lab-materials" aria-label="材质纹理"><strong>材质纹理</strong><div class="lab-material-grid"><button v-for="choice in materialSamples" :key="choice.id" :data-texture="choice.id" :aria-pressed="material.id===choice.id" @click="selectMaterial(choice)"><span class="lab-material-swatch" :style="{backgroundImage:choice.url?'url('+choice.url+')':'none'}" aria-hidden="true"></span>{{choice.name}}</button></div></section>
<button @click="switchMode('personal')">Sunday · 个人助理</button><button @click="switchMode('project')">N · 项目会话</button><button @click="startPing()">T · Ping</button><button @click="switchMode('capture')">Ping · 截图标注</button><button @click="switchMode('realtime')">T · 实时控制条</button><button @click="switchMode('library')">库 · 本机索引、搜索与预览</button><button @click="switchMode('network')">Easy Net · 完整工作区</button><button @click="beginJourney">完整体验 · 从上传到交付</button><button @click="sampleDelegationReceipt">委派回执 · 等待到接收</button><button @click="sampleOutcomeReceipt">成果回执 · 阶段与完成</button><button @click="sampleDeletedDelegation">委派目标删除 · 历史保留</button><button @click="sampleChecklist">任务清单 · 多状态</button><button v-if="mode!=='ping'" @click="requestConfirmation">审批演示</button><button v-if="mode!=='ping'" @click="sampleQuestion">提问、多选与自由回答</button><button v-if="mode!=='ping'" @click="sampleAttachments">添加示例图片与文件</button><button v-if="mode!=='ping'" @click="attachmentError">附件失败与重试</button><button v-if="mode!=='ping'" @click="sampleDeliverable">接收成果、预览与保存</button><button v-if="mode!=='ping'" @click="sampleQueue">目标、排队与引导</button><button v-if="mode!=='ping'" @click="sampleProcess">工具过程与异常</button><button @click="showToast('notice','引导已发送');options=false">引导提示</button><button v-if="mode!=='ping'" @click="sampleError">消息发送失败与重试</button><button v-if="mode!=='ping'" @click="offline=!offline;options=false">{{offline?'恢复连接':'模拟断连'}}</button><a v-if="mobileLabEnabled" class="lab-gallery-link" href="./mobile-lab.html">手机版 · 完整导航与对话</a><a class="lab-gallery-link" href="./gallery/design-system.html">全部组件与动效展厅</a><a class="lab-gallery-link" href="./model-lab.html">模型与供应商</a><a class="lab-gallery-link" href="./local-model-lab.html">本地模型部署</a><a class="lab-gallery-link" href="./local-model-lab.html?scenario=composer">会话 · 本地模型启动</a><a class="lab-gallery-link" href="./pairing-lab.html">设备配对</a><a class="lab-gallery-link" href="./onboarding-lab.html">首次使用</a><a class="lab-gallery-link" href="./arrange-lab.html">定时任务</a><a class="lab-gallery-link" href="./voice-lab.html">语音设置、WAV 与音色工坊</a><a class="lab-gallery-link" href="./settings-lab.html">设置 · 交互体验</a><a class="lab-gallery-link" href="./coverage.html">全流程验收清单</a><button v-if="mode!=='ping'" data-lab-confirm-dialog @click="openDemoDialog('confirm')">通用确认框</button><button v-if="mode!=='ping'" data-lab-prompt-dialog @click="openDemoDialog('prompt')">重命名输入框</button><button v-if="!mobile&&mode==='personal'" @click="addFloat();options=false">新增自动浮层（可重复）</button><button @click="toggleDark"><component :is="dark?Sun:Moon" :size="17"/> {{dark?'浅色':'深色'}}主题</button></div></div>
</template>
<style>
.core-personal-status-band{display:flex;justify-content:center;flex:0 0 auto;min-width:0;margin:0 auto 8px;width:100%}.lab-controls{position:fixed;right:12px;top:12px;z-index:100000;font-family:system-ui,sans-serif}.lab-open{width:36px;height:36px;border-radius:14px;display:grid;place-items:center;border:1px solid #aaa4;color:#888;background:#ddd3;backdrop-filter:blur(15px);cursor:pointer}.lab-menu{position:absolute;right:0;top:44px;width:min(280px,calc(100vw - 24px));max-height:calc(100dvh - 65px);overflow-y:auto;background:#fff;border:1px solid #ddd;border-radius:22px;corner-shape:superellipse(2);padding:14px;box-shadow:0 2px 8px #0001,0 12px 36px #0002;color:#222;display:grid;gap:6px}.lab-controls--float{top:auto;bottom:12px}.lab-controls--float .lab-menu{top:auto;bottom:44px}.lab-menu.dark{background:#222;color:#eee;border-color:#444}.lab-menu-title{display:flex;align-items:center;justify-content:space-between}.lab-gallery-link{display:block;border-radius:10px;corner-shape:superellipse(2);padding:9px;background:#8881;color:inherit;text-decoration:none;font-size:14px}.lab-menu button{border:none;border-radius:9px;padding:9px;text-align:left;background:#8881;color:inherit;display:flex;align-items:center;gap:8px;cursor:pointer}.lab-menu-title button{padding:4px}.lab-menu small{font-size:12px;color:#888;line-height:1.5}.lab-attach{display:grid;place-items:center}.lab-attachment{padding:6px 12px;color:var(--theme-composer-text)}.lab-attachment button{background:none;border:none;color:inherit}.lab-browser{height:100%;padding:12px;background:var(--theme-main-background);color:var(--theme-main-text);overflow:auto;font-size:14px}.lab-browser-search{padding:9px;border:1px solid var(--theme-main-border);border-radius:12px;display:flex;align-items:center;gap:8px}.lab-browser hr{border:0;border-top:1px solid var(--theme-main-border)}.lab-ping{position:fixed;inset:0;display:grid;place-items:center;background:#f6f6f6}.lab-ping.dark{background:#151515;color:#eee}.lab-ping .quick-card{position:relative;inset:auto;width:min(90vw,420px)}.lab-special-actions{position:absolute;bottom:24px;display:flex;gap:8px;justify-content:center;flex-wrap:wrap}.lab-special-actions button,.lab-special-page>button{border:1px solid #8885;background:transparent;color:inherit;padding:10px 14px;border-radius:15px;corner-shape:superellipse(2);cursor:pointer}.lab-special-page{position:fixed;inset:0;overflow:auto;background:#f8f8f8;color:#222;padding:18px}.lab-special-page.dark{background:#171717;color:#eee}.lab-special-page .ping-capture-sandbox{color:#f4f4f4;--panel:#242424;--border:#ffffff26;--muted:#bbbbbb;max-width:1100px;margin:10px auto 0;border-radius:24px}.lab-network{padding:12px;display:flex;flex-direction:column;gap:10px}.lab-network>button{align-self:flex-start}.lab-network .network-journey{flex:1;min-height:0}.lab-realtime{text-align:center}.lab-realtime>button{display:block}.lab-realtime .rt-mode{display:flex;justify-content:center;margin:32px auto}.lab-realtime p{max-width:440px;margin:16px auto;line-height:1.6}@media(max-width:720px){.lab-controls{right:6px;top:5px}.lab-open{width:32px;height:32px}.lab-menu{top:40px}.lab-controls:has(.lab-open) .lab-open{display:none}.lab-ping + .lab-controls .lab-open{display:grid}}

/* Lab-only swatches apply the same tiled transparent surface across production
   theme layers. No full-page opacity, filtering, geometry or text changes. */
html[data-lab-texture] .workspace-shell {
  --theme-backdrop-image:var(--lab-material-image) !important;--theme-backdrop-image-size:512px 512px !important;--theme-backdrop-image-repeat:repeat !important;
  --theme-main-image:var(--lab-material-image) !important;--theme-main-image-size:512px 512px !important;--theme-main-image-repeat:repeat !important;
  --theme-composer-image:var(--lab-material-image) !important;--theme-composer-image-size:512px 512px !important;--theme-composer-image-repeat:repeat !important;
  --theme-control-image:var(--lab-material-image) !important;--theme-control-image-size:512px 512px !important;--theme-control-image-repeat:repeat !important;
}
html[data-lab-texture] :is(.personal-status-card,.outcome-card,.sunday-delegation-receipt,.lab-special-page,.lab-ping,.quick-card,.lab-browser) {
  background-image:var(--lab-material-image) !important;background-size:512px 512px !important;background-repeat:repeat !important;
}
.lab-materials{margin-block:6px 8px;display:grid;gap:8px}
.lab-materials>strong{font-size:14px;font-weight:550}
.lab-material-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.lab-menu .lab-material-grid button{min-width:0;min-height:44px;display:flex;flex-direction:column;align-items:stretch;gap:5px;padding:6px;text-align:center;font-size:13px;border:1px solid transparent;border-radius:14px;corner-shape:superellipse(2)}
.lab-menu .lab-material-grid button[aria-pressed="true"]{border-color:currentColor;background:#8882}
.lab-material-swatch{display:block;height:28px;border-radius:9px;corner-shape:superellipse(2);background-color:#e8e8e7;background-size:128px 128px;box-shadow:inset 0 0 0 1px #8883}
.lab-menu.dark .lab-material-swatch{background-color:#292929}
</style>
