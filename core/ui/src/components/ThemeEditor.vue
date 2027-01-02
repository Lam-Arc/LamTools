<template>
  <section ref="themeRootEl" class="theme-editor-root" data-ui-id="settings.theme-editor">
    <section ref="dialogEl" class="theme-editor-dialog theme-editor-dialog--inline" aria-labelledby="theme-editor-title">
          <header class="theme-editor-head">
            <div>
              <h2 id="theme-editor-title">{{ t("主题") }}</h2>
              <p>{{ t("主题和密度只影响当前 Sunday 界面。") }}</p>
            </div>
            <button class="btn btn--quiet" type="button" @click="$emit('reset-theme')">{{ t("恢复默认") }}</button>
          </header>

          <div class="theme-editor-scroll">
            <section class="theme-editor-section theme-editor-appearance">
              <div class="theme-section-copy">
                <strong>{{ t("外观") }}</strong>
                <span>{{ t("选择主题随系统变化、固定在一个模式，或按时段自动切换。") }}</span>
              </div>
              <!-- user:“确保视觉、功能和交互不退化”+(外观单选组保留原样式并支持键盘切换)。 -->
              <div class="theme-mode-options" role="radiogroup" :aria-label="t('外观模式')" @keydown="onRadioGroupKeydown">
                <button
                  v-for="mode in appearanceModes"
                  :key="mode.value"
                  class="theme-mode-option"
                  :class="{ 'is-active': themeMode === mode.value }"
                  type="button"
                  role="radio"
                  :aria-checked="themeMode === mode.value ? 'true' : 'false'"
                  :tabindex="themeMode === mode.value ? 0 : -1"
                  :data-theme-mode="mode.value"
                  @click="setThemeMode(mode.value)"
                >
                  <span aria-hidden="true" />
                  {{ mode.label }}
                </button>
              </div>
              <div v-if="themeMode === 'scheduled'" class="theme-schedule-options" data-theme-schedule>
                <label class="field">
                  <span>{{ t("浅色从") }}</span>
                  <input
                    type="time"
                    :value="themeSchedule.lightFrom"
                    :aria-label="t('浅色开始时间')"
                    data-theme-schedule-light
                    @change="updateThemeSchedule('lightFrom', ($event.target as HTMLInputElement).value)"
                  />
                </label>
                <label class="field">
                  <span>{{ t("深色从") }}</span>
                  <input
                    type="time"
                    :value="themeSchedule.darkFrom"
                    :aria-label="t('深色开始时间')"
                    data-theme-schedule-dark
                    @change="updateThemeSchedule('darkFrom', ($event.target as HTMLInputElement).value)"
                  />
                </label>
                <p class="theme-schedule-hint">{{ t("其余时间用另一个模式；跨天时段同样有效。") }}</p>
              </div>
            </section>

            <section class="theme-editor-section theme-editor-presets">
              <div class="theme-section-copy">
                <strong>{{ t("预设颜色") }}</strong>
                <span>{{ t("当前显示") }}{{ effectiveThemeMode === 'dark' ? t("深色") : t("浅色") }}{{ t("版本；切换后立即生效。") }}</span>
              </div>
              <div class="theme-preset-list" role="list">
                <button
                  v-for="preset in presets"
                  :key="preset.id"
                  class="theme-preset"
                  :class="{ 'is-active': isPresetActive(preset) }"
                  type="button"
                  role="listitem"
                  :data-theme-preset="preset.id"
                  @click="selectPreset(preset, $event.currentTarget as HTMLElement)"
                >
                  <span class="theme-preset-swatch" :style="presetBackdropStyle(preset)">
                    <i :style="presetMainStyle(preset)" />
                    <b :style="presetControlStyle(preset)" />
                  </span>
                  <span>{{ preset.name }}</span>
                  <em v-if="isPresetActive(preset)" :aria-label="t('当前主题')">✓</em>
                </button>
              </div>
            </section>

            <section class="theme-editor-section theme-editor-preview-section">
              <div class="theme-section-copy">
                <strong>{{ t("实时预览") }}</strong>
                <span>{{ t("主题会即时同步到当前 Sunday 界面。") }}</span>
              </div>
              <ThemePreview
                ref="previewEl"
                :backdrop-style="themePreviewStyle"
                :main-style="themePreviewMainStyle"
                :composer-style="themePreviewComposerStyle"
                :control-style="themePreviewControlStyle"
                :product-name="productName"
                :content-description="defaultUiText(contentDescription, 'Sunday 工作区')"
                :area-stops="previewAreaStops"
                interactive
                @select-area="openAreaPopover"
              />
            </section>

            <details class="theme-advanced">
              <summary>
                <span>
                  <strong>{{ t("高级调整") }}</strong>
                  <small>{{ t("颜色节点、透明度与界面密度") }}</small>
                </span>
              </summary>
              <div class="theme-advanced-content">
                <section class="theme-density-section">
                  <div class="theme-section-copy">
                    <strong>{{ t("界面密度") }}</strong>
                    <span>{{ t("调整内容区的信息密度。") }}</span>
                  </div>
                  <SundaySegmented
                    :model-value="density"
                    :options="densityOptions"
                    :label="t('界面密度')"
                    @update:model-value="$emit('update:density', $event)"
                  />
                  <div v-if="contentWidth" class="field theme-width-field">
                    <SundayRange
                      :model-value="contentWidth ?? 0"
                      :min="560"
                      :max="1120"
                      :step="20"
                      suffix="px"
                      :label="t('内容宽度')"
                      @update:model-value="$emit('update:content-width', Number($event))"
                    />
                  </div>
                </section>
                <section class="theme-process-icon-section">
                  <div class="theme-section-copy">
                    <strong>{{ t("图标色彩") }}</strong>
                    <span>{{ t("控制过程行前的常规、运行与完成图标；等待和错误仍使用状态色。") }}</span>
                  </div>
                  <label class="field color-field theme-process-icon-field">
                    <span class="theme-process-icon-sample" :style="{ color: processIconColor }" aria-hidden="true">
                      <i></i>
                    </span>
                    <span>
                      <input
                        :value="processIconColor"
                        type="color"
                        :aria-label="t('过程图标颜色')"
                        data-theme-process-icon-color
                        @change="$emit('update:process-icon-color', ($event.target as HTMLInputElement).value)"
                      />
                      <input
                        :value="processIconColor"
                        :aria-label="t('过程图标颜色十六进制值')"
                        @change="$emit('update:process-icon-color', ($event.target as HTMLInputElement).value)"
                      />
                    </span>
                  </label>
                </section>
                <div class="theme-area-list">
                  <section v-for="area in areas" :key="area.key" class="theme-area-row">
                    <button
                      class="theme-area-summary"
                      :class="{ 'is-expanded': activeArea === area.key }"
                      type="button"
                      :aria-expanded="activeArea === area.key ? 'true' : 'false'"
                      :data-theme-area="area.key"
                      @click="openAreaPopover(area.key)"
                    >
                      <span class="theme-area-summary-name">{{ area.label }}</span>
                      <em class="theme-area-mode" :data-theme-area-mode="area.key">{{ fillLabel(area.key) }}</em>
                      <span class="theme-area-nodes" :aria-label="t('{0}颜色节点', { 0: area.label })">
                        <span v-for="(stop, index) in getStops(area.key)" :key="`${stop.color}-${index}`" class="theme-area-node">
                          <i :style="{ background: stop.color }" />
                        </span>
                      </span>
                    </button>
                  </section>
                </div>
              </div>
            </details>
          </div>

    </section>
    <Teleport to="body">
      <Transition @enter="animateAreaPopoverEnter" @leave="animateAreaPopoverLeave">
        <div v-if="activeArea && activeAreaConfig" ref="areaPopoverOverlayEl" class="theme-area-popover-overlay">
          <section ref="areaPopoverEl" class="theme-area-popover" role="dialog" aria-modal="true" :aria-labelledby="`theme-area-popover-${activeArea}`">
            <header class="theme-area-popover-head">
              <div>
                <span>{{ t("详细调整") }}</span>
                <h3 :id="`theme-area-popover-${activeArea}`">{{ activeAreaConfig.label }}</h3>
              </div>
              <button class="theme-area-popover-close" type="button" data-theme-area-popover-close :aria-label="t('关闭详细调整')" @click="closeAreaPopover">×</button>
            </header>
            <ThemeAreaEditor
              :label="activeAreaConfig.label"
              :stops="getStops(activeArea)"
              :angle="getAngle(activeArea)"
              :opacity="getOpacity(activeArea)"
              :text-color="getTextColor(activeArea)"
              :show-opacity="activeAreaConfig.showOpacity"
              :fill-mode="getFillMode(activeArea)"
              :glass-level="getGlassLevel(activeArea)"
              :image="getImage(activeArea)"
              :image-fit="getImageFit(activeArea)"
              @update:stops="(stops) => $emit('update:stops', activeArea!, stops)"
              @update:angle="(angle) => $emit('update:angle', activeArea!, angle)"
              @update:opacity="(opacity) => $emit('update:opacity', activeArea!, opacity)"
              @update:text-color="(color) => $emit('update:text-color', activeArea!, color)"
              @update:fill-mode="(mode) => $emit('update:fill-mode', activeArea!, mode)"
              @update:glass-level="(level) => $emit('update:glass-level', activeArea!, level)"
              @update:image="(dataUrl) => $emit('update:image', activeArea!, dataUrl)"
              @update:image-fit="(fit) => $emit('update:image-fit', activeArea!, fit)"
              @add-stop="$emit('add-stop', activeArea!)"
              @remove-stop="(index) => $emit('remove-stop', activeArea!, index)"
              @sort-stops="$emit('sort-stops', activeArea!)"
            />
          </section>
        </div>
      </Transition>
    </Teleport>
  </section>
</template>

<script setup lang="ts">
import { defaultUiText } from '@/i18n/index.ts'

import { t } from '@/i18n/index.ts'

import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { gsap } from 'gsap'
import ThemeAreaEditor from '@/components/ThemeAreaEditor.vue'
import ThemePreview from '@/components/ThemePreview.vue'
import SundayRange from '@/components/SundayRange.vue'
import SundaySegmented from '@/components/SundaySegmented.vue'
import { themeAreaBackground, themeAreaFill, themeAreaGlass, themeForMode, DEFAULT_THEME_SCHEDULE, type ThemeArea, type ThemeFillMode, type ThemeGlassPreference, type ThemeImageFit, type ThemeMode, type ThemePreset, type ThemeSchedule, type ThemeStop } from '@/helpers/theme.ts'
import { useOutsidePointerDismiss } from '@/composables/useOutsidePointerDismiss.ts'
import { onRadioGroupKeydown } from '@/composables/radioGroupKeyboard.ts'

const props = withDefaults(defineProps<{
  productName?: string
  contentDescription?: string
  density: string
  densityOptions: Array<{ value: string; label: string }>
  contentWidth?: number
  themeMode?: ThemeMode
  themeSchedule?: ThemeSchedule
  effectiveThemeMode?: 'light' | 'dark'
  getStops: (area: ThemeArea) => ThemeStop[]
  getAngle: (area: ThemeArea) => number
  getOpacity: (area: ThemeArea) => number
  getTextColor: (area: ThemeArea) => string
  getFillMode: (area: ThemeArea) => ThemeFillMode
  getGlassLevel: (area: ThemeArea) => ThemeGlassPreference
  getImage: (area: ThemeArea) => string
  getImageFit: (area: ThemeArea) => ThemeImageFit
  processIconColor?: string
  presets: ThemePreset[]
  themePreviewStyle: Record<string, string>
  themePreviewMainStyle: Record<string, string>
  themePreviewComposerStyle: Record<string, string>
  themePreviewControlStyle: Record<string, string>
}>(), {
  productName: 'Sunday',
  contentDescription: 'Sunday 工作区',
  themeMode: 'system',
  themeSchedule: () => ({ ...DEFAULT_THEME_SCHEDULE }),
  effectiveThemeMode: 'dark',
  processIconColor: '#a693ff',
})

const emit = defineEmits<{
  'reset-theme': []
  'apply-preset': [preset: ThemePreset]
  'update:theme-mode': [mode: ThemeMode]
  'update:theme-schedule': [schedule: ThemeSchedule]
  'update:density': [value: string]
  'update:content-width': [value: number]
  'update:stops': [area: ThemeArea, stops: ThemeStop[]]
  'update:angle': [area: ThemeArea, angle: number]
  'update:opacity': [area: ThemeArea, value: number]
  'update:text-color': [area: ThemeArea, color: string]
  'update:fill-mode': [area: ThemeArea, mode: ThemeFillMode]
  'update:glass-level': [area: ThemeArea, level: ThemeGlassPreference]
  'update:image': [area: ThemeArea, dataUrl: string]
  'update:image-fit': [area: ThemeArea, fit: ThemeImageFit]
  'update:process-icon-color': [color: string]
  'add-stop': [area: ThemeArea]
  'remove-stop': [area: ThemeArea, index: number]
  'sort-stops': [area: ThemeArea]
}>()

const areas: Array<{ key: ThemeArea; label: string; showOpacity: boolean }> = [
  { key: 'backdrop', get label() { return t("背景板 / 侧边栏") }, showOpacity: false },
  { key: 'main', get label() { return t("主界面") }, showOpacity: true },
  { key: 'composer', get label() { return t("输入栏") }, showOpacity: true },
  { key: 'control', get label() { return t("控件") }, showOpacity: true },
]
const appearanceModes: Array<{ value: ThemeMode; label: string }> = [
  { value: 'system', get label() { return t("跟随系统") } },
  { value: 'light', get label() { return t("浅色") } },
  { value: 'dark', get label() { return t("深色") } },
  { value: 'scheduled', get label() { return t("定时切换") } },
]

const activeArea = ref<ThemeArea | null>(null)
const themeRootEl = ref<HTMLElement | null>(null)
const dialogEl = ref<HTMLElement | null>(null)
const previewEl = ref<InstanceType<typeof ThemePreview> | null>(null)
const areaPopoverOverlayEl = ref<HTMLElement | null>(null)
const areaPopoverEl = ref<HTMLElement | null>(null)
let motionContext: gsap.Context | null = null
let motionMedia: gsap.MatchMedia | null = null
let previewTween: gsap.core.Tween | null = null
let motionEnabled = false

const previewAreaStops = computed<Partial<Record<ThemeArea, ThemeStop[]>>>(() => Object.fromEntries(
  areas.map(({ key }) => [key, props.getStops(key)]),
))
const activeAreaConfig = computed(() => areas.find(({ key }) => key === activeArea.value) ?? null)

function presetTheme(preset: ThemePreset) {
  return themeForMode(preset, props.effectiveThemeMode)
}

function presetBackdropStyle(preset: ThemePreset) {
  return { background: themeAreaBackground(presetTheme(preset), 'backdrop') }
}

function presetMainStyle(preset: ThemePreset) {
  return { background: themeAreaBackground(presetTheme(preset), 'main') }
}

function presetControlStyle(preset: ThemePreset) {
  return { background: themeAreaBackground(presetTheme(preset), 'control') }
}

function fillLabel(area: ThemeArea): string {
  const fill = props.getFillMode(area)
  const fillText = t(fill === 'image' ? '图片' : fill === 'gradient' ? '渐变' : '纯色')
  const glass = props.getGlassLevel(area)
  if (glass === 'off') return fillText
  return `${fillText}·${glass === 'low' ? t('低透玻璃') : t('高透玻璃')}`
}

function isPresetActive(preset: ThemePreset) {
  const candidate = presetTheme(preset)
  return candidate.processIconColor === props.processIconColor && areas.every(({ key }) => {
    const stops = candidate[`${key}Stops` as keyof typeof candidate]
    const angle = candidate[`${key}Angle` as keyof typeof candidate]
    const text = candidate[`${key}Text` as keyof typeof candidate]
    const opacity = candidate[`${key}Opacity` as keyof typeof candidate]
    return JSON.stringify(stops) === JSON.stringify(props.getStops(key))
      && angle === props.getAngle(key)
      && text === props.getTextColor(key)
      && (key === 'backdrop' || opacity === props.getOpacity(key))
      && themeAreaFill(candidate, key) === props.getFillMode(key)
      && themeAreaGlass(candidate, key) === props.getGlassLevel(key)
  })
}

function setThemeMode(mode: ThemeMode) {
  emit('update:theme-mode', mode)
}

function updateThemeSchedule(key: keyof ThemeSchedule, value: string) {
  emit('update:theme-schedule', { ...props.themeSchedule, [key]: value })
}

function openAreaPopover(area: ThemeArea) {
  activeArea.value = area
}

function closeAreaPopover() {
  activeArea.value = null
}

useOutsidePointerDismiss({
  overlay: areaPopoverOverlayEl,
  card: areaPopoverEl,
  isActive: () => Boolean(activeArea.value && activeAreaConfig.value),
  onDismiss: closeAreaPopover,
})

function animateAreaPopoverEnter(element: Element, done: () => void) {
  const target = element as HTMLElement
  if (!motionEnabled || !motionContext) {
    done()
    return
  }
  const finish = () => {
    gsap.set(target, { clearProps: 'opacity,visibility,transform' })
    done()
  }
  motionContext.add(() => {
    gsap.killTweensOf(target)
    gsap.fromTo(
      target,
      { autoAlpha: 0, y: 8, scale: 0.98, transformOrigin: '50% 45%' },
      { autoAlpha: 1, y: 0, scale: 1, duration: 0.22, ease: 'back.out(1.05)', overwrite: 'auto', onComplete: finish, onInterrupt: finish },
    )
  })
}

function animateAreaPopoverLeave(element: Element, done: () => void) {
  const target = element as HTMLElement
  if (!motionEnabled || !motionContext) {
    done()
    return
  }
  const finish = () => {
    gsap.set(target, { clearProps: 'opacity,visibility,transform' })
    done()
  }
  motionContext.add(() => {
    gsap.killTweensOf(target)
    gsap.fromTo(
      target,
      { autoAlpha: 1, y: 0, scale: 1, transformOrigin: '50% 45%' },
      { autoAlpha: 0, y: 4, scale: 0.985, duration: 0.14, ease: 'power2.in', overwrite: 'auto', onComplete: finish, onInterrupt: finish },
    )
  })
}

function selectPreset(preset: ThemePreset, target: HTMLElement) {
  emit('apply-preset', preset)
  if (!motionEnabled || !motionContext) return
  motionContext.add(() => {
    gsap.fromTo(target, { scale: 0.96, transformOrigin: '50% 50%' }, { scale: 1, duration: 0.22, ease: 'back.out(1.15)', overwrite: 'auto', clearProps: 'transform' })
  })
}

function animatePreviewChange() {
  if (!motionEnabled || !motionContext) return
  const previews = [previewEl.value?.$el].filter((item): item is HTMLElement => item instanceof HTMLElement)
  if (!previews.length) return
  previewTween?.kill()
  motionContext.add(() => {
    previewTween = gsap.fromTo(previews, { autoAlpha: 0.72, scale: 0.992 }, { autoAlpha: 1, scale: 1, duration: 0.26, ease: 'power2.out', overwrite: 'auto', clearProps: 'opacity,visibility,transform' })
  })
}

watch([
  () => props.themePreviewStyle,
  () => props.themePreviewMainStyle,
  () => props.themePreviewComposerStyle,
  () => props.themePreviewControlStyle,
], async () => {
  await nextTick()
  animatePreviewChange()
})

onMounted(() => {
  if (!themeRootEl.value) return
  motionContext = gsap.context(() => {}, themeRootEl.value)
  motionMedia = gsap.matchMedia()
  motionMedia.add('(prefers-reduced-motion: no-preference)', () => {
    motionEnabled = true
    return () => { motionEnabled = false }
  })
})

onUnmounted(() => {
  previewTween?.kill()
  motionMedia?.revert()
  motionContext?.revert()
  previewTween = null
  motionMedia = null
  motionContext = null
})
</script>
