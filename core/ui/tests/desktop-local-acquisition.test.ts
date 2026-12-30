import { afterEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DesktopLocalAcquisition from '@/components/DesktopLocalAcquisition.vue'
import DesktopLocalLibrary from '@/components/DesktopLocalLibrary.vue'
import { splitNative } from '@/split/native'
vi.mock('@/split/native',()=>({splitNative:vi.fn(),hasSplitNative:()=>true}))
const api=vi.mocked(splitNative)
enableAutoUnmount(afterEach)
const recommendations=[{id:'tide-compact',name:'Compact v3',repo:'strata-engine/Qwen4',quant:'Compact',purpose:'chat',context:262144,backend:'tide',bytes:15000000000,filename:'Compact.strata',revision:'pinned'}]
const catalog={provider:'huggingface',repo:'strata-engine/Qwen4',name:'Qwen4',url:'https://huggingface.co/strata-engine/Qwen4',revision:'pinned',files:[{path:'Compact.strata',bytes:15000000000,format:'Strata'},{path:'Balanced-v3.strata',bytes:24900000000,format:'Strata'}]}
it('recommendation opens exact repository and selected actual artifact without launching model',async()=>{
 api.mockResolvedValueOnce({catalog}).mockResolvedValueOnce({download:{ref:'local-one',files:[]}})
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations,library:[]}})
 await wrapper.get('.acq-recommend').trigger('click');await flushPromises()
 expect(api.mock.calls[0][1]).toMatchObject({action:'catalog_detail',requestData:{repo:'strata-engine/Qwen4',revision:'pinned'}})
 expect(wrapper.text()).toContain('Balanced-v3.strata')
 await wrapper.findAll('button').find(x=>x.text().includes('加入下载'))!.trigger('click');await flushPromises()
 expect(api.mock.calls[1][1]).toMatchObject({action:'library_download',requestData:{primary:'Compact.strata',files:['Compact.strata'],source:{revision:'pinned'}}})
 expect(wrapper.emitted('refresh')).toBeTruthy()
 expect(api.mock.calls.every(x=>x[1].action!=='deploy')).toBe(true)
})
it('one source failing does not hide other results or pretend both have no matches',async()=>{
 api.mockImplementation(async(_cmd,args)=>{const data=args.requestData as any;if(data.provider==='modelscope')throw new Error('offline');return {catalog:{items:[catalog],next:'more'}}})
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('button').find(x=>x.text().includes('全部模型'))!.trigger('click');await flushPromises()
 expect(wrapper.text()).toContain('Qwen4')
 expect(wrapper.text()).toContain('offline')
 expect(wrapper.findAll('button').some(x=>x.text().includes('加载更多'))).toBe(true)
})
it('library differentiates configuration and existing start and permits no accidental deletion',async()=>{
 const base={name:'Existing',ref:'existing',engine:'llama',path:'E:/models/file.gguf',runtimeState:'stopped',configured:true,files:[]}
 const wrapper=mount(DesktopLocalLibrary,{props:{items:[base,{...base,name:'New',ref:'new',configured:false,runtimeState:'unconfigured'}],loading:false,error:'',busy:false,managedRefs:[]}})
 await wrapper.findAll('button').find(x=>x.text()==='启动')!.trigger('click')
 expect(wrapper.emitted('start')?.[0]?.[0]).toMatchObject({ref:'existing'})
 await wrapper.findAll('button').find(x=>x.text()==='部署配置')!.trigger('click')
 expect(wrapper.emitted('configure')?.[0]?.[0]).toMatchObject({ref:'new'})
 await wrapper.findAll('button').find(x=>x.text()==='详情')!.trigger('click')
 await wrapper.findAll('button').find(x=>x.text()==='删除模型文件')!.trigger('click')
 expect(wrapper.text()).toContain('永久删除')
 expect(wrapper.emitted('refresh')).toBeFalsy()
})

it('resolving a second repository link replaces the previous file selection',async()=>{
 const first={...catalog,repo:'strata-engine/first',files:[{path:'old.strata',bytes:20,format:'Strata'}]}
 const second={...catalog,repo:'community/second',files:[{path:'fresh.gguf',bytes:30,format:'GGUF'}]}
 api.mockReset()
 api.mockResolvedValueOnce({catalog:first,selectedFile:'old.strata'}).mockResolvedValueOnce({catalog:second,selectedFile:'fresh.gguf'}).mockResolvedValueOnce({download:{ref:'fresh',files:[]}})
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('button').find(x=>x.text().includes('链接下载'))!.trigger('click')
 await wrapper.get('input[type=url]').setValue('https://huggingface.co/strata-engine/first')
 await wrapper.get('form').trigger('submit');await flushPromises()
 await wrapper.findAll('button').find(x=>x.text()==='返回')!.trigger('click')
 await wrapper.get('input[type=url]').setValue('https://huggingface.co/community/second')
 await wrapper.get('form').trigger('submit');await flushPromises()
 await wrapper.findAll('button').find(x=>x.text().includes('加入下载'))!.trigger('click');await flushPromises()
 expect(api.mock.calls[2][1]).toMatchObject({action:'library_download',requestData:{primary:'fresh.gguf',files:['fresh.gguf']}})
})

it('selects source and exact repository revision through Sunday menus',async()=>{
 api.mockReset().mockImplementation(async(_command,args)=>{
   const data=args.requestData as any
   if(args.action==='catalog_search') return {catalog:{items:[{...catalog,provider:data.provider}],next:null}}
   if(args.action==='catalog_detail') return {catalog:{...catalog,provider:data.provider,revision:data.revision || 'pinned'}}
   if(args.action==='catalog_revisions') return {revisions:[{name:'stable',kind:'branch',revision:'stable-sha'},{name:'release',kind:'tag',revision:'stable-sha'}]}
   throw new Error(String(args.action))
 })
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]},attachTo:document.body})
 const select=async (label:string,option:string)=>{
   await wrapper.get('button[aria-label="'+label+'"]').trigger('click')
   await flushPromises()
   const row=[...document.querySelectorAll<HTMLButtonElement>('.ui-select-menu:not([inert]) .ui-select-option')].find(n=>n.textContent?.trim()===option)!
   expect(row).toBeTruthy();row.click();await flushPromises()
 }
 await wrapper.findAll('button').find(x=>x.text().includes('全部模型'))!.trigger('click');await flushPromises()
 expect(wrapper.find('select').exists()).toBe(false)
 await select('来源','ModelScope')
 expect(api.mock.calls.at(-1)?.[1]).toMatchObject({action:'catalog_search',requestData:{provider:'modelscope'}})
 await wrapper.get('.acq-row').trigger('click');await flushPromises()
 await wrapper.findAll('button').find(x=>x.text()==='查看分支与版本')!.trigger('click');await flushPromises()
 await select('查看分支与版本','release · tag')
 expect(api.mock.calls.at(-1)?.[1]).toMatchObject({action:'catalog_detail',requestData:{provider:'modelscope',revision:'stable-sha'}})
})

it('editing a probed port invalidates the old service selection',async()=>{
 api.mockReset().mockResolvedValueOnce({items:['old-model']})
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('.acq-row').at(-1)!.trigger('click')
 await wrapper.get('form').trigger('submit');await flushPromises()
 await wrapper.get('input[type=checkbox]').setValue(true)
 expect(wrapper.text()).toContain('old-model')
 await wrapper.get('input[aria-label=Port]').setValue('1234')
 expect(wrapper.text()).not.toContain('old-model')
 expect(wrapper.find('input[type=checkbox]').exists()).toBe(false)
 expect(api.mock.calls).toHaveLength(1)
})
it('a background download admission refreshes the library without reopening a screen the user left',async()=>{
 let finish!:(value:unknown)=>void
 api.mockReset().mockResolvedValueOnce({catalog}).mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations,library:[]}})
 await wrapper.get('.acq-recommend').trigger('click');await flushPromises()
 await wrapper.get('.acq-bar .btn--primary').trigger('click')
 expect(api.mock.calls.at(-1)?.[1].action).toBe('library_download')
 await wrapper.get('header.acq-bar button').trigger('click')
 expect(wrapper.find('.acq-rows').exists()).toBe(true)
 finish({download:{ref:'downloaded',files:[]}});await flushPromises()
 expect(wrapper.find('.acq-rows').exists()).toBe(true)
 expect(wrapper.find('.acq-progress').exists()).toBe(false)
 expect(wrapper.emitted('refresh')).toHaveLength(1)
})
it('a late admission error does not surface on a different acquisition screen',async()=>{
 let fail!:(reason:unknown)=>void
 api.mockReset().mockResolvedValueOnce({catalog}).mockImplementationOnce(()=>new Promise((_resolve,reject)=>{fail=reject}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations,library:[]}})
 await wrapper.get('.acq-recommend').trigger('click');await flushPromises()
 await wrapper.get('.acq-bar .btn--primary').trigger('click')
 await wrapper.get('header.acq-bar button').trigger('click')
 fail(new Error('old download failed'));await flushPromises()
 expect(wrapper.text()).not.toContain('old download failed')
})

it('a new port must be probed before connecting and the result keeps its original port and model IDs',async()=>{
 let complete!:(value:unknown)=>void
 api.mockReset().mockResolvedValueOnce({items:['old-model']}).mockResolvedValueOnce({items:['new-model','other']}).mockImplementationOnce(()=>new Promise(resolve=>{complete=resolve}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('.acq-row').at(-1)!.trigger('click')
 await wrapper.get('form').trigger('submit');await flushPromises()
 await wrapper.get('input[aria-label=Port]').setValue('1234')
 await wrapper.get('form').trigger('submit');await flushPromises()
 await wrapper.get('input[aria-label=new-model]').setValue(true)
 await wrapper.get('.acq > button.btn--primary').trigger('click')
 expect(api.mock.calls.at(-1)?.[1]).toMatchObject({action:'library_connect',requestData:{port:1234,models:['new-model']}})
 expect(wrapper.get('input[aria-label=Port]').attributes('disabled')).toBeDefined()
 await wrapper.get('input[aria-label=other]').setValue(true)
 complete({capabilities:{'new-model':'text'}});await flushPromises()
 expect(wrapper.emitted('connect')).toEqual([[1234,['new-model'],{'new-model':'text'}]])
})
it('a delayed service probe cannot overwrite the newer probe after leaving and returning',async()=>{
 let first!:(value:unknown)=>void, second!:(value:unknown)=>void
 api.mockReset().mockImplementationOnce(()=>new Promise(resolve=>{first=resolve})).mockImplementationOnce(()=>new Promise(resolve=>{second=resolve}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('.acq-row').at(-1)!.trigger('click')
 await wrapper.get('form').trigger('submit')
 await wrapper.get('header.acq-bar button').trigger('click')
 await wrapper.findAll('.acq-row').at(-1)!.trigger('click')
 await wrapper.get('input[aria-label=Port]').setValue('1234')
 await wrapper.get('form').trigger('submit')
 first({items:['stale-model']});await flushPromises()
 expect(wrapper.text()).not.toContain('stale-model')
 expect(wrapper.get('input[aria-label=Port]').attributes('disabled')).toBeDefined()
 second({items:['fresh-model']});await flushPromises()
 expect(wrapper.text()).toContain('fresh-model')
 expect(wrapper.get('input[aria-label=Port]').attributes('disabled')).toBeUndefined()
})
it('a completed import after leaving the import page refreshes but does not navigate the user',async()=>{
 let complete!:(value:unknown)=>void
 api.mockReset().mockImplementationOnce(()=>new Promise(resolve=>{complete=resolve}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('.acq-row')[2].trigger('click')
 await wrapper.get('.acq-drop .btn--secondary').trigger('click')
 await wrapper.get('header.acq-bar button').trigger('click')
 complete({imported:['imported-model'],errors:[]});await flushPromises()
 expect(wrapper.find('.acq-rows').exists()).toBe(true)
 expect(wrapper.emitted('refresh')).toHaveLength(1)
 expect(wrapper.emitted('acquired')).toBeUndefined()
})
it('a slow local scan cannot overwrite a newer scan after leaving and returning',async()=>{
 let old!:(value:unknown)=>void,newer!:(value:unknown)=>void
 api.mockReset().mockImplementationOnce(()=>new Promise(resolve=>{old=resolve})).mockImplementationOnce(()=>new Promise(resolve=>{newer=resolve}))
 const wrapper=mount(DesktopLocalAcquisition,{props:{recommendations:[],library:[]}})
 await wrapper.findAll('.acq-row')[3].trigger('click')
 await wrapper.get('.acq-bar .btn--primary').trigger('click')
 await wrapper.get('header.acq-bar button').trigger('click')
 await wrapper.findAll('.acq-row')[3].trigger('click')
 await wrapper.get('.acq-bar .btn--primary').trigger('click')
 old({files:['C:/old.gguf']});await flushPromises()
 expect(wrapper.text()).not.toContain('old.gguf')
 expect(wrapper.get('.acq-bar .btn--primary').attributes('disabled')).toBeDefined()
 newer({files:['C:/new.gguf']});await flushPromises()
 expect(wrapper.text()).toContain('new.gguf')
})