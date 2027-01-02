import {afterEach,expect,it,vi} from 'vitest'
import {enableAutoUnmount,flushPromises,mount} from '@vue/test-utils'
import DesktopLocalLibrary from '@/components/DesktopLocalLibrary.vue'
import {splitNative} from '@/split/native'
import type {LibraryRecord} from '@/components/DesktopLocalAcquisition.vue'
vi.mock('@/split/native',()=>({splitNative:vi.fn()}))
vi.mock('@/i18n/index',()=>({t:(x:string)=>x}))
vi.mock('@/transfer/downloadHandoff',()=>({requestLocalModelDownload:vi.fn()}))
vi.mock('@/components/model-catalog/localModelArtwork',()=>({modelArt:()=>''}))
enableAutoUnmount(afterEach)
const bridge=vi.mocked(splitNative)
const asset={path:'fixture/model.gguf',repositoryPath:'model.gguf',gid:'one',status:'removed',bytes:100}
const item:LibraryRecord={ref:'model',name:'Model',path:asset.path,engine:'llama',configured:false,acquisition:'interrupted',runtimeState:'missing',files:[asset],assetFiles:[asset]}
async function page(patch:Partial<LibraryRecord>={}){
 bridge.mockReset().mockResolvedValue({busy:false,removed:'model',deleted:[asset.path]})
 const app=mount(DesktopLocalLibrary,{props:{items:[{...item,...patch}],loading:false,error:'',busy:false,managedRefs:[]}})
 await app.get('.ll-row .btn--quiet').trigger('click')
 return app
}
it('deletes a stopped incomplete model only after explicit confirmation',async()=>{
 const app=await page()
 await app.get('[data-local-delete-interrupted]').trigger('click')
 expect(bridge).not.toHaveBeenCalled()
 expect(app.get('.ll-confirm').text()).toContain('永久删除')
 await app.get('.ll-confirm .btn--primary').trigger('click')
 await flushPromises()
 expect(bridge).toHaveBeenCalledWith('native_local_models',{action:'library_remove',reference:'model',requestData:{ref:'model',deleteFiles:true}})
 expect(app.emitted('refresh')).toHaveLength(1)
})
it('does not expose deletion for an unknown or running download',async()=>{
 const app=await page({transferUnknown:true})
 expect(app.find('[data-local-delete-interrupted]').exists()).toBe(false)
 await app.setProps({items:[{...item,acquisition:'downloading'}]})
 expect(app.find('[data-local-delete-interrupted]').exists()).toBe(false)
})

it('does not offer destructive cleanup for an unadmitted or reused file',async()=>{
 const app=await page({files:[{...asset,gid:undefined}]})
 expect(app.find('[data-local-delete-interrupted]').exists()).toBe(false)
 await app.setProps({items:[{...item,files:[{...asset,reused:true}]}]})
 expect(app.find('[data-local-delete-interrupted]').exists()).toBe(false)
})
