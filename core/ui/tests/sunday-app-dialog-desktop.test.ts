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

  it('Back dismisses the last opened dialog, even when mounted first and focus is lost', async()=>{
    const child=mount(SundayAppDialog,{props:{open:false,title:'Child',variant:'ledger',ledgerDetail:true},attachTo:document.body})
    const parent=mount(SundayAppDialog,{props:{open:true,title:'Parent',variant:'ledger',ledgerDetail:true},attachTo:document.body})
    try {
      await flushPromises()
      await child.setProps({open:true}); await flushPromises();
      (document.activeElement as HTMLElement)?.blur()
      const event=new CustomEvent('sunday:back',{cancelable:true})
      window.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(true)
      expect(child.emitted('cancel')).toHaveLength(1)
      expect(parent.emitted('cancel')).toBeUndefined()
      await child.setProps({open:false});await flushPromises()
      window.dispatchEvent(new CustomEvent('sunday:back',{cancelable:true}))
      expect(parent.emitted('cancel')).toHaveLength(1)
    } finally {child.unmount();parent.unmount()}
  })
  it('Back is consumed by a busy topmost dialog without closing its parent',async()=>{
    const child=mount(SundayAppDialog,{props:{open:false,title:'Child',busy:true},attachTo:document.body})
    const parent=mount(SundayAppDialog,{props:{open:true,title:'Parent'},attachTo:document.body})
    try {
      await flushPromises();await child.setProps({open:true});await flushPromises()
      const event=new CustomEvent('sunday:back',{cancelable:true})
      window.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(true)
      expect(child.emitted('cancel')).toBeUndefined()
      expect(parent.emitted('cancel')).toBeUndefined()
    } finally {child.unmount();parent.unmount()}
  })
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


it('dismisses a ledger card without a fake back arrow and retains real detail navigation', async () => {
  const wrapper = mount(SundayAppDialog, { attachTo: document.body, props: { open: true, title: 'Ledger', mode: 'notice', variant: 'ledger', confirmLabel: 'Close' } })
  await flushPromises()
  expect(activeDialog().querySelector('.sunday-app-dialog__ledger-close')).toBeNull()
  expect(activeDialog().querySelector('[data-sunday-dialog-confirm]')?.textContent).toBe('Close')
  activeDialog().dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
  expect(wrapper.emitted('cancel')).toHaveLength(1)
  await wrapper.setProps({ open: false })
  await wrapper.setProps({ open: true, ledgerDetail: true, confirmLabel: 'Back' })
  await flushPromises()
  expect(activeDialog().querySelector('.sunday-app-dialog__actions')).toBeNull()
  const back = activeDialog().querySelector<HTMLButtonElement>('.sunday-app-dialog__ledger-close')!
  expect(back.getAttribute('aria-label')).toBe('Back')
  back.click()
  expect(wrapper.emitted('confirm')).toHaveLength(1)
})

it('keeps personal-center subpages in the same surface without registering another modal', async()=>{
  const parent=mount(SundayAppDialog,{props:{open:true,title:'Center',variant:'ledger',ledgerDetail:true,keepOpenOnCancel:true,keepOpenOnConfirm:true},attachTo:document.body})
  const nested=mount(SundayAppDialog,{props:{open:true,title:'Archive',embedded:true,variant:'ledger',showActions:true},attachTo:document.body})
  await flushPromises()
  expect(document.querySelectorAll('dialog[data-sunday-app-dialog][open]')).toHaveLength(1)
  expect(nested.get('section[data-sunday-app-dialog]').attributes('aria-modal')).toBeUndefined()
  await nested.get('[data-center-inline-back]').trigger('click')
  expect(nested.emitted('cancel')).toHaveLength(1)
  for(let i=0;i<2;i++)window.dispatchEvent(new CustomEvent('sunday:back',{cancelable:true}))
  expect(parent.emitted('cancel')).toHaveLength(2)
  expect(nested.emitted('cancel')).toHaveLength(1)
  await nested.setProps({open:false})
  expect(nested.find('section[data-sunday-app-dialog]').exists()).toBe(false)
})
