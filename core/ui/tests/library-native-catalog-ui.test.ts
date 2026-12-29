// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import Desktop from '@/components/LocalFilesView.vue'
import Android from '../android/components/LocalFilesView.vue'

for (const [name, Component] of [['desktop', Desktop], ['android', Android]] as const) {
  it(name + ' displays native partial results and continues the same catalog cursor', async () => {
    const rpc = vi.fn(async (method: string, args?: Record<string, unknown>) => {
      if (method === 'libraryfs.status') return {engine:'native',state:'indexing',available:true,message:'正在建立本机索引'}
      if (method === 'libraryfs.search') {
        if (!args?.cursor) return {engine:'native',source:'local',items:[],total:null,scan_pending:true,cursor:'catalog:1',has_more:true,search_notice:'本机索引 · 正在建立'}
        return {engine:'native',source:'local',items:[{path:'E:/fixture/verified.txt',name:'verified.txt',kind:'document'}],total:null,has_more:false,search_notice:'本机索引 · 正在建立'}
      }
      return {}
    })
    const view=mount(Component,{props:{requestRpc:rpc}})
    try {
      await flushPromises()
      expect(view.text()).toContain('verified.txt')
      expect(view.text()).toContain('本机索引 · 正在建立')
      expect(view.text()).not.toContain('Everything')
      expect(rpc).toHaveBeenCalledWith('libraryfs.search',expect.objectContaining({cursor:'catalog:1',offset:0,resumable:true}))
    } finally { view.unmount() }
  })
}

for (const [name, Component] of [['desktop', Desktop], ['android', Android]] as const) {
  it(name + ' refreshes the current search once when native indexing settles', async () => {
    vi.useFakeTimers()
    let ready = false
    const rpc = vi.fn(async (method: string, args?: Record<string, unknown>) => {
      if (method === 'libraryfs.status') return {engine:'native',state:ready?'ready':'indexing',available:true,message:ready?'Index ready':'Index building'}
      if (method === 'libraryfs.search') return {engine:'native',source:'local',items:ready?[{path:'E:/fixture/finished.txt',name:'finished.txt',kind:'document'}]:[],total:ready?1:null,has_more:false,search_notice:ready?'':'Index building'}
      return {}
    })
    const view=mount(Component,{props:{requestRpc:rpc}})
    try {
      await flushPromises()
      expect(view.text()).toContain('Index building')
      ready=true
      await vi.advanceTimersByTimeAsync(2500)
      await flushPromises()
      expect(view.text()).toContain('finished.txt')
      expect(view.text()).not.toContain('Index building')
      const calls=rpc.mock.calls.length
      await vi.advanceTimersByTimeAsync(8000)
      expect(rpc.mock.calls.length).toBe(calls)
    } finally { view.unmount(); vi.useRealTimers() }
  })
}
