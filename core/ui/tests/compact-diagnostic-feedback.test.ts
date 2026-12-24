import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import CoreToastHost from '@/components/CoreToastHost.vue'
import CoreSubmissionStatus from '@/components/CoreSubmissionStatus.vue'
import { coreDiagnosticSummary } from '@/helpers/coreDiagnosticSummary'
import { __resetCoreToastStoreForTests, showToast, useCoreToast } from '@/composables/useCoreToast'
import type { CoreComposerSubmission } from '@/composables/useCoreLiveComposerController'

const raw = ' (sqlite3.OperationalError) no such column: core_thread_snapshot_items.item_type [SQL: SELECT\n' +
  'core_thread_snapshot_items.item_id FROM core_thread_snapshot_items\n[parameters: ' +
  'synthetic-id'.repeat(40) + ']\n' + '后端诊断信息\n'.repeat(30) + ' '
const findDialog = () => document.querySelector<HTMLDialogElement>('dialog[open]')
const openDetails = async (wrapper: ReturnType<typeof mount>, selector: string) => {
  await wrapper.get(selector).trigger('click')
  await flushPromises()
  return findDialog()!
}

describe('compact diagnostic feedback', () => {
  beforeEach(() => {
    __resetCoreToastStoreForTests()
    vi.useFakeTimers()
  })
  afterEach(() => {
    __resetCoreToastStoreForTests()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })
  it('summarizes the explanatory text instead of dumping a SQL stack; preserves unicode and generic diagnostics', () => {
    expect(coreDiagnosticSummary(raw)).toBe('no such column: core_thread_snapshot_items.item_type')
    expect(coreDiagnosticSummary('网络异常\n完整错误\n用户诊断')).toBe('网络异常')
    expect(coreDiagnosticSummary('😀'.repeat(150))).toBe('😀'.repeat(120) + '…')
  })
  it('keeps the full original text in the dialog even after the toast auto-dismisses, and copies it unchanged', async () => {
    const writer = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: writer }, configurable: true })
    const wrapper = mount(CoreToastHost, { attachTo: document.body })
    showToast('error', raw)
    showToast('error', raw)
    await nextTick()
    expect(wrapper.findAll('.core-toast')).toHaveLength(1)
    expect(wrapper.get('.core-toast__text').text()).toBe(coreDiagnosticSummary(raw))
    expect(wrapper.get('.core-toast').text()).not.toContain('[SQL:')
    const dialog = await openDetails(wrapper as unknown as ReturnType<typeof mount>, '.core-toast__details')
    expect(dialog.querySelector('pre')?.textContent).toBe(raw)
    vi.advanceTimersByTime(8001)
    await nextTick()
    expect(useCoreToast().toasts.value).toHaveLength(0)
    expect(dialog.open).toBe(true)
    dialog.querySelector<HTMLButtonElement>('[data-core-diagnostic-copy]')!.click()
    await flushPromises()
    expect(writer).toHaveBeenCalledExactlyOnceWith(raw)
    expect(dialog.querySelector('[data-core-diagnostic-copy]')?.textContent).toContain('已复制')
    const back = new CustomEvent('sunday:back',{cancelable:true})
    window.dispatchEvent(back)
    await nextTick()
    expect(back.defaultPrevented).toBe(true)
    expect(dialog.open).toBe(false)
    showToast('error', '新的错误')
    await nextTick()
    const next = await openDetails(wrapper as unknown as ReturnType<typeof mount>, '.core-toast__details')
    expect(next.querySelector('pre')?.textContent).toBe('新的错误')
    expect(next.querySelector('[data-core-diagnostic-copy]')?.textContent).toBe('复制')
    wrapper.unmount()
    Reflect.deleteProperty(navigator,'clipboard')
  })
  it('exposes full error from the persistent failed submission while preserving retry and edit actions', async () => {
    const row: CoreComposerSubmission = {id:'qa-submission',threadId:'qa-thread',state:'failed',text:'hello',attachments:[],error:raw}
    const wrapper = mount(CoreSubmissionStatus, { props:{submissions:[row],canEdit:true}, attachTo:document.body })
    const dialog = await openDetails(wrapper as unknown as ReturnType<typeof mount>, '.submission-status__error')
    expect(dialog.querySelector('pre')?.textContent).toBe(raw)
    dialog.querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!.click()
    await nextTick()
    expect(dialog.open).toBe(false)
    await wrapper.get('[data-submission-retry]').trigger('click')
    expect(wrapper.emitted('retry')).toEqual([['qa-submission']])
    await wrapper.get('[data-submission-edit]').trigger('click')
    expect(wrapper.emitted('edit')).toEqual([['qa-submission']])
    wrapper.unmount()
  })
  it('reports clipboard rejection truthfully and supports fallback inside the open native modal', async () => {
    Object.defineProperty(navigator, 'clipboard', {value:{writeText:vi.fn().mockRejectedValue(new Error('denied'))},configurable:true})
    Object.defineProperty(document, 'execCommand', {configurable:true,value:vi.fn(()=>{
      const active = document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')
      expect(active?.value).toBe(raw)
      return false
    })})
    const wrapper = mount(CoreToastHost, {attachTo:document.body})
    showToast('error',raw)
    await nextTick()
    const dialog = await openDetails(wrapper as unknown as ReturnType<typeof mount>, '.core-toast__details')
    dialog.querySelector<HTMLButtonElement>('[data-core-diagnostic-copy]')!.click()
    await flushPromises()
    expect(dialog.querySelector('[data-core-diagnostic-copy]')?.textContent).toContain('复制失败')
    expect(dialog.querySelector('textarea')).toBeNull()
    expect(dialog.open).toBe(true)
    wrapper.unmount()
    Reflect.deleteProperty(navigator,'clipboard')
    Reflect.deleteProperty(document,'execCommand')
  })
})
