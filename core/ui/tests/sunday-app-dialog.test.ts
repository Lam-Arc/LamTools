import { mount, flushPromises } from '@vue/test-utils'
import { describe, it, expect, vi, afterEach } from 'vitest'
import SundayAppDialog from '@/components/SundayAppDialog.vue'

const button=(selector:string)=>document.querySelector<HTMLButtonElement>('dialog[data-sunday-app-dialog][open] '+selector)!
const dialog=()=>document.querySelector<HTMLDialogElement>('dialog[data-sunday-app-dialog][open]')
afterEach(()=>{document.body.innerHTML='';vi.restoreAllMocks()})
describe('Sunday app-owned dialogs',()=>{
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
  it('confirms the exact explicit decision once and keeps cancel focus first',async()=>{
    const opener=document.createElement('button');document.body.append(opener);opener.focus()
    const wrapper=mount(SundayAppDialog,{props:{open:false,title:'撤销配对',detail:'解除与 DEV 的配对',danger:true},attachTo:document.body})
    await wrapper.setProps({open:true});await flushPromises()
    expect(dialog()?.getAttribute('role')).toBe('alertdialog')
    expect(document.activeElement).toBe(button('[data-sunday-dialog-cancel]'))
    const confirm=button('[data-sunday-dialog-confirm]');confirm.click();confirm.click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    await wrapper.setProps({open:false})
    expect(document.activeElement).toBe(opener)
    wrapper.unmount()
  })
  it('cancels on explicit cancel or Android Back without confirming',async()=>{
    const wrapper=mount(SundayAppDialog,{props:{open:true,title:'撤销配对',danger:true},attachTo:document.body})
    await flushPromises()
    const event=new CustomEvent('sunday:back',{cancelable:true})
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(wrapper.emitted('cancel')).toHaveLength(1)
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.setProps({open:false});await wrapper.setProps({open:true});await flushPromises()
    button('[data-sunday-dialog-cancel]').click()
    expect(wrapper.emitted('cancel')).toHaveLength(2)
    wrapper.unmount()
  })
  it('does not accept a disabled or busy prompt and updates entered text',async()=>{
    const wrapper=mount(SundayAppDialog,{props:{open:true,title:'重命名标签',mode:'prompt',inputValue:'旧名称',confirmDisabled:true},attachTo:document.body})
    await flushPromises()
    const input=dialog()!.querySelector('input')!
    expect(document.activeElement).toBe(input)
    input.value='新名称';input.dispatchEvent(new Event('input',{bubbles:true}))
    expect(wrapper.emitted('update:inputValue')).toEqual([['新名称']])
    button('[data-sunday-dialog-confirm]').click()
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.setProps({confirmDisabled:false,busy:true})
    button('[data-sunday-dialog-confirm]').click()
    expect(wrapper.emitted('confirm')).toBeUndefined()
    await wrapper.setProps({busy:false})
    button('[data-sunday-dialog-confirm]').click()
    expect(wrapper.emitted('confirm')).toHaveLength(1)
    wrapper.unmount()
  })
})
