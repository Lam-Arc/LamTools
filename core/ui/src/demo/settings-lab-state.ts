import { overlayStateRef } from '@/core-app/overlayAction'

import { createLocalModelLab } from './local-model-lab-state'
import { defaultConfig } from '@/pet/config'
import { speechFixture } from './voice-lab-state'
const clone = <T>(v:T):T => structuredClone(v)
const delay = (ms:number) => new Promise<void>(r=>setTimeout(r,ms))
let failure = false
let agents = '# 示例全局约束\n保持任务结果可复核。'
let custom = { enabled:false, text:'示例提示词' }
let context:Record<string,unknown> = { addition:[{name:'TEAM_RULES.md',priority:50,kind:'system'}], except:[] }
let modes:Record<string,unknown> = { execute:{description:'执行任务',tools:['read_file','write_file']}, review:{description:'检查结果',tools:['read_file']} }
const catalog = [{name:'read_file',category:'file'},{name:'write_file',category:'file'},{name:'shell',category:'system'}]
let subagentGuide = '只报告已验证的结果。'
let subagent:Record<string,unknown> = { default_multimodal_model:'',delegation_strategy:'medium',role_assignments:[] }
let trusted = [{key:JSON.stringify(['示例工具','read']),level:1}]
const settings:Record<string,Record<string,unknown>> = {
  'core.network':{proxy:'',no_proxy:'localhost,127.0.0.1',ca_cert:''},
  'core.commandShell':{preference:'auto'},'core.contextCompaction':{retained_steps:6},
  'core.keepAwake':{enabled:false,display_while_working:true},'core.memoryResume':{enabled:true,threshold_gb:4},
  'core.memory':{enabled:true},'core.sendBehavior':{mode:'guide'},'core.askAutoContinue':{enabled:false},
}
let directCalls:Record<string,any>[]=[]
const currentCall=(id:unknown)=>{
  const c=directCalls.find(c=>c.id===id)
  if(!c)throw Error('示例调用记录不存在')
  if(!c.finished&&Date.now()>=c.due){
    c.status='completed';c.finished=true;c.finished_at=new Date().toISOString()
    c.results=c.results.map((r:Record<string,unknown>)=>({...r,status:'ok',text:'示例回答（未调用真实模型）',duration_ms:1200}))
  }
  return clone(c)
}
let transferStarted=0, transferState='idle', bgModel='', updateChecked=false
const updateOffer = {status:'update_available',current_version:'0.4.14-demo',latest_version:'0.4.15-demo',source:'site',offer_id:'demo-offer',sha256:'0'.repeat(64),size:60_000_000,install_supported:true,install_hint:'仅模拟安装交接，不下载或安装软件。',release_notes:'示例更新：体验设置保存与恢复。'}
function status() {
  if (transferStarted && Date.now()-transferStarted>3200){transferState='verified'; transferStarted=0}
  return {ok:true,state:transferState,total:60_000_000,received:transferState==='verified'?60_000_000:transferStarted?Math.min(59_000_000,(Date.now()-transferStarted)*18_000):0,phase:transferStarted?'download':'',message:transferState==='verified'?'示例安装包已校验（模拟）':'',check:updateChecked?updateOffer:undefined}
}
let pet = defaultConfig() as unknown as Record<string,unknown>
let overlay = {grant:false,granted:false,running:false,wanted:false}
let apiVersion=1, hostRunning=false, autoConnect=false
const localModels=createLocalModelLab()
const fakeApi = () => ({base_url:'https://sunday-demo.invalid',key_file:'demo:/sunday-api.key'})
function merge(old:Record<string,unknown>,patch:Record<string,unknown>):Record<string,unknown> {
  const result={...old}; for(const [k,v] of Object.entries(patch)){
    const prior=result[k];result[k]=v && typeof v==='object' && !Array.isArray(v) && prior && typeof prior==='object' && !Array.isArray(prior)?merge(prior as Record<string,unknown>,v as Record<string,unknown>):v
  }return result
}
function failIfArmed(){if(failure){failure=false;throw Error('示例保存失败，请重试。')}}
export const settingsFixture={
  failNext(){failure=true},
  checkFailure:failIfArmed,
  async rpc(method:string,p:Record<string,unknown>={}):Promise<Record<string,unknown>> {
    await delay(90)
    if (method.endsWith('.set') || method==='settings.update' || method==='permissions.trust.revoke' || method==='update.check' || method==='update.download' || method==='update.install') failIfArmed()
    const ns=String(p.namespace||'')
    switch(method){
      case 'settings.get': return {namespace:ns,value:clone(settings[ns]||{})}
      case 'settings.update': settings[ns]=merge(settings[ns]||{},p.value as Record<string,unknown>||{});return {namespace:ns,value:clone(settings[ns])}
      case 'config.agents_md.get':return {agents_md:{exists:true,content:agents}}
      case 'config.agents_md.set':agents=String(p.content||'');return {agents_md:{exists:true,content:agents}}
      case 'config.custom_system_prompt.get':return clone(custom)
      case 'config.custom_system_prompt.set':custom={enabled:p.enabled===true,text:String(p.text||'')};return clone(custom)
      case 'config.load_context.get':return clone(context)
      case 'config.load_context.set':context={addition:clone(p.addition),except:clone(p.except)};return clone(context)
      case 'config.loadtools.get':return {modes:clone(modes),catalog,source:'config'}
      case 'config.loadtools.set':modes=clone(p.modes as Record<string,unknown>);return {modes:clone(modes),catalog,source:'config'}
      case 'config.subagent.guide.get':return {content:subagentGuide,is_builtin:false}
      case 'config.subagent.guide.set':subagentGuide=String(p.content||'');return {content:subagentGuide}
      case 'config.subagent.settings.get':return {settings:clone(subagent),effective_delegation_strategy:subagent.delegation_strategy,effective_role_assignments:subagent.role_assignments}
      case 'config.subagent.settings.set':subagent=merge(subagent,p.settings as Record<string,unknown>);return {settings:clone(subagent)}
      case 'permissions.trust.list':return {entries:clone(trusted)}
      case 'permissions.trust.revoke':trusted=trusted.filter(e=>e.key!==p.key);return {ok:true}
      case 'config.models.background':if(typeof p.model_id==='string')bgModel=p.model_id;return {model_id:bgModel}
      case 'config.models.usage':return {totals:{calls:0,tokens:0,cost:0},by_model:[],by_provider:[],daily:[]}
      case 'config.providers.status':case 'config.providers.probe':return {providers:{'demo-provider':{state:'ok',latency_ms:80,model_count:1}}}
      case 'config.model_groups.list':return {groups:[],revision:1}
      case 'direct.list':return {calls:directCalls.map(c=>currentCall(c.id)).filter(c=>!p.output_type||p.output_type===c.output_type).slice(Number(p.offset||0),Number(p.offset||0)+Number(p.limit||20))}
      case 'direct.run':{
        failIfArmed()
        const prompts=Array.isArray(p.prompts)?p.prompts.map(String):[]
        const id=crypto.randomUUID(), now=new Date().toISOString()
        if(!prompts.length)throw Error('请输入示例提示词')
        const c={id,model_record_id:String(p.model_ref),model_id:String(p.model_ref),display_name:'示例文本模型',provider_id:'demo-provider',provider_name:'示例供应商',output_type:'text',status:'running',finished:false,prompts,system:String(p.system||''),params:clone(p.params||{}),results:prompts.map((prompt,index)=>({index,prompt,status:'pending',text:'',files:[],error:'',usage:{},duration_ms:0})),error:'',created_at:now,started_at:now,finished_at:'',due:Date.now()+1800}
        directCalls.unshift(c);return {call:clone(c)}
      }
      case 'direct.get':return {call:currentCall(p.call_id)}
      case 'direct.cancel':{
        const c=directCalls.find(c=>c.id===p.call_id)
        if(c&&!c.finished){c.status='cancelled';c.finished=true;c.finished_at=new Date().toISOString();c.results=c.results.map((r:Record<string,unknown>)=>({...r,status:'cancelled'}))}
        return {ok:true}
      }
      case 'direct.delete':directCalls=directCalls.filter(c=>c.id!==p.call_id);return {ok:true}
      case 'update.status':return status()
      case 'update.check':updateChecked=true;return clone(updateOffer)
      case 'update.download':if(p.offer_id!=='demo-offer')return {ok:false,reason:'offer_expired'};transferStarted=Date.now();transferState='downloading';return status()
      case 'update.cancel':transferStarted=0;transferState='cancelled';return {ok:true}
      case 'update.install':if(transferState!=='verified')throw Error('未校验');return {ok:true,quit:false,message:'仅模拟交给安装程序；未安装任何软件。'}
      default:throw Error('未连接真实服务：'+method)
    }
  },
  async invoke(command:string,args:Record<string,unknown>={}):Promise<unknown>{
    if(command.startsWith('native_dictation') || command.startsWith('native_read_aloud') || ['native_pick_voice_samples','pick_directory','pick_files','native_hotkey'].includes(command)) return speechFixture.invoke(command,args)
    if(command==='native_local_models')return localModels.call(args,()=>{const pending=failure;failure=false;return pending})
    if(command==='native_sunday_api'){
      if(args.action==='rotate'){failIfArmed();apiVersion++}
      if(args.action==='export_skills')return {...fakeApi(),saved:'demo:/skills.zip（模拟）'}
      return {...fakeApi(),...(args.action==='reveal'||args.action==='rotate'?{api_key:'DEMO-INVALID-ONLY-'+apiVersion}:{})}
    }
    if(command==='pet_config_read')return JSON.stringify(pet)
    if(command==='pet_config_patch'){failIfArmed();pet=merge(pet,JSON.parse(String(args.patch)));return JSON.stringify(pet)}
    if(['pet_overlay_open','pet_overlay_close','pet_set_z_mode','pet_hotkey_set'].includes(command))return true
    if(command==='overlay_state')return clone(overlay)
    if(command==='overlay_open_settings'){overlay.granted=true;overlayStateRef.value={granted:true,running:overlay.running,wanted:overlay.wanted};return true}
    if(command==='overlay_start'){overlay.running=true;overlay.wanted=true;return true}
    if(command==='overlay_stop'){overlay.running=false;overlay.wanted=false;return true}
    if(command==='pip_enter')return false
    if(command==='p2p_status')return {localDeviceName:'Sunday · 示例设备',running:hostRunning,serving:hostRunning,connected:false,autoConnect,error:null}
    if(command==='p2p_devices')return {devices:[],revoked:[]}
    if(command==='p2p_ticket'){hostRunning=true;return {localDeviceName:'Sunday · 示例设备',running:true,serving:true,ticket:'INVALID-LAB-TICKET',expiresAt:Date.now()+300000}}
    if(command==='p2p_qr')return {svg:'<svg xmlns="http://www.w3.org/2000/svg" width="200" height="200"><rect width="200" height="200" fill="white"/><text x="100" y="100" text-anchor="middle">DEMO ONLY</text></svg>'}
    if(command==='p2p_serve_stop'){hostRunning=false;return {}}
    if(command==='p2p_config_set'){autoConnect=args.autoConnect===true;return {autoConnect}}
    if(command==='p2p_local_wallpaper_thumbnail')return null
    throw Error('此操作在独立体验站中未连接真实设备：'+command)
  }
}
