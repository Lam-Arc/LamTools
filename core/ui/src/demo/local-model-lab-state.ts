import type { CatalogDetail, LibraryRecord, Recommendation } from '@/components/DesktopLocalAcquisition.vue'

const repo = 'preview/Qwen-35B-A3B-GGUF'
const filename = 'Qwen-35B-A3B-Q4_K_M.gguf'
const bytes = 18_000_000_000
const refId = 'fixture-gguf'
const samplePath = 'D:/示例/Models/' + filename
const downloadPath = samplePath.replace('/Models/', '/Models/Downloads/')
const rec: Recommendation = {id:refId,name:'Qwen 35B-A3B · GGUF',repo,quant:'Q4_K_M',purpose:'chat',
  context:131072,backend:'vulkan',bytes,filename,revision:'fixture-revision'}
const detail: CatalogDetail = {provider:'huggingface',repo,name:rec.name,url:'https://example.invalid/models',
  revision:rec.revision,nativeContext:262144,files:[{path:filename,bytes,format:'gguf',role:'primary'}]}

export const COMPOSER_FIXTURE_MODELS = [
  { ref:'fixture-composer-a',name:'Qwen 35B-A3B · GGUF',configured:true },
  { ref:'fixture-composer-b',name:'Qwen 8B · GGUF',configured:true },
  { ref:'fixture-composer-configure',name:'示例未配置模型',configured:false },
] as const

export function createLocalModelLab(now = () => Date.now(), seedComposer = false) {
  let library: LibraryRecord[] = []
  let due = 0
  let pendingRef = ''
  let failStart = false
  let verifyDue = 0
  let lastTick = now()
  const downloadMillis = 9000
  const state: Record<string, any> = {
    busy:false,enabled:true,active:null,plan:null,saved:[],error:'',
    device:{gpu:'示例 GPU · 12 GB',ramMiB:32768,ramFreeMiB:24000,vramMiB:12288,vramFreeMiB:11000},
    disk:{path:'D:/示例/Models',free:120,media:'ssd'},
    recommendations:[rec],hub:[],tideCompact:{available:false,canImport:false},
  }
  const snapshot = () => structuredClone(state)
  function find(ref: unknown) {
    const row = library.find(r => r.ref === ref)
    if (!row) throw new Error('示例模型不存在')
    return row
  }
  function install(path=samplePath, ref=refId) {
    let row = library.find(r => r.ref === ref)
    if (!row) {
      row={ref,name:rec.name,path,engine:'llama',bytes,configured:false,runtimeState:'stopped',
        acquisition:'ready',context:131072,contextNative:262144,contextMax:262144,backend:'vulkan',
        files:[],assetFiles:[{path,bytes,status:'complete'}]}
      library.push(row)
    }
    return row
  }
  function saved() {
    state.saved=library.filter(x=>x.configured&&x.engine!=='external').map(x=>({ref:x.ref,name:x.name,
      engine:x.engine,context:x.context,backend:x.backend,custom:true}))
  }
  if (seedComposer) {
    for (const entry of COMPOSER_FIXTURE_MODELS) {
      const row=install('D:/示例/Models/'+entry.ref+'.gguf', entry.ref)
      row.name=entry.name; row.configured=entry.configured
    }
    saved()
  }
  function advance() {
    const tick=now(), elapsed=Math.max(0,tick-lastTick)
    lastTick=tick
    for (const row of library) {
      if (row.acquisition!=='downloading') continue
      for (const asset of row.files) {
        if (asset.status!=='active') continue
        asset.completedBytes=Math.min(Number(asset.totalBytes),Number(asset.completedBytes)+Math.floor(bytes*elapsed/downloadMillis))
        if(asset.completedBytes===asset.totalBytes){asset.status='complete';asset.bytesPerSecond=0}
      }
      if (row.files.every(f=>f.status==='complete')) row.acquisition='ready'
    }
    if(due && now()>=due) {
      due=0
      const row=find(pendingRef)
      state.busy=false;state.loading=null
      if(failStart) {
        row.runtimeState='stopped';state.error='模拟显存不足：可在本地模型中重试';state.retryable=true
        state.failedModel={name:row.name,engine:row.engine,context:row.context}
      } else {
        row.runtimeState='running';row.configured=true
        state.active={ref:row.ref,name:row.name,engine:row.engine,context:row.context,
          backend:row.backend,port:8080,model:seedComposer?row.ref:'preview-qwen-35b',capability:'text'}
        state.error='';state.retryable=false;state.connectionStatus='owned';saved()
      }
    }
    if(verifyDue && now()>=verifyDue) {
      verifyDue=0
      state.check={state:'passed',durationMs:480}
    }
  }
  function begin(row: LibraryRecord, fail: boolean) {
    if(state.active) find(state.active.ref).runtimeState='stopped'
    state.active=null;state.plan=null;state.error='';state.retryable=false;state.check=null
    state.busy=true;state.phase='load';state.loading={...row};row.runtimeState='loading'
    pendingRef=row.ref;failStart=fail;due=now()+1600
  }
  function stop() {
    if (state.active) find(state.active.ref).runtimeState='stopped'
    if (due) find(pendingRef).runtimeState='stopped'
    due=0;verifyDue=0;state.active=null;state.loading=null;state.plan=null;state.busy=false;
    state.retryable=false;state.error='';state.check=null;state.connectionStatus='not_listening'
  }
  async function call(args: Record<string, unknown>, fail=()=>false): Promise<unknown> {
    const action=String(args.action)
    const data=(args.requestData || {}) as Record<string,unknown>
    advance()
    // Polls do not consume the user's deliberately selected failure.
    if(action==='status')return snapshot()
    if(action==='library_status')return {library:structuredClone(library),activeRef:state.active?.ref??null,loadingRef:state.loading?.ref??null,busy:state.busy}
    if(action==='catalog_search')return {catalog:{items:String(data.query||'').trim() &&
      !rec.name.toLowerCase().includes(String(data.query).toLowerCase()) ? [] : [{...detail,provider:data.provider}],next:null}}
    if(action==='catalog_detail'||action==='catalog_link') {
      if(fail()) throw Error('模拟目录请求失败，请重试')
      return {catalog:{...detail,provider:data.provider||'huggingface'},selectedFile:filename}
    }
    if(action==='catalog_revisions')return {revisions:[{name:'示例版本',revision:detail.revision,kind:'tag'}]}
    if(action==='library_download') {
      if(fail()) throw Error('模拟下载创建失败，请重试')
      const row=install(downloadPath, 'fixture-download')
      if(row.files.length && row.acquisition==='ready') return {download:{ref:row.ref,files:structuredClone(row.files)}}
      if(row.acquisition==='downloading') return {download:{ref:row.ref,files:structuredClone(row.files)}}
      row.acquisition='downloading'
      row.files=[{path:downloadPath,repositoryPath:filename,bytes,gid:'sample-download',status:'active',
        completedBytes:0,totalBytes:bytes,bytesPerSecond:Math.floor(bytes*1000/downloadMillis)}]
      row.source={provider:'huggingface',repo,url:detail.url,revision:detail.revision}
      return {download:{ref:row.ref,files:structuredClone(row.files)}}
    }
    if(action==='library_transfer') {
      const row=find(data.ref||args.reference)
      const file=row.files.find(f=>f.gid===data.gid)
      if(!file)throw Error('示例下载不存在')
      if(data.operation==='pause'){file.status='paused';file.bytesPerSecond=0}
      else if(['resume','retry'].includes(String(data.operation))){file.status='active';row.acquisition='downloading';file.bytesPerSecond=Math.floor(bytes*1000/downloadMillis)}
      else if(data.operation==='cancel'){file.status='removed';row.acquisition='interrupted'}
      else throw Error('体验站未模拟此下载操作')
      return {ok:true}
    }
    if(action==='library_discover'||action==='library_scan_folder')return {files:[samplePath]}
    if(['library_import','library_pick_files','library_pick_folder','library_drop_zone'].includes(action)){
      if(fail())throw Error('模拟导入失败：文件格式无法识别')
      return {imported:[install().ref],errors:[]}
    }
    if(action==='library_configure') {
      const row=find(data.ref)
      state.plan={name:row.name,engine:'llama',ticket:'fixture-plan',gb:0,free:120,context:Number(data.context)||row.context,
        requestedContext:row.context,contextNative:262144,contextMax:262144,contextOptions:[32768,65536,131072,262144],backend:data.backend||row.backend,
        folder:state.disk.path,bytes, warnings:[]}
      pendingRef=row.ref
      return snapshot()
    }
    if(action==='library_save_configuration'||action==='deploy'){
      if(!state.plan)throw Error('请先建立部署方案')
      const row=find(pendingRef);row.context=Number(data.context||args.context)||state.plan.context
      row.backend=state.plan.backend;row.configured=true;saved()
      if(action==='deploy')begin(row,fail())
      else state.plan=null
      return snapshot()
    }
    if(action==='start_saved'||action==='switch_saved'||action==='retry'){
      const row=find(action==='retry'?pendingRef:args.reference)
      begin(row,fail());return snapshot()
    }
    if(action==='verify'){
      if(!state.active)throw Error('请先启动模型')
      state.check={state:'running'};verifyDue=now()+1000;return snapshot()
    }
    if(action==='stop'){stop();return snapshot()}
    if(action==='storage'){state.disk.path='E:/示例/Models';return snapshot()}
    if(action==='library_move'){
      const row=find(data.ref||args.reference)
      if(row.runtimeState==='running')throw Error('请先停止模型')
      row.path='E:/示例/Models/'+filename
      if(row.assetFiles)row.assetFiles=row.assetFiles.map(x=>({...x,path:row.path!}))
      return {ok:true}
    }
    if(action==='library_remove'){
      const row=find(data.ref||args.reference)
      if(row.runtimeState==='running')throw Error('请先停止模型')
      const failed=fail()
      if(failed && !data.deleteFiles)throw Error('模拟记录保存失败，请重试')
      library=library.filter(x=>x.ref!==row.ref);saved()
      // Simulate a committed record deletion with a retained (locked) file.
      return failed && row.path ? {ok:true,retainedCopies:[row.path]} : {ok:true}
    }
    if(action==='library_connect'){
      if(Number(data.port)!==11434 || !Array.isArray(data.models) || !data.models.includes('preview-local-service'))throw Error('Unknown preview service')
      if(!library.some(x=>x.ref==='fixture-external')) library.push({ref:'fixture-external',name:'preview-local-service',model:'preview-local-service',port:11434,engine:'external',configured:true,runtimeState:'running',acquisition:'ready',files:[]})
      return {capabilities:{'preview-local-service':'text'}}
    }
    if(action==='discover'){
      if(Number(args.port)!==11434)throw Error('该示例端口没有服务')
      return {...snapshot(),items:['preview-local-service'],capabilities:{'preview-local-service':'text'}}
    }
    throw Error('体验站尚未模拟该操作：'+action)
  }
  return {call}
}
