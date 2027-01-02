import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'

import { selectPendingCoreDecisions } from '../src/appServer/pendingDecisions'
import MessageView from '../src/components/MessageView.vue'
import ChatThread from '../src/components/ChatThread.vue'
import { flushPromises } from '@vue/test-utils'
import { resetAnsweredGroups } from '../src/helpers/questionGroupAnswered'
import type { CoreMessage, MessagePart } from '../src/types'
import { createFakeTransport } from './fake-transport'

// user:“优化现有的，但是不加新功能”+(提问组重构取消了前后端五分钟自动跳过，保留手动提交和审批边界)。
const OLD_WINDOW = 5 * 60_000

function decision(id: string, toolName = 'run_command'): MessagePart {
  return {
    id, partType: 'decision', status: 'pending', toolName,
    metadata: { waitingRequest: { request_id: id, kind: toolName === 'question' ? 'question' : 'approval' } },
  }
}

function member(id: string, part: MessagePart): MessagePart {
  return {
    id, partType: 'agent_summary', status: 'running', toolName: 'sub_agent',
    metadata: { agent_name: id, sub_session_id: id, subLineParts: [part] },
  }
}

function group(id = 'part', groupId = 'g1'): MessagePart {
  return {
    id, partType: 'questionGroup', status: 'pending',
    metadata: {
      question_group_id: groupId,
      questions: [{ id: 'q1', title: '继续吗？', type: 'single', required: true, options: [{ label: '继续' }] }],
    },
  }
}

function message(parts: MessagePart[]): CoreMessage {
  return { id: 'm1', role: 'assistant', content: '', timestamp: '2026-01-01T00:00:00Z', parts }
}

function render(parts: MessagePart[], personalSubmit?: (payload: unknown) => Promise<void>) {
  const transport = createFakeTransport()
  const send = vi.spyOn(transport, 'send')
  const wrapper = mount(MessageView, {
    props: { msg: message(parts), transport, turnStatus: 'paused', personalAssistant: !!personalSubmit, submitQuestion: personalSubmit },
    global: {
      stubs: { teleport: true },
    },
  })
  onTestFinished(() => wrapper.unmount())
  function expectNoAction() {
    expect(wrapper.emitted('question-skip')).toBeUndefined()
    expect(wrapper.emitted('question-submit')).toBeUndefined()
    expect(wrapper.emitted('decision-select')).toBeUndefined()
    expect(send).not.toHaveBeenCalled()
  }
  return { wrapper, expectNoAction }
}

beforeEach(() => {
  vi.useFakeTimers()
  resetAnsweredGroups()
})

afterEach(() => {
  vi.useRealTimers()
  resetAnsweredGroups()
})

describe('questions stay pending until the user acts', () => {
  it.each([
    { label: 'approval', item: decision('r1'), question: false },
    { label: 'legacy question', item: decision('r1', 'question'), question: true },
    { label: 'member question', item: member('child', decision('r1', 'question')), question: true },
    { label: 'nested approval', item: member('child', member('nested', decision('r1'))), question: false },
  ])('leaves a $label alone across old timeout windows', async ({ item, question }) => {
    const { wrapper, expectNoAction } = render([item])
    await vi.advanceTimersByTimeAsync(OLD_WINDOW * 3)
    expectNoAction()
    const pending = selectPendingCoreDecisions([wrapper.props('msg')])
    expect(pending).toMatchObject([{ requestId: 'r1', isQuestion: question, status: 'pending' }])
  })

  it('never submits a chosen answer or an adjacent approval on the timer boundary', async () => {
    const { wrapper, expectNoAction } = render([decision('approval'), group()])
    await wrapper.get('.question-group__choice').trigger('click')
    for (const delay of [OLD_WINDOW - 1, 1, 2 * OLD_WINDOW]) {
      await vi.advanceTimersByTimeAsync(delay)
      expectNoAction()
      expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('pending')
      expect(wrapper.get('.question-group__choice').attributes('aria-pressed')).toBe('true')
    }
    await wrapper.get('[data-question-submit]').trigger('click')
    await vi.advanceTimersByTimeAsync(OLD_WINDOW * 2)
    expect(wrapper.emitted('question-submit')).toEqual([
      [{ partId: 'part', groupId: 'g1', answers: { q1: '继续' }, text: 'Q1 继续吗？：继续' }],
    ])
    expect(wrapper.emitted('decision-select')).toBeUndefined()
    expect(wrapper.emitted('question-skip')).toBeUndefined()
    expect(selectPendingCoreDecisions([wrapper.props('msg')])).toMatchObject([{ requestId: 'approval' }])
  })

  it('skips only when clicked, even if the same unanswered group is projected twice', async () => {
    const { wrapper, expectNoAction } = render([group()])
    await vi.advanceTimersByTimeAsync(OLD_WINDOW)
    await wrapper.setProps({ msg: message([group(), group('duplicate')]) })
    await vi.advanceTimersByTimeAsync(OLD_WINDOW)
    expectNoAction()
    expect(wrapper.findAll('[data-question-skip]')).toHaveLength(1)
    await wrapper.get('[data-question-skip]').trigger('click')
    await vi.advanceTimersByTimeAsync(OLD_WINDOW)
    expect(wrapper.emitted('question-skip')).toEqual([[{ partId: 'part', groupId: 'g1' }]])
    expect(wrapper.emitted('question-submit')).toBeUndefined()
  })

  it('keeps the first position and closed state across the answer without merging unrelated cards', async () => {
    const answer: MessagePart = { id: 'answer', partType: 'model_text', status: 'completed', content: '正文' }
    const closed = group('closed')
    closed.metadata = { ...closed.metadata, closed_reason: 'user_message' }
    const { wrapper, expectNoAction } = render([])
    await wrapper.setProps({
      msg: {
        ...message([group(), answer, closed, group('other', 'g2'), group('g1', ''), group('legacy', '')]),
        answerPart: answer, answerText: answer.content, content: '正文',
      },
    })
    const order = wrapper.findAll('.assistant-answer, [data-question-group]')
      .map(node => node.attributes('data-state') || 'answer')
    expect(order).toEqual(['answered', 'answer', 'pending', 'pending', 'pending'])
    expectNoAction()
  })

  it('leaves a failed personal answer available for manual retry, without a timed resend', async () => {
    const submit = vi.fn().mockRejectedValueOnce(new Error('连接中断')).mockResolvedValue(undefined)
    const { wrapper, expectNoAction } = render([group()], submit)
    await wrapper.get('.question-group__choice').trigger('click')
    await wrapper.get('[data-question-submit]').trigger('click')
    await vi.advanceTimersByTimeAsync(OLD_WINDOW * 2)
    expect(wrapper.get('.question-group__submit-error').text()).toBe('连接中断')
    expect(submit).toHaveBeenCalledTimes(1)
    await wrapper.get('[data-question-submit]').trigger('click')
    await vi.advanceTimersByTimeAsync(OLD_WINDOW)
    expect(submit).toHaveBeenCalledTimes(2)
    expect(submit.mock.calls[1]).toEqual(submit.mock.calls[0])
    expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('answered')
    expectNoAction()
  })
})

describe('question receipts are acknowledged by the owning conversation', () => {
  it.each([false, true])('waits for a successful backend answer (personal=%s)', async personal => {
    let reject!: (reason: Error) => void
    const deferred = new Promise<void>((_, fail) => { reject = fail })
    const submit = vi.fn().mockReturnValueOnce(deferred).mockResolvedValue(undefined)
    const props = { messages: [message([group()])], transport: createFakeTransport(), personalAssistant: personal, submitQuestion: submit }
    const wrapper = mount(ChatThread, { props, global: { stubs: { teleport: true } } })
    onTestFinished(() => wrapper.unmount())
    await wrapper.get('.question-group__choice').trigger('click')
    await wrapper.get('[data-question-submit]').trigger('click')
    expect(submit).toHaveBeenCalledTimes(1)
    expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('pending')
    expect(wrapper.get('[data-question-submit]').attributes('disabled')).toBeDefined()
    reject(new Error('连接中断'))
    await flushPromises()
    expect(wrapper.get('.question-group__submit-error').text()).toBe('连接中断')
    await vi.advanceTimersByTimeAsync(OLD_WINDOW * 2)
    expect(submit).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.question-group__choice').attributes('aria-pressed')).toBe('true')
    const reopened = mount(ChatThread, { props, global: { stubs: { teleport: true } } })
    onTestFinished(() => reopened.unmount())
    expect(reopened.get('[data-question-group]').attributes('data-state')).toBe('pending')
    await wrapper.get('[data-question-submit]').trigger('click')
    await flushPromises()
    expect(submit.mock.calls[1]).toEqual(submit.mock.calls[0])
    expect(submit.mock.calls[0][0]).toEqual({ partId: 'part', groupId: 'g1', answers: { q1: '继续' }, text: 'Q1 继续吗？：继续' })
    expect(wrapper.get('[data-question-group]').attributes('data-state')).toBe('answered')
    expect(wrapper.emitted('question-submit')).toBeUndefined()
  })
})
