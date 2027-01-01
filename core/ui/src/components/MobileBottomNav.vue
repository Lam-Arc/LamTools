<template>
  <nav class="mobile-bottom-nav" :class="{ 'has-switched': switched }" :aria-label="t('主导航')" data-mobile-bottom-nav>
    <span class="nav-track" aria-hidden="true">
      <span :style="{ '--index': items.findIndex(item => item.id === props.active) }" />
    </span>
    <button
      v-for="item in items"
      :key="item.id"
      type="button"
      class="mobile-bottom-nav__item"
      :class="{ 'is-active': props.active === item.id }"
      :aria-label="item.label"
      :aria-current="props.active === item.id ? 'page' : undefined"
      :data-mobile-nav="item.id"
      :disabled="item.id === 'sunday' && props.sundayAvailable === false"
      @click="emit('select', item.id)"
    >
      <span class="mobile-bottom-nav__icon" aria-hidden="true">
        <svg viewBox="0 0 28 28" width="25" height="25" fill="none" stroke="currentColor"
          stroke-width="1.95" stroke-linecap="round" stroke-linejoin="round">
          <template v-if="item.id === 'sunday'">
            <path class="ink" d="M14 3.7c6.7 0 11.3 4.2 11.3 10.2C25.4 20 20.6 24 14 24c-2.1 0-3.5-.32-4.9-.92l-5 1.4a.68.7 0 0 1-.82-.84l1.4-4.5a9.4 9.4 0 0 1-1.9-5.3C2.6 7.9 7.3 3.7 14 3.7Z"/>
            <g class="detail talk"><circle cx="10.2" cy="13.9" r="1.1"/>
            <path d="M14.2 13.9H18.6"/>
            </g>
          </template>
          <template v-else-if="item.id === 'chat'">
            <path class="ink" d="M3.2 8.1c0-2 1.4-3.4 3.4-3.4h4.6c1 0 1.6.35 2.4 1.2l1.6 1.7h6.6c1.9 0 3 1.2 3 3.1v9.1c0 2-1.4 3.4-3.4 3.4H6.6c-2 0-3.4-1.4-3.4-3.4Z"/>
            <path class="detail" d="M8.2 13.9h11.6M8.2 18h7"/>
          </template>
          <template v-else>
            <circle class="more-dot" cx="6.3" cy="14" r="1.8"/>
            <circle class="more-dot" cx="14" cy="14" r="1.8"/>
            <circle class="more-dot" cx="21.7" cy="14" r="1.8"/>
          </template>
        </svg>
        <span v-if="item.id === 'chat' && notice" :key="notice" class="nav-notice" />
      </span>
      <span class="mobile-bottom-nav__label">{{ item.label }}</span>
    </button>
    <span role="status" class="nav-status">{{ notice ? t('有会话需要处理') : '' }}</span>
  </nav>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { t } from '@/i18n/index.ts'

export type MobileNavKey = 'sunday' | 'chat' | 'settings'
const props = withDefaults(defineProps<{
  active: MobileNavKey
  sundayAvailable?: boolean
  sessions?: ReadonlyArray<{ id: string; status?: string | null }>
}>(), { sundayAvailable: true })
const emit = defineEmits<{ select: [key: MobileNavKey] }>()
const items = computed(() => [
  { id: 'sunday', label: 'Sunday' },
  { id: 'chat', label: t('会话') },
  { id: 'settings', label: t('更多') },
] as const)

// 不把初次加载、切页或刷新当作新消息。仅对同一会话从执行到待确认/失败的边沿提示一次。
const switched = ref(false)
const notice = ref(0)
let noticeTimer: ReturnType<typeof setTimeout> | undefined
function clearNotice() {
  clearTimeout(noticeTimer)
  notice.value = 0
}
onBeforeUnmount(clearNotice)
watch(() => props.active, key => {
  switched.value = true
  if (key === 'chat') clearNotice()
})
watch(
  () => new Map(props.sessions?.map(s => [s.id, s.status?.toLowerCase()] as const)),
  (current, previous) => {
    if (props.active === 'chat' || document.hidden) return
    for (const [id, state] of current) {
      const before = previous.get(id)
      if (before !== 'running' && before !== 'sub_agents') continue
      if (state !== 'waiting' && state !== 'pending' && state !== 'failed' && state !== 'error') continue
      clearTimeout(noticeTimer)
      notice.value++
      noticeTimer = setTimeout(clearNotice, 1350)
      break
    }
  },
)
</script>

<style scoped>
.mobile-bottom-nav {
  position: fixed;
  inset: auto 0 0 0;
  z-index: var(--z-popover);
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-items: stretch;
  /* user:“pad 的 sunday M 是不是 UI 不正常，该修修该适配适配”+(四项入口在宽屏仍为可达的一组，底色和分隔线满幅)。 */
  --nav-inset: max(0px, calc((100% - 640px) / 2));
  padding-inline: var(--nav-inset);
  height: var(--mobile-bottom-nav-height, 56px);
  /* 底部安全区（手势条/刘海屏）由变量吃进来，导航条本身贴着窗口下沿。 */
  padding-bottom: var(--safe-area-bottom);
  box-sizing: content-box;
  border-top: 1px solid color-mix(in srgb, var(--theme-main-text) 8%, transparent);
  background: var(--theme-main-background);
  color: color-mix(in srgb, var(--theme-main-text) 62%, transparent);
  user-select: none;
}
.mobile-bottom-nav__item {
  display: grid;
  grid-template-rows: 26px 14px;
  align-content: center;
  justify-items: center;
  gap: 1px;
  min-width: 48px;
  min-height: 48px;
  padding: 0 0 5px;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}
.mobile-bottom-nav__item:disabled { opacity: .42; cursor: default; }
.mobile-bottom-nav__label { font-size: 11px; line-height: 14px; font-weight: 550; white-space: nowrap; }
.more-dot { fill: currentColor; stroke: none; }
.mobile-bottom-nav__item.is-active { color: var(--theme-main-text); }
.mobile-bottom-nav__item:focus-visible { outline: 2px solid currentColor; outline-offset: -4px; }
.mobile-bottom-nav__icon { position: relative; display: grid; place-items: center; }
.ink { fill: currentColor; fill-opacity: 0; }
.talk circle { fill: currentColor; stroke: none; }
.is-active .ink { fill-opacity: 1; }
.is-active .detail { stroke: var(--theme-main-solid); }
.is-active .talk circle { fill: var(--theme-main-solid); }
.nav-track {
  position: absolute;
  pointer-events: none;
  inset: auto var(--nav-inset) calc(var(--safe-area-bottom, 0px) + 2px);
  color: var(--theme-main-text);
}
.nav-track span {
  display: grid;
  width: calc(100% / 3);
  justify-items: center;
  transform: translateX(calc(100% * var(--index)));
}
.nav-track:dir(rtl) span { transform: translateX(calc(-100% * var(--index))); }
.nav-track span::after {
  content: '';
  height: 3px;
  width: 16px;
  border-radius: 2px;
  background: currentColor;
}
.nav-notice {
  position: absolute;
  top: -2px;
  right: -4px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--red, #fa6565);
}
.nav-status { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
@media (prefers-reduced-motion: no-preference) {
  .nav-track span { transition: transform 280ms cubic-bezier(.22,.85,.25,1); }
  .mobile-bottom-nav__item { transition: color 160ms ease; }
  .ink { transition: fill-opacity 150ms ease; }
  .talk { transform-box: fill-box; transform-origin: center; }
  .has-switched .is-active .talk { animation: answer 360ms ease-out; }
  .nav-notice { animation: alert-once 1350ms ease-out both; }
  .mobile-bottom-nav__icon:has(.nav-notice) svg { animation: nudge 480ms ease-out; }
}
@keyframes answer {
  0% { opacity: 0; transform: translateX(-3px); }
  60% { opacity: 1; transform: translateX(1px); }
}
@keyframes nudge {
  23% { transform: translateY(-3px) rotate(-9deg); }
  55% { transform: translateY(1px) rotate(5deg); }
  80% { transform: rotate(-2deg); }
}
@keyframes alert-once {
  0%,100% { opacity: 0; transform: scale(.35); }
  16% { opacity: 1; transform: scale(1.25); }
  29%,82% { opacity: 1; transform: scale(1); }
}
@media (forced-colors: active) {
  .nav-track span::after, .nav-notice { background: Highlight; }
}
</style>
