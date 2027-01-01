(()=>{const fetchOriginal=window.fetch;window.fetch=(input,init)=>{const u=new URL(typeof input==='string'?input:input.url??String(input),location.href);if(u.origin!==location.origin) return Promise.reject(new Error('Preview: external networking disabled'));return fetchOriginal(input,init)};window.WebSocket=class {constructor(){throw new Error('Preview: no real backend')}};
localStorage.setItem('lamtools.core.first-run.v1', JSON.stringify({ version: 1, completed: true }));
const project = { id: 'p1', name: '平板适配', work_root: '/work/pad' };
const session = { id: 's1', title: '输入与布局', project_id: project.id, metadata: {work_root: project.work_root}, status: 'idle' };
const sundayProject={id:'sunday:home:fixture',name:'Sunday',work_root:'/work/sunday'};
const sunday={id:'sunday:protagonist:fixture',title:'Sunday',project_id:sundayProject.id,metadata:{work_root:sundayProject.work_root},status:'idle'};
const original={"thread_id": "sunday:protagonist:fixture", "snapshot_seq": 0, "revision": 0, "status": "idle", "items": {"old-user": {"item_id": "old-user", "seq": 2, "turn_id": "old-turn", "parent_item_id": null, "type": "userMessage", "status": "completed", "content": [{"type": "text", "text": "\u5e2e\u6211\u6574\u7406\u5b66\u4e60\u8d44\u6599"}]}}, "item_order": ["old-user"], "turns": {"old-turn": {"turn_id": "old-turn", "items": ["old-user"], "status": "completed", "created_at": "2026-12-30T05:00:00", "input": [{"type": "text", "text": "\u5e2e\u6211\u6574\u7406\u5b66\u4e60\u8d44\u6599"}], "work_root": ""}}, "core": {"thread_id": "sunday:protagonist:fixture", "snapshot_seq": 0, "seen_event_ids": ["assistant"], "turns": {"old-turn": {"turn_id": "old-turn", "status": "completed", "items": ["old-assistant"]}}, "items": {"old-assistant": {"item_id": "old-assistant", "content": "\u597d\uff0c\u8d44\u6599\u5df2\u6574\u7406\u597d\u3002", "deltas": [], "seq": 3, "turn_id": "old-turn", "kind": "message", "last_kind": "message", "type": "agentMessage", "status": "completed", "payload": {"type": "agentMessage", "role": "assistant", "content": "\u597d\uff0c\u8d44\u6599\u5df2\u6574\u7406\u597d\u3002"}}}, "item_order": ["old-assistant"], "requests": {}, "artifacts": {}, "status": "idle"}}; let archived=false, deleted=false, restored=false;
const blank={...original,items:{},item_order:[],turns:{},core:{...original.core,items:{},item_order:[],turns:{},seen_event_ids:[]}};
const earlier={...original.core.items['old-assistant'],item_id:'earlier-assistant',seq:2,content:'\u8fd9\u662f\u66f4\u65e9\u7684\u6574\u7406\u8bb0\u5f55\u3002',payload:{...original.core.items['old-assistant'].payload,content:'\u8fd9\u662f\u66f4\u65e9\u7684\u6574\u7406\u8bb0\u5f55\u3002'}};
const newestArchive={...original,history_page:{char_limit:200000,character_count:100,item_count:2,total_items:3,has_more:true,next_before_item_id:'old-assistant',next_before_seq:3}};
const olderArchive={...original,core:{...original.core,items:{'earlier-assistant':earlier},item_order:['earlier-assistant'],turns:{'old-turn':{...original.core.turns['old-turn'],items:['earlier-assistant']}}},history_page:{char_limit:200000,character_count:100,item_count:2,total_items:3,has_more:false,next_before_item_id:null,next_before_seq:null}};
const demoSettings={"core.assistantDisplay":{name:"Sunday",avatar:""},"core.sundayPersonal":{prompt:"回复简洁。重要事项主动提醒我，长时间任务委派给项目会话。"}};
const demoTask={id:"d1",thread_id:session.id,title:"学习资料",summary:"整理学习资料",status:"running",mode:"new",turn_id:"old-turn",queue_item_id:"q1",created_at:"2026-12-30T05:00:00Z"};
const demoDone={...demoTask,id:"d2",summary:"复习计划",status:"completed",outcome_status:"confirmed"};
const callbacks = new Map(), events = new Map(); let next = 1;
const insets = { top: 28, bottom: 24, keyboard: 0 };
window.publishInsets = (keyboard) => {
  insets.keyboard = keyboard;
  for (const cb of events.get('insets') ?? []) callbacks.get(cb)?.({payload: {...insets}});
};
window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {unregisterListener(){}};
window.__TAURI_INTERNALS__ = {
  metadata: {currentWindow: {label:'main'}, currentWebview: {label:'main'}},
  transformCallback(f) { const id = next++; callbacks.set(id, f); return id },
  unregisterCallback(id) { callbacks.delete(id) }, convertFileSrc(s){return s},
  async invoke(cmd, args={}) {
    if (cmd === 'plugin:event|listen') {
      const handlers = events.get(args.event) ?? []; handlers.push(args.handler); events.set(args.event, handlers); return next++;
    }
    if (cmd === 'window_insets') return {...insets};
    if(cmd==='p2p_status') return {running:false};
    if(cmd==='p2p_devices') return {devices:[],revoked:[]};
    if (cmd === 'p2p_scan') {
      window.quickFlowScanCount = (window.quickFlowScanCount || 0) + 1;
      return {ticket: window.quickFlowScanTicket || null};
    }
    if (cmd === 'p2p_connect') {
      window.quickFlowDialCount = (window.quickFlowDialCount || 0) + 1;
      if (window.quickFlowDialState === 'pending') throw new Error('[pairing_pending] 等待电脑确认');
      throw new Error('deadline has elapsed');
    }

    if (cmd === 'core_rpc') {
 const {method,params={}}=args;
 if(method==='settings.get') return {namespace:params.namespace,value:demoSettings[params.namespace]||{}};
 if(method==='settings.update'){demoSettings[params.namespace]={...demoSettings[params.namespace],...params.value};return {namespace:params.namespace,value:demoSettings[params.namespace]};}
 if(method==='thread/delegations') return {tasks:[demoTask,demoDone],active_tasks:[demoTask],recent_outcomes:[],next_before:null};
 if (method==='thread/read'||method==='thread/resume') return params.thread_id===sunday.id?{snapshot:archived?blank:original,events:[]}: {events:[]};
 if (method==='session.sunday.archives') return {archives:archived&&!deleted?[{id:'a1',created_at:'2026-12-30T05:15:00Z',item_count:3}]:[],next_offset:null};
 if (method==='session.sunday.archive.summary') return {status:'ready',summary:'- 已完成学习资料的整理。\n- 后续可继续使用既有资料，无需重复整理。',restored};
 if (method==='session.sunday.archive.restore') { restored=true;return {restored:true}; }
 if (method==='session.sunday.archive.delete') { deleted=true;return {deleted:true}; }
 if (method==='session.sunday.archive.read') return params.archive_id==='a1'&&archived?{snapshot:params.before_item_id?olderArchive:newestArchive}:{};
 if (method==='session.sunday.reset') { archived=true;deleted=false;restored=false;return {reset:true,snapshot:blank}; }
 if (method==='config.providers.list') return {providers:[{id:'p',name:'Fixture',has_api_key:true}]};
 if (method==='config.models.list') return {models:[{id:'m',model_id:'fixture',provider_id:'p',capability:'text'}],scene_models:{chat:'m'}};
 }
 if (cmd === 'core_rpc') return {sessions:[session,sunday], messages:[], models:[], groups:[], providers:[], plugins:[], items:[], records:[]};
    if (cmd === 'core_http') {
      const p = args.path.split('?')[0];
      const body = p === '/projects' ? {projects:[project,sundayProject]} : p === '/sessions' ? [session,sunday]
        : p === '/projects/p1' ? project : p === '/sessions/s1' ? session
        : p.endsWith('/sessions') ? {sessions:[session,sunday]} : {messages:[], items:[], entries:[], models:[], plugins:[], groups:[]};
      return {status:200, content_type:'application/json', body:JSON.stringify(body)};
    }
    return null;
  }
};
})();