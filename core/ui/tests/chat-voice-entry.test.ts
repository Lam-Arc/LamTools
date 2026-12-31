import { mount } from '@vue/test-utils'
import { h } from 'vue'
import { expect, it } from 'vitest'
import ComposerBar from '@/components/ComposerBar.vue'
import ComposerDictation from '@/components/ComposerDictation.vue'

it('keeps the integrated microphone directly before the send button and only emits draft text', async () => {
  let draft = '原草稿：'
  const view = mount(ComposerBar, { props: { modelValue: draft }, slots: {
    tools: () => h('button', { type: 'button', 'data-attachment-stub': true }, '附件'),
    'before-action': () => h(ComposerDictation, { preview: true, onCommit: (text: string) => { draft += text } }),
  } })
  expect(view.find('.speech-tools:has([data-dictation-mic]) + .core-send-stop-button__anchor button[type="submit"]').exists()).toBe(true)
  expect(view.get('[data-dictation-mic]').attributes('aria-label')).toBe('语音输入')
  await view.get('[data-dictation-mic]').trigger('click')
  expect(view.get('[data-dictation-mic]').attributes('aria-label')).toBe('完成听写')
  expect(view.get('.speech-status').text()).toContain('正在听写')
  expect(view.find('[data-dictation-panel]').exists()).toBe(false)
  expect(draft).toBe('原草稿：')
  await view.get('[data-dictation-done]').trigger('click')
  expect(draft).toBe('原草稿：请帮我整理今天的会议记录。')
  expect(view.emitted('submit')).toBeUndefined()
  view.unmount()
})
