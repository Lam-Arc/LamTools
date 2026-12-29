// In-memory replies for the isolated browser Lab. No disk, network, mic or GPU.
const delay = (ms: number) => new Promise<void>(resolve => setTimeout(resolve, ms))
const sampleVoice = { id: 'user_' + '1'.repeat(32), label: '示例音色', sharedPlayback: true }
const importedVoice = { id: 'user_' + '2'.repeat(32), label: '导入示例', sharedPlayback: true }
let voices = [sampleVoice]
let prefs = { voice: 'star', style: 'auto', rate: 1 }
let sttReady = false, sttStarted = 0, sttIssue = '', ttsReady = true
let trainingStarted = 0, setupStarted = 0, trainingReady = false, trainingIssue = '', trainedName = ''
let failNext = false
const pendingWav = new Map<string, (result: unknown) => void>()
const playbacks = new Set<string>()
const clone = <T>(value: T): T => structuredClone(value)
function sttStatus() {
  const elapsed = Date.now() - sttStarted
  if (sttStarted && elapsed >= 2900) { sttStarted = 0; sttReady = true }
  return { busy: !!sttStarted, ready: sttReady ? ['mixed'] : [], downloads: { mixed: 385_000_000 },
    turns_ready: sttReady, pack: 'mixed', phase: elapsed > 2200 ? 'verify' : 'download',
    progress: sttStarted ? Math.min(99, Math.round(elapsed / 29)) : 0, issue: sttIssue }
}
function workshopStatus() {
  if (setupStarted && Date.now() - setupStarted > 3100) { setupStarted = 0; trainingReady = true }
  let previewVoice = ''
  if (trainingStarted && Date.now() - trainingStarted > 3600) {
    trainingStarted = 0
    const voice = { id: 'user_' + '3'.repeat(32), label: trainedName, sharedPlayback: true }
    voices = [...voices.filter(v => v.id !== voice.id), voice]; previewVoice = voice.id
  }
  return { busy: !!(trainingStarted || setupStarted), voices: clone(voices), previewVoice, issue: trainingIssue,
    setup: { state: setupStarted ? 'preparing' : trainingReady ? 'ready' : 'missing', knownBytes: 620_000_000,
      additional: false, playbackReady: trainingReady, phase: 'download', currentTotal: 620_000_000,
      currentBytes: setupStarted ? Math.min(620_000_000, Math.round((Date.now() - setupStarted) * 200_000)) : 0 },
    phase: trainingStarted ? 'train' : '', progress: trainingStarted ? Math.min(99, Math.round((Date.now() - trainingStarted) / 36)) : 0 }
}
function takeFailure() { const fail = failNext; failNext = false; return fail }
export const speechFixture = {
  failNext() { failNext = true },
  async invoke(command: string, args: Record<string, unknown>) {
    await delay(100)
    if (command === 'native_pick_voice_samples') return Array.from({ length: 10 }, (_, i) => ({
      path: 'demo:/voice/sample-' + (i+1) + '.wav', name: 'sample-' + (i+1) + '.wav', text: '', note: ''
    }))
    if (command === 'pick_directory') return 'demo:/voice/import'
    if (command === 'pick_files') return ['demo:/voice/sample.zip']
    const request = args.request as Record<string, unknown> | undefined
    if (!request) throw Error('Unsupported lab command: ' + command)
    const kind = String(request.kind), id = String(request.id ?? '')
    if (command === 'native_dictation') {
      if (kind === 'status') return sttStatus()
      if (kind === 'install') {
        sttIssue = takeFailure() ? 'network' : ''
        if (!sttIssue) sttStarted = Date.now()
        return sttStatus()
      }
      if (kind === 'cancel_install') { sttStarted = 0; sttIssue = ''; return sttStatus() }
    }
    if (command === 'native_read_aloud') {
      if (kind === 'status') return { busy: false, ready: ttsReady, studio: { ready: ttsReady, available: true, bytes: 620_000_000 }, sharedPlayback: { available: true, ready: true, missing: [] } }
      if (kind === 'install') { ttsReady = true; return { busy: false, ready: true, studio: { ready: true, available: true }, sharedPlayback: { available: true, ready: true } } }
      if (kind === 'preferences_get') return { configured: true, preferences: clone(prefs) }
      if (kind === 'preferences_set') { prefs = { ...prefs, ...(request.preferences as typeof prefs) }; return { configured: true, preferences: clone(prefs) } }
      if (kind === 'workshop_voices') return { voices: clone(voices) }
      if (kind === 'start') { if (takeFailure()) return { issue: 'network' }; playbacks.add(id); return { total: 1 } }
      if (kind === 'next') {
        if (!playbacks.delete(id)) return { finished: true }
        // Only silent PCM is used to show the real playback state transition.
        return { sampleRate: 24000, pcm: btoa('\0'.repeat(48000)), finished: true, continues: false }
      }
      if (kind === 'stop') { pendingWav.get(id)?.({ cancelled: true }); pendingWav.delete(id); playbacks.delete(id); return {} }
      if (kind === 'export_wav') {
        const failed = takeFailure()
        return new Promise(resolve => {
          const finish = (result: unknown) => { clearTimeout(timer); pendingWav.delete(id); resolve(result) }
          const timer = setTimeout(() => finish(failed ? { issue: 'network' } : { path: 'demo:/voice/preview.wav', durationSeconds: 3 }), 2000)
          pendingWav.set(id, finish)
        })
      }
      if (kind === 'workshop_status') return workshopStatus()
      if (kind === 'workshop_prepare' || kind === 'workshop_import_assets') {
        trainingIssue = takeFailure() ? 'network' : ''
        if (!trainingIssue) setupStarted = Date.now()
        return workshopStatus()
      }
      if (kind === 'workshop_transcribe') return { transcript: '这是用于演示的录音台词。' }
      if (kind === 'workshop_start') {
        trainingIssue = takeFailure() ? 'memory' : ''
        trainedName = String(request.name ?? request.label ?? '新示例音色')
        if (!trainingIssue) trainingStarted = Date.now()
        return workshopStatus()
      }
      if (kind === 'workshop_cancel') { setupStarted = trainingStarted = 0; trainingIssue = 'cancelled'; return workshopStatus() }
      if (kind === 'workshop_import_voice') {
        if (takeFailure()) return { issue: 'import_integrity' }
        const existing = voices.some(v => v.id === importedVoice.id)
        if (!existing) voices.push(importedVoice)
        return { voices: clone(voices), importedVoice: importedVoice.id, importedLabel: importedVoice.label, existing }
      }
      if (kind === 'workshop_apply') return { voices: clone(voices) }
    }
    throw Error('Unsupported lab command: ' + command + '/' + kind)
  }
}
