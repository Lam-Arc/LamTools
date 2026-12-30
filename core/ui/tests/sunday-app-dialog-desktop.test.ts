import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { mount, flushPromises, enableAutoUnmount } from '@vue/test-utils'
import CoreWorkspaceTabs from '@/components/CoreWorkspaceTabs.vue'
import SundayAppDialog from '@/components/SundayAppDialog.vue'

enableAutoUnmount(afterEach)
beforeEach(() => {
  const methods = ['showModal', 'close'] as const
  for (const action of methods) Object.defineProperty(HTMLDialogElement.prototype, action, {
    configurable: true, value(this: HTMLDialogElement) { this.open = action === 'showModal' },
  })
})
afterEach(() => vi.restoreAllMocks())

const activeDialog = () => document.querySelector<HTMLDialogElement>('dialog[data-sunday-app-dialog][open]')!
const tabs = [{ id: 'repo', title: '原标签', resource: 'https://example.com', kind: 'browser' as const }]

it('renames the exact tab through a real themed dialog and rejects Cancel, blank, stale and duplicate confirmation', async () => {
  const nativePrompt = vi.spyOn(window, 'prompt').mockImplementation(() => { throw new Error('native prompt forbidden') })
  const wrapper = mount(CoreWorkspaceTabs, { attachTo: document.body, props: { areaId: 'main', axis: 'horizontal', tabs, activeId: 'repo' } })
  const open = async () => {
    wrapper.get<HTMLButtonElement>('[role="tab"]').element.focus()
    await wrapper.get('[data-ws2-tab="repo"]').trigger('dblclick')
    await flushPromises()
    expect(activeDialog()).toBeTruthy()
  }
  await open()
  const input = () => activeDialog().querySelector<HTMLInputElement>('input')!
  expect(input().value).toBe('原标签')
  expect(document.activeElement).toBe(input())
  expect(input().selectionStart).toBe(0)
  expect(input().selectionEnd).toBe(input().value.length)
  activeDialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-cancel]')!.click()
  await flushPromises()
  expect(wrapper.emitted('rename')).toBeUndefined()
  expect(document.activeElement).toBe(wrapper.get('[role="tab"]').element)
  await open()
  const setName = async (name: string) => {
    input().value = name
    input().dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
  }
  await setName('  ')
  expect(activeDialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!.disabled).toBe(true)
  await setName(' 新标签 ')
  const confirm = activeDialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!
  confirm.click(); confirm.click()
  await flushPromises()
  expect(wrapper.emitted('rename')).toEqual([['repo', '新标签']])
  await open()
  await setName('删除后不能改名')
  await wrapper.setProps({ tabs: [] })
  activeDialog().querySelector<HTMLButtonElement>('[data-sunday-dialog-confirm]')!.click()
  await flushPromises()
  expect(wrapper.emitted('rename')).toEqual([['repo', '新标签']])
  expect(nativePrompt).not.toHaveBeenCalled()
})

it('uses safe focus, top-layer cancel events, and an app-owned confirmation without firing while busy', async () => {
  const wrapper = mount(SundayAppDialog, { attachTo: document.body, props: { open: true, danger: true, title: '撤销配对', detail: '长说明', confirmLabel: '撤销配对' } })
  await flushPromises()
  const dialog = activeDialog()
  expect(dialog.getAttribute('role')).toBe('alertdialog')
  expect(dialog.querySelector('[data-sunday-dialog-cancel]')?.textContent).toBe('取消')
  expect(document.activeElement).toBe(dialog.querySelector('[data-sunday-dialog-cancel]'))
  await wrapper.setProps({ busy: true })
  dialog.dispatchEvent(new Event('cancel', { cancelable: true }))
  expect(wrapper.emitted('cancel')).toBeUndefined()
  await wrapper.setProps({ busy: false })
  dialog.dispatchEvent(new Event('cancel', { cancelable: true }))
  expect(wrapper.emitted('cancel')).toEqual([[]])
  expect(wrapper.emitted('confirm')).toBeUndefined()
})


it('uses the visible viewport and a filled confirmation pair by default, including on input prompts', async () => {
  const wrapper = mount(SundayAppDialog, { attachTo: document.body, props: { open: true, title: 'Rename', mode: 'prompt' } })
  await flushPromises()
  const dialog = activeDialog()
  expect(dialog.classList.contains('uses-viewport-insets')).toBe(true)
  expect(dialog.querySelector('.sunday-app-dialog__actions')?.classList.contains('is-confirm-pair')).toBe(true)
  expect(document.activeElement?.tagName).toBe('INPUT')
  const back = new Event('sunday:back', { cancelable: true })
  window.dispatchEvent(back)
  expect(back.defaultPrevented).toBe(true)
  expect(wrapper.emitted('cancel')).toEqual([[]])
  expect(wrapper.emitted('confirm')).toBeUndefined()
})

it('keeps notice and custom action slots flexible instead of forcing a two-button grid', async () => {
  const wrapper = mount(SundayAppDialog, { attachTo: document.body, props: { open: true, title: 'Details', mode: 'notice' }, slots: { actions: '<button type="button">Copy</button>' } })
  await flushPromises()
  const actions = activeDialog().querySelector('.sunday-app-dialog__actions')!
  expect(actions.classList.contains('is-confirm-pair')).toBe(false)
  expect(actions.querySelectorAll('button')).toHaveLength(2)
  await wrapper.setProps({ mode: 'confirm' })
  expect(actions.classList.contains('is-confirm-pair')).toBe(false)
  expect(actions.querySelectorAll('button')).toHaveLength(3)
})
