import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import QuickAnswerCard from '../src/pet/ui/QuickAnswerCard.vue'
import { nextTick } from 'vue'
import { createQuickAsk } from '../src/pet/ping/quickAsk'

afterEach(() => vi.unstubAllGlobals())

describe('transient quick ask', () => {
  it('renders each arriving delta and keeps no state after closing', async () => {
    let stream!: ReadableStreamDefaultController<Uint8Array>
    const response = new Response(new ReadableStream({ start(c) { stream = c } }))
    const fetcher = vi.fn(async () => response)
    vi.stubGlobal('fetch', fetcher)
    const quick = createQuickAsk()
    const run = quick.ask('http://127.0.0.1:1', 'Explain')
    const encode = (data: string) => new TextEncoder().encode(data)
    stream.enqueue(encode('{"delta":"first"}\n'))
    await vi.waitFor(() => expect(quick.state.text).toBe('first'))
    expect(quick.state.busy).toBe(true)
    stream.enqueue(encode('{"delta":" second"}\n{"done":true}\n'))
    stream.close()
    await run
    expect(quick.state.text).toBe('first second')
    expect(quick.state.busy).toBe(false)
    expect(fetcher).toHaveBeenCalledTimes(1)
    quick.close()
    expect(quick.state).toMatchObject({ visible:false, busy:false, text:'', error:'' })
  })
  it('aborts active fetch and never shows an abandoned request', async () => {
    let signal: AbortSignal | undefined
    vi.stubGlobal('fetch', vi.fn((_url, init) => new Promise((_resolve,reject) => {
      signal = init.signal
      signal?.addEventListener('abort', () => reject(new DOMException('aborted','AbortError')))
    })))
    const quick = createQuickAsk()
    const run = quick.ask('', 'Explain')
    quick.close()
    await run
    expect(signal?.aborted).toBe(true)
    expect(quick.state).toMatchObject({visible:false,busy:false,text:'',error:''})
  })
  it('supports repeated follow-ups with the original screenshot and role-paired transient history', async () => {
    const calls: any[] = []
    vi.stubGlobal('fetch', vi.fn(async (_url, init) => {
      calls.push(JSON.parse(init.body))
      return new Response('{"delta":"**Answer '+calls.length+'**"}\n{"done":true}\n')
    }))
    const q=createQuickAsk()
    await q.ask('http://localhost','first?',new Blob(['image'],{type:'image/png'}))
    await q.followup('second?')
    expect(calls[1].history).toEqual([{question:'first?',answer:'**Answer 1**'}])
    expect(calls[1].image_url).toBe(calls[0].image_url)
    expect(q.state.turns).toEqual(calls[1].history)
    expect(q.state.text).toBe('**Answer 2**')
    await q.followup('third?')
    expect(calls[2].history).toHaveLength(2)
    q.close()
    expect(q.state.turns).toEqual([])
    await q.ask('http://localhost','fresh?')
    expect(calls[3].history).toBeUndefined()
    expect(calls[3].image_url).toBeUndefined()
  })
  it('renders actual Markdown and permits a follow-up without closing the card or submitting an IME composition', async () => {
    const card=mount(QuickAnswerCard,{props:{state:{visible:true,busy:false,text:'**Strong**\n\n- bullet\n\n`code`',error:''},allowFollowup:true}})
    await flushPromises()
    expect(card.get('.quick-card__body strong').text()).toBe('Strong')
    expect(card.get('.quick-card__body li').text()).toBe('bullet')
    expect(card.get('.quick-card__body code').text()).toBe('code')
    const input=card.get('textarea')
    await input.setValue('具体为什么？')
    await input.trigger('keydown',{key:'Enter',isComposing:true})
    expect(card.emitted('followup')).toBeUndefined()
    await card.get('form').trigger('submit')
    expect(card.emitted('followup')).toEqual([['具体为什么？']])
    expect(card.emitted('close')).toBeUndefined()
    card.unmount()
  })

})
