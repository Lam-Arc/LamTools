import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'
import ts from 'typescript'
import { describe, expect, it, vi } from 'vitest'
import CoreWorkspace from '../src/components/CoreWorkspace.vue'
import { useWorkspace } from '../src/workspace/useWorkspace'
import type { OpenContextMenuOptions } from '../src/components/context-menu/types'

const appSource = readFileSync(resolve(process.cwd(), 'src/app/LamToolsApp.vue'), 'utf8')

// user:“优化现有的，但是不加新功能”+(顶栏菜单使用完整的按钮边界，空间不足时仍能正确定位)。
function mobileMenu(isPersonal: boolean, trigger: HTMLElement | null): OpenContextMenuOptions | undefined {
  const start = appSource.indexOf('function openMobileChatMenu(')
  const end = appSource.indexOf('\nfunction deleteMobileSession(', start)
  if (start < 0 || end < 0) throw new Error('Missing mobile menu handler')
  const script = ts.transpile(appSource.slice(start, end), { target: ts.ScriptTarget.ES2022 })
  let options: OpenContextMenuOptions | undefined
  const open = new Function('activeSessionId', 'isProtagonistSession', 'openContextMenu', 't', 'mobileComposerOptionsOpen', 'exportSession', 'mobileSessionSettingsOpen', 'deleteMobileSession', `${script}; return openMobileChatMenu;`)
  const handler: (event: Event) => void = open(
    { value: 'session' }, () => isPersonal, (value: OpenContextMenuOptions) => { options = value },
    (value: string) => value, { value: false }, vi.fn(), { value: false }, vi.fn(),
  )
  if (!trigger) handler(new MouseEvent('click'))
  else {
    trigger.addEventListener('click', handler, { once: true })
    trigger.click()
  }
  return options
}

describe('shared app workspace contracts', () => {
  it.each([true, false])('anchors the chat menu to the complete button rect (personal=%s)', (personal) => {
    const trigger = document.createElement('button')
    vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue({ left: 20, right: 60, top: 70, bottom: 100 } as DOMRect)
    expect(mobileMenu(personal, trigger)?.anchor).toEqual({ type: 'rect', left: 20, right: 60, top: 70, bottom: 100 })
    expect(mobileMenu(personal, null)?.anchor).toBeUndefined()
  })

  it('keeps the pin preview aligned with the proposed workspace bounds', async () => {
    const controller = useWorkspace(ref('contract.pin-preview'), undefined, undefined, { persist: false })
    controller.setBounds({ x: 0, y: 0, width: 1200, height: 800 })
    controller.openFloat('browser', 'https://example.com', 'Float')
    const wrapper = mount(CoreWorkspace, { props: { controller, workRoot: '' } })
    try {
      await wrapper.get('[data-ws2-float-pin]').trigger('pointerenter')
      const rect = controller.pinPreview.value?.rect
      expect(rect).toBeTruthy()
      const preview = wrapper.get('[data-ws2-pin-preview]').element as HTMLElement
      expect(preview.style.left).toBe(`${rect!.x}px`)
      expect(preview.style.top).toBe(`${rect!.y}px`)
      expect(preview.style.width).toBe(`${rect!.width}px`)
      expect(preview.style.height).toBe(`${rect!.height}px`)
      await wrapper.get('[data-ws2-float-pin]').trigger('pointerleave')
      expect(wrapper.find('[data-ws2-pin-preview]').exists()).toBe(false)
    } finally { wrapper.unmount() }
  })
})
