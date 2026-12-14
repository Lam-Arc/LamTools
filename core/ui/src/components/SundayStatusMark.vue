<script lang="ts">
// 说明：(运行、暂停、完成保留示意图的负形与比例；接缝透出所在表面)。
export type SundayStatusKind = 'notice' | 'loading' | 'paused' | 'empty' | 'success' | 'error'

// 业务状态只在展示层归类。等待不代表暂停，未知值也不显示为已完成。
export function taskStatusKind(status: string): SundayStatusKind {
  switch (status) {
    case 'running': case 'active': case 'streaming': return 'loading'
    case 'paused': return 'paused'
    case 'completed': case 'complete': case 'done': case 'success': return 'success'
    case 'failed': case 'failure': case 'error': return 'error'
    case 'idle': return 'empty'
    default: return 'notice'
  }
}

// 说明：(每个面四个对应顶点，顶部保留两个可收为点的镂空，换形过程无需叠放新旧图标)。
function point(x: number, y: number) {
  return 'M' + Array(4).fill(`${x} ${y}`).join(' ') + 'Z'
}
function solid(face: string, x: number, y: number) {
  return face + point(x, y).repeat(2)
}

// 说明：(提示类独用俯视投影，符号只镂在顶面；不改变三态图形)。
function signal(cutout: string): string[] {
  return [
    'M20 .4 39.8 17.6 20 36 .2 17.6Z' + cutout,
    'M.25 19.45 19.34 37.2 19.34 45.6 3.56 29.15Z',
    'M39.75 19.45 20.66 37.2 20.66 45.6 36.44 29.15Z',
  ]
}

const faces: Record<SundayStatusKind, string[]> = {
  loading: [
    solid('M20 .4 37.62 10.57 20 20.74 2.38 10.57Z', 20, 10.57),
    'M0 14.7 17.62 24.87 17.62 45.21 0 35.04Z',
    'M40 14.7 22.38 24.87 22.38 45.21 40 35.04Z',
  ],
  paused: [
    solid('M8.5 3.08 25.49 12.89 19.72 22.84 8.5 22.84Z', 15, 15),
    'M8.5 23.16 19.72 23.16 25.49 33.11 8.5 42.92Z',
    'M43 23 25.76 13.04 20.04 23 25.76 32.96Z',
  ],
  success: [
    solid('M20 .4 39.32 11.56 20 22.72 .68 11.56Z', 20, 11.56),
    'M0 12.72 19.32 23.88 19.32 45.98 0 35.03Z',
    'M40 12.72 20.68 23.88 20.68 45.98 40 35.03Z',
  ],
  empty: signal('M20 7.35 32.1 17.86 20 29.1 7.9 17.86Z' + point(20, 29.1)),
  error: signal('M16.6 7.2 23.4 7.2 22.45 20.1 17.55 20.1Z M17.15 23.3 22.85 23.3 22.85 28.9 17.15 28.9Z'),
  notice: signal('M17.15 7.2 22.85 7.2 22.85 12.8 17.15 12.8Z M17.15 16 22.85 16 22.85 28.9 17.15 28.9Z'),
}
</script>

<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'

const props = withDefaults(defineProps<{ kind?: SundayStatusKind; size?: number }>(), { kind: 'notice', size: 40 })
const mark = ref<SVGSVGElement>()

// 说明：(换态时保留三面当下的亮度；空终点让浏览器接力到运动中的新亮度)。
watch(() => props.kind, async kind => {
  const svg = mark.value
  if (!svg?.animate || svg.closest('.sunday-motion-preview-reduced')) return
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active)')
  if (reduced.matches) return
  const paths = Array.from(svg.querySelectorAll('path'))
  const current = paths.map(face => getComputedStyle(face).opacity)
  await nextTick()
  if (kind !== props.kind || !svg.isConnected || reduced.matches) return
  const blends = paths.map((face, i) => {
    for (const a of face.getAnimations()) if (a.id === 'sunday-blend') a.cancel()
    return face.animate([{ opacity: current[i], offset: 0 }, { offset: 1 }], {
      id: 'sunday-blend', duration: 240, easing: 'cubic-bezier(.32,0,.18,1)',
    })
  })
  const stop = () => blends.forEach(a => a.cancel())
  reduced.addEventListener('change', stop, {once: true})
  void Promise.allSettled(blends.map(a => a.finished)).then(() => reduced.removeEventListener('change', stop))
})
</script>

<template>
  <svg ref="mark" class="sunday-status-mark" :data-sunday-state="kind"
    :style="{ '--status-size': size + 'px' }" viewBox="0 0 40 46" fill="currentColor"
    fill-rule="evenodd" aria-hidden="true" focusable="false">
    <path v-for="(face, i) in faces[kind]" :key="i" :d="face"/>
  </svg>
</template>

<style scoped>
.sunday-status-mark {
  display: inline-block;
  width: calc(var(--status-size) * 40 / 46);
  height: var(--status-size);
  flex: none;
  vertical-align: middle;
  pointer-events: none;
  overflow: visible;
}
.sunday-status-mark path { fill: currentColor; stroke: none; }
.sunday-status-mark:is([data-sunday-state="loading"], [data-sunday-state="paused"], [data-sunday-state="success"]) {
  color: var(--sunday-state-ink, var(--theme-state-ink, currentColor));
}
[data-sunday-state="loading"] path:not(:first-child) { opacity: .18; }
:is([data-sunday-state="notice"], [data-sunday-state="error"], [data-sunday-state="empty"]) path:nth-child(2) { opacity: .34; }
:is([data-sunday-state="notice"], [data-sunday-state="error"], [data-sunday-state="empty"]) path:nth-child(3) { opacity: .21; }

@media (prefers-reduced-motion: no-preference) {
  /* 说明：(连续改态由浏览器从屏幕当前形状接续，不推迟文字和按钮)。 */
  .sunday-status-mark path { transition: d 240ms cubic-bezier(.32,0,.18,1); }
  /* 说明：(元素顺序为顶、左、右；错开三分之一周期，亮度在相邻两面间交接)。 */
  [data-sunday-state="loading"] path { animation: sunday-relay 1.65s ease-in-out infinite; }
  [data-sunday-state="loading"] path:nth-child(2) { animation-delay: -.55s; }
  [data-sunday-state="loading"] path:nth-child(3) { animation-delay: -1.1s; }
}
@keyframes sunday-relay {
  0%, 100% { opacity: 1; }
  33.333333%, 66.666667% { opacity: .18; }
}
:global(.sunday-motion-preview-reduced .sunday-status-mark path) { animation: none; transition: none; }
@media (forced-colors: active) {
  .sunday-status-mark[data-sunday-state] path { opacity: 1; animation: none; transition: none; }
}
</style>
