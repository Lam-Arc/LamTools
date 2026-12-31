import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import VoiceWorkshop from '../src/components/VoiceWorkshop.vue'
const readyWorkshop = { busy: false, setup: { state: 'ready', knownBytes: 0, additional: false } }
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native }))

it('keeps an imported voice when an older initial status arrives late', async () => {
  native.mockClear()
  let oldStatus!: (value: unknown) => void
  let statusCalls = 0
  const id = 'user_' + 'a'.repeat(32)
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'pick_files') return ['C:/fixture/manifest.json']
    if (request.kind === 'workshop_status') {
      if (++statusCalls === 1) return new Promise(resolve => { oldStatus = resolve })
      return { ...readyWorkshop, voices: [{ id, label: 'Imported' }] }
    }
    if (request.kind === 'workshop_import_voice') return { importedVoice: id, voices: [{ id, label: 'Imported' }] }
    throw new Error('Unexpected RPC')
  })
  const w = mount(VoiceWorkshop)
  try {
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(w.get('.saved-voice').text()).toContain('Imported')
    oldStatus({ ...readyWorkshop, voices: [] })
    await flushPromises()
    expect(w.get('.saved-voice').text()).toContain('Imported')
  } finally { w.unmount() }
})

it('finishes loading status after cancelling a picker during the initial check', async () => {
  let oldStatus!: (value: unknown) => void
  let statusCalls = 0
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'pick_files') return null
    if (request.kind === 'workshop_status') {
      if (++statusCalls === 1) return new Promise(resolve => { oldStatus = resolve })
      return { ...readyWorkshop, voices: [{ id: 'user_' + 'b'.repeat(32), label: 'Existing' }] }
    }
    throw new Error('Unexpected RPC')
  })
  const w = mount(VoiceWorkshop)
  try {
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    oldStatus({ ...readyWorkshop, voices: [] })
    await flushPromises()
    expect(w.get('.saved-voice').text()).toContain('Existing')
  } finally { w.unmount() }
})

it('clears the connection warning after a successful status retry', async () => {
  let statusCalls = 0
  native.mockImplementation(async () => {
    if (++statusCalls === 1) throw new Error('bridge unavailable')
    return { ...readyWorkshop, voices: [] }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    expect(w.get('.issue').text()).toContain('正在重试')
    await vi.waitFor(() => expect(w.find('.issue').exists()).toBe(false), { timeout: 3500 })
    expect(statusCalls).toBe(2)
    expect(w.get('.workshop-setup').text()).toContain('训练组件已就绪')
  } finally { w.unmount() }
})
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
    return readyWorkshop
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import]').trigger('click')
    await flushPromises()
    await w.findAll('textarea')[1].setValue('手工修改')
    finish({ transcript: '稍后到达的台词' })
    await flushPromises()
    expect(w.findAll('textarea').slice(0, 3).map(x => x.element.value)).toEqual(['已核对', '手工修改', '自动台词'])
    await w.find('input').setValue('测试音色')
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeUndefined()
    await w.get('form.training-pane').trigger('submit')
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
    return readyWorkshop
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import]').trigger('click')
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
    return readyWorkshop
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import]').trigger('click')
    await flushPromises()
    await w.find('input').setValue('卡提 · 桌面实测')
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeUndefined()
    await w.get('form.training-pane').trigger('submit')
    await flushPromises()
    expect(w.get('.workshop-body').findAll('textarea')).toHaveLength(10)
    expect(w.get('.workshop-body').text()).not.toContain('用这个音色朗读')
    const result = w.get('.workshop-result')
    expect(result.text()).toContain('训练完成')
    expect(result.get('.saved-voice').text()).toContain('卡提 · 桌面实测')
    const actions = result.get('.saved-actions').findAll('button')
    expect(actions.map(x => x.text())).toEqual(['试听', '用这个音色朗读'])
    await actions[0].trigger('click')
    expect(w.emitted('preview')).toEqual([[id]])
    await actions[1].trigger('click')
    await flushPromises()
    expect(native).toHaveBeenCalledWith('native_read_aloud', {request:{kind:'workshop_apply', voice:id}})
    expect(w.emitted('applied')).toEqual([[id]])
  } finally { w.unmount() }
})

it('shows local playback preparation and decimal byte progress without adding shared components twice', async () => {
  native.mockClear()
  let ready = false
  native.mockImplementation(async (_command, { request }) => {
    if (request.kind === 'workshop_status') return { busy: false, voices: [],
      setup: { state: 'missing', knownBytes: 2_370_000_000, playbackBytes: 820_000_000, playbackReady: false, additional: false } }
    if (request.kind === 'workshop_prepare') {
      ready = true
      return { busy: true, setup: { state: 'preparing', phase: 'runtime', knownBytes: 2_370_000_000,
        playbackBytes: 820_000_000, playbackReady: false, additional: false, currentBytes: 155_200_000, currentTotal: 820_000_000 } }
    }
    throw Error('Unexpected RPC')
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    expect(w.get('.workshop-setup').text()).toContain('2.37 G')
    expect(w.get('.workshop-setup').text()).not.toContain('3.19 G')
    expect(ready).toBe(false)
    await w.get('.setup-actions .btn--secondary').trigger('click')
    await flushPromises()
    expect(ready).toBe(true)
    expect(w.get('.workshop-setup').text()).toContain('本地播报组件')
    expect(w.get('.workshop-setup').text()).toContain('155.2 MB / 820 MB')
    expect(w.get('.training-action button').text()).toContain('取消准备')
  } finally { w.unmount() }
})

it('does not offer unsupported training setup but preserves an existing voice preview', async () => {
  native.mockClear()
  const id = 'user_' + 'c'.repeat(32)
  native.mockImplementation(async (command, { request } = {}) => {
    if (command === 'native_pick_voice_samples') return Array.from({ length: 10 }, (_, i) => ({
      path: 'checked' + i + '.wav', name: 'checked' + i + '.wav', text: '逐条核对的台词',
    }))
    if (request.kind !== 'workshop_status') throw new Error('Unexpected RPC')
    return { busy: false, voices: [{ id, label: '原有音色' }],
      setup: { state: 'failed', issue: 'unsupported', playbackReady: false, playbackBytes: 820_000_000,
        knownBytes: 2_370_000_000, additional: true } }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import]').trigger('click')
    await flushPromises()
    await w.get('input').setValue('新音色')
    expect(w.get('.workshop-setup').text()).toContain('此设备暂不能在本机训练音色。')
    expect(w.get('.workshop-setup').text()).not.toContain('2.37 G')
    expect(w.find('.setup-actions').exists()).toBe(false)
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeDefined()
    await w.get('form.training-pane').trigger('submit')
    expect(native.mock.calls.some(([, data]) => data?.request?.kind === 'workshop_start' || data?.request?.kind === 'workshop_prepare')).toBe(false)
    await w.get('.saved-actions .btn--secondary').trigger('click')
    expect(w.emitted('preview')).toEqual([[id]])
  } finally { w.unmount() }
})

it('does not claim training ready when the explicit playback readiness is false', async () => {
  native.mockClear()
  native.mockResolvedValue({ busy: false, voices: [],
    setup: { state: 'ready', playbackReady: false, playbackBytes: 0, knownBytes: 0, additional: false } })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    const setup = w.get('.workshop-setup')
    expect(setup.text()).toContain('本地播报组件未就绪')
    expect(setup.text()).not.toContain('训练组件已就绪')
    expect(w.get('[data-voice-train]').attributes('disabled')).toBeDefined()
  } finally { w.unmount() }
})


it('imports a native voice from the workshop without applying it for playback', async () => {
  native.mockClear()
  const id = 'user_' + 'b'.repeat(32)
  const paths = ['C:\\Voice\\adapter.lora', 'C:\\Voice\\speaker.spk']
  native.mockImplementation(async (command, args) => {
    if (command === 'pick_files') return paths
    if (args.request.kind === 'workshop_import_voice') {
      return { importedVoice: id, voices: [{ id, label: 'Imported voice' }] }
    }
    return readyWorkshop
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(native).toHaveBeenCalledWith('native_read_aloud', { request: { kind: 'workshop_import_voice', paths } })
    expect(w.get('.saved-voice').text()).toContain('Imported voice')
    expect(w.get('[data-lora-note]').text()).toContain('已导入')
    expect(w.emitted('applied')).toBeUndefined()
    expect(w.emitted('preview')).toBeUndefined()
    expect(native.mock.calls.some(([, args]) => args?.request?.kind === 'workshop_apply')).toBe(false)
  } finally { w.unmount() }
})

it('leaves saved voices intact after an incompatible Base or a cancelled picker', async () => {
  native.mockClear()
  const selected = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce(['C:\\Voice\\manifest.json'])
  native.mockImplementation(async (command, args) => {
    if (command === 'pick_files') return selected()
    if (args.request.kind === 'workshop_import_voice') return { issue: 'import_base' }
    return { ...readyWorkshop, voices: [{ id: 'user_' + 'c'.repeat(32), label: 'Existing' }] }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(w.find('.workshop-result [role="alert"]').exists()).toBe(false)
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(w.get('.workshop-result [role="alert"]').text()).toContain('底模不同')
    expect(w.get('.saved-voice').text()).toContain('Existing')
  } finally { w.unmount() }
})


it.each([
  { title: 'ZIP', selector: '[data-workshop-import-lora]', command: 'pick_files',
    selection: ['E:\\fixture\\Synthetic voice.ZIP'], paths: ['E:\\fixture\\Synthetic voice.ZIP'] },
  { title: 'directory', selector: '[data-workshop-import-lora-folder]', command: 'pick_directory',
    selection: 'E:\\fixture\\Synthetic voice folder', paths: ['E:\\fixture\\Synthetic voice folder'] },
])('imports a native $title through the existing picker and the single Core import endpoint', async ({ selector, command, selection, paths }) => {
  native.mockClear()
  const id = 'user_' + 'c'.repeat(32)
  const voices = [{ id, label: 'Synthetic native adapter', sharedPlayback: true }]
  native.mockImplementation(async (actual, args) => {
    if (actual === command) return selection
    if (actual !== 'native_read_aloud') throw new Error('Wrong native picker: ' + actual)
    if (args.request.kind === 'workshop_import_voice') return { importedVoice: id, voices }
    return { ...readyWorkshop, voices: [] }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get(selector).trigger('click')
    await flushPromises()
    expect(native).toHaveBeenCalledWith(command, {})
    expect(native).toHaveBeenCalledWith('native_read_aloud', { request: { kind: 'workshop_import_voice', paths } })
    expect(native.mock.calls.filter(([, args]) => args?.request?.kind === 'workshop_import_voice')).toHaveLength(1)
    expect(w.get('.saved-voice').text()).toContain('Synthetic native adapter')
    expect(w.emitted('applied')).toBeUndefined()
    expect(w.emitted('preview')).toBeUndefined()
  } finally { w.unmount() }
})

it('cancels the folder picker without submitting an import or removing existing voices', async () => {
  native.mockClear()
  const voices = [{ id: 'user_' + 'd'.repeat(32), label: 'Existing adapter' }]
  native.mockImplementation(async (command, args) => {
    if (command === 'pick_directory') return null
    if (args.request.kind === 'workshop_import_voice') throw new Error('Must not import after cancel')
    return { ...readyWorkshop, voices }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import-lora-folder]').trigger('click')
    await flushPromises()
    expect(w.get('.saved-voice').text()).toContain('Existing adapter')
    expect(w.find('.workshop-result [role="alert"]').exists()).toBe(false)
    expect(native.mock.calls.some(([, args]) => args?.request?.kind === 'workshop_import_voice')).toBe(false)
  } finally { w.unmount() }
})

it.each([
  ['import_archive', 'ZIP 结构不正确'],
  ['import_size', '超过大小限制'],
])('shows the exact archive error %s without applying or hiding existing voices', async (issue, message) => {
  native.mockClear()
  const voices = [{ id: 'user_' + 'e'.repeat(32), label: 'Existing adapter' }]
  native.mockImplementation(async (command, args) => {
    if (command === 'pick_files') return ['E:\\fixture\\Synthetic voice.zip']
    if (args.request.kind === 'workshop_import_voice') return { issue }
    return { ...readyWorkshop, voices }
  })
  const w = mount(VoiceWorkshop)
  try {
    await flushPromises()
    await w.get('[data-workshop-import-lora]').trigger('click')
    await flushPromises()
    expect(w.get('.workshop-result [role="alert"]').text()).toContain(message)
    expect(w.get('.saved-voice').text()).toContain('Existing adapter')
    expect(w.emitted('applied')).toBeUndefined()
  } finally { w.unmount() }
})
