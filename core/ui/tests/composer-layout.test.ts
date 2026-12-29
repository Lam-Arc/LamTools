import { defineComponent, h, nextTick, ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import {
  calculateKeyboardInset,
  useComposerLayout,
} from '../src/composables/useComposerLayout'

describe('useComposerLayout', () => {
  it('calculates only the visual viewport area covered by the keyboard', () => {
    expect(calculateKeyboardInset(800, { height: 480, offsetTop: 0 })).toBe(320)
    expect(calculateKeyboardInset(800, { height: 840, offsetTop: 0 })).toBe(0)
    expect(calculateKeyboardInset(800, { height: 480, offsetTop: 24 })).toBe(296)
    expect(calculateKeyboardInset(800, { height: 700, offsetTop: 0 })).toBe(100)
    expect(calculateKeyboardInset(800, { height: 480, offsetTop: 0, scale: 1.2 })).toBe(320)
    // With Android adjustResize the layout viewport is already reduced, so no
    // second keyboard inset is added.
    expect(calculateKeyboardInset(480, { height: 480, offsetTop: 0 })).toBe(0)
    expect(calculateKeyboardInset(800, null)).toBe(0)
  })

  it('updates on visual viewport changes and clears the inset when the keyboard closes', async () => {
    const listeners = new Map<string, Set<() => void>>()
    const visualViewport = {
      height: 800,
      offsetTop: 0,
      addEventListener(type: string, listener: () => void) {
        const current = listeners.get(type) ?? new Set<() => void>()
        current.add(listener)
        listeners.set(type, current)
      },
      removeEventListener(type: string, listener: () => void) {
        listeners.get(type)?.delete(listener)
      },
    }
    const originalViewport = Object.getOwnPropertyDescriptor(window, 'visualViewport')
    const originalInnerHeight = Object.getOwnPropertyDescriptor(window, 'innerHeight')
    Object.defineProperty(window, 'visualViewport', {
      configurable: true,
      value: visualViewport,
    })
    Object.defineProperty(window, 'innerHeight', {
      configurable: true,
      value: 800,
    })

    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        const emptySession = ref(false)
        const viewportOpen = ref(false)
        const sessionKey = ref<string | null>('session-a')
        const sessionReady = ref(true)
        const layout = useComposerLayout({
          root,
          emptySession,
          viewportOpen,
          sessionKey,
          sessionReady,
        })
        return { root, sessionKey, layout }
      },
      render() {
        return h('div', { ref: 'root' }, [
          h('div', { class: 'floating-composer' }, [h('textarea')]),
        ])
      },
    })

    const wrapper = mount(Harness, { attachTo: document.body })
    const input = wrapper.get('textarea').element as HTMLTextAreaElement
    input.focus()

    visualViewport.height = 480
    listeners.get('resize')?.forEach((listener) => listener())
    await nextTick()
    expect(wrapper.vm.layout.state.value.keyboardInset).toBe(320)

    visualViewport.height = 800
    listeners.get('scroll')?.forEach((listener) => listener())
    await nextTick()
    expect(wrapper.vm.layout.state.value.keyboardInset).toBe(0)

    visualViewport.height = 480
    listeners.get('resize')?.forEach((listener) => listener())
    await nextTick()
    expect(wrapper.vm.layout.state.value.keyboardInset).toBe(320)
    wrapper.vm.sessionKey = 'session-b'
    await nextTick()
    expect(wrapper.vm.layout.state.value.keyboardInset).toBe(0)

    wrapper.unmount()
    if (originalViewport) Object.defineProperty(window, 'visualViewport', originalViewport)
    else Reflect.deleteProperty(window, 'visualViewport')
    if (originalInnerHeight) Object.defineProperty(window, 'innerHeight', originalInnerHeight)
  })

  it('keeps the mobile native host on the resize path', () => {
    const manifest = readFileSync(
      resolve(process.cwd(), '../mobile/android/app/src/main/AndroidManifest.xml'),
      'utf8',
    )
    expect(manifest).toContain('android:windowSoftInputMode="adjustResize"')
  })

  it('keeps working-state placement after keyboard and viewport changes', async () => {
    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        const emptySession = ref(true)
        const viewportOpen = ref(false)
        const sessionKey = ref<string | null>('session-a')
        const sessionReady = ref(true)
        const layout = useComposerLayout({
          root,
          emptySession,
          viewportOpen,
          sessionKey,
          sessionReady,
        })
        return { root, emptySession, viewportOpen, sessionKey, sessionReady, layout }
      },
      render() {
        return h('div', { ref: 'root' }, [h('div', { class: 'floating-composer' })])
      },
    })

    const wrapper = mount(Harness)
    expect(wrapper.vm.layout.placement.value).toBe('center')

    wrapper.vm.layout.enterBottom()
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('bottom')

    wrapper.vm.viewportOpen = true
    await nextTick()
    wrapper.vm.viewportOpen = false
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('bottom')

    wrapper.vm.emptySession = false
    await nextTick()
    wrapper.vm.emptySession = true
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('bottom')
    expect(wrapper.vm.layout.state.value.hasEnteredWorkMode).toBe(true)
    expect(wrapper.vm.layout.style.value['--composer-bottom-offset']).toBe(
      'calc(max(var(--keyboard-inset), var(--native-keyboard-inset, 0px), var(--safe-area-bottom)) + var(--shell-bottom-inset, 6px))',
    )

    wrapper.vm.sessionReady = false
    wrapper.vm.sessionKey = 'session-b'
    await nextTick()
    wrapper.vm.sessionReady = true
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('center')

    wrapper.vm.sessionReady = false
    wrapper.vm.sessionKey = 'session-a'
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('bottom')
    wrapper.vm.sessionReady = true
    await nextTick()
    expect(wrapper.vm.layout.placement.value).toBe('bottom')

    wrapper.unmount()
  })

  it('re-measures the composer when a start page adds it after mount', async () => {
    const heightSpy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        return {
          height: this.classList.contains('floating-composer') ? 88 : 0,
          width: 0,
          top: 0,
          right: 0,
          bottom: 0,
          left: 0,
          x: 0,
          y: 0,
          toJSON: () => ({}),
        } as DOMRect
      })

    const showComposer = ref(false)
    const Harness = defineComponent({
      setup() {
        const root = ref<HTMLElement | null>(null)
        const emptySession = ref(true)
        const viewportOpen = ref(false)
        const sessionKey = ref<string | null>('session-a')
        const sessionReady = ref(true)
        const layout = useComposerLayout({
          root,
          emptySession,
          viewportOpen,
          sessionKey,
          sessionReady,
        })
        return { root, showComposer, layout }
      },
      render() {
        return h('div', { ref: 'root' }, [
          showComposer.value ? h('div', { class: 'floating-composer' }) : null,
        ])
      },
    })

    const wrapper = mount(Harness)
    await nextTick()
    expect(wrapper.vm.layout.state.value.composerHeight).toBe(0)

    wrapper.vm.showComposer = true
    await nextTick()
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(wrapper.vm.layout.state.value.composerHeight).toBe(88)

    heightSpy.mockRestore()
    wrapper.unmount()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })
})

describe('mobile composer corner geometry', () => {
  it('keeps a fixed isotropic corner for the compact pill, expanded editor and tall decision card', () => {
    const css = readFileSync(resolve('src/styles/composer-mobile.css'), 'utf8')
    const block = (selector: string) => css.split(selector + ' {')[1]?.split('}')[0] || ''
    const prefix = '.workspace-shell--mobile-chat-detail '
    expect(block(prefix + '.composer-bar--floating.composer-bar--mobile-adaptive')).toContain('border-radius: 26px;')
    expect(block(prefix + '.composer-bar--floating.composer-bar--mobile-adaptive')).toContain('superellipse(1.4)')
    expect(block(prefix + '.composer-bar--mobile-adaptive.composer-bar--mobile-expanded')).toContain('border-radius: 24px;')
    const takeover = block(prefix + '.composer-bar--mobile-adaptive:has(> [data-pending-decision-panel])')
    expect(takeover).toContain('border-radius: 26px;')
    expect(takeover).toContain('superellipse(2)')
    expect(css).not.toMatch(/border-radius:\s*\d+px\s*\/\s*\d+%/)
  })
})

describe('mobile approval overflow geometry', () => {
  it('bounds the takeover independently of its contents and reserves the keyboard and editor', () => {
    const css = readFileSync(resolve('src/styles/composer-mobile.css'), 'utf8')
    const panel = css.split('.composer-bar--mobile-adaptive > [data-pending-decision-panel] {')[1]?.split('}')[0] || ''
    expect(panel).toContain('100dvh - var(--composer-bottom-offset, 0px) - var(--composer-rest-bottom, 16px)')
    expect(panel).toContain('overflow-y: auto')
    expect(panel).toContain('overscroll-behavior-y: contain')
    expect(css).toContain('.pending-decision__details[open]')
  })
})
describe('mobile editor visible viewport', () => {
  it('preserves the normal editor cap while reducing it for the keyboard, including CodeMirror inline styles', () => {
    const css = readFileSync(resolve('src/styles/composer-mobile.css'), 'utf8')
    expect(css).toContain('--mobile-composer-editor-space: max(44px, calc(100dvh - var(--composer-bottom-offset, 0px) - var(--composer-rest-bottom, 16px) - 116px))')
    expect(css).toContain('max-height: min(190px, var(--mobile-composer-editor-space))')
    expect(css).toContain('max-height: min(var(--composer-editor-max-height, calc(8 * 1.6em + 16px)), var(--mobile-composer-editor-space)) !important')
  })
})