<template>
  <div class="cu-capsule" :class="{ 'cu-capsule--paused': paused }">
    <!-- user:“内圆”+(外沿贴着屏幕四角保持直角，内侧收成圆弧，四角不是硬方框。) -->
    <div
      v-show="screenFrame"
      ref="frameEl"
      class="cu-screen-frame"
      :style="{ clipPath: frameClip }"
      aria-hidden="true"
    />

    <div class="cu-bar-slot">
      <div ref="barEl" class="cu-bar" role="status">
        <span class="cu-bar-ring" :class="{ 'cu-bar-ring--screen': screenFrame }" aria-hidden="true" />
        <!-- user:“左边加一个手机符号或者一个电脑符号”+(外部设备在左，Sunday 机器人紧随其后)。 -->
        <span v-if="sources.length" class="cu-bar-sources">
          <template v-for="source in sources" :key="source">
            <button
              v-if="sources.length > 1"
              class="cu-bar-btn"
              type="button"
              :data-control-source="source"
              :title="'仅结束' + sourceLabels[source]"
              :aria-label="'仅结束' + sourceLabels[source]"
              :disabled="source === 'sunday' ? agentStopping : externalStopping"
              @click="emit('stopSource', source)"
            >
              <component :is="sourceIcons[source]" :size="14" aria-hidden="true" />
            </button>
            <span v-else :data-control-source="source" role="img" :aria-label="sourceLabels[source]">
              <component :is="sourceIcons[source]" :size="14" aria-hidden="true" />
            </span>
          </template>
        </span>
        <span class="cu-bar-text">{{ label }}</span>
        <!-- user:“只留一个结束”+(胶囊里只保留结束按钮。) -->
        <button
          type="button"
          class="cu-bar-btn"
          :title="stopping ? '正在停止' : sources.length > 1 ? '全部结束' : '结束'"
          :aria-label="stopping ? '正在停止' : sources.length > 1 ? '全部结束' : '结束'"
          :disabled="stopping"
          @click="emit('stop')"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path
              d="M6.6 6.6l10.8 10.8M17.4 6.6L6.6 17.4"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              fill="none"
            />
          </svg>
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * 屏幕操作状态胶囊；屏幕级控制另外保留整圈 2px 呼吸边框。
 * 只画界面，不连后端、不做业务判断；覆盖层和预览页共用这一份。
 */
import { Bot, Monitor, Smartphone } from 'lucide-vue-next'
import type { ControlSource } from './controlSources'
import { onBeforeUnmount, onMounted, ref } from 'vue'

withDefaults(
  defineProps<{
    label?: string
    paused?: boolean
    sources?: ControlSource[]
    stopping?: boolean
    agentStopping?: boolean
    externalStopping?: boolean
    screenFrame?: boolean
  }>(),
  {
    label: '正在控制你的电脑',
    sources: () => ['sunday'],
    paused: false,
    screenFrame: true,
  },
)

const sourceIcons = { phone: Smartphone, computer: Monitor, sunday: Bot }
const sourceLabels = { phone: '手机远控', computer: '外部电脑远控', sunday: 'Sunday 操控' }

const emit = defineEmits<{
  (event: 'stop'): void
  (event: 'stopSource', source: ControlSource): void
}>()

/** 覆盖层要按胶囊位置开点击区域，所以把节点交给调用方量矩形。 */
const barEl = ref<HTMLDivElement | null>(null)
const frameEl = ref<HTMLDivElement | null>(null)

/** 边框线宽和四角内侧圆弧半径。 */
const STROKE = 2
const CORNER_RADIUS = 6

/**
 * 外方内圆：外圈是贴着屏幕四边的直角矩形，内圈是带圆角的矩形。
 * 两条子路径方向相反，nonzero 填充规则下自然挖空成一条 2px 的框，
 * 四角外侧保持贴住屏幕角，内侧收成圆弧。
 */
function buildFramePath(width: number, height: number): string {
  const radius = Math.max(
    0,
    Math.min(CORNER_RADIUS, Math.min(width, height) / 2 - STROKE),
  )
  const left = STROKE
  const top = STROKE
  const right = width - STROKE
  const bottom = height - STROKE
  const outer = `M 0 0 L ${width} 0 L ${width} ${height} L 0 ${height} Z`
  // 逆时针，和外圈方向相反，才能挖出中间的洞。
  const inner = [
    `M ${right - radius} ${top}`,
    `L ${left + radius} ${top}`,
    `A ${radius} ${radius} 0 0 0 ${left} ${top + radius}`,
    `L ${left} ${bottom - radius}`,
    `A ${radius} ${radius} 0 0 0 ${left + radius} ${bottom}`,
    `L ${right - radius} ${bottom}`,
    `A ${radius} ${radius} 0 0 0 ${right} ${bottom - radius}`,
    `L ${right} ${top + radius}`,
    `A ${radius} ${radius} 0 0 0 ${right - radius} ${top}`,
    'Z',
  ].join(' ')
  return `path("${outer} ${inner}")`
}

const frameClip = ref(buildFramePath(window.innerWidth, window.innerHeight))
let observer: ResizeObserver | null = null

function syncFrameClip(): void {
  const element = frameEl.value
  const width = element?.clientWidth || window.innerWidth
  const height = element?.clientHeight || window.innerHeight
  if (width < STROKE * 4 || height < STROKE * 4) return
  frameClip.value = buildFramePath(width, height)
}

onMounted(() => {
  syncFrameClip()
  if (typeof ResizeObserver === 'undefined') return
  observer = new ResizeObserver(() => syncFrameClip())
  if (frameEl.value) observer.observe(frameEl.value)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
})

defineExpose({ barEl })
</script>

<style scoped>
.cu-capsule {
  position: absolute;
  inset: 0;
  pointer-events: none;
  /* 流光角度由页面根节点统一驱动，胶囊继承同一个值，和光标、屏幕边框永远同相。 */
}

@property --cu-angle {
  syntax: '<angle>';
  initial-value: 0deg;
  /* 继承：父层跑一次流转，边框和胶囊拿到的角度永远同步，交界处不会一快一慢。 */
  inherits: true;
}

/* 整圈屏幕边框：2px 流光，和胶囊共用同一套颜色与节奏。 */
.cu-screen-frame {
  position: absolute;
  inset: 0;
  background: conic-gradient(
    from var(--cu-angle),
    #7b62c9,
    #2f8f84,
    #a4566d,
    #4f68b8,
    #7b62c9
  );
  /* 形状由外方内圆的裁剪路径给，这里只铺色和呼吸。 */
  animation: cu-capsule-breathe 2.8s ease-in-out infinite;
  pointer-events: none;
}

/* 胶囊横向居中槽位：不上 transform，避免 fixed 背景被降级成局部坐标系。 */
.cu-bar-slot {
  position: absolute;
  top: 8px;
  left: 0;
  right: 0;
  padding-inline: var(--space-2, 8px);
  display: flex;
  justify-content: center;
  pointer-events: none;
}

/* 四角同一条 G2 连续曲线，面色复用 Sunday 窗口胶囊的明暗主题令牌。 */
.cu-bar {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: var(--space-2, 8px);
  min-width: 0;
  max-width: 100%;
  height: 32px;
  padding: 0 7px 0 13px;
  border-radius: 24px / 16px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-window-capsule-fill, #0c0d10);
  color: var(--theme-main-text, #f2efeb);
  font-size: var(--type-sm, 12px);
  line-height: 1;
  letter-spacing: 0.01em;
  pointer-events: auto;
  user-select: none;
}

.cu-bar-ring {
  position: absolute;
  inset: 0;
  border: 1px solid color-mix(in srgb, currentColor 24%, transparent);
  border-radius: inherit;
  corner-shape: inherit;
  pointer-events: none;
}

/* 屏幕级胶囊仍与屏幕边框共用原有流光；窗口级只保留平面主题描边。 */
.cu-bar-ring--screen {
  border-color: transparent;
  background: conic-gradient(
      from var(--cu-angle),
      #7b62c9,
      #2f8f84,
      #a4566d,
      #4f68b8,
      #7b62c9
    )
    border-box;
  background-attachment: fixed;
  -webkit-mask:
    linear-gradient(#000 0 0) padding-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask:
    linear-gradient(#000 0 0) padding-box,
    linear-gradient(#000 0 0);
  mask-composite: exclude;
  animation: cu-capsule-breathe 2.8s ease-in-out infinite;
}

.cu-capsule--paused {
  animation-play-state: paused;
}

.cu-capsule--paused .cu-screen-frame,
.cu-capsule--paused .cu-bar-ring {
  animation-play-state: paused;
  opacity: 0.45;
}

.cu-bar-sources {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1, 4px);
  flex: none;
}

.cu-bar-sources svg { display: block; }

.cu-bar-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cu-bar-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: transparent;
  color: inherit;
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.cu-bar-btn svg {
  width: 13px;
  height: 13px;
  display: block;
}

.cu-bar-btn:disabled { opacity: 0.55; cursor: wait; }

.cu-bar-btn:not(:disabled):hover {
  background: color-mix(in srgb, currentColor 10%, transparent);
}

@keyframes cu-capsule-breathe {
  0%,
  100% {
    opacity: 0.72;
  }
  50% {
    opacity: 1;
  }
}

/* user:“梳理所有可见的组件、样式、布局、动效及交互”+(减少动态效果时也停止驱动边框渐变的父层动画)。 */
@media (prefers-reduced-motion: reduce) {
  .cu-capsule,
  .cu-screen-frame,
  .cu-bar-ring {
    animation: none;
  }
}
</style>
