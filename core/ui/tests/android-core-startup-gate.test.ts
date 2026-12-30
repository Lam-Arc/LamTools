import { mount, flushPromises } from '@vue/test-utils'
import { describe, it, expect, vi } from 'vitest'
import { gateAndroidCoreTransport } from '@/core-app/androidCoreStartup'
import MobileChatList from '@/components/MobileChatList.vue'
describe('Android Core startup', () => {
  it('does not forward failed startup requests or their forks', async () => {
    const request = vi.fn(async () => 'never')
    const base = { request, fork: () => ({ request }) }
    const coreError = new Error('ARM64 Core unavailable')
    const ready = Promise.reject(coreError)
    const gated = gateAndroidCoreTransport(base, ready)
    await expect(gated.request()).rejects.toBe(coreError)
    await expect(gated.fork().request()).rejects.toBe(coreError)
    expect(request).not.toHaveBeenCalled()
  })
  it('releases waiting requests only after the actual readiness reply', async () => {
    let resolve!: () => void
    const ready = new Promise<void>(r => { resolve = r })
    const request = vi.fn(async () => 'ok')
    const gated = gateAndroidCoreTransport({request}, ready)
    const result = gated.request()
    await flushPromises()
    expect(request).not.toHaveBeenCalled()
    resolve()
    await expect(result).resolves.toBe('ok')
    expect(request).toHaveBeenCalledTimes(1)
  })
  it('shows waiting, actionable failure, and true empty separately; switching is available', async () => {
    const w = mount(MobileChatList,{props:{groups:[], startupPending:true}})
    expect(w.get('[data-mobile-chat-startup]').attributes('role')).toBe('status')
    expect(w.find('[data-mobile-chat-create-project]').exists()).toBe(false)
    expect(w.find('[data-mobile-chat-retry]').exists()).toBe(false)
    await w.get('[data-mobile-chat-environment]').trigger('click')
    expect(w.emitted('pick-environment')).toHaveLength(1)
    await w.setProps({startupError:'ARM64 Core unavailable'})
    expect(w.get('[data-mobile-chat-startup]').attributes('role')).toBe('alert')
    expect(w.get('[data-mobile-chat-startup]').text()).toContain('ARM64 Core unavailable')
    expect(w.get('[data-mobile-chat-startup]').find('.error-feedback-trigger').exists()).toBe(true)
    await w.get('[data-mobile-chat-retry]').trigger('click')
    expect(w.emitted('retry-startup')).toHaveLength(1)
    await w.setProps({startupPending:false, startupError:undefined})
    expect(w.find('[data-mobile-chat-startup]').exists()).toBe(false)
    expect(w.find('[data-mobile-chat-create-project]').exists()).toBe(true)
    w.unmount()
  })
})
