import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DesktopLocalLibrary from '@/components/DesktopLocalLibrary.vue'
import type { LibraryRecord } from '@/components/DesktopLocalAcquisition.vue'
import { splitNative } from '@/split/native'

vi.mock('@/split/native', () => ({ splitNative: vi.fn() }))
vi.mock('@/i18n/index', () => ({t: (x: string) => x}))
vi.mock('@/transfer/downloadHandoff', () => ({requestLocalModelDownload: vi.fn()}))
vi.mock('@/components/model-catalog/localModelArtwork', () => ({modelArt: () => ''}))
enableAutoUnmount(afterEach)
const bridge=vi.mocked(splitNative)
beforeEach(()=>{bridge.mockReset().mockResolvedValue({busy:false})})
const source={provider:'huggingface',repo:'fixture/model',revision:'pinned',url:'https://huggingface.co/fixture/model'}
const asset={path:'fixture/model.gguf',repositoryPath:'model.gguf',bytes:4,status:'error',error:'fixture admission error'}
const row:LibraryRecord={ref:'fixture-ref',name:'Fixture',path:asset.path,engine:'llama',configured:false,acquisition:'interrupted',runtimeState:'missing',source,assetFiles:[asset],files:[asset]}
async function page(record:LibraryRecord){
  const app=mount(DesktopLocalLibrary,{props:{items:[record],loading:false,error:'',busy:false,managedRefs:[]}})
  await app.get('.ll-hero .btn--quiet').trigger('click')
  return app
}
it('recovers a missing GID from a reopened library without searching again',async()=>{
  const app=await page(row)
  expect(app.text()).toContain(asset.error)
  await app.get('[data-local-retry-admission]').trigger('click')
  await flushPromises()
  expect(bridge).toHaveBeenCalledWith('native_local_models',{action:'library_download',requestData:{source:{provider:source.provider,repo:source.repo,revision:source.revision},primary:asset.repositoryPath,files:[asset.repositoryPath]}})
  expect(app.emitted('refresh')).toHaveLength(1)
  await app.get('[data-local-remove-interrupted]').trigger('click')
  await app.get('.ll-confirm .btn--primary').trigger('click')
  await flushPromises()
  expect(bridge).toHaveBeenLastCalledWith('native_local_models',{action:'library_remove',reference:row.ref,requestData:{ref:row.ref,deleteFiles:false}})
})
it('does not offer admission retry or removal while queue status is unknown',async()=>{
  const app=await page({...row,transferUnknown:true})
  expect(app.find('[data-local-retry-admission]').exists()).toBe(false)
  expect(app.find('[data-local-remove-interrupted]').exists()).toBe(false)
  expect(bridge).not.toHaveBeenCalled()
})
it('can retry an unassigned file while other files continue, but cannot remove an active record',async()=>{
  const app=await page({...row,acquisition:'downloading'})
  expect(app.find('[data-local-retry-admission]').exists()).toBe(true)
  expect(app.find('[data-local-remove-interrupted]').exists()).toBe(false)
})

it('reports retained model files even after the removed record disappears',async()=>{
  bridge.mockResolvedValue({busy:false,removed:row.ref,deleted:[],retainedCopies:['fixture/locked.gguf']})
  const app=await page({...row,acquisition:'ready',runtimeState:'stopped'})
  const deleteButton=app.findAll('.ll-detail button').find(button=>button.text()==='\u5220\u9664\u6a21\u578b\u6587\u4ef6')
  expect(deleteButton).toBeDefined()
  await deleteButton!.trigger('click')
  await app.get('.ll-confirm .btn--primary').trigger('click')
  await flushPromises()
  expect(app.emitted('refresh')).toHaveLength(1)
  await app.setProps({items:[]})
  expect(app.find('.ll-detail').exists()).toBe(false)
  expect(app.get('[role="alert"]').text()).toContain('fixture/locked.gguf')
  expect(app.get('[role="alert"]').text()).toContain('\u5df2\u79fb\u9664\u8bb0\u5f55')
})

it('keeps error details visible when the removal did not commit',async()=>{
  bridge.mockImplementation(async()=>{throw new Error('fixture commit failure')})
  const app=await page({...row,acquisition:'ready',runtimeState:'stopped'})
  const deleteButton=app.findAll('.ll-detail button').find(button=>button.text()==='\u5220\u9664\u6a21\u578b\u6587\u4ef6')
  await deleteButton!.trigger('click')
  await app.get('.ll-confirm .btn--primary').trigger('click')
  await flushPromises()
  expect(app.find('.ll-detail').exists()).toBe(true)
  expect(app.text()).toContain('fixture commit failure')
  expect(app.emitted('refresh')).toBeUndefined()
})
