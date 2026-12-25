import { nextTick } from 'vue'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  CORE_COMPOSER_ATTACHMENTS_PREFIX,
  usePendingAttachments,
} from '../src/composables/usePendingAttachments'
import type { CoreAttachment } from '../src/types'

function uploaded(id: string, filename = `${id}.txt`): CoreAttachment {
  return {
    id,
    filename,
    label: filename,
    mime_type: 'text/plain',
    size: 12,
    preview_type: 'text',
    status: 'uploaded',
  }
}

describe('usePendingAttachments per-session tray', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('parks the outgoing session tray and restores each session independently', async () => {
    const tray = usePendingAttachments()
    tray.setSession('thread-a')
    tray.addUploaded(uploaded('att-a'))
    await nextTick()

    tray.setSession('thread-b')
    tray.addUploaded(uploaded('att-b'))
    await nextTick()

    tray.setSession('thread-a')
    expect(tray.pendingAttachments.value.map(item => item.id)).toEqual(['att-a'])

    tray.setSession('thread-b')
    expect(tray.pendingAttachments.value.map(item => item.id)).toEqual(['att-b'])
  })

  it('restores only uploaded attachments after a restart', async () => {
    const tray = usePendingAttachments()
    tray.setSession('thread-c')
    tray.addUploaded(uploaded('att-uploaded'))
    tray.addProcessing('att-uploading', 'large.bin', 'C:/large.bin')
    tray.markFailed('att-failed', 'bad.bin', 'boom')
    await nextTick()

    const restarted = usePendingAttachments()
    restarted.setSession('thread-c')

    expect(restarted.pendingAttachments.value).toEqual([
      expect.objectContaining({ id: 'att-uploaded', status: 'uploaded' }),
    ])
  })

  it('drops the stored tray when the composer send clears attachments', async () => {
    const tray = usePendingAttachments()
    tray.setSession('thread-d')
    tray.addUploaded(uploaded('att-d'))
    await nextTick()
    expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}thread-d`)).not.toBeNull()

    tray.clearAttachments()
    await nextTick()

    expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}thread-d`)).toBeNull()
  })
})


it('retains only the original parked session entries and discards them on confirmed deletion', async () => {
  const tray = usePendingAttachments()
  tray.setSession('deleted')
  tray.addProcessing('pending-deleted', 'private.txt', 'pending://deleted/private.txt')
  tray.markFailed('pending-deleted', 'private.txt', 'fixture only')
  tray.addUploaded(uploaded('uploaded-deleted'))
  tray.setSession('other')
  tray.addProcessing('other-pending', 'other.txt', 'pending://other/other.txt')
  await nextTick()
  const stored = window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}deleted`)
  expect(stored).toContain('uploaded-deleted')
  expect(stored).not.toContain('private.txt')
  expect(tray.hasAttachment('pending-deleted', 'deleted')).toBe(true)
  tray.discardSession('deleted')
  expect(tray.hasAttachment('pending-deleted', 'deleted')).toBe(false)
  expect(tray.pendingAttachments.value.map(item => item.id)).toEqual(['other-pending'])
  expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}deleted`)).toBeNull()
  tray.setSession('deleted')
  expect(tray.pendingAttachments.value).toEqual([])
})

it('releases parked temporary state on exit and still retires a late accepted persisted attachment', async () => {
  const tray = usePendingAttachments()
  tray.setSession('parked')
  tray.addProcessing('parked-pending', 'temporary.txt', 'pending://parked/temporary.txt')
  tray.addUploaded(uploaded('confirmed'))
  tray.setSession('active')
  tray.dispose()
  expect(tray.pendingAttachments.value).toEqual([])
  expect(tray.hasAttachment('parked-pending', 'parked')).toBe(false)
  expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}parked`)).toContain('confirmed')
  expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}parked`)).not.toContain('temporary.txt')
  tray.removeSubmittedAttachments('parked', [{ type: 'attachment', attachment_id: 'confirmed' }])
  expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}parked`)).toBeNull()
})


it('a late accepted submission retires only confirmed IDs in its parked tray', async () => {
  const tray = usePendingAttachments()
  tray.setSession('submitted')
  tray.addUploaded(uploaded('sent'))
  tray.addProcessing('still-pending', 'new.txt', 'pending://submitted/new.txt')
  tray.setSession('current')
  tray.addProcessing('current-pending', 'current.txt', 'pending://current/current.txt')
  tray.removeSubmittedAttachments('submitted', [{ type: 'attachment', attachment_id: 'sent' }])
  expect(tray.pendingAttachments.value.map(item => item.id)).toEqual(['current-pending'])
  tray.setSession('submitted')
  expect(tray.pendingAttachments.value.map(item => item.id)).toEqual(['still-pending'])
  expect(tray.hasBlockingFailure.value).toBe(true)
  expect(window.localStorage.getItem(`${CORE_COMPOSER_ATTACHMENTS_PREFIX}submitted`)).toBeNull()
})
