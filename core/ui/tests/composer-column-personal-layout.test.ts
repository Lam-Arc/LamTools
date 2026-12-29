// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { useComposerColumn } from '@/composables/useComposerColumn'

describe('composer column during personal floating-panel transitions', () => {
  it('does not read layout in the CSS-driven mode, and clears split ownership', async () => {
    let callback: FrameRequestCallback | undefined
    let sequence = 0
    vi.stubGlobal('requestAnimationFrame', (fn: FrameRequestCallback) => { callback = fn; return ++sequence })
    vi.stubGlobal('cancelAnimationFrame', () => { callback = undefined })
    const runFrame = async () => {
      await nextTick()
      await Promise.resolve()
      const fn = callback
      callback = undefined
      fn?.(0)
    }
    const split = ref(false)
    const generation = ref(0)
    const wrapper = mount(defineComponent({
      setup() {
        const shell = ref<HTMLElement | null>(null)
        useComposerColumn(shell)
        return () => h('div', { ref: shell, class: split.value ? 'workspace-shell--split' : 'workspace-shell--personal-layout' }, [
          h('div', { class: 'workspace-main' }),
          h('div', { class: 'floating-composer', key: generation.value }),
        ])
      },
    }))
    const main = wrapper.get('.workspace-main').element as HTMLElement
    const measure = vi.spyOn(main, 'getBoundingClientRect').mockReturnValue({ x: 0, y: 0, left: 0, top: 0, width: 800, height: 600, right: 800, bottom: 600, toJSON: () => ({}) })
    try {
      await runFrame()
      for (let i = 0; i < 25; i++) {
        (wrapper.element as HTMLElement).style.setProperty('--ws2-yield-right', `${i}px`)
        await runFrame()
      }
      expect(measure).not.toHaveBeenCalled()
      split.value = true
      await runFrame()
      const first = wrapper.get('.floating-composer').element as HTMLElement
      expect(first.style.left).toBe('388px')
      expect(measure).toHaveBeenCalledTimes(1)
      generation.value++
      await nextTick()
      window.dispatchEvent(new Event('resize'))
      await runFrame()
      const second = wrapper.get('.floating-composer').element as HTMLElement
      expect(second.style.left).toBe('388px')
      expect(first.style.left).toBe('')
      split.value = false
      await runFrame()
      expect(second.style.left).toBe('')
      expect(second.style.width).toBe('')
      expect(second.style.maxWidth).toBe('')
      expect(measure).toHaveBeenCalledTimes(2)
    } finally {
      wrapper.unmount()
      vi.unstubAllGlobals()
      measure.mockRestore()
    }
  })
})
