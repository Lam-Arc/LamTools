<template>
  <div class="full-area-column full-area-surface" :style="settingsThemeStyle">
    <SettingsShell
          :sections="sections"
          :title="t('插件')"
          :initial-section="props.initialSection"
          :settings-theme-style="settingsThemeStyle"
          :hide-nav="props.hideNav"
          :active-section="props.activeSection"
          @close="$emit('close')"
          @section-change="$emit('section-change', $event)"
        >
          <template #default="{ activeSection }">
            <section v-if="activeSection === 'plugins'" class="settings-panel">
              <CorePluginSystemEditor :request-rpc="props.requestRpc" :open-page-in-browser="props.openPageInBrowser" />
            </section>
            <section v-else-if="activeSection === 'skills'" class="settings-panel">
              <CoreSkillsEditor
                :request-rpc="props.requestRpc"
                @changed="$emit('capabilities-changed', false)"
              />
            </section>
            <section v-else-if="activeSection === 'hooks'" class="settings-panel">
              <KeepAlive>
                <CoreHooksEditor :request-rpc="props.requestRpc" />
              </KeepAlive>
            </section>
          </template>
    </SettingsShell>
  </div>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'

/**
 * PluginsShell — 与设置（CoreSettings）同级的插件管理全屏页。
 *
 * 插件 / 技能 / 钩子是插件管理体系的导航内页（用户共识）：
 * - 插件：唯一插件页（CorePluginSystemEditor，列表/启停/卸载/配置）
 * - 技能：系统级技能管理（CoreSkillsEditor，含 create-plugin / plugin-manager）
 * - 钩子：系统级 Hook 管理（CoreHooksEditor，逐条信任）
 * 复用 SettingsShell 骨架（同一 overlay/侧边栏布局 + --settings-* token）。
 */
import { computed, ref } from 'vue'
import SettingsShell from '@/components/SettingsShell.vue'
import { PLUGIN_SHELL_SECTIONS, type SettingsSection } from '@/components/settingsSections.ts'
import CorePluginSystemEditor from '@/components/CorePluginSystemEditor.vue'
import CoreSkillsEditor from '@/components/CoreSkillsEditor.vue'
import CoreHooksEditor from '@/components/CoreHooksEditor.vue'
import { type ThemeData } from '@/helpers/theme.ts'
import { settingsThemeVars } from '@/helpers/settingsTheme.ts'
import type { LamToolsTransport } from '@/transport/index.ts'

const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  transport: LamToolsTransport
  theme?: ThemeData | null
  /** Section to open on: a search hit for a skill lands on 技能, not 插件. */
  initialSection?: string
  /** Hide the built-in left nav: the host renders it in the workspace drawer. */
  hideNav?: boolean
  /** Controlled section from the host's drawer nav. */
  activeSection?: string
  /** user:“做全”+(插件管理内的入口也复用 Browser 标签)。 */
  openPageInBrowser?: boolean
}>()

const emit = defineEmits<{
  close: []
  'section-change': [id: string]
  'capabilities-changed': [refreshDesktop: boolean]
}>()


const sections = PLUGIN_SHELL_SECTIONS

// user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(多个页面使用同一主题映射)。
const settingsThemeStyle = computed(() => settingsThemeVars(props.theme))

</script>
