import { createApp, h, ref } from 'vue'
import WorkspaceShell from '../../src/components/WorkspaceShell.vue'
import CoreQueuedInputTray from '../../src/components/CoreQueuedInputTray.vue'
import CoreExecutionControls from '../../src/components/CoreExecutionControls.vue'
import InlineFileComposer from '../../src/components/InlineFileComposer.vue'
import AttachmentSourceMenu from '../../src/components/AttachmentSourceMenu.vue'
import { useCoreAutoFollowScroll } from '../../src/composables/useCoreAutoFollowScroll.ts'
import type { CoreGoal } from '../../src/durable/types.ts'
import '../../src/styles/variables.css'
import '../../src/styles/base.css'
import '../../src/styles/layout.css'
import '../../src/styles/workspace-shell.css'
import '../../src/styles/split-workspace.css'

const objective: CoreGoal = {
  id: 'goal', thread_id: 'session', objective: '整理项目资料并列出下一步',
  status: 'active', created_at: '', updated_at: '',
}
const queued = [{ id: 'first', text: '先整理现有资料', status: 'queued' }, { id: 'second', text: '再列出待确认事项', status: 'queued' }]

createApp({
  setup() {
    const draft = ref('')
    const mobile = location.search.startsWith('?mobile')
    const optionsOpen = ref(false)
    const goal = ref<CoreGoal | null>(null)
    const items = ref<typeof queued>([])
    const thread = ref<HTMLElement | null>(null)
    const sentinel = ref<HTMLElement | null>(null)
    const follow = useCoreAutoFollowScroll(thread, { sentinelRef: sentinel })

    return () => h(WorkspaceShell, {
      productName: 'Sunday',
      compactChrome: true,
      collapseLeftSidebar: true,
      composerPlaceholder: '给 Sunday 发送任务...',
      platform: location.search.startsWith('?mobile') ? 'mobile' : 'desktop',
      composerCompact: location.search === '?mobile-compact',
      mobileComposerOptionsOpen: optionsOpen.value,
      composerSendDisabled: !draft.value.trim(),
      onComposerSubmit: () => { draft.value = '' },
      class: location.search === '?split' ? 'workspace-shell--split' : location.search.startsWith('?mobile') ? 'workspace-shell--mobile-chat-detail' : '',
      style: '--split-primary-width: 720px; --split-primary-height: calc(100vh - 26px); --split-primary-bottom: 0px; --titlebar-offset: 20px',
    }, {
      'main-header': () => h('div', [
        h('button', { type: 'button', onClick: () => { goal.value = objective; items.value = queued } }, '显示目标与排队'),
        h('button', { type: 'button', onClick: () => { items.value = []; goal.value = null } }, '清空小栏'),
        h('button', { type: 'button', onClick: () => { optionsOpen.value = !optionsOpen.value } }, 'Input options'),
        h('button', { type: 'button', onClick: () => follow.scrollToBottom(true) }, '跟随到底'),
      ]),
      'main-content': () => h('section', {
        ref: thread, class: 'thread', onScroll: follow.handleScroll, onWheel: follow.handleWheel,
        'data-follow': follow.autoFollow.value, 'data-at-bottom': follow.atBottom.value,
      }, [
        h('div', { style: 'min-height: 1400px; display: flex; align-items: flex-end' }, '最后一条消息'),
        h('div', { ref: sentinel, class: 'thread-bottom-sentinel' }),
      ]),
      'composer-queue-panel': () => h(CoreQueuedInputTray, {
        goal: goal.value,
        items: items.value,
        onCancelGoal: () => { goal.value = null },
      }),
      ...(mobile ? {
        'composer-textarea': () => h(InlineFileComposer, { modelValue: draft.value, placeholder: '向 Sunday 提问', 'onUpdate:modelValue': (value: string) => { draft.value = value } }),
        'composer-attach-button': () => h(AttachmentSourceMenu, { categorized: true }),
      } : {}),
      'composer-tools': () => h(CoreExecutionControls, {
        modelValue: 'example-model', modelOptions: [{ value: 'example-model', label: 'DeepSeek V4.1 Flash' }],
        thinkingMode: 'max', thinkingModeOptions: [{ value: 'max', label: '极高' }],
        permissionPreset: 'full_access', hideMode: true,
      }, mobile ? {} : { leading: () => h(AttachmentSourceMenu) }),
    })
  },
}).mount('#app')
