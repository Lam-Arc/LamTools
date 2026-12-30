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
      @click="emit('select', item.id)"
    >
      <span class="mobile-bottom-nav__icon" aria-hidden="true">
        <svg viewBox="0 0 28 28" width="28" height="28" fill="none" stroke="currentColor"
          stroke-width="1.95" stroke-linecap="round" stroke-linejoin="round">
          <template v-if="item.id === 'chat'">
            <path class="ink" d="M14 3.7c6.7 0 11.3 4.2 11.3 10.2C25.4 20 20.6 24 14 24c-2.1 0-3.5-.32-4.9-.92l-5 1.4a.68.7 0 0 1-.82-.84l1.4-4.5a9.4 9.4 0 0 1-1.9-5.3C2.6 7.9 7.3 3.7 14 3.7Z"/>
            <g class="detail talk"><circle cx="10.2" cy="13.9" r="1.1"/>
            <path d="M14.2 13.9H18.6"/>
            </g>
          </template>
          <template v-else-if="item.id === 'workspace'">
            <g class="ink tiles"><rect x="3.3" y="3.3" width="8.8" height="11" rx="2.4"/>
            <rect x="15.9" y="3.3" width="8.8" height="6.7" rx="2.4"/>
            <rect x="15.9" y="13.8" width="8.8" height="11" rx="2.4"/>
            <rect x="3.3" y="18.1" width="8.8" height="6.7" rx="2.4"/>
            </g>
          </template>
          <template v-else-if="item.id === 'task'">
            <rect class="ink" x="3.6" y="5.3" width="20.7" height="19.3" rx="4.3"/>
            <path d="M9.3 3V7M18.6 3V7"/>
            <path class="detail check" pathLength="1" d="m9.3 15.5 3.1 3.1 6.3-6.5"/>
          </template>
          <template v-else>
            <path class="ink gear" d="M11.2 5Q11.8 4.8 11.9 3.7Q12.1 2.5 13 2.5L15 2.5Q15.9 2.5 16.1 3.7Q16.3 4.8 16.8 5L18.4 5.7Q18.9 5.9 19.8 5.3Q20.8 4.5 21.4 5.2L22.8 6.6Q23.5 7.2 22.7 8.2Q22.1 9.1 22.3 9.6L23 11.2Q23.2 11.8 24.3 11.9Q25.5 12.1 25.5 13L25.5 15Q25.5 15.9 24.3 16.1Q23.2 16.3 23 16.8L22.3 18.4Q22.1 18.9 22.7 19.8Q23.5 20.8 22.8 21.4L21.4 22.8Q20.8 23.5 19.8 22.7Q18.9 22.1 18.4 22.3L16.8 23Q16.3 23.2 16.1 24.3Q15.9 25.5 15 25.5L13 25.5Q12.1 25.5 11.9 24.3Q11.8 23.2 11.2 23L9.6 22.3Q9.1 22.1 8.2 22.7Q7.2 23.5 6.6 22.8L5.2 21.4Q4.5 20.8 5.3 19.8Q5.9 18.9 5.7 18.4L5 16.8Q4.8 16.3 3.7 16.1Q2.5 15.9 2.5 15L2.5 13Q2.5 12.1 3.7 11.9Q4.8 11.8 5 11.2L5.7 9.6Q5.9 9.1 5.3 8.2Q4.5 7.2 5.2 6.6L6.6 5.2Q7.2 4.5 8.2 5.3Q9.1 5.9 9.6 5.7L11.2 5Z"/>
            <circle class="detail dial" cx="14" cy="14" r="4.2"/>
          </template>
        </svg>
        <span v-if="item.id === 'chat' && notice" :key="notice" class="nav-notice" />
      </span>
    </button>
    <span role="status" class="nav-status">{{ notice ? t('有会话需要处理') : '' }}</span>
  </nav>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { t } from '@/i18n/index.ts'

export type MobileNavKey = 'chat' | 'workspace' | 'task' | 'settings'
const props = defineProps<{
  active: MobileNavKey
  sessions?: ReadonlyArray<{ id: string; status?: string | null }>
}>()
const emit = defineEmits<{ select: [key: MobileNavKey] }>()
const items = computed(() => [
  { id: 'chat', label: t('对话') },
  { id: 'workspace', label: t('工作区') },
  { id: 'task', label: t('任务') },
  { id: 'settings', label: t('设置') },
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
  grid-template-columns: repeat(4, 1fr);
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
  place-items: center;
  min-width: 48px;
  min-height: 48px;
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  cursor: pointer;
  -webkit-tap-highlight-color: transparent;
}
.mobile-bottom-nav__item.is-active { color: var(--theme-main-text); }
.mobile-bottom-nav__item:focus-visible { outline: 2px solid currentColor; outline-offset: -4px; }
.mobile-bottom-nav__icon { position: relative; display: grid; place-items: center; }
.ink { fill: currentColor; fill-opacity: 0; }
.talk circle { fill: currentColor; stroke: none; }
.is-active .ink { fill-opacity: 1; }
.is-active .detail { stroke: var(--theme-main-solid); }
.is-active .talk circle, .is-active .dial { fill: var(--theme-main-solid); }
.nav-track {
  position: absolute;
  pointer-events: none;
  inset: auto var(--nav-inset) calc(var(--safe-area-bottom, 0px) + 4px);
  color: var(--theme-main-text);
}
.nav-track span {
  display: grid;
  width: 25%;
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
  .talk, .tiles rect, .gear { transform-box: fill-box; transform-origin: center; }
  .has-switched .is-active .talk { animation: answer 360ms ease-out; }
  .has-switched .is-active .tiles rect { animation: settle 270ms ease-out backwards; }
  .has-switched .is-active .tiles rect:nth-child(2) { animation-delay: 50ms; }
  .has-switched .is-active .tiles rect:nth-child(3) { animation-delay: 100ms; }
  .has-switched .is-active .tiles rect:nth-child(4) { animation-delay: 150ms; }
  .has-switched .is-active .check { stroke-dasharray: 1; animation: complete 300ms ease-out; }
  .has-switched .is-active .gear { animation: tune 420ms cubic-bezier(.25,.85,.25,1); }
  .nav-notice { animation: alert-once 1350ms ease-out both; }
  .mobile-bottom-nav__icon:has(.nav-notice) svg { animation: nudge 480ms ease-out; }
}
@keyframes answer {
  0% { opacity: 0; transform: translateX(-3px); }
  60% { opacity: 1; transform: translateX(1px); }
}
@keyframes settle {
  from { transform: scale(.72); }
  65% { transform: scale(1.07); }
}
@keyframes complete { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes tune { from { transform: rotate(-45deg); } }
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
