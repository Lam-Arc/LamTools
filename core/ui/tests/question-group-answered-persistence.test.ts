import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

import CoreQuestionGroup from '@/components/CoreQuestionGroup.vue'
import { rememberAnsweredGroup, resetAnsweredGroups } from '@/helpers/questionGroupAnswered.ts'
import type { MessagePart } from '@/types.ts'

const QUESTION = {
  id: 'q1',
  title: '要不要继续？',
  description: '',
  type: 'single',
  required: true,
  options: [{ label: '继续', description: '' }, { label: '停止', description: '' }],
  placeholder: '',
}

function partWith(id: string): MessagePart {
  return {
    id,
    partType: 'questionGroup',
    status: 'waiting',
    content: '',
    metadata: { question_group_id: 'group-persist', questions: [QUESTION] },
  } as unknown as MessagePart
}

function choice(wrapper: ReturnType<typeof mount>, label: string) {
  return wrapper.findAll('.question-group__choice').find(node => node.text().includes(label))!
}

beforeEach(resetAnsweredGroups)
afterEach(() => {
  resetAnsweredGroups()
  vi.useRealTimers()
})

/**
 * user:“我这一张卡明明回答了，我看见它折叠了，随后又出现在我的回答下方，且变成了未回答，
 * 但是根据模型的回复它确实收到了我的回答”+(已回答此前只存在组件本地态：卡片一旦因位置
 * 换算或重复投影被重新挂载，就退回未回答。同一问组重新挂上来必须仍然是「已回答」。)
 */
describe('CoreQuestionGroup answered persistence', () => {
  // user:“优化现有的，但是不加新功能”+(历史卡片以该组已落库的答案为准，展开和取消不能丢失答案)。
  function history(answers: Record<string, string>, closed = 'user_message'): MessagePart {
    return {
      id: 'history', partType: 'questionGroup', status: 'completed',
      metadata: {
        question_group_id: 'history', closed_reason: closed,
        questions: [
          { ...QUESTION, answer: answers.q1 },
          { id: 'q2', title: '选择材料', type: 'multiple', options: ['甲', '乙', '丙'], answer: answers.q2 },
          { id: 'q3', title: '补充', type: 'text', required: false, answer: answers.q3 },
        ],
      },
    }
  }

  it('restores single, multiple and free-text answers on a fresh client, including after cancelling edits', async () => {
    const part = history({ q1: '继续', q2: '甲、丙', q3: '第一行\n下一行' })
    const wrapper = mount(CoreQuestionGroup, { props: { part } })
    expect(wrapper.get('[data-question-open]').text()).toContain('已回答 3 个问题')
    for (let pass = 0; pass < 2; pass++) {
      await wrapper.get('[data-question-open]').trigger('click')
      expect(wrapper.findAll('[aria-pressed="true"]').map(node => node.text())).toEqual(['继续', '甲', '丙'])
      const note = wrapper.get<HTMLTextAreaElement>('textarea[aria-label="补充"]')
      expect(note.element.value).toBe('第一行\n下一行')
      expect(wrapper.get('[data-question-submit]').attributes('disabled')).toBeUndefined()
      await choice(wrapper, '停止').trigger('click')
      await note.setValue('未保存')
      await wrapper.get('[data-question-cancel]').trigger('click')
    }
    expect(wrapper.emitted('submit')).toBeUndefined()
    wrapper.unmount()
  })

  it.each(['skipped', 'user_message'])('does not invent answers from stale local data on %s', async reason => {
    rememberAnsweredGroup('history', { q1: '停止', q3: '旧答案' })
    const wrapper = mount(CoreQuestionGroup, { props: { part: history({}, reason) } })
    expect(wrapper.get('[data-question-open]').text()).toContain('已回答 0 个问题')
    await wrapper.get('[data-question-open]').trigger('click')
    expect(wrapper.findAll('[aria-pressed="true"]')).toHaveLength(0)
    expect(wrapper.findAll<HTMLTextAreaElement>('textarea').every(node => !node.element.value)).toBe(true)
    expect(wrapper.get('[data-question-submit]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('accepts a later reply after a skip without losing the draft on repeat projection', async () => {
    const wrapper = mount(CoreQuestionGroup, { props: { part: history({}, 'skipped') } })
    await wrapper.setProps({ part: history({ q1: '继续' }, 'skipped') })
    expect(wrapper.get('[data-question-open]').text()).toContain('已回答 1 个问题')
    await wrapper.get('[data-question-open]').trigger('click')
    await choice(wrapper, '停止').trigger('click')
    await wrapper.setProps({ part: history({ q1: '继续' }, 'skipped') })
    expect(choice(wrapper, '停止').attributes('aria-pressed')).toBe('true')
    wrapper.unmount()
  })

  it('prefers a recorded answer over a stale cache and never resends it from the collapsed summary', async () => {
    rememberAnsweredGroup('history', { q1: '停止', q3: '旧答案' })
    const wrapper = mount(CoreQuestionGroup, { props: { part: history({ q1: '继续', q2: '甲' }) } })
    await wrapper.trigger('keydown', { key: 'Enter', ctrlKey: true })
    expect(wrapper.emitted('submit')).toBeUndefined()
    await wrapper.get('[data-question-open]').trigger('click')
    expect(choice(wrapper, '继续').attributes('aria-pressed')).toBe('true')
    expect(choice(wrapper, '停止').attributes('aria-pressed')).toBe('false')
    expect(wrapper.get<HTMLTextAreaElement>('textarea[aria-label="补充"]').element.value).toBe('')
    wrapper.unmount()
  })

  it('clears selected answers and old collapse timers when the component changes groups', async () => {
    vi.useFakeTimers()
    const wrapper = mount(CoreQuestionGroup, { props: { part: partWith('p1') } })
    await choice(wrapper, '继续').trigger('click')
    await wrapper.get('[data-question-submit]').trigger('click')
    await wrapper.setProps({ part: history({ q1: '停止' }) })
    await wrapper.get('[data-question-open]').trigger('click')
    await vi.advanceTimersByTimeAsync(1000)
    expect(choice(wrapper, '停止').attributes('aria-pressed')).toBe('true')
    expect(choice(wrapper, '继续').attributes('aria-pressed')).toBe('false')
    await wrapper.setProps({ part: partWith('p2') })
    await wrapper.get('[data-question-open]').trigger('click')
    expect(choice(wrapper, '继续').attributes('aria-pressed')).toBe('true')
    wrapper.unmount()
  })

  it('keeps a late personal submission from marking a new session answered', async () => {
    let finish!: () => void
    const pending = new Promise<void>(resolve => { finish = resolve })
    const wrapper = mount(CoreQuestionGroup, {
      props: { part: partWith('p1'), personal: true },
      global: { provide: { 'sunday-question-submit': () => pending } },
    })
    await choice(wrapper, '继续').trigger('click')
    await wrapper.get('[data-question-submit]').trigger('click')
    const other: MessagePart = { ...partWith('p2'), metadata: { question_group_id: 'new', questions: [QUESTION] } }
    await wrapper.setProps({ part: other })
    finish()
    await pending
    await wrapper.vm.$nextTick()
    expect(wrapper.attributes('data-state')).toBe('pending')
    expect(wrapper.findAll('[aria-pressed="true"]')).toHaveLength(0)
    expect(wrapper.get('[data-question-submit]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('stays answered when the same question group is mounted again', async () => {
    vi.useFakeTimers()
    const first = mount(CoreQuestionGroup, { props: { part: partWith('p1') } })
    await choice(first, '继续').trigger('click')
    await first.find('[data-question-submit]').trigger('click')
    expect(first.attributes('data-state')).toBe('answered')
    first.unmount()

    // 分片 id 变了（重新投影），问组 id 没变：仍然算已回答
    const second = mount(CoreQuestionGroup, { props: { part: partWith('p2') } })
    await second.vm.$nextTick()
    expect(second.attributes('data-state')).toBe('answered')
    await vi.advanceTimersByTimeAsync(900)
    expect(second.text()).toContain('已回答 1 个问题')
    second.unmount()
  })

  it('does not leak the answered state to a different question group', async () => {
    const other = mount(CoreQuestionGroup, {
      props: {
        part: {
          id: 'p9',
          partType: 'questionGroup',
          status: 'waiting',
          content: '',
          metadata: { question_group_id: 'group-other', questions: [QUESTION] },
        } as unknown as MessagePart,
      },
    })
    await other.vm.$nextTick()
    expect(other.attributes('data-state')).toBe('pending')
    other.unmount()
  })
})
