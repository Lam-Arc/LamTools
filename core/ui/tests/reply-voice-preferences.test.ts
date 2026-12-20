// user:“名字改成 “sunday”就行，作为默认音色”+(只改显示名；star ID 和已有手选音色不迁移)。
import { beforeEach, describe, expect, it } from 'vitest'
import { isRetiredReadingVoice, preferences, saveReadingPreferences, storedReadingVoice, trainedVoiceId, trainedVoices, voices } from '../src/speech/replyPlayback'

const key = 'sunday.reply-reader.v1'
beforeEach(() => localStorage.clear())

describe('sunday default voice', () => {
  it('renames the existing star voice, preserving the engine IDs', () => {
    expect(voices.star).toBe('sunday')
    expect(Object.keys(voices)).toEqual(['star'])
    expect(trainedVoiceId).not.toBe('star')
    expect(trainedVoices['sunday-he-yin-v1'].label).toBe('和音')
    expect(trainedVoices['sunday-qing-ling-v1'].label).toBe('晴铃')
    for (const alias of ['luna', 'iris', 'kai', 'river']) expect(isRetiredReadingVoice(alias)).toBe(true)
  })
  it('uses star only as the no-preference default without writing storage', () => {
    expect(preferences()).toEqual({ voice: 'star', style: 'auto', rate: 1 })
    expect(localStorage.getItem(key)).toBeNull()
  })
  it('keeps independent saved style and speed when voice is absent', () => {
    const saved = JSON.stringify({ style: 'soft', rate: .9 })
    localStorage.setItem(key, saved)
    expect(preferences()).toEqual({ voice: 'star', style: 'soft', rate: .9 })
    expect(localStorage.getItem(key)).toBe(saved)
  })
  it.each(['star', trainedVoiceId, 'sunday-he-yin-v1', 'sunday-qing-ling-v1', 'luna', 'iris', 'kai', 'river', 'user_' + 'a'.repeat(32)])('preserves the explicit selection %s', voice => {
    const saved = JSON.stringify({ voice, style: 'bright', rate: 1 })
    localStorage.setItem(key, saved)
    expect(preferences()).toEqual({ voice, style: 'bright', rate: 1 })
    expect(localStorage.getItem(key)).toBe(saved)
  })
  it('does not migrate or overwrite a damaged stored preference', () => {
    localStorage.setItem(key, '{broken')
    expect(preferences().voice).toBe('star')
    expect(localStorage.getItem(key)).toBe('{broken')
  })
  it('retains an explicitly saved retired ID until its owner chooses a replacement', () => {
    saveReadingPreferences({ voice: 'iris', style: 'natural', rate: 1.25 })
    expect(preferences()).toEqual({ voice: 'iris', style: 'natural', rate: 1.25 })
    expect(storedReadingVoice()).toBe('iris')
  })
})
