import { beforeEach, afterEach, expect, it, vi } from 'vitest'
const { native } = vi.hoisted(() => ({ native: vi.fn() }))
vi.mock('@/split/native', () => ({ splitNative: native }))
import { loadReadingPreferences, saveReadingPreferences, preferences, storedReadingVoice } from '../src/speech/replyPlayback'
const key = 'sunday.reply-reader.v1'
let saved: {voice: string | null, style: string, rate: number} | null
beforeEach(() => {
  localStorage.clear(); saved = null
  Object.defineProperty(window, '__TAURI_INTERNALS__', { value: {}, configurable: true })
  native.mockImplementation(async (_command, {request}) => {
    if (request.kind === 'preferences_set' && (!request.if_empty || !saved)) saved = {voice: null, style: 'auto', rate: 1, ...saved, ...request.preferences}
    return {configured: !!saved, preferences: saved ?? {voice: null, style: 'auto', rate: 1}}
  })
})
afterEach(() => { delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ })
it('imports an existing UI voice only if the Core has no stored preferences', async () => {
  const voice = 'user_' + 'a'.repeat(32)
  localStorage.setItem(key, JSON.stringify({ voice, style: 'soft', rate: 1.1 }))
  expect(await loadReadingPreferences()).toEqual({voice, style:'soft', rate:1.1})
  expect(saved).toEqual({voice, style:'soft', rate:1.1})
  saved = {voice:'star', style:'bright', rate:1}
  expect(await loadReadingPreferences()).toEqual(saved)
  expect(storedReadingVoice()).toBe('star')
})
it('preserves a remote voice while writing style and reads the updated shared state', async () => {
  saved = {voice:'sunday-trained-v1',style:'auto',rate:1}
  localStorage.setItem(key, JSON.stringify({ voice: 'star', style: 'auto', rate: 1 }))
  saveReadingPreferences({...preferences(), style:'soft'}, false)
  expect(await loadReadingPreferences()).toEqual({voice:'sunday-trained-v1',style:'soft',rate:1})
  expect(saved?.voice).toBe('sunday-trained-v1')
})
it('keeps no explicit default voice for a legacy style-only preference', async () => {
  localStorage.setItem(key, JSON.stringify({ style:'soft', rate:.9 }))
  expect(await loadReadingPreferences()).toEqual({voice:'star',style:'soft',rate:.9})
  expect(saved?.voice).toBeNull()
  expect(storedReadingVoice()).toBeUndefined()
})
it('retries an explicit edit when Core is briefly unavailable instead of restoring an old default', async () => {
  saved = {voice:'star',style:'auto',rate:1}
  await loadReadingPreferences()
  native.mockRejectedValueOnce(new Error('Core is starting'))
  saveReadingPreferences({...preferences(), style:'bright'},false)
  expect(await loadReadingPreferences()).toEqual({voice:'star',style:'bright',rate:1})
  expect(saved?.style).toBe('bright')
})
