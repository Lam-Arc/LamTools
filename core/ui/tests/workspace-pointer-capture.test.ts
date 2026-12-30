import { mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import CoreWorkspace from '@/components/CoreWorkspace.vue'
import { useWorkspace } from '@/workspace/useWorkspace'

function controller() {
  const c = useWorkspace(ref('pointer-capture-loss'), undefined, undefined, { persist: false })
  c.setBounds({ x: 0, y: 0, width: 1200, height: 760 })
  return c
}

function fire(element: Element, type: string, x: number, y: number) {
  element.dispatchEvent(new PointerEvent(type, {
    bubbles: true, cancelable: true, clientX: x, clientY: y, button: 0, pointerId: 1,
  }))
}

function terminate(target: Element, type: string, x: number, y: number) {
  if (type === 'lostpointercapture') fire(target, type, x, y)
  else if (type === 'blur') window.dispatchEvent(new Event('blur'))
  else window.dispatchEvent(new PointerEvent(type, { bubbles: true, button: 0, pointerId: 1 }))
}

describe.each(['lostpointercapture', 'pointerup', 'blur'])('workspace gesture termination: %s', terminal => {
  it.each([['.ws2-float__head', false], ['[data-ws2-float-grip="se"]', true]] as const)(
    'finishes a float gesture on %s', async (selector, resize) => {
      const c = controller()
      const tab = c.add('browser', 'https://example.test', 'Example', 'main')!
      c.setSurfaceMode(tab.id, 'float')
      const wrapper = mount(CoreWorkspace, { props: { controller: c, workRoot: '' } })
      try {
        const target = wrapper.get(selector).element
        const before = { ...c.floats.value[0].rect }
        fire(target, 'pointerdown', 500, 400)
        fire(target, 'pointermove', 450, 410)
        expect(c.interactionPhase.value).toBe('floating')
        terminate(target, terminal, 450, 410)
        await nextTick()
        expect(c.interactionPhase.value).toBe('idle')
        expect(wrapper.get('[data-ws2-float="' + tab.id + '"]').classes()).not.toContain('is-dragging')
        const final = { ...c.floats.value[0].rect }
        expect(resize ? final.width : final.x).not.toBe(resize ? before.width : before.x)
        fire(target, 'pointermove', 200, 200)
        fire(target, 'pointerup', 200, 200)
        await nextTick()
        expect(c.floats.value[0].rect).toEqual(final)
      } finally { wrapper.unmount() }
    },
  )

  it('ends divider resize and ignores later movement', async () => {
    const c = controller()
    c.split('main', 'right')
    const wrapper = mount(CoreWorkspace, { props: { controller: c, workRoot: '' } })
    try {
      const target = wrapper.get('[data-ws2-divider]').element
      fire(target, 'pointerdown', 600, 300)
      fire(target, 'pointermove', 500, 300)
      expect(c.interactionPhase.value).toBe('resizingDivider')
      terminate(target, terminal, 500, 300)
      await nextTick()
      expect(c.interactionPhase.value).toBe('idle')
      const final = c.geometry.value.areas.main.rect.width
      fire(target, 'pointermove', 100, 300)
      fire(target, 'pointerup', 100, 300)
      await nextTick()
      expect(c.geometry.value.areas.main.rect.width).toBe(final)
    } finally { wrapper.unmount() }
  })
})
