 // In-memory examples only. No host, network, credentials or personal data.
 const settings: Record<string, Record<string, unknown>> = {
   'core.assistantDisplay': { name: 'Sunday', avatar: '' },
   'core.sundayPersonal': { prompt: '\u56de\u590d\u7b80\u6d01\uff0c\u9700\u8981\u65f6\u59d4\u6d3e\u9879\u76ee\u3002' },
 }
 const archives = [
   { id: 'preview-a2', created_at: '2026-12-30T06:15:00Z', item_count: 2, question: '\u6574\u7406\u672c\u5468\u7684\u5b66\u4e60\u8d44\u6599', answer: '\u5df2\u5c06\u8d44\u6599\u6309\u8bfe\u7a0b\u6574\u7406\u3002', summary: '- \u6309\u8bfe\u7a0b\u5f52\u7c7b\u672c\u5468\u5b66\u4e60\u8d44\u6599\uff0c\u5f85\u4e0b\u6b21\u590d\u4e60\u3002' },
   { id: 'preview-a1', created_at: '2026-12-29T06:15:00Z', item_count: 2, question: '\u5b89\u6392\u5468\u672b\u884c\u7a0b', answer: '\u5df2\u5217\u51fa\u4e24\u4e2a\u5907\u9009\u65b9\u6848\u3002', summary: '- \u5468\u672b\u6709\u4e24\u4e2a\u884c\u7a0b\u5907\u9009\u65b9\u6848\uff0c\u5c1a\u672a\u786e\u8ba4\u3002' },
 ]
 const restored = new Set<string>()
 export async function personalCenterRpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
   const ns = String(params.namespace || '')
   if (method === 'settings.get') return { value: { ...settings[ns] } }
   if (method === 'settings.update') {
     settings[ns] = { ...settings[ns], ...(params.value as Record<string, unknown>) }
     return { value: { ...settings[ns] } }
   }
   if (method === 'session.sunday.archives') return { archives: archives.map(({ id, created_at, item_count }) => ({ id, created_at, item_count })), next_offset: null }
   const index = archives.findIndex(a => a.id === params.archive_id)
   const a = archives[index]
   if (!a) throw new Error('Archive not found in preview')
   if (method === 'session.sunday.archive.summary') return { status:'ready', summary:a.summary, restored:restored.has(a.id) }
   if (method === 'session.sunday.archive.restore') { restored.add(a.id); return { restored: true } }
   if (method === 'session.sunday.archive.delete') { archives.splice(index, 1); restored.delete(a.id); return { deleted: true } }
   if (method === 'session.sunday.archive.read') {
     const turn = { turn_id:'demo-turn', status:'completed', items:['demo-user'], input:[{type:'text', text:a.question}] }
     return { snapshot:{
       thread_id:'preview-personal', snapshot_seq:3, revision:3, status:'idle',
       items:{'demo-user':{item_id:'demo-user',turn_id:'demo-turn',seq:1,type:'userMessage',status:'completed',content:[{type:'text',text:a.question}]}},
       item_order:['demo-user'], turns:{'demo-turn':turn},
       core:{thread_id:'preview-personal',snapshot_seq:3,status:'idle',seen_event_ids:[],requests:{},artifacts:{},item_order:['demo-answer'],
         turns:{'demo-turn':{...turn,items:['demo-answer']}},
         items:{'demo-answer':{item_id:'demo-answer',turn_id:'demo-turn',seq:2,kind:'message',last_kind:'message',type:'agentMessage',status:'completed',content:a.answer,deltas:[],payload:{type:'agentMessage',content:a.answer}}}
       }
     }}
   }
   throw new Error('Preview operation unavailable')
 }
