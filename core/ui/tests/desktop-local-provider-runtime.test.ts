
import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import CoreModelCatalog from '@/components/CoreModelCatalog.vue'
import { splitNative } from '@/split/native'
vi.mock('@/split/native',()=>({splitNative:vi.fn(),hasSplitNative:()=>true}))
enableAutoUnmount(afterEach)
it('uses same provider-managed row to start and stop without changing enable switch or jumping to local page',async()=>{
 let active=false
 const item={ref:'stable',name:'Managed',engine:'llama',configured:true,runtimeState:'stopped',context:32768,files:[]}
 const bridge=vi.mocked(splitNative)
 bridge.mockImplementation(async(_cmd,args)=>{
   if(args.action==='start_saved')active=true
   if(args.action==='stop')active=false
   if(args.action==='library_status')return {library:[{...item,runtimeState:active?'running':'stopped'}],busy:false,activeRef:active?'stable':null}
   return {}
 })
 const wrapper=mount(CoreModelCatalog,{props:{models:[{id:'model-record',provider_id:'managed-p',model_id:'stable',display_name:'Managed',enabled:true,catalog_provider_id:'sunday:managed-local'}],providers:[{id:'managed-p',name:'Managed',base_url:'http://127.0.0.1:12345/v1',api_type:'openai-compatible',extra:{local_runtime:'llama',local_ref:'stable'},catalog_provider_id:'sunday:managed-local'}],persistCatalog:vi.fn().mockResolvedValue(undefined)},global:{stubs:{Teleport:true}}})
 await wrapper.get('[data-model-card="model-record"]').trigger('click')
 await flushPromises()
 const status=wrapper.get('[data-managed-runtime]')
 expect(status.text()).toContain('已停止')
 await status.get('button').trigger('click');await flushPromises()
 expect(bridge.mock.calls.some(x=>x[1].action==='start_saved'&&x[1].reference==='stable')).toBe(true)
 expect(status.text()).toContain('运行中')
 expect(wrapper.find('[data-local-panel]').exists()).toBe(false)
 await status.get('button').trigger('click');await flushPromises()
 expect(status.text()).toContain('已停止')
 expect(wrapper.find('[data-model-enabled-toggle]').exists()).toBe(true)
})
