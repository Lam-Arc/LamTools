<template>
  <div class="core-execution-controls composer-model-row">
    <slot name="leading" />
    <CoreRuntimeMenu
      v-if="showRuntimeMenu"
      :active-mode="activeMode"
      :active-mode-label="runtimeModeLabel"
      :mode-options="modeOptions"
      :hide-mode="hideMode"
      :permission-preset="permissionPreset"
      :disabled="disabled"
      @update:active-mode="$emit('update:activeMode', $event)"
      @update:permission-preset="$emit('update:permissionPreset', $event)"
    />
    <!-- 权限/模式芯片右侧的子代理活动位（只占位，激活与否由宿主决定）。 -->
    <slot name="runtime-indicator" />
    <slot name="after-runtime" />
    <CoreModelThinkingMenu
      :model-value="modelValue"
      :model-options="modelOptions"
      :model-loading="modelLoading"
      :allow-model-create="allowModelCreate"
      :local-model-ref="localModelRef"
      @manage-local-model="$emit('manage-local-model')"
      @add-model="$emit('add-model', $event)"
      :catalog-view="catalogView"
      :thinking-mode="thinkingMode"
      :thinking-mode-options="thinkingModeOptions"
      :shallow-thinking-enabled="shallowThinkingEnabled"
      :model-aria-label="defaultUiText(modelAriaLabel, '模型')"
      :thinking-aria-label="defaultUiText(thinkingAriaLabel, '思考模式')"
      :shallow-label="shallowLabel"
      :disabled="disabled"
      @update:model-value="$emit('update:modelValue', $event)"
      @update:catalog-view="$emit('update:catalogView', $event)"
      @update:thinking-mode="$emit('update:thinkingMode', $event)"
      @update:shallow-thinking-enabled="$emit('update:shallowThinkingEnabled', $event)"
    />
    <slot name="trailing" />
  </div>
</template>

<script setup lang="ts">
import { defaultUiText } from '@/i18n/index.ts'

import type {
  CorePermissionPreset,
  CoreModelCatalogView,
  CoreSelectOption,
  CoreThinkingMode,
  CoreThinkingModeOption,
} from '@/composer/execution.ts'
import CoreModelThinkingMenu from '@/components/CoreModelThinkingMenu.vue'
import CoreRuntimeMenu from '@/components/CoreRuntimeMenu.vue'

const props = withDefaults(defineProps<{
  modelValue?: string
  modelOptions?: CoreSelectOption[]
  /** 模型清单还没读到过：菜单要区分「正在加载」和「真的没有」。 */
  modelLoading?: boolean
  allowModelCreate?: boolean
  localModelRef?: string
  catalogView?: CoreModelCatalogView
  thinkingMode: CoreThinkingMode | string
  thinkingModeOptions: CoreThinkingModeOption[]
  shallowThinkingEnabled?: boolean
  activeMode?: string
  modeOptions?: CoreSelectOption[]
  permissionPreset?: CorePermissionPreset | string
  runtimeModeLabel?: string
  showRuntimeMenu?: boolean
  hideMode?: boolean
  disabled?: boolean
  modelAriaLabel?: string
  thinkingAriaLabel?: string
  shallowLabel?: string
  shallowTitle?: string
}>(), {
  modelValue: '',
  modelOptions: () => [],
  modelLoading: false,
  catalogView: 'provider',
  shallowThinkingEnabled: false,
  activeMode: '',
  modeOptions: () => [],
  permissionPreset: 'ask',
  runtimeModeLabel: '',
  showRuntimeMenu: true,
  hideMode: false,
  disabled: false,
  modelAriaLabel: '模型',
  thinkingAriaLabel: '思考模式',
  shallowLabel: 'Shallow',
  shallowTitle: 'Shallow thinking',
})

const emit = defineEmits<{
  'add-model': [providerId?: string]
  'manage-local-model': []
  'update:modelValue': [value: string]
  'update:catalogView': [value: CoreModelCatalogView]
  'update:thinkingMode': [value: string]
  'update:shallowThinkingEnabled': [value: boolean]
  'update:activeMode': [value: string]
  'update:permissionPreset': [value: CorePermissionPreset]
}>()
</script>

<style scoped>
.core-execution-controls.composer-model-row {
  min-width: 0;
  width: 100%;
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  gap: var(--space-1);
}

.core-execution-controls :deep(.core-runtime-menu),
.core-execution-controls :deep(.core-workspace-menu),
.core-execution-controls :deep(.core-model-thinking-menu) {
  min-width: 0;
  flex: 0 1 auto;
}

.core-execution-controls :deep(.core-model-thinking-menu) {
  margin-left: auto;
}

:global(.floating-composer:has(.core-execution-controls [data-core-runtime-menu]),
.floating-composer:has(.core-execution-controls [data-core-workspace-menu]),
.floating-composer:has(.core-execution-controls [data-core-model-thinking-menu])) {
  overflow: visible;
}
</style>
