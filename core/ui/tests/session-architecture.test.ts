import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import SessionSidebar from '../src/components/SessionSidebar.vue'
import MobileChatList from '../src/components/MobileChatList.vue'
import { canChooseSessionMode, isProtagonistProject, isProtagonistSession } from '../src/projects/sessionArchitecture'
describe('1+N fixed protagonist entry', () => {
  const protagonist = { id: 'sunday:protagonist:abc', title: 'Sunday', status: 'idle' }
  it('recognizes identity, not human-visible name', () => {
    expect(isProtagonistProject('sunday:home:abc')).toBe(true)
    expect(isProtagonistSession(protagonist.id)).toBe(true)
    expect(isProtagonistSession('Sunday')).toBe(false)
    expect(canChooseSessionMode(protagonist.id)).toBe(false)
    expect(canChooseSessionMode('ordinary-session')).toBe(true)
  })
  it('opens the fixed desktop home even without normal projects', async () => {
    const wrapper = mount(SessionSidebar, { props: { projectGroups: [], protagonist }, global: { stubs: { SundayLogo: true } } })
    await wrapper.get('[data-sunday-protagonist]').trigger('click')
    expect(wrapper.emitted('select-session')).toEqual([[protagonist.id]])
    wrapper.unmount()
  })
  it('opens the same fixed home on mobile without an ordinary project', async () => {
    const wrapper = mount(MobileChatList, { props: { groups: [], protagonist, activeSessionId: protagonist.id }, global: { stubs: { SundayLogo: true } } })
    expect(wrapper.get('[data-sunday-protagonist]').attributes('aria-current')).toBe('page')
    await wrapper.get('[data-sunday-protagonist]').trigger('click')
    expect(wrapper.emitted('open')).toEqual([[protagonist.id]])
    wrapper.unmount()
  })
})
