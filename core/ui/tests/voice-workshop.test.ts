import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import VoiceWorkshop from '../src/components/VoiceWorkshop.vue'
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native }))
it('keeps imported and manually edited transcripts and submits checked text', async () => {
  const enough = Array.from({ length: 7 }, (_, i) => ({
    path: `extra-${i}.wav`, name: `extra-${i}.wav`, text: 'Checked transcript.',
  }))
  let finish!: (x: unknown) => void
  native.mockImplementation(async (command, args) => {
    if (command === 'native_pick_voice_samples') return [
      { path: 'p1.wav', name: 'p1.wav', text: '已核对' },
      { path: 'p2.wav', name: 'p2.wav', text: '' },
      { path: 'p3.wav', name: 'p3.wav', text: '' },
      ...enough,
    ]
    if (args.request.kind === 'workshop_transcribe') {
      if (args.request.path === 'p2.wav') return await new Promise(r => { finish = r })
      return { transcript: '自动台词' }
    }
    return { busy: false }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.findAll('form button')[0].trigger('click')
    await flushPromises()
    await w.findAll('textarea')[1].setValue('手工修改')
    finish({ transcript: '稍后到达的台词' })
    await flushPromises()
    expect(w.findAll('textarea').slice(0, 3).map(x => x.element.value)).toEqual(['已核对', '手工修改', '自动台词'])
    await w.find('input').setValue('测试音色')
    await w.find('form').trigger('submit')
    expect(native).toHaveBeenCalledWith('native_read_aloud', { request: {
      kind: 'workshop_start', name: '测试音色', examples: [
        { path: 'p1.wav', text: '已核对' }, { path: 'p2.wav', text: '手工修改' }, { path: 'p3.wav', text: '自动台词' },
        ...enough.map(({path, text}) => ({path, text})),
      ],
    } })
    await flushPromises()
  } finally { w.unmount() }
})

it('polls a long transcription job and fills the complete transcript', async () => {
  native.mockClear()
  const job = 'a'.repeat(32)
  let polls = 0
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'native_pick_voice_samples') return [{ path: 'long.wav', name: 'long.wav', text: '' }]
    if (request.kind === 'workshop_transcribe') return { busy: true, transcriptJob: job }
    if (request.kind === 'workshop_transcript') {
      expect(request.transcriptJob).toBe(job)
      return ++polls < 2 ? { busy: true } : { busy: false, transcript: 'First sentence. Second sentence.' }
    }
    return { busy: false }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.findAll('form button')[0].trigger('click')
    await vi.waitFor(() => expect(w.find('textarea').element.value).toBe('First sentence. Second sentence.'), { timeout: 2000 })
    expect(polls).toBe(2)
    await w.find('input').setValue('Voice')
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeDefined()
    await w.find('form').trigger('submit')
    expect(native.mock.calls.some(([, data]) => data?.request?.kind === 'workshop_start')).toBe(false)
  } finally { w.unmount() }
})

it('keeps preview and apply outside the scrolling transcripts after training succeeds', async () => {
  native.mockClear()
  const id = 'user_' + 'f'.repeat(32)
  const voices = [{ id, label: '卡提 · 桌面实测' }]
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'native_pick_voice_samples') return Array.from({ length: 10 }, (_, i) => ({
      path: 'clip' + i + '.wav', name: 'clip' + i + '.wav', text: '核对过的台词',
    }))
    if (request.kind === 'workshop_start' || request.kind === 'workshop_apply') {
      return { busy: false, previewVoice: id, voices }
    }
    return { busy: false }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.findAll('form button')[0].trigger('click')
    await flushPromises()
    await w.find('input').setValue('卡提 · 桌面实测')
    await w.get('[data-voice-train]').trigger('submit')
    await flushPromises()
    expect(w.get('.workshop-body').findAll('textarea')).toHaveLength(10)
    expect(w.get('.workshop-body').text()).not.toContain('用这个音色朗读')
    const result = w.get('.workshop-result')
    expect(result.text()).toContain('训练完成')
    const actions = result.findAll('button')
    expect(actions.map(x => x.text())).toEqual(['试听', '用这个音色朗读'])
    await actions[0].trigger('click')
    expect(w.emitted('preview')).toEqual([[id]])
    await actions[1].trigger('click')
    await flushPromises()
    expect(w.emitted('applied')).toEqual([[id]])
  } finally { w.unmount() }
})
