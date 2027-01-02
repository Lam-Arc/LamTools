<template>
  <section v-if="state.visible" class="quick-card" data-pet-hit role="region" aria-label="Ping">
    <header>
      <span class="quick-card__identity"><strong>{{ t('快速问答') }}</strong></span>
      <button class="quick-card__icon" type="button" :aria-label="t('关闭')" @click="$emit('close')"><X :size="17" /></button>
    </header>
    <div class="quick-card__body" aria-live="polite">
      <template v-for="(turn, index) in state.turns || []" :key="index">
        <p class="quick-card__question">{{ turn.question }}</p>
        <MarkdownRenderer :content="turn.answer" :file-references="false" :mermaid="false" />
      </template>
      <p v-if="state.turns?.length && state.question" class="quick-card__question">{{ state.question }}</p>
      <MarkdownRenderer v-if="state.text" :content="state.text" :streaming="state.busy" :file-references="false" :mermaid="false" />
      <p v-else-if="state.busy" class="quick-card__pending" role="status"><SundayStatusMark kind="loading" :size="16" /> {{ t('正在回答') }}</p>
      <p v-if="state.error" class="quick-card__error" role="alert">{{ state.error }}</p>
    </div>
    <form v-if="allowFollowup" class="quick-card__followup" @submit.prevent="submit">
      <textarea v-model="draft" rows="1" :placeholder="t('继续追问')" :aria-label="t('继续追问')" :disabled="state.busy" @keydown="onInputKeydown" @pointerdown="$emit('input-focus')" />
      <button type="submit" :disabled="state.busy || !draft.trim()" :aria-label="t('发送')"><ArrowUp :size="18" /></button>
    </form>
    <footer>
      <small class="quick-card__hint" :data-streaming="state.busy">
        <span v-if="state.busy && state.text" class="quick-card__live-dot" aria-hidden="true" />
        {{ state.busy && state.text ? t('正在回答') : t('不保留会话') }}
      </small>
      <span v-if="copyResult" role="status" class="quick-card__copy-status">{{ copyResult }}</span>
      <button v-if="state.text" class="quick-card__secondary" type="button" @click="copy"><Copy :size="14" />{{ t('复制') }}</button>
      <button class="quick-card__primary" type="button" @click="$emit('close')">{{ state.busy ? t('停止') : t('完成') }}</button>
    </footer>
  </section>
</template>
<script setup lang="ts">
import { ref, watch } from 'vue'
import { ArrowUp, Copy, X } from 'lucide-vue-next'
import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
import type { QuickTurn } from '../ping/quickAsk'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { t } from '@/i18n/index.ts'
const props = defineProps<{ state: { visible: boolean; busy: boolean; text: string; error: string; turns?: QuickTurn[]; question?: string }; allowFollowup?: boolean }>()
const emit = defineEmits<{ close: []; followup: [text: string]; 'input-focus': [] }>()
const draft = ref('')
function onInputKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  submit()
}
function submit() {
  if (props.state.busy || !draft.value.trim()) return
  emit('followup', draft.value.trim())
  draft.value = ''
}
const copyResult = ref('')
watch(() => props.state.visible, () => { copyResult.value = ''; draft.value = '' })
async function copy() {
  try { await navigator.clipboard.writeText(props.state.text); copyResult.value = t('已复制') }
  catch { copyResult.value = t('复制失败，请选中文本复制') }
}
</script>
<style scoped>
.quick-card {
  position: fixed; right: max(16px, env(safe-area-inset-right)); top: max(72px, calc(env(safe-area-inset-top) + 12px)); width: min(380px, calc(100vw - 32px)); max-height: calc(100dvh - 100px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
  display: flex; flex-direction: column; pointer-events: auto; padding: 16px; box-sizing: border-box;
  border-radius: 24px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 1px solid var(--theme-main-border, color-mix(in srgb, CanvasText 12%, transparent));
  --quick-card-surface: var(--theme-main-background, Canvas);
  --quick-card-ink: var(--theme-main-text, CanvasText);
  background: var(--quick-card-surface); color: var(--quick-card-ink);
  box-shadow: var(--shadow-lg, 0 18px 58px #0002, 0 3px 10px #0002);
}
header, footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.quick-card__identity { display: flex; align-items: center; gap: 6px; min-width: 0; }
.quick-card__identity strong { font-size: 14px; font-weight: 700; }
.quick-card__identity small, .quick-card__hint, .quick-card__copy-status { font-size: 11px; color: color-mix(in srgb, currentColor 64%, transparent); }
.quick-card__body { min-height: 0; overflow: auto; white-space: normal; overflow-wrap: anywhere; font-size: 14px; line-height: 1.65; user-select: text; margin: 6px 0 14px; }
.quick-card__body p { margin: 4px 0; }
/* Markdown must inherit the actual card palette even before the overlay theme loads. */
.quick-card__body { --theme-main-text: var(--quick-card-ink); --theme-main-background: var(--quick-card-surface); --theme-main-solid: var(--quick-card-surface); --message-surface-chat-face: var(--quick-card-surface); }
.quick-card__body :deep(.markdown-body) { color: var(--quick-card-ink); }
.quick-card__question { margin: 12px 0 8px !important; font-weight: 600; padding: 8px 10px; border-radius: 12px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background: color-mix(in srgb, currentColor 7%, transparent); white-space: pre-wrap; }
.quick-card__followup { display:flex; align-items:center; gap: 8px; padding: 5px; border: 1px solid color-mix(in srgb, currentColor 16%, transparent); border-radius: 18px; corner-shape: var(--sunday-g2-corner, superellipse(2)); margin: 0 0 10px; flex-shrink: 0; }
.quick-card__followup textarea { flex:1; min-width:0; background:transparent; color:inherit; border:0; resize:none; padding:7px 9px; font:inherit; outline:none; }
.quick-card__followup:focus-within { border-color: color-mix(in srgb, currentColor 48%, transparent); }
.quick-card__followup button { padding: 8px; min-width:36px; justify-content:center; background: var(--theme-main-text, CanvasText); color: var(--theme-main-background, Canvas); }
.quick-card__followup button:disabled { opacity:.4; cursor:default; }
.quick-card__pending { display: flex; align-items: center; gap: 6px; }
.quick-card__error { color: var(--red, #b84048); }
button { display: inline-flex; align-items: center; gap: 5px; color: inherit; background: transparent; border: 0; border-radius: 12px; corner-shape: var(--sunday-g2-corner, superellipse(2)); cursor: pointer; min-height: 36px; padding: 8px 12px; font: inherit; font-size: 12px; transition: background 150ms ease-out; }
button:hover { background: color-mix(in srgb, currentColor 8%, transparent); }
button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
button.quick-card__icon { padding: 7px; min-height: 30px; }
button.quick-card__primary { background: var(--theme-main-text, CanvasText); color: var(--theme-main-background, Canvas); font-weight: 650; }
footer { justify-content: flex-end; flex-wrap: wrap; }
.quick-card__hint { margin-right: auto; display: inline-flex; align-items: center; gap: 6px; }
.quick-card__live-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--green, #648b70); flex: none; }
@media (max-width: 360px) { .quick-card { right: 12px; width: calc(100vw - 24px); padding: 12px; } button { padding-inline: 9px; } }
</style>
