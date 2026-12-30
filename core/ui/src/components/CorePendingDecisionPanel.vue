<template>
  <section
    v-if="items.length > 0"
    class="pending-decision"
    :class="{ 'pending-decision--personal': personal, 'pending-decision--compact': minimal }"
    data-pending-decision-panel
    role="group"
    :aria-label="ariaLabel"
    @keydown.esc="handleEscape"
  >
    <header class="pending-decision__head">
      <CircleHelp class="pending-decision__icon" :size="15" :stroke-width="2" aria-hidden="true" />
      <span class="pending-decision__headline">{{ minimal ? t("审批") : t("需要你确认") }}</span>
      <span v-if="!minimal || items.length > 1 || active?.submitting" class="pending-decision__count" role="status" aria-live="polite">{{ countLabel }}</span>
    </header>

    <ol v-if="items.length > 1" class="pending-decision__queue" :aria-label="t('待处理项')">
      <li v-for="(item, index) in items" :key="item.partId" class="pending-decision__queue-cell">
        <button
          type="button"
          class="pending-decision__queue-item"
          :aria-current="index === activeIndex ? 'true' : undefined"
          :data-pending-decision-item="item.partId"
          @click="activate(index)"
        >
          <span class="pending-decision__queue-index">{{ index + 1 }}</span>
          <span class="pending-decision__queue-title">{{ item.subject }}</span>
          <span class="pending-decision__queue-state">{{ item.submitting ? t("处理中…") : (index === activeIndex ? t("待你选择") : t("待处理")) }}</span>
        </button>
      </li>
    </ol>

    <div v-if="active" class="pending-decision__body">
      <p v-if="active.subAgentName" class="pending-decision__origin" data-pending-decision-origin>{{ t("来自子代理") }}<strong>{{ active.subAgentName }}</strong>{{ t("的") }}{{ active.kindLabel }}
      </p>
      <p class="pending-decision__subject" data-pending-decision-subject>{{ active.subject }}</p>
      <p v-if="active.detail && !minimal" class="pending-decision__detail">{{ active.detail }}</p>
      <details v-if="minimal && (active.detail || active.facts.length || active.options.some(option => option.description))" class="pending-decision__details">
        <summary>{{ t('详情') }}</summary>
        <p v-if="active.detail" class="pending-decision__detail">{{ active.detail }}</p>
        <p v-for="fact in active.facts" :key="fact.label + fact.value" class="pending-decision__detail">{{ fact.label }}：{{ fact.value }}</p>
        <p v-for="option in active.options.filter(option => option.description)" :key="option.id" class="pending-decision__detail">{{ option.label }}：{{ option.description }}</p>
      </details>
      <p v-for="fact in minimal ? active.facts.filter(fact => fact.tone === 'warn') : []" :key="fact.label + fact.value" class="pending-decision__notice">{{ fact.label }}：{{ fact.value }}</p>

      <ul v-if="!minimal && active.facts.length > 0" class="pending-decision__facts">
        <li
          v-for="fact in active.facts"
          :key="fact.label + fact.value"
          class="pending-decision__fact"
          :class="'is-' + fact.tone"
        >
          <span class="pending-decision__fact-label">{{ fact.label }}</span>
          <span class="pending-decision__fact-value" :class="{ 'is-mono': fact.mono }">{{ fact.value }}</span>
        </li>
      </ul>

      <div v-if="active.options.length > 0" class="pending-decision__actions" :class="{ 'is-confirm-pair': confirmPair }" role="group" :aria-label="t('处理方式')">
        <div v-for="(option, index) in displayOptions" :key="option.id" class="pending-decision__action" :class="{ 'is-extra': minimal && (displayOptions.length === 1 || index >= 2) }">
          <span v-if="!minimal" class="pending-decision__option-index" aria-hidden="true">{{ index + 1 }}</span>
          <button
            type="button"
            class="pending-decision__option"
            :class="optionClass(option)"
            :data-decision-option-id="option.id"
            :disabled="active.submitting || !channelReady"
            @click="decide(active, option)"
          >
            {{ option.label }}
          </button>
          <span v-if="option.description && !minimal" class="pending-decision__option-desc">{{ option.description }}</span>
        </div>
      </div>

      <button v-if="minimal && active.canGuide" type="button" class="pending-decision__guide-toggle" :aria-expanded="guideOpen" @click="guideOpen = !guideOpen">{{ t('其他处理方式') }}</button>
      <div v-if="!minimal || (active.canGuide && guideOpen)" class="pending-decision__guide">
        <span v-if="!minimal" class="pending-decision__option-index" aria-hidden="true">{{ active.options.length + 1 }}</span>
        <div class="pending-decision__guide-row">
          <textarea
            :id="guideInputId"
            ref="guideInputEl"
            class="pending-decision__guide-input"
            data-pending-decision-guide
            :value="guideDraft"
            rows="1"
            :disabled="active.submitting"
            :aria-label="t('用一句话说明要怎么处理')"
            :placeholder="t('输入你的回答…')"
            @input="updateGuideDraft"
            @keydown="onGuideKeydown"
          />
          <button
            type="button"
            class="pending-decision__guide-submit"
            data-pending-decision-guide-submit
            :disabled="active.submitting || !channelReady || !guideDraft.trim()"
            @click="submitGuide"
          >{{ t("发送") }}</button>
        </div>
      </div>

      <p v-if="!minimal" class="pending-decision__hint">
        <Info class="pending-decision__hint-icon" :size="13" :stroke-width="2" aria-hidden="true" />
        <span>{{ t("点击选项直接提交；也可以写下你的处理方式，回车或点「发送」。") }}</span>
      </p>

      <p v-if="!channelReady" class="pending-decision__notice" role="alert">{{ t("与运行时的确认通道已断开，恢复连接后才能提交选择。") }}</p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

/**
 * CorePendingDecisionPanel — composer-area takeover for waiting requests.
 *
 * The reported failure was a comprehension gap: when the runtime waits for an
 * approval or a question, the composer was still the most prominent input, so
 * users answered there — the text was queued as a normal turn input and the
 * request stayed unanswered. This panel replaces the composer input while any
 * request is pending, states what is being asked about, and turns every option
 * into a button on the existing decision channel.
 *
 * Decisions are emitted as `decision-select` with exactly the payload the
 * in-thread card emits, so `coreDecisionSelectionPlan` and the approval
 * controller stay the only decision path — no new protocol.
 */
import { computed, nextTick, ref, watch } from 'vue'
import { CircleHelp, Info } from 'lucide-vue-next'
import { autoGrowTextarea } from '@/helpers/autoGrowTextarea.ts'
import type { CoreDecisionChoice, CorePendingDecision } from '@/appServer/pendingDecisions.ts'

const props = withDefaults(defineProps<{
  items: CorePendingDecision[]
  personal?: boolean
  compact?: boolean
  /** Approval channel reachable; when false every option is disabled. */
  channelReady?: boolean
}>(), {
  channelReady: true,
})

const emit = defineEmits<{
  'decision-select': [payload: { partId: string; option: CoreDecisionChoice; response: string }]
}>()

const minimal = computed(() => props.personal || props.compact)
const activeIndex = ref(0)
const guideOpen = ref(false)
const guideDrafts = ref<Record<string, string>>({})
const guideInputEl = ref<HTMLTextAreaElement | null>(null)

const active = computed<CorePendingDecision | null>(() => (
  props.items[Math.min(Math.max(activeIndex.value, 0), props.items.length - 1)] ?? null
))

const displayOptions = computed(() => {
  const options = active.value?.options || []
  if (!minimal.value) return options
  const rank = (o: CoreDecisionChoice) => o.id === 'deny' || o.id === 'cancel' ? 0 : o.id === 'approve' || o.id === 'confirm' ? 1 : 2
  return [...options].sort((a,b) => rank(a)-rank(b))
})
// Only a real cancel/confirm pair gets different visual weight. Arbitrary
// question choices stay equal; a trust/always option never becomes the primary.
const confirmPair = computed(() => {
  const [secondary, primary] = displayOptions.value
  return minimal.value && !active.value?.isQuestion
    && !!secondary && !!primary
    && ['deny', 'cancel'].includes(secondary.id)
    && ['approve', 'confirm'].includes(primary.id)
})
watch(() => active.value?.partId, () => { guideOpen.value = false })
watch(guideOpen, open => { if (open) void nextTick(() => { resizeGuideInput(); guideInputEl.value?.focus() }) })
const countLabel = computed(() => {
  if (props.items.length > 1) {
    return t("第 {0} / {1} 项", { 0: activeIndex.value + 1, 1: props.items.length })
  }
  const item = active.value
  if (item?.lifecycle === 'ending') return t("完成")
  if (item?.lifecycle === 'processing' || item?.submitting) return t("处理中")
  return t("待处理")
})

const ariaLabel = computed(() => (
  props.items.length > 1 ? t("需要你确认，共 {0} 项", { 0: props.items.length }) : t("需要你确认")
))

const guideInputId = computed(() => `pending-decision-guide-${(active.value?.partId || 'none').replace(/[^A-Za-z0-9_-]/g, '_')}`)

const guideDraft = computed(() => (active.value ? guideDrafts.value[active.value.partId] || '' : ''))

// Follow the queue: keep the selected request selected when other requests
// resolve, and take the next one's place when the selected request itself is
// answered — several waiting requests get drained one after another.
watch(
  () => props.items.map(item => item.partId),
  (ids, previousIds) => {
    const previousId = previousIds?.[Math.min(activeIndex.value, Math.max((previousIds?.length || 1) - 1, 0))] || ''
    if (previousId && ids.includes(previousId)) {
      activeIndex.value = ids.indexOf(previousId)
      return
    }
    const previousPosition = previousId ? (previousIds?.indexOf(previousId) ?? -1) : -1
    activeIndex.value = Math.max(0, Math.min(previousPosition < 0 ? 0 : previousPosition, ids.length - 1))
  },
)

// One row is the resting height; each request keeps its own answer, so the
// field has to re-measure whenever the panel switches to another request.
watch(
  () => active.value?.partId,
  () => void nextTick(resizeGuideInput),
  { immediate: true },
)

function resizeGuideInput() {
  autoGrowTextarea(guideInputEl.value)
}

function activate(index: number) {
  if (index < 0 || index >= props.items.length) return
  activeIndex.value = index
}

function optionClass(option: CoreDecisionChoice): string {
  if (option.id === 'approve' || option.id === 'trust' || option.id === 'confirm') return 'is-approve'
  if (option.id === 'deny' || option.id === 'cancel') return 'is-deny'
  return 'is-neutral'
}

function updateGuideDraft(event: Event) {
  const target = event.target as HTMLTextAreaElement | null
  const item = active.value
  if (!item) return
  guideDrafts.value = { ...guideDrafts.value, [item.partId]: target?.value || '' }
  autoGrowTextarea(target)
}

function onGuideKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    clearGuideDraft()
    return
  }
  if (event.key !== 'Enter' || event.shiftKey) return
  // IME confirm must not submit (same guard as the composer).
  if (event.isComposing) return
  event.preventDefault()
  submitGuide()
}

function handleEscape() {
  if (guideDraft.value) clearGuideDraft()
  else guideInputEl.value?.blur()
}

function clearGuideDraft() {
  const item = active.value
  if (!item) return
  if (!guideDrafts.value[item.partId]) return
  const next = { ...guideDrafts.value }
  delete next[item.partId]
  guideDrafts.value = next
  void nextTick(resizeGuideInput)
}

function decide(item: CorePendingDecision, option: CoreDecisionChoice) {
  if (item.submitting || !props.channelReady) return
  emit('decision-select', {
    partId: item.partId,
    option,
    response: option.wireResponse,
  })
}

function submitGuide() {
  const item = active.value
  // user:“确保视觉、功能和交互不退化”+(确认通道断开时保留草稿，不发送或清空，恢复后可继续提交)。
  if (!item || item.submitting || !props.channelReady) return
  const text = guideDraft.value.trim()
  if (!text) return
  const option: CoreDecisionChoice = { id: 'guide', get label() { return t("引导") }, wireResponse: text }
  if (!minimal.value) clearGuideDraft()
  emit('decision-select', { partId: item.partId, option, response: text })
}
</script>

<style scoped>
/* Composer-area takeover surface: composer theme area, composer tokens. */
.pending-decision {
  --text: var(--theme-composer-text);
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  padding: var(--space-2) var(--space-4) var(--space-1);
}

.pending-decision__head {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.pending-decision__icon {
  /* Waiting-state semantics: --orange 70% against the area text. */
  color: color-mix(in srgb, var(--orange) 70%, var(--text));
}

.pending-decision__headline {
  min-width: 0;
  color: var(--text);
  font-size: 13px;
  font-weight: 650;
  line-height: 1.35;
}

.pending-decision__count {
  color: color-mix(in srgb, var(--text) 62%, transparent);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.35;
  white-space: nowrap;
}

/* Several waiting requests read as a pager strip: numbered entries, the active
   one stated in words, so the panel never hides which request it is answering. */
.pending-decision__queue {
  display: flex;
  gap: var(--space-1);
  min-width: 0;
  margin: 0;
  padding: 0;
  list-style: none;
  overflow-x: auto;
}

.pending-decision__queue-cell {
  min-width: 0;
  flex: 0 1 auto;
}

.pending-decision__queue-item {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  max-width: 240px;
  min-width: 0;
  padding: 4px var(--space-2);
  border: 1px solid color-mix(in srgb, var(--text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: color-mix(in srgb, var(--text) 72%, transparent);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
  transition: background-color 140ms ease-out, border-color 140ms ease-out;
}

.pending-decision__queue-item:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
}

.pending-decision__queue-item:active {
  background: color-mix(in srgb, var(--text) var(--alpha-active), transparent);
}

.pending-decision__queue-item[aria-current='true'] {
  border-color: color-mix(in srgb, var(--orange) 45%, transparent);
  color: var(--text);
}

.pending-decision__queue-index {
  font-variant-numeric: tabular-nums;
  font-weight: 650;
}

.pending-decision__queue-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pending-decision__queue-state {
  flex: 0 0 auto;
  color: color-mix(in srgb, var(--text) 52%, transparent);
}

.pending-decision__body {
  display: grid;
  gap: var(--space-2);
  min-width: 0;
  padding-top: var(--space-2);
  border-top: 1px solid color-mix(in srgb, var(--text) 8%, transparent);
}

/* 来自子代理的等待请求：先点名是谁在问，再给问题本身——主代理与子代理的
   确认面共用同一套配方，只有这一行区分来源（用户 2026-10-12 口径）。 */
.pending-decision__origin {
  margin: 0;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  font-size: 12.5px;
  line-height: 1.5;
}
.pending-decision__origin strong {
  color: var(--text);
  font-weight: 650;
}

.pending-decision__subject {
  margin: 0;
  color: var(--text);
  font-size: 14px;
  font-weight: 650;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.pending-decision__detail {
  margin: 0;
  color: color-mix(in srgb, var(--text) 65%, transparent);
  font-size: 12.5px;
  line-height: 1.55;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.pending-decision__facts {
  display: grid;
  gap: 2px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.pending-decision__fact {
  display: flex;
  align-items: baseline;
  gap: var(--space-2);
  min-width: 0;
  font-size: 12px;
  line-height: 1.5;
}

.pending-decision__fact-label {
  flex: 0 0 auto;
  color: color-mix(in srgb, var(--text) 45%, transparent);
}

.pending-decision__fact-value {
  min-width: 0;
  color: color-mix(in srgb, var(--text) 80%, transparent);
  overflow-wrap: anywhere;
}

.pending-decision__fact-value.is-mono {
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.pending-decision__fact.is-warn .pending-decision__fact-value {
  color: color-mix(in srgb, var(--orange) 74%, var(--text));
  font-weight: 600;
}

/* Numbered choice rows — the same shape as the in-thread card: the marker and
   the consequence stay outside the click target, so a misread costs nothing. */
.pending-decision__actions {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: var(--space-1);
  min-width: 0;
}

.pending-decision__action {
  display: grid;
  grid-template-columns: auto fit-content(50%) minmax(0, 1fr);
  align-items: baseline;
  column-gap: var(--space-2);
  min-width: 0;
}

.pending-decision__option-index {
  color: color-mix(in srgb, var(--text) 42%, transparent);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  line-height: 1.5;
}

/* One recipe for the panel's choice rows: transparent surface, tone in the
   text, hover and active from the shared alpha scale. */
.pending-decision__option {
  min-height: 32px;
  padding: 4px 7px;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 12.5px;
  font-weight: 650;
  text-align: left;
  cursor: pointer;
  transition: background-color 140ms ease-out, color 140ms ease-out;
}

.pending-decision__option:hover:not(:disabled) {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
}

.pending-decision__option:active:not(:disabled) {
  background: color-mix(in srgb, var(--text) var(--alpha-active), transparent);
}

.pending-decision__option:disabled {
  opacity: .45;
  cursor: default;
}

.pending-decision__option.is-approve {
  color: color-mix(in srgb, var(--green) 78%, var(--text));
}

.pending-decision__option.is-approve:hover:not(:disabled) {
  background: color-mix(in srgb, var(--green) var(--alpha-hover), transparent);
}

.pending-decision__option.is-approve:active:not(:disabled) {
  background: color-mix(in srgb, var(--green) var(--alpha-active), transparent);
}

.pending-decision__option.is-deny {
  color: color-mix(in srgb, var(--red) 78%, var(--text));
}

.pending-decision__option.is-deny:hover:not(:disabled) {
  background: color-mix(in srgb, var(--red) var(--alpha-hover), transparent);
}

.pending-decision__option.is-deny:active:not(:disabled) {
  background: color-mix(in srgb, var(--red) var(--alpha-active), transparent);
}

.pending-decision__option:focus-visible,
.pending-decision__queue-item:focus-visible,
.pending-decision__guide-submit:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--blue) 78%, transparent);
  outline-offset: 2px;
}

.pending-decision__option-desc {
  min-width: 0;
  color: color-mix(in srgb, var(--text) 55%, transparent);
  font-size: 11.5px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

/* Free-form answer: numbered as the row after the offered choices. */
.pending-decision__guide {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: baseline;
  column-gap: var(--space-2);
  min-width: 0;
}

.pending-decision__guide-row {
  display: flex;
  align-items: flex-end;
  gap: var(--space-2);
  min-width: 0;
}

/* One row at rest, grown by `autoGrowTextarea` as the answer is typed, then
   scrolling at the five-line cap (the global composer textarea hides that
   overflow, which would silently cut a long explanation). */
.pending-decision__guide-input {
  flex: 1 1 auto;
  min-width: 0;
  padding: 8px var(--space-2);
  border: 1px solid color-mix(in srgb, var(--text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--text);
  font: inherit;
  font-size: 13px;
  line-height: 1.45;
  resize: none;
  max-height: calc(5 * 1.45em + 16px);
  overflow-y: auto;
}

/* Inputs carry no focus decoration — the caret is the focus indicator. */
.pending-decision__guide-input:focus-visible {
  outline: none;
}

.pending-decision__guide-input::placeholder {
  color: color-mix(in srgb, var(--text) 45%, transparent);
}

.pending-decision__guide-submit {
  flex: 0 0 auto;
  min-height: 30px;
  padding: 6px var(--space-3);
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-control-background);
  color: var(--theme-control-text);
  font: inherit;
  font-size: 12px;
  font-weight: 650;
  cursor: pointer;
  transition: filter 140ms ease-out;
}

.pending-decision__guide-submit:hover:not(:disabled) {
  filter: brightness(.94);
}

.pending-decision__guide-submit:active:not(:disabled) {
  filter: brightness(.9);
}

.pending-decision__guide-submit:disabled {
  opacity: .45;
  cursor: default;
}

/* What each surface answers: the field is the free-form choice, the hint says
   so once instead of leaving the user to guess. */
.pending-decision__hint {
  display: flex;
  align-items: center;
  gap: var(--space-1);
  margin: 0;
  color: color-mix(in srgb, var(--text) 50%, transparent);
  font-size: 11.5px;
  line-height: 1.45;
}

.pending-decision__hint-icon {
  flex: 0 0 auto;
}

.pending-decision__notice {
  margin: 0;
  color: color-mix(in srgb, var(--orange) 74%, var(--text));
  font-size: 11.5px;
  line-height: 1.45;
}

@media (max-width: 640px) {
  .pending-decision {
    padding: var(--space-2) var(--space-3) var(--space-1);
  }

  /* A phone must not clip a decision: every choice starts a new row, the
     consequence drops under its label, and the answer field sits above a
     full-width send button. */
  .pending-decision__action {
    grid-template-columns: auto minmax(0, 1fr);
  }

  .pending-decision__option-desc {
    grid-column: 2;
  }

  .pending-decision__queue-item {
    max-width: 60vw;
  }

  .pending-decision__guide-row {
    flex-direction: column;
    align-items: stretch;
  }

  .pending-decision__guide-submit {
    width: 100%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .pending-decision__queue-item,
  .pending-decision__option,
  .pending-decision__guide-submit {
    transition: none;
  }
}

/* Calm conversation surface; the project workbench keeps its established takeover. */
.pending-decision--compact { width:min(100%, 440px); box-sizing:border-box; padding:var(--space-2) var(--space-3); gap:var(--space-2); }
.pending-decision--personal { --text: var(--theme-main-text); width: min(100%, 288px); box-sizing: border-box; align-self: flex-start; padding: 12px; gap: 8px; border: 1px solid color-mix(in srgb,var(--text) 10%,transparent); border-radius: var(--radius-lg); corner-shape: var(--sunday-g2-corner, superellipse(2)); background: color-mix(in srgb,var(--text) 3%,var(--theme-main-background)); }
.pending-decision--compact .pending-decision__body { grid-template-columns:minmax(0,1fr) auto; padding-top:0; border-top:0; gap:6px 10px; }
.pending-decision--compact .pending-decision__body > * { grid-column:1/-1; }
.pending-decision--compact .pending-decision__details { order:2; grid-column:1; }
.pending-decision--compact .pending-decision__details[open] { grid-column:1/-1; }
.pending-decision--compact .pending-decision__guide-toggle { order:2; grid-column:2; justify-self:end; }
.pending-decision--compact .pending-decision__guide { order:3; }
.pending-decision--compact .pending-decision__subject { font-size: 15px; line-height: 1.5; overflow-wrap:anywhere; text-align:center; }
.pending-decision--compact .pending-decision__actions { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; }
.pending-decision--compact .pending-decision__actions.is-confirm-pair { grid-template-columns: minmax(0, 38.2fr) minmax(0, 61.8fr); }
.pending-decision--compact .pending-decision__action.is-extra { grid-column:1/-1; }
.pending-decision--compact .pending-decision__option { justify-content:center; text-align:center!important; }
.pending-decision--compact .pending-decision__option.is-approve { background:var(--theme-control-background); color:var(--theme-control-text); }
.pending-decision--compact .pending-decision__option.is-deny { background:color-mix(in srgb,var(--text) 5%,transparent); color:var(--text); }
.pending-decision__details { font-size:12px; color:var(--text); overflow-wrap:anywhere; }
.pending-decision__details summary { cursor:pointer; color:color-mix(in srgb,var(--text) 76%,transparent); min-height:28px; display:flex; align-items:center; gap:6px; }
.pending-decision__details summary::before { content:"›"; font-size:16px; transition:transform .15s ease; }
.pending-decision__details[open] summary::before { transform:rotate(90deg); }
.pending-decision__guide-toggle { color:color-mix(in srgb,var(--text) 75%,transparent); background:none; border:0; padding:0; justify-self:start; min-height:30px; font:inherit; font-size:12px; cursor:pointer; }
.pending-decision--compact .pending-decision__action { display: grid; grid-template-columns: minmax(0,1fr); gap: 4px; }
.pending-decision--compact .pending-decision__option { min-height: 44px; width:100%; border-radius: var(--radius); white-space:normal; overflow-wrap:anywhere; text-align:start; padding: 10px 12px; }
.pending-decision--compact .pending-decision__option-desc { grid-column: 1; padding-inline: 4px; }
.pending-decision--compact .pending-decision__guide { grid-template-columns: minmax(0,1fr); }
.pending-decision--compact .pending-decision__guide-row { flex-direction: row; align-items: flex-end; }
.pending-decision--compact .pending-decision__guide-input { min-height:44px; box-sizing:border-box; border-radius:var(--radius); }
.pending-decision--compact .pending-decision__guide-submit { width:auto; min-height:44px; border-radius:var(--radius); }
.pending-decision--compact .pending-decision__guide-input:focus-visible { outline:2px solid color-mix(in srgb,var(--blue) 65%,transparent); outline-offset:1px; }
</style>
