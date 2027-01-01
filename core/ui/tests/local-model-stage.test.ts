import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import { splitNative } from '@/split/native'
vi.mock('@/split/native', () => ({ hasSplitNative: vi.fn(() => true), splitNative: vi.fn() }))
enableAutoUnmount(afterEach)
const bridge = vi.mocked(splitNative)
const idle = { busy:false, enabled:true, saved:[], active:null, plan:null, error:'' }
const item = { engine:'strata', name:'Swift Qwen4', ref:'tide-custom' }
const active = { ...item, model:'local-qwen4', port:50123, context:262144, custom:true, tide:true }
const saved = { ...idle, saved:[item] }
const live = { ...saved, active }
beforeEach(()=>{ bridge.mockReset().mockResolvedValue(idle) })
it('foregrounds the last local model and starts it without asking for the source again', async()=>{
  bridge.mockResolvedValueOnce(saved).mockResolvedValueOnce(live)
  const app=mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('.lm-stage').text()).toContain(item.name)
  expect(app.find('[data-local-mode]').exists()).toBe(false)
  await app.get('[data-local-resume]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({action:'start_saved',reference:item.ref})
  expect(app.get('.lm-stage').text()).toContain('运行中')
})
it('uses the real queue byte counters, never the stale stage percentage; same GID pause/resume',async()=>{
  const busy={...saved,busy:true,loading:active,phase:'hf_download',progress:99,transfer:{gid:'one',filename:'PLE.gguf',status:'active',totalBytes:16000000,completedBytes:4000000,bytesPerSecond:3000000}}
  bridge.mockResolvedValueOnce(busy).mockResolvedValueOnce({...busy,transfer:{...busy.transfer,status:'paused'}}).mockResolvedValueOnce(busy)
  const app=mount(DesktopLocalModels,{props:{embedded:true}})
  await flushPromises()
  expect(app.get('.lm-ink-number').text()).toContain('25%')
  expect(app.get('.lm-ink-number').text()).toContain('当前文件')
  expect(app.get('.lm-stage').text()).toContain('4 MB / 16 MB')
  expect(app.get('.lm-stage').text()).toContain('3 MB/s')
  await app.get('[data-local-transfer-action]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({action:'pause_transfer',reference:'one'})
  expect(app.get('[data-local-transfer-action]').text()).toContain('继续下载')
  await app.get('[data-local-transfer-action]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({action:'resume_transfer',reference:'one'})
})
it('does not paint a fake percentage during source probing; exposes a real indeterminate state',async()=>{
  bridge.mockResolvedValue({...saved,busy:true,loading:active,phase:'source_probe',progress:100,elapsedSeconds:22})
  const app=mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('.lm-stage').classes()).toContain('lm-stage--unknown')
  expect(app.get('.lm-stage').text()).toContain('正在选择下载来源')
  expect(app.find('.lm-ink-number').exists()).toBe(false)
  expect(app.get('.lm-stage [role=progressbar]').attributes('aria-valuenow')).toBeUndefined()
})
it('shows exact imported and missing files without claiming that the local model itself is downloading',async()=>{
  bridge.mockResolvedValue({...idle,plan:{engine:'strata',name:'Imported',ticket:'x',gb:11.52,free:100,context:0,tideImport:true,bytes:15000000000,warnings:[],dependencies:[
    {name:'Imported.strata',bytes:15000000000,state:'imported'},
    {name:'PLE.gguf',bytes:11520000000,state:'missing'},
    {name:'tokenizer.json',bytes:13000000,state:'present'}]}})
  const app=mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('.lm-stage').text()).toContain('原模型不会重新下载')
  await app.get('.lm-dependency-toggle').trigger('click')
  const rows=app.findAll('.lm-dependency')
  expect(rows[0].text()).toContain('本机原文件')
  expect(rows[1].text()).toContain('需要下载')
  expect(rows[2].text()).toContain('待校验')
})
it('registers the actual model then opens a chat for that exact identity, never changes global default',async()=>{
  bridge.mockResolvedValue(live)
  const save=vi.fn().mockResolvedValue(undefined)
  const received=vi.fn()
  const onChat=(event:Event)=>{event.preventDefault(); const {item,resolve}=(event as CustomEvent).detail; received(item); resolve()}
  window.addEventListener('sunday:local-model-chat',onChat)
  try{
    const app=mount(DesktopLocalModels,{props:{embedded:true,save}})
    await flushPromises()
    await app.get('[data-local-chat]').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledTimes(1)
    expect(save.mock.calls[0][0].models[0]).toMatchObject({model_id:active.model,is_default:false})
    expect(received).toHaveBeenCalledWith({engine:'strata',model:active.model,ref:active.ref,port:active.port})
  }finally{window.removeEventListener('sunday:local-model-chat',onChat)}
})

it('uses aggregate model-file progress without hiding the real current file counters',async()=>{
  bridge.mockResolvedValue({...saved,busy:true,loading:active,phase:'hf_download',progress:10,
    assetProgress:{completedBytes:110000000,totalBytes:120000000},
    transfer:{gid:'two',filename:'tokenizer.json',status:'active',totalBytes:20000000,completedBytes:10000000,bytesPerSecond:2000000}})
  const app=mount(DesktopLocalModels)
  await flushPromises()
  expect(app.get('.lm-ink-number').text()).toContain('91%')
  expect(app.get('.lm-ink-number').text()).toContain('模型文件总进度')
  expect(app.get('.lm-stage').text()).toContain('当前文件 · 10 MB / 20 MB')
})

it('applies a GGUF projector using the active deployment ticket and displays the chosen file',async()=>{
  const plan={engine:'llama',ticket:'vision-pick',name:'GGUF',context:32768,free:80,gb:0,warnings:[],mmproj:''}
  bridge.mockResolvedValueOnce({...idle,plan}).mockResolvedValueOnce({...idle,plan:{...plan,mmproj:'E:/fixture/mmproj.gguf'}})
  const app=mount(DesktopLocalModels)
  await flushPromises()
  await app.get('[data-local-vision-pick]').trigger('click')
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({action:'gguf_projector_pick',ticket:'vision-pick'})
  expect(app.text()).toContain('mmproj.gguf')
  expect(app.find('[data-local-vision-clear]').exists()).toBe(true)
})
it('lets a user opt out of Tide visual dependencies from the existing import plan',async()=>{
  const plan={engine:'strata',ticket:'vision-plan',name:'Compact',context:262144,free:80,gb:.9,warnings:[],tideImport:true,visionEnabled:true}
  bridge.mockResolvedValueOnce({...idle,plan}).mockResolvedValueOnce({...idle,plan:{...plan,ticket:'text-plan',visionEnabled:false,gb:0}})
  const app=mount(DesktopLocalModels)
  await flushPromises()
  await app.get('[data-local-vision-toggle] [role=switch]').setValue(false)
  await flushPromises()
  expect(bridge.mock.calls.at(-1)?.[1]).toEqual({action:'tide_vision_config',requestData:{ticket:'vision-plan',visionEnabled:false}})
  expect((app.get('[data-local-vision-toggle] [role=switch]').element as HTMLInputElement).checked).toBe(false)
})
