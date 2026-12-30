import { describe, expect, it } from 'vitest'
import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { projectManagedDownload, updateIsInSharedTransferList } from '@/downloads/managedDownloads'

describe('managed downloads', () => {
  it('leaves active update transfers to the shared real row, but keeps installation here', () => {
    expect(updateIsInSharedTransferList({ state: 'downloading', transfer: { gid: 'exact-row', status: 'active' } })).toBe(true)
    expect(updateIsInSharedTransferList({ state: 'cancelled', transfer: { gid: 'exact-row', status: 'paused' } })).toBe(true)
    expect(updateIsInSharedTransferList({ state: 'downloading', transfer: { gid: ' ', status: 'active' } })).toBe(false)
    expect(updateIsInSharedTransferList({ state: 'downloading' })).toBe(false)
    expect(updateIsInSharedTransferList({ state: 'verified', transfer: { gid: 'exact-row', status: 'complete' } })).toBe(false)
  })
  it('distinguishes exact local missing bytes from an unavailable size', () => {
    expect(projectManagedDownload('recognition', { ready: [], downloads: { [DICTATION_MODULE]: 0 } })).toMatchObject({ missing: 0, action: 'start' })
    expect(projectManagedDownload('recognition', { ready: [] }).missing).toBeUndefined()
    expect(projectManagedDownload('workshop', { setup: { state: 'missing', knownBytes: 23, additional: true } }))
      .toMatchObject({ missing: 23, additional: true })
  })
  it('trusts bytes only with a determinate denominator', () => {
    expect(projectManagedDownload('recognition', { busy: true, phase: 'download', downloadReceivedBytes: 23 }))
      .toMatchObject({ stage: 'download', progress: { received: 23, total: undefined } })
    expect(projectManagedDownload('recognition', { busy: true, phase: 'verify', downloadReceivedBytes: 23, downloadTotalBytes: 23 }).stage).toBe('verify')
  })
  it('keeps training and dependency extraction separate and prevents cancellation of training', () => {
    expect(projectManagedDownload('workshop', { busy: true, phase: 'train', progress: 22, setup: { state: 'ready' } }))
      .toEqual({ id: 'workshop', stage: 'training', issue: '' })
    expect(projectManagedDownload('workshop', { busy: true, setup: { state: 'preparing', phase: 'dependency', step: 'extract' } }))
      .toMatchObject({ stage: 'extract', currentFile: true, cancel: true })
  })
  it('allows only the owner to act while shared speech assets are being prepared', () => {
    expect(projectManagedDownload('workshop', { setup: { state: 'waiting_for_playback' } }))
      .toEqual({ id: 'workshop', stage: 'prepare', issue: '', failedPhase: undefined })
    expect(projectManagedDownload('reading', { waitingForWorkshop: true })).toMatchObject({ stage: 'prepare' })
    expect(projectManagedDownload('reading', { waitingForWorkshop: true }).action).toBeUndefined()
  })
  it('only offers install when the native updater affirms that the artifact was verified', () => {
    expect(projectManagedDownload('update', { state: 'downloading', received: 10, total: 10 }))
      .toMatchObject({ stage: 'verify', cancel: true })
    expect(projectManagedDownload('update', { state: 'verified', size: 10 })).toMatchObject({ stage: 'ready', action: 'install' })
    expect(projectManagedDownload('update', { state: 'idle' }, { status: 'update_available', install_supported: true, size: 99, missing_bytes: 5 }))
      .toMatchObject({ stage: 'missing', action: 'start', missing: 5 })
    expect(projectManagedDownload('update', { state: 'idle' }, { status: 'update_available', install_supported: false }).action).toBe('check')
  })
})
