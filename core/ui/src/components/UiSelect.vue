<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import '@/styles/sunday-motion.css'
import { t } from '@/i18n/index.ts'

import { Search  } from 'lucide-vue-next'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

defineOptions({ name: 'UiSelect' })

type SelectOption = {
  value: string
  label: string
  selectedLabel?: string
  secondary?: string
  meta?: string
  keywords?: string
  matchDetail?: (terms: string[]) => string | undefined
  match?: string
  utility?: boolean
  group?: string
  disabled?: boolean
  selected?: boolean
  separatorBefore?: boolean
  activeAccent?: boolean
}

const props = withDefaults(defineProps<{
  modelValue: string
  options: SelectOption[]
  placeholder?: string
  ariaLabel?: string
  searchPlaceholder?: string
  directory?: boolean
  inline?: boolean
  /**
   * Direction the menu prefers: 'down' (default) or 'up'. The menu flips to the
   * other side whenever the preferred one cannot hold it.
   */
  direction?: 'up' | 'down'
  /**
   * Menu alignment: 'right' forces right-aligned; 'left' forces left-aligned;
   * omitted → auto: the menu flips to whichever side keeps it inside the
   * viewport, so it never widens the page.
   */
  menuAlign?: 'left' | 'right'
  /** Menu width floor in px; 0 makes the menu exactly as wide as the trigger. */
  menuMinWidth?: number
  /** Fixed menu width in px; wins over the trigger width and is clamped to the viewport. */
  menuWidth?: number
  menuMaxHeight?: number
  hideArrow?: boolean
  disabled?: boolean
}>(), {
  menuMinWidth: 280,
  menuMaxHeight: 320,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'select-match': [value: string]
}>()

const open = ref(false)
const root = ref<HTMLElement | null>(null)
const triggerEl = ref<HTMLButtonElement | null>(null)
const menuEl = ref<HTMLElement | null>(null)
const searchEl = ref<HTMLInputElement | null>(null)
const search = ref('')

type MenuPlacement = {
  up: boolean
  alignRight: boolean
  left: number
  /** null when the menu hangs from its bottom edge (upward direction). */
  top: number | null
  bottom: number | null
  width: number
  maxHeight: number
}

const VIEWPORT_MARGIN = 8
const MENU_GAP = 6
const MENU_MIN_HEIGHT = 96

const placement = ref<MenuPlacement>({
  up: false,
  alignRight: false,
  left: 0,
  top: 0,
  bottom: null,
  width: 280,
  maxHeight: 320,
})
/** Height the placement is solved against; refreshed whenever the menu is measured. */
const naturalHeight = ref(0)
/**
 * False only for the frame the menu is measured in: the menu sits at its
 * preferred side and stays hidden, so even if that frame reached the screen the
 * user never sees it jump to the flipped side.
 */
const prepared = ref(false)
const menuVars = ref<Record<string, string>>({})

/**
 * The menu is teleported to body so no card can clip it, which drops the
 * scoped tokens the settings/plugins surfaces declare on their own root.
 * Copy the resolved values off the trigger at open time so the floating menu
 * keeps exactly the colours it had while rendered in place.
 */
// user:“确保视觉、功能和交互不退化”+(传送菜单时保留所在区域的配色与层级，避免被全屏编辑器遮住)
const MENU_SCOPED_VARS = ['--settings-control-solid', '--settings-control-text', '--ui-select-layer'] as const

function readScopedVars(): Record<string, string> {
  const element = triggerEl.value
  if (!element || typeof getComputedStyle !== 'function') return {}
  const computedStyle = getComputedStyle(element)
  const vars: Record<string, string> = {}
  for (const name of MENU_SCOPED_VARS) {
    const value = computedStyle.getPropertyValue(name).trim()
    if (value) vars[name] = value
  }
  return vars
}

function measureMenu(): number {
  const height = menuEl.value?.offsetHeight ?? 0
  return height > 0 ? height : props.menuMaxHeight
}

function resolvePlacement(height: number): MenuPlacement {
  const rect = triggerEl.value?.getBoundingClientRect()
  const viewportWidth = window.innerWidth
  const viewportHeight = window.innerHeight
  const anchor = rect ?? { left: 0, right: 0, top: 0, bottom: 0, width: 0 }
  const viewportWidthLimit = Math.max(120, viewportWidth - VIEWPORT_MARGIN * 2)
  const width = Math.min(props.menuWidth ?? Math.max(props.menuMinWidth, anchor.width), viewportWidthLimit)
  const spaceBelow = viewportHeight - anchor.bottom - MENU_GAP - VIEWPORT_MARGIN
  const spaceAbove = anchor.top - MENU_GAP - VIEWPORT_MARGIN
  // 首选方向放不下、另一侧更宽裕时翻转：卡片底缘的触发器不再探出视口。
  let up = props.direction === 'up'
  const fits = up ? spaceAbove >= height : spaceBelow >= height
  if (!fits) {
    const roomAbove = spaceAbove > spaceBelow
    if (up ? !roomAbove : roomAbove) up = !up
  }
  const maxHeight = Math.max(MENU_MIN_HEIGHT, Math.min(props.menuMaxHeight, up ? spaceAbove : spaceBelow))
  const alignRight = props.menuAlign === 'right'
    || (!props.menuAlign && anchor.left + width > viewportWidth - VIEWPORT_MARGIN)
  const left = alignRight ? anchor.right - width : anchor.left
  return {
    up,
    alignRight,
    left: Math.min(Math.max(VIEWPORT_MARGIN, left), Math.max(VIEWPORT_MARGIN, viewportWidth - VIEWPORT_MARGIN - width)),
    top: up ? null : anchor.bottom + MENU_GAP,
    bottom: up ? viewportHeight - anchor.top + MENU_GAP : null,
    width,
    maxHeight,
  }
}

const menuStyle = computed<Record<string, string>>(() => {
  const current = placement.value
  return {
    left: `${current.left}px`,
    top: current.top === null ? 'auto' : `${current.top}px`,
    bottom: current.bottom === null ? 'auto' : `${current.bottom}px`,
    width: `${current.width}px`,
    maxHeight: `${current.maxHeight}px`,
    visibility: prepared.value ? 'visible' : 'hidden',
    ...menuVars.value,
  }
})

function onViewportChange(): void {
  if (!open.value) return
  placement.value = resolvePlacement(naturalHeight.value)
}

function startTrackingViewport(): void {
  window.addEventListener('resize', onViewportChange)
  // 滚动事件不冒泡：只有捕获阶段能听到整版页面、卡片这类内部滚动容器。
  document.addEventListener('scroll', onViewportChange, true)
}

function stopTrackingViewport(): void {
  window.removeEventListener('resize', onViewportChange)
  document.removeEventListener('scroll', onViewportChange, true)
}

async function openMenu(): Promise<void> {
  search.value = ''
  menuVars.value = readScopedVars()
  naturalHeight.value = props.menuMaxHeight
  prepared.value = false
  placement.value = resolvePlacement(props.menuMaxHeight)
  open.value = true
  startTrackingViewport()
  await nextTick()
  if (!open.value) return
  naturalHeight.value = measureMenu()
  placement.value = resolvePlacement(naturalHeight.value)
  prepared.value = true
  await nextTick()
  if (open.value) {
    const enabled = enabledOptions()
    // Opening a populated ordinary picker must not silently move keyboard
    // selection to a different model or provider.
    const current = !props.directory ? enabled.find(option => option.classList.contains('active')) : undefined
    ;(searchEl.value || current || enabled[0])?.focus()
  }
}

function closeMenu(): void {
  open.value = false
  prepared.value = false
  stopTrackingViewport()
}

// user:“确保视觉、功能和交互不退化”+(保存或加载导致控件禁用时立即关闭浮层，防止继续选择)。
watch(() => props.disabled, disabled => {
  if (disabled && open.value) closeMenu()
}, { flush: 'sync' })

watch(
  () => props.options,
  () => {
    if (!open.value) return
    // user:“确保视觉、功能和交互不退化”+(选项异步消失或禁用时保留键盘入口，不自动改变选中值)。
    const focused = document.activeElement instanceof HTMLButtonElement && menuEl.value?.contains(document.activeElement)
      ? document.activeElement : null
    void nextTick(() => {
      if (!open.value) return
      naturalHeight.value = measureMenu()
      placement.value = resolvePlacement(naturalHeight.value)
      if (focused && (!focused.isConnected || focused.disabled)
        && (document.activeElement === focused || document.activeElement === document.body)) {
        ;(enabledOptions()[0] || searchEl.value || triggerEl.value)?.focus()
      }
    })
  },
  { deep: true },
)

const selectedLabel = computed(() => {
  const option = props.options.find((item) => item.value === props.modelValue)
  return option?.selectedLabel || option?.label?.replace(/^\s*-\s*/, '') || props.placeholder || t("未指定")
})

/** 触发器的状态类：强制侧与非强制侧（打开时按视口定）都如实反映。 */
const rootClasses = computed(() => ({
  open: open.value,
  'ui-select--inline': props.inline,
  'ui-select--up': placement.value.up,
  'ui-select--right': props.menuAlign === 'right' || (!props.menuAlign && placement.value.alignRight),
}))

// user:“让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(大量供应商时支持按名称和 ID 查找，仅在传入搜索占位时启用)。
const visibleOptions = computed<SelectOption[]>(() => {
  const terms = props.searchPlaceholder ? search.value.trim().toLowerCase().split(/\s+/).filter(Boolean) : []
  if (!terms.length) return props.options
  const primary: SelectOption[] = []
  const matches: SelectOption[] = []
  for (const option of props.options) {
    const text = option.keywords || [option.label, option.value].join(' ').toLowerCase()
    if (terms.every(term => text.includes(term))) {
      primary.push(option)
    } else {
      const match = option.matchDetail?.(terms)
      if (match) matches.push({ ...option, secondary: match, match })
    }
  }
  if (!props.directory) return primary
  const query = terms.join(' ')
  const exact = (item: SelectOption) => [item.label, item.value, item.match].some(text => text?.toLowerCase() === query)
  const byExact = (a: SelectOption, b: SelectOption) => Number(exact(b)) - Number(exact(a))
  return primary.sort(byExact).concat(matches.sort(byExact))
})
const resultCount = computed(() => visibleOptions.value.filter(option => !option.utility).length)

// user:“同时因数量激增，UI同步重做”+(只绘制首批结果，滚动续载；保留键盘操作的入口。)
const chunk = 40
const limit = ref(chunk)
watch([search, open, () => props.inline, () => props.options], () => {
  if (!props.directory) return
  limit.value = chunk
  if (menuEl.value) menuEl.value.scrollTop = 0
})
watch(() => props.inline, () => { if (open.value) closeMenu() })
function loadMore() {
  const el = menuEl.value
  if (props.directory && el && limit.value < visibleOptions.value.length
    && el.scrollTop + el.clientHeight >= el.scrollHeight - 80) limit.value += chunk
}
async function moreByKeyboard() {
  const before = enabledOptions().length
  limit.value += chunk
  await nextTick()
  enabledOptions()[before]?.focus()
}

const groupedOptions = computed(() => {
  const groups: Array<{ group: string; options: SelectOption[] }> = []
  const indexByGroup = new Map<string, number>()
  for (const option of props.directory ? visibleOptions.value.slice(0, limit.value) : visibleOptions.value) {
    const group = props.directory && search.value.trim() ? '' : option.group || ''
    let index = indexByGroup.get(group)
    if (index === undefined) {
      index = groups.length
      indexByGroup.set(group, index)
      groups.push({ group, options: [] })
    }
    groups[index].options.push(option)
  }
  return groups
})

function toggle() {
  if (props.disabled) return
  if (open.value) closeMenu()
  else void openMenu()
}

// user:“确保视觉、功能和交互不退化”+(共享下拉提供一致的键盘操作，禁用项不能获得焦点或被选择)
function enabledOptions(): HTMLButtonElement[] {
  return Array.from(menuEl.value?.querySelectorAll<HTMLButtonElement>('.ui-select-option:not(:disabled)') ?? [])
}

function onMenuKeydown(event: KeyboardEvent): void {
  if (event.isComposing) return
  // user:“确保视觉、功能和交互不退化”+(Tab 从触发器的位置继续前进，浮层关闭且不困住键盘焦点)
  if (event.key === 'Tab') {
    if (props.inline) return
    triggerEl.value?.focus()
    closeMenu()
    return
  }
  if (event.key === 'Escape') {
    if (props.inline && !search.value) return
    if (props.inline) { search.value = ''; searchEl.value?.focus() }
    event.preventDefault()
    event.stopPropagation()
    closeMenu()
    triggerEl.value?.focus()
    return
  }
  const inSearch = event.target === searchEl.value
  if (inSearch && event.key === 'Enter') {
    // A search field must never submit the surrounding settings form.
    event.preventDefault()
    if (props.directory) enabledOptions()[0]?.click()
    return
  }
  if (inSearch && event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  const options = enabledOptions()
  if (!options.length) return
  const current = options.indexOf(document.activeElement as HTMLButtonElement)
  let index: number
  if (event.key === 'ArrowDown') index = (current + 1) % options.length
  else if (event.key === 'ArrowUp' && current === 0 && searchEl.value) {
    event.preventDefault()
    searchEl.value.focus()
    return
  } else if (event.key === 'ArrowUp') index = (current <= 0 ? options.length : current) - 1
  else if (event.key === 'Home') index = 0
  else if (event.key === 'End') index = options.length - 1
  else return
  event.preventDefault()
  options[index]?.focus()
}

function selectOption(option: SelectOption) {
  if (props.disabled || option.disabled) return
  emit('update:modelValue', option.value)
  if (option.match) emit('select-match', option.match)
  if (props.inline) return
  closeMenu()
  triggerEl.value?.focus()
}

function onPointerDown(event: PointerEvent) {
  const target = event.target as Node | null
  if (!target) return
  if (root.value?.contains(target)) return
  // 菜单已传送到 body，不再包在 root 里，必须单独判定，否则点选项会先关掉菜单。
  if (menuEl.value?.contains(target)) return
  closeMenu()
}

onMounted(() => {
  document.addEventListener('pointerdown', onPointerDown)
})

onUnmounted(() => {
  document.removeEventListener('pointerdown', onPointerDown)
  stopTrackingViewport()
})
</script>

<template>
  <div ref="root" class="ui-select" :class="rootClasses">
    <button
      v-if="!inline"
      ref="triggerEl"
      class="ui-select-trigger" :class="{ 'has-choices': options.some(option => !option.disabled) }"
      type="button"
      :disabled="disabled"
      :aria-label="ariaLabel || t('当前选择：{0}', { 0: selectedLabel })"
      :title="directory ? selectedLabel : undefined"
      :aria-expanded="open"
      @click="toggle"
      @keydown.esc="open && onMenuKeydown($event)"
      @keydown.tab="open && closeMenu()"
    >
      <span>{{ selectedLabel }}</span>
      <span v-if="!hideArrow" class="ui-select-arrow"></span>
    </button>
    <!-- 菜单传送到 body：卡片（整版界面滚动区、右栏玻璃面）都有 overflow，
         就地展开会被裁掉。坐标按触发器实算，仍贴着触发器出现。 -->
    <Teleport to="body" :disabled="inline">
      <!-- user:“做”+(真实下拉使用共有浮层开合，关闭时立即退出交互)。 -->
      <Transition name="sunday-motion-fade" @before-leave="el => el.setAttribute('inert', '')">
        <div
          v-if="open || inline"
          ref="menuEl"
          class="ui-select-menu sunday-motion-popover"
          :class="{ 'ui-select-menu--up': placement.up, 'ui-select-menu--search': searchPlaceholder, 'ui-select-menu--inline': inline, 'ui-select-menu--directory': directory }"
          :style="inline ? undefined : menuStyle"
          @scroll="loadMore"
          @keydown="onMenuKeydown"
        >
          <div v-if="searchPlaceholder" class="ui-select-search-row">
            <Search v-if="directory" :size="15" aria-hidden="true" />
            <input
              ref="searchEl"
              v-model="search"
              class="ui-select-search"
              type="search"
              :placeholder="searchPlaceholder"
              :aria-label="searchPlaceholder"
              autocomplete="off"
              :disabled="disabled"
            />
            <span v-if="directory && resultCount" role="status">{{ resultCount }}</span>
          </div>
          <div v-if="searchPlaceholder && !visibleOptions.length" class="ui-select-group-label" role="status"><SundayStatus kind="empty">{{ t('无匹配结果') }}</SundayStatus></div>
          <div v-for="group in groupedOptions" :key="group.group || 'default'" class="ui-select-group">
            <div v-if="group.group" class="ui-select-group-label">{{ group.group }}</div>
            <button
              v-for="option in group.options"
              :key="option.value"
              class="ui-select-option"
              :class="{
                active: option.selected ?? option.value === modelValue,
                'active-accent': option.activeAccent,
                'separator-before': option.separatorBefore,
                disabled: option.disabled,
              }"
              type="button"
              :disabled="disabled || option.disabled"
              :aria-pressed="directory ? option.value === modelValue : (option.selected ?? option.value === modelValue)"
              :data-option-id="directory ? option.value : undefined"
              :data-secondary="option.secondary"
              :title="directory ? [option.label, option.secondary].filter(Boolean).join(' · ') : undefined"
              :tabindex="directory ? -1 : undefined"
              @click="selectOption(option)"
            >
              <span v-if="directory" class="ui-select-caption" :data-meta="option.meta"><span>{{ option.label }}</span></span>
              <template v-else>{{ option.label }}</template>
            </button>
          </div>
          <button
            v-if="directory && limit < visibleOptions.length"
            type="button"
            class="ui-select-more"
            @click="moreByKeyboard"
          >{{ t('显示更多') }}</button>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped src="../styles/ui-select.css"></style>
