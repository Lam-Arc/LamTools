import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import SundayProtagonistEntry from '../src/components/SundayProtagonistEntry.vue'
import QuickAnswerCard from '../src/pet/ui/QuickAnswerCard.vue'
import MessageView from '../src/components/MessageView.vue'
import { createFakeTransport } from './fake-transport'
import { ASSISTANT_DISPLAY_DEFAULTS, setAssistantDisplayPreferences } from '../src/composables/useAssistantDisplayPreferences'
import type { CoreMessage } from '../src/types'

afterEach(() => setAssistantDisplayPreferences(ASSISTANT_DISPLAY_DEFAULTS))
describe('LB25 restrained identity', () => {
  it('uses a textual fixed entry, still reports state and opens the same session', async () => {
    const entry = mount(SundayProtagonistEntry, { props: { session: { id: 'sunday:protagonist:abc', status: 'running' }, active: true } })
    expect(entry.text()).toContain('Sunday')
    expect(entry.get('button').attributes('aria-current')).toBe('page')
    expect(entry.find('img').exists()).toBe(false)
    expect(entry.find('.sunday-logo').exists()).toBe(false)
    expect(entry.find('svg').exists()).toBe(true)
    await entry.get('button').trigger('click')
    expect(entry.emitted('open')).toHaveLength(1)
    entry.unmount()
  })
  it('omits the generated avatar only for personal assistant; respects a selected avatar', async () => {
    const msg: CoreMessage = { id: 'answer:1', role: 'assistant', content: 'Done', timestamp: '', parts: [
      { id: 'text', partType: 'model_text', status: 'completed', label: 'Answer', content: 'Done' },
    ] }
    setAssistantDisplayPreferences({ bubblesEnabled: true })
    const view = mount(MessageView, { props: { msg, transport: createFakeTransport(), personalAssistant: true } })
    expect(view.find('.assistant-avatar').exists()).toBe(false)
    await view.setProps({ assistantLabel: 'DeepSeek' })
    expect(view.get('.assistant-label').text()).toBe('Sunday')
    expect(view.get('.assistant-label').attributes('title')).toBe('DeepSeek')
    expect(view.find('.assistant-bubble').exists()).toBe(true)
    await view.setProps({ personalAssistant: false })
    expect(view.find('.assistant-avatar__initial').exists()).toBe(true)
    expect(view.get('.assistant-label').text()).toBe('DeepSeek')
    await view.setProps({ personalAssistant: true })
    setAssistantDisplayPreferences({ avatar: 'https://example.test/avatar.png' })
    await view.vm.$nextTick()
    expect(view.find('.assistant-avatar img').exists()).toBe(true)
    view.unmount()
  })
  it('summarizes ordinary live work on 1, leaves N detailed, and never hides decisions or failures', async () => {
    const ordinary: CoreMessage = { id: 'assistant:turn', role: 'assistant', content: '', timestamp: '', metadata: { live: true }, parts: [
      { id: 'read', partType: 'tool_call', status: 'running', label: 'Read', toolName: 'read_file', content: '' },
    ] }
    const view = mount(MessageView, { props: { msg: ordinary, transport: createFakeTransport(), personalAssistant: true, turnStatus: 'running' } })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('false')
    expect(view.find('.process-stream').exists()).toBe(false)
    expect(view.get('.process-summary-mark').attributes('data-sunday-state')).toBe('loading')
    expect(view.findAll('.process-summary-mark')).toHaveLength(1)
    expect(view.find('.process-summary-chevron').exists()).toBe(true)
    expect(view.find('.stream-spinner').exists()).toBe(false)
    await view.setProps({ processExpandedIds: new Set([ordinary.id]) })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('true')
    expect(view.find('.process-stream').exists()).toBe(true)
    await view.setProps({ personalAssistant: false, processExpandedIds: new Set() })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('true')
    await view.setProps({ personalAssistant: true, turnStatus: 'paused' })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('true')
    await view.setProps({ turnStatus: 'running', msg: { ...ordinary, parts: [{ ...ordinary.parts![0], status: 'error' }] } })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('true')
    await view.setProps({ msg: { ...ordinary, parts: [{ id: 'approval', partType: 'decision', status: 'pending', label: 'Approval', content: 'Confirm' }] } })
    expect(view.get('.process-summary').attributes('aria-expanded')).toBe('true')
    // Personal Assistant renders the pending approval once from the canonical pool; N still renders its own process card.
    expect(view.find('.decision-card').exists()).toBe(false)
    await view.setProps({ personalAssistant: false })
    expect(view.find('.decision-card').exists()).toBe(true)
    view.unmount()
  })
  it('shows waiting, streaming and completion without redundant branding and supports closing', async () => {
    const card = mount(QuickAnswerCard, { props: { state: { visible: true, busy: true, text: '', error: '' } } })
    expect(card.find('.quick-card__pending').exists()).toBe(true)
    expect(card.find('img').exists()).toBe(false)
    await card.setProps({ state: { visible: true, busy: true, text: 'First token', error: '' } })
    expect(card.get('.quick-card__body').text()).toContain('First token')
    expect(card.get('.quick-card__hint').attributes('data-streaming')).toBe('true')
    expect(card.find('.quick-card__live-dot').exists()).toBe(true)
    await card.setProps({ state: { visible: true, busy: false, text: 'First token, final answer', error: '' } })
    expect(card.find('.quick-card__live-dot').exists()).toBe(false)
    await card.get('.quick-card__primary').trigger('click')
    expect(card.emitted('close')).toHaveLength(1)
    card.unmount()
  })
})
