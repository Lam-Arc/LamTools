<script setup lang="ts">
/**
 * user:“全部统一以这个为示例 可复用化，可调参数为胶囊/卡片,填充颜色,是否玻璃”
 * +(消息气泡的唯一外壳：形状、填充、玻璃三个参数；排布与尺寸仍由宿主类负责，
 *   surface=false 时只做普通容器；用户和助手气泡不铺模拟光影，玻璃开关只控制真实背景模糊)。
 *
 * user:“这里的阴影为什么会有清晰边界？能够解决吗？”+
 * (backdrop-filter 会把投影一起纳入模糊层，纹理背景上就出现一块矩形硬边；
 *  所以投影留在外层 message-surface，模糊和填充放在内层 message-surface__body，
 *  两层分开后模糊层的边界不再包含投影)。
 *
 * user:“按对角线”+(玻璃边分界按元素宽高算角度：右上角 θ = atan2(w, h)，
 * 左下角是 180°+θ；用 ResizeObserver 把 θ 写进 --message-surface-edge-angle)。
 *
 * 材质配方在 styles/message-surface.css，这里只把 props 翻译成类名与 CSS 变量。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { relativeLuminance } from '@/helpers/theme.ts'
import { messageSurfaceEdgeAngle } from '@/helpers/messageSurfaceAngle.ts'

const props = withDefaults(
  defineProps<{
    /** card=28px 圆角卡片；capsule=高圆角胶囊 */
    shape?: 'card' | 'capsule'
    /** 填充颜色：任意 CSS 颜色；留空使用主题角色色 */
    fill?: string
    /** 是否玻璃：开=毛玻璃，关=实色填充 */
    glass?: boolean
    /** 是否套材质；关闭时只渲染容器，不产生任何气泡外观 */
    surface?: boolean
    /** 标记用户 / 助手消息，让伪造反光只留给非消息工具界面 */
    tone?: 'user' | 'assistant' | ''
  }>(),
  { shape: 'card', fill: '', glass: true, surface: true, tone: '' },
)

const surfaceStyle = computed(() => {
  if (!props.fill) return undefined
  const style: Record<string, string> = { '--message-surface-fill': props.fill }
  // 设置页的自选实色不能与当前主题文字撞色；Markdown 也从局部变量读色。
  if (props.tone && /^#[0-9a-f]{6}$/i.test(props.fill)) {
    style['--theme-main-text'] = relativeLuminance(props.fill) > 0.179 ? '#000000' : '#ffffff'
  }
  return style
})

const surfaceEl = ref<HTMLElement | null>(null)
let resizeObserver: ResizeObserver | null = null

function syncEdgeAngle(): void {
  const el = surfaceEl.value
  if (!el) return
  const { width, height } = el.getBoundingClientRect()
  const angle = messageSurfaceEdgeAngle(width, height)
  el.style.setProperty('--message-surface-edge-angle', `${angle.toFixed(2)}deg`)
}

onMounted(() => {
  // 消息没有斜面反光，不为每条消息读布局或注册尺寸观察器。
  if (!props.surface || props.tone) return
  syncEdgeAngle()
  if (typeof ResizeObserver === 'undefined') return
  resizeObserver = new ResizeObserver(syncEdgeAngle)
  if (surfaceEl.value) resizeObserver.observe(surfaceEl.value)
})

onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  resizeObserver = null
})
</script>

<template>
  <div
    v-if="surface"
    ref="surfaceEl"
    class="message-surface"
    :class="[
      `message-surface--${shape}`,
      glass ? 'message-surface--glass' : 'message-surface--solid',
      tone ? 'message-surface--chat' : 'message-surface--decorative',
    ]"
    :style="surfaceStyle"
  >
    <div class="message-surface__body">
      <slot />
    </div>
  </div>
  <div v-else>
    <slot />
  </div>
</template>
