<template>
  <Teleport to="body">
    <!-- user:“你去重做“新人引导” 先设计好引导流程然后再设计UI”+(先选服务，再显示所需字段，取密钥的入口与密钥输入放在一起。) -->
    <div class="onboarding-overlay" :class="{ 'onboarding-overlay--first': firstRun }" :style="overlayStyle">
      <section
        ref="dialog"
        class="onboarding-card"
        :class="{ 'onboarding-card--first': firstRun, 'onboarding-card--compact': compactSetup }"
        role="dialog"
        aria-modal="true"
        :aria-label="firstRun ? t('新人引导') : t('配置聊天模型')"
        :aria-busy="saving"
        tabindex="-1"
        @keydown.esc.stop="!firstRun && skip()"
        @keydown.tab="trapDialogTab"
      >
        <!-- user:“左白色背景‘直接开始’，右黑色背景白色控件多步”+(用入口图形和步骤轨道让两条路径一眼可辨。) -->
        <div v-if="firstRun && !compactSetup" class="onboarding-direct">
          <span class="onboarding-wordmark">Sunday</span>
          <div class="onboarding-direct-content">
            <span class="onboarding-entry-icon" aria-hidden="true"><LogIn :size="56" :stroke-width="1.4" /></span>
            <h1><span lang="zh-Hans">直接开始</span><span class="onboarding-heading-en" lang="en">Start now</span></h1>
            <!-- user:“稍后配置，直接开始”+(按钮直接说明跳过配置，去掉重复的说明段落)。 -->
            <div class="onboarding-language">
              <!-- user:“这里，要再配一个英语”+(非英文界面补上英文入口提示，不挤占下拉框宽度)。 -->
              <span class="onboarding-language-label">
                <Globe2 :size="15" aria-hidden="true" />
                <span>{{ t("界面语言") }}<small v-if="uiLanguage !== 'en'" lang="en">Language</small></span>
              </span>
              <UiSelect
                :model-value="selectedLanguage ?? uiLanguage"
                :options="languageOptions"
                :disabled="languageSaving"
                :menu-min-width="0"
                aria-label="Language / 语言"
                data-onboarding-language
                @update:model-value="selectLanguage"
              />
              <p v-if="languageError" class="onboarding-error" role="alert">{{ languageError }}</p>
            </div>
            <button class="btn btn--primary" type="button" :disabled="saving || languageSaving" data-onboarding-direct @click="skip">
              {{ t("稍后配置，直接开始") }} <ArrowRight :size="17" aria-hidden="true" />
            </button>
            <button v-if="voiceAvailable" type="button" class="btn btn--quiet onboarding-voice-entry"
              data-onboarding-voice-entry :disabled="saving || languageSaving" @click="openVoice(false)">
              <AudioLines :size="17" aria-hidden="true" />{{ t('语音设置') }}
            </button>
          </div>
        </div>
        <!-- user:“后续白屏缩小为一个‘快速开始’圆形按钮即可”+(后续配置用完整宽度，保留圆形退出入口。) -->
        <button
          v-if="compactSetup && !voiceOpen"
          class="btn btn--primary onboarding-quick-start"
          type="button"
          :disabled="saving"
          data-onboarding-quick-start
          @click="skip"
        ><LogIn :size="18" aria-hidden="true" />{{ t("快速开始") }}</button>

        <div class="onboarding-setup">
          <div class="onboarding-setup-content">
            <ol v-if="firstRun" class="onboarding-steps" :aria-label="t('配置进度')">
              <li :aria-current="!modelConfigured && !voiceOpen ? 'step' : undefined" :class="{ 'is-complete': modelConfigured }">
                <span><Check v-if="modelConfigured" :size="19" /><KeyRound v-else :size="19" /></span>{{ t("模型") }}
              </li>
              <li :aria-current="modelConfigured && !voiceOpen ? 'step' : undefined">
                <span><SlidersHorizontal :size="19" /></span>{{ t("偏好") }}
              </li>
              <li v-if="voiceAvailable" :aria-current="voiceOpen ? 'step' : undefined">
                <span><AudioLines :size="19" /></span>{{ t('语音') }}
              </li>
            </ol>
            <header v-if="voiceOpen" class="onboarding-header">
              <span class="onboarding-icon" aria-hidden="true"><AudioLines :size="20" /></span>
              <div>
                <h2 ref="voiceHeading" tabindex="-1">{{ t('语音设置') }}</h2>
                <p class="onboarding-hint">{{ t('下载语音模块，在本机听写和播报。也可以稍后在设置里下载。') }}</p>
              </div>
            </header>
            <header v-else-if="!localOpen" class="onboarding-header" aria-live="polite">
              <span class="onboarding-icon" aria-hidden="true"><KeyRound :size="20" /></span>
              <div>
                <h2 v-if="firstRun">
                  <span lang="zh-Hans">{{ modelConfigured ? "代理偏好" : "连接第一个模型" }}</span>
                  <span class="onboarding-heading-en" lang="en">{{ modelConfigured ? "Agent preferences" : "Connect your first model" }}</span>
                </h2>
                <h2 v-else>{{ t("配置聊天模型") }}</h2>
                <p class="onboarding-hint">{{ modelConfigured
                  ? t("这些偏好适用于整个工作台，可随时在设置中调整。")
                  : hasSplitNative() ? t("选择已有账号的服务，或在这台电脑上运行模型。")
                  : t("选择你已有账号的服务，或添加兼容 OpenAI 接口的服务。") }}</p>
              </div>
            </header>

            <!-- (首次使用可直接部署本地模型，再进入原有偏好设置。) -->
            <template v-if="voiceOpen">
              <OnboardingVoiceSetup />
              <div class="onboarding-actions onboarding-voice-actions">
                <button class="btn btn--quiet" type="button" @click="backFromVoice">{{ t('返回') }}</button>
                <button class="btn btn--primary" type="button" data-onboarding-voice-finish @click="finishVoice">
                  {{ t('开始使用') }} <ArrowRight :size="16" aria-hidden="true" />
                </button>
              </div>
            </template>
            <div v-else-if="readyLanding" class="onboarding-actions">
              <button
                class="btn btn--primary"
                type="button"
                :disabled="languageSaving"
                data-onboarding-continue-setup
                @click="setupStarted = true"
              >{{ t("继续配置") }} <ArrowRight :size="16" aria-hidden="true" /></button>
            </div>
            <div v-else-if="!onPreferences && localOpen">
              <DesktopLocalModels :first-run="firstRun" :save="saveLocal" @close="backToPresets" />
            </div>
            <form v-else-if="!onPreferences" class="onboarding-form" @submit.prevent="submitProvider">
              <div class="field">
                <span>{{ t("模型服务") }}</span>
                <!-- user:“你自行优化吧”+(自定义服务和预设都在首行可见，切换回预设直接打开列表。) -->
                <div class="onboarding-provider-choice" :class="{ 'onboarding-provider-choice--split': firstRun }">
                  <span v-if="firstRun && customService" class="onboarding-custom-service">
                    <Check :size="16" aria-hidden="true" />{{ t("自定义（兼容 OpenAI）") }}
                  </span>
                  <UiSelect
                    v-else
                    :model-value="presetId"
                    :options="presetOptions"
                    :placeholder="t('请选择模型服务')"
                    :aria-label="t('模型服务')"
                    :disabled="saving || languageSaving"
                    data-onboarding-preset
                    directory
                    :menu-max-height="420"
                    :menu-min-width="390"
                    :search-placeholder="t('搜索供应商、网址或模型 ID')"
                    @select-match="presetModelId = $event"
                    @update:model-value="onPresetChange"
                  />
                  <button
                    v-if="firstRun && customService"
                    class="btn btn--secondary onboarding-alternate"
                    type="button"
                    :disabled="saving || languageSaving"
                    data-onboarding-back-to-presets
                    @click="returnToPresets"
                  ><ChevronDown :size="15" aria-hidden="true" />{{ t("选择预设") }}</button>
                  <button
                    v-else-if="firstRun"
                    class="btn btn--secondary onboarding-alternate"
                    type="button"
                    :disabled="saving || languageSaving"
                    data-onboarding-custom
                    @click="chooseCustomService"
                  ><Plus :size="15" aria-hidden="true" />{{ t("自定义服务") }}</button>
                </div>
              </div>

              <button
                v-if="hasSplitNative()" class="btn btn--secondary" type="button" data-local-models
                :disabled="saving || languageSaving" @click="setupStarted = true; localOpen = true"
              ><Cpu :size="16" aria-hidden="true" />{{ t('本地模型') }}</button>

              <div v-if="editableService" class="onboarding-service-fields" :class="{ 'onboarding-service-fields--compact': customService && firstRun }">
                <label class="field">{{ t("服务名称") }}
                  <input v-model.trim="providerName" type="text" placeholder="DeepSeek" required :readonly="saving" data-onboarding-provider-name />
                </label>
                <label v-if="customService && firstRun" class="field">{{ t("模型 ID") }}
                  <input v-model.trim="customModelId" type="text" placeholder="example-chat" required :readonly="saving" data-onboarding-model-id />
                </label>
                <label class="field onboarding-service-address">{{ t("服务地址") }}
                  <input v-model.trim="providerBaseUrl" type="url" placeholder="https://api.example.com/v1" required :readonly="saving" data-onboarding-provider-base-url />
                  <small v-if="hasProviderUrlPlaceholder(providerBaseUrl)">{{ t('请将接口地址中的占位符替换为实际值') }}</small>
                </label>
                <label v-if="customService && !firstRun" class="field">{{ t("模型 ID") }}
                  <input v-model.trim="customModelId" type="text" :placeholder="t('填写服务商提供的模型 ID')" required :readonly="saving" data-onboarding-model-id />
                </label>
              </div>
              <label v-if="selectedPreset?.deploymentRequired" class="field">{{ t('部署名称') }}
                <input v-model.trim="deploymentName" type="text" required :placeholder="t('填写服务商控制台中的部署名称')" :readonly="saving" data-onboarding-provider-deployment />
              </label>
              <label v-if="selectedPreset?.tenantField" class="field">{{ tenantLabel(selectedPreset) }}
                <input v-model.trim="tenantValue" type="text" required :readonly="saving" data-onboarding-tenant />
                <small v-if="tenantValue && !validTenant(tenantValue)">{{ t('以字母或数字开头，可含点、下划线和短横线，最多 128 位') }}</small>
              </label>
              <label v-if="customService" class="field">{{ t('接口类型') }}
                <UiSelect v-model="customApiType" :options="PROVIDER_API_TYPES" :aria-label="t('接口类型')" :disabled="saving" />
              </label>
              <div v-if="selectedPreset && !selectedPreset.deploymentRequired && (presetModelOptions.length > 1 || !selectedPreset.defaultModelId)" class="field">
                <span>{{ t("模型") }}</span>
                <UiSelect v-model="presetModelId" :options="presetModelOptions" data-onboarding-model :placeholder="t('选择模型')" directory :search-placeholder="t('搜索模型 ID')" :aria-label="t('模型')" :disabled="saving" />
              </div>

              <div v-if="presetId" class="field">
                <label class="field">{{ credentialLabel(selectedPreset) }}
                  <input v-model="apiKey" type="password" autocomplete="new-password" required :readonly="saving" data-onboarding-api-key />
                </label>
                <div v-if="selectedPreset?.apiKeyUrl || selectedPreset?.docsUrl" class="onboarding-links">
                  <a v-if="selectedPreset.apiKeyUrl" :href="selectedPreset.apiKeyUrl" @click.prevent="openExternalUrl(selectedPreset.apiKeyUrl)">{{ t("获取 API Key") }}</a>
                  <a v-if="selectedPreset.docsUrl" :href="selectedPreset.docsUrl" @click.prevent="openExternalUrl(selectedPreset.docsUrl)">{{ t("服务文档") }}</a>
                </div>
              </div>

              <p v-if="error" class="onboarding-error" role="alert">{{ error }}</p>
              <div class="onboarding-actions">
                <button v-if="!firstRun" class="btn btn--quiet" type="button" :disabled="saving" data-onboarding-skip @click="skip">{{ t("稍后配置") }}</button>
                <button class="btn btn--primary" type="submit" :disabled="saving || !canSubmit" :title="firstRun ? t('这里只检查模型列表，不发送聊天请求。服务没有模型列表时，可先保存，实际可用性以聊天为准。') : undefined" data-onboarding-submit>
                  {{ saving ? (firstRun ? t("正在检查并保存…") : t("保存中…")) : firstRun ? t("验证并继续") : t("保存模型") }}
                  <ArrowRight v-if="firstRun" :size="16" aria-hidden="true" />
                </button>
              </div>
            </form>
            <form v-else class="onboarding-form" data-onboarding-preferences @submit.prevent="finishPreferences">
              <!-- user:“不是针对第一个对话的设置”+(第二步调整代理和工作台的全局偏好。) -->
              <p v-if="preferencesLoading" class="onboarding-hint" role="status">{{ t("加载中…") }}</p>
              <template v-else-if="preferences">
                <div class="field">
                  <span>{{ t("默认审批") }}</span>
                  <UiSelect
                    :model-value="preferences.permissionPreset" :options="permissionOptions" :aria-label="t('默认审批')" :disabled="saving"
                    @update:model-value="preferences.permissionPreset = normalizeCorePermissionPreset($event)"
                  />
                  <p class="onboarding-hint onboarding-preference-hint">{{ CORE_PERMISSION_PRESET_DESCRIPTIONS[preferences.permissionPreset] }}</p>
                </div>
                <label class="field">{{ t("全局约束") }}
                  <textarea v-model="preferences.instructions" rows="3" :readonly="saving" data-onboarding-instructions
                    :placeholder="t('例如：用中文回复，并在修改文件前说明计划。')" />
                </label>
                <div class="onboarding-memory" data-onboarding-memory>
                  <div>
                    <span>{{ t("主动记忆") }}</span>
                    <p class="onboarding-hint onboarding-preference-hint">{{ t("自动整理记忆，并在会话中使用。") }}</p>
                  </div>
                  <SundaySwitch v-model="preferences.memoryEnabled" :label="t('主动记忆')" :disabled="saving" />
                </div>
              </template>
              <p v-if="preferenceError" class="onboarding-error" role="alert">{{ preferenceError }}</p>
              <div class="onboarding-actions">
                <button v-if="!preferences && preferenceError" class="btn btn--secondary" type="button" @click="readPreferences">{{ t("重试") }}</button>
                <button v-else class="btn btn--primary" type="submit" :disabled="saving || !preferences">
                  {{ saving ? t("保存中…") : (voiceAvailable ? t("下一步：语音") : t("完成配置")) }} <ArrowRight :size="16" aria-hidden="true" />
                </button>
              </div>
            </form>
          </div>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, AudioLines, Check, ChevronDown, Cpu, Globe2, KeyRound, LogIn, Plus, SlidersHorizontal } from 'lucide-vue-next'
import '@/styles/sunday-controls.css'
import { trapDialogTab } from '@/composables/trapDialogTab.ts'
import { isUiLanguage, t, UI_LANGUAGES, uiLanguage, type UiLanguage } from '@/i18n/index.ts'
import { CORE_PERMISSION_PRESET_DESCRIPTIONS, CORE_PERMISSION_PRESET_LABELS, normalizeCorePermissionPreset } from '@/composer/execution.ts'
import { inferKnownModel, inferredModelExtra, presetWithDefaultModel, PROVIDER_PRESETS } from '@/data/provider-presets.ts'
import { themeToCSSVars, type ThemeData } from '@/helpers/theme.ts'
import { openExternalUrl } from '@/helpers/openUrl.ts'
import DesktopLocalModels from '@/components/DesktopLocalModels.vue'
import OnboardingVoiceSetup from '@/components/OnboardingVoiceSetup.vue'
import { hasSplitNative } from '@/split/native'
import UiSelect from '@/components/UiSelect.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import type { FirstRunAgentPreferences } from '@/firstRun/agentPreferences.ts'
import type { CoreSettingsProviderPayload } from '@/components/model-catalog/types'
import { withProviderPresetModels } from '@/data/providerSetup'
import {
  credentialLabel, explicitManualProfile, manualProfileDefaults, hasProviderUrlPlaceholder, initialTenant,
  providerBrowseOptions, providerModelOptions, PROVIDER_API_TYPES, tenantLabel, validTenant,
} from '@/helpers/providerTemplateEntry'

const props = defineProps<{
  theme: ThemeData
  save: (payload: CoreSettingsProviderPayload & { onboarding_request_id?: string }) => Promise<void>
  firstRun?: boolean
  modelReady?: boolean
  saveLanguage?: (locale: UiLanguage) => Promise<void>
  loadPreferences?: () => Promise<FirstRunAgentPreferences>
  savePreferences?: (next: FirstRunAgentPreferences, initial: FirstRunAgentPreferences) => Promise<void>
}>()
const emit = defineEmits<{ skip: []; finish: [] }>()

const dialog = ref<HTMLElement | null>(null)
const presetId = ref('')
const presetModelId = ref('')
const deploymentName = ref('')
const tenantValue = ref('')
const customApiType = ref('openai')
const providerName = ref('')
const providerBaseUrl = ref('')
const customModelId = ref('')
const apiKey = ref('')
const saving = ref(false)
const error = ref('')
const modelSaved = ref(false)
const localOpen = ref(false)
const setupStarted = ref(false)
const voiceOpen = ref(false)
const voiceHeading = ref<HTMLElement>()
const voiceAvailable = computed(() => props.firstRun && hasSplitNative()
  && typeof navigator !== 'undefined' && (/^Win/i.test(navigator.platform) || /Windows/i.test(navigator.userAgent))
  && !/Android/i.test(navigator.userAgent))
let voiceAfterPreferences = false
let voiceOpener: HTMLElement | null = null
const compactSetup = computed(() => props.firstRun && (setupStarted.value || voiceOpen.value))
const modelConfigured = computed(() => props.firstRun && (modelSaved.value || props.modelReady))
const readyLanding = computed(() => modelConfigured.value && !compactSetup.value)
const onPreferences = computed(() => modelConfigured.value && compactSetup.value)
const preferences = ref<FirstRunAgentPreferences>()
let initialPreferences: FirstRunAgentPreferences | undefined
const preferencesLoading = ref(false)
const preferenceError = ref('')
const languageOptions = [...UI_LANGUAGES]
const selectedLanguage = ref<UiLanguage>()
const languageSaving = ref(false)
const languageError = ref('')
const permissionOptions = computed(() => (['ask', 'auto', 'full_access'] as const).map(value => ({
  value, label: CORE_PERMISSION_PRESET_LABELS[value],
})))
let requestId: string | undefined
let opener: HTMLElement | null = null

const overlayStyle = computed(() => ({ ...themeToCSSVars(props.theme) }))
const presetOptions = computed(() => [
  ...(props.firstRun ? [] : [{ value: 'custom', label: t('自定义接口'), utility: true }]),
  ...providerBrowseOptions(PROVIDER_PRESETS),
])
const selectedPreset = computed(() => PROVIDER_PRESETS.find(preset => preset.id === presetId.value))
// user:“优选一些模型启用，其他默认不启用”+(首屏可搜全部型号，没有精选时让用户主动选择。)
const presetModelOptions = computed(() => providerModelOptions(selectedPreset.value))
// user:“开局的引导体验极差且有bug”+(先选服务，只有自定义服务才需要填写模型 ID。)
const customService = computed(() => presetId.value === 'custom')
const editableService = computed(() => customService.value || selectedPreset.value?.baseUrlEditable
  || hasProviderUrlPlaceholder(selectedPreset.value?.baseUrl || ''))
const canSubmit = computed(() => Boolean(
  providerName.value && providerBaseUrl.value && !hasProviderUrlPlaceholder(providerBaseUrl.value) && apiKey.value.trim()
  && (!selectedPreset.value?.tenantField || validTenant(tenantValue.value))
  && (!selectedPreset.value?.deploymentRequired || deploymentName.value.trim())
  && (!selectedPreset.value?.directory || selectedPreset.value.deploymentRequired || presetModelId.value)
  && (selectedPreset.value || (customService.value && customModelId.value)),
))

function onPresetChange(value: string) {
  if (presetId.value === value) return
  if (props.firstRun && value) setupStarted.value = true
  presetId.value = value
  providerName.value = selectedPreset.value?.name || ''
  providerBaseUrl.value = selectedPreset.value?.baseUrl || ''
  customModelId.value = ''
  presetModelId.value = selectedPreset.value?.deploymentRequired ? '' : selectedPreset.value?.defaultModelId || ''
  deploymentName.value = ''
  tenantValue.value = initialTenant(selectedPreset.value)
  customApiType.value = 'openai'
  apiKey.value = selectedPreset.value?.defaultApiKey || ''
  error.value = ''
}

async function chooseCustomService() {
  onPresetChange('custom')
  await nextTick()
  dialog.value?.querySelector<HTMLInputElement>('[data-onboarding-provider-name]')?.focus()
}

async function returnToPresets() {
  onPresetChange('')
  await nextTick()
  const trigger = dialog.value?.querySelector<HTMLButtonElement>('[data-onboarding-preset] button')
  trigger?.focus()
  trigger?.click()
}

// user:“该修就修”+(不改表单就重试同一笔保存，改变内容后才生成新编号。)
watch([presetId, presetModelId, providerName, providerBaseUrl, customModelId, apiKey, deploymentName, tenantValue, customApiType], () => {
  requestId = undefined
  error.value = ''
}, { flush: 'sync' })

async function submitProvider() {
  if (saving.value || !canSubmit.value) return
  const preset = selectedPreset.value && presetWithDefaultModel(selectedPreset.value, presetModelId.value)
  let payload: CoreSettingsProviderPayload & { onboarding_request_id?: string } = {
    name: providerName.value,
    api_type: preset?.apiType || customApiType.value,
    base_url: providerBaseUrl.value,
    api_key: apiKey.value.trim(),
  }
  if (props.firstRun) payload.onboarding_request_id = requestId ??= crypto.randomUUID()
  if (preset) {
    payload = withProviderPresetModels(
      { ...payload, extra: { ...preset.extra, adapter_profile_id: preset.adapterProfile } },
      preset, preset.deploymentRequired ? deploymentName.value.trim() : presetModelId.value,
      preset.tenantField ? tenantValue.value : undefined,
    )
  } else {
    // user:“最好别看命名，去看 iD”+(按模型 ID 预填参数，原样保存用户输入的 ID。)
    const known = inferKnownModel(customModelId.value, providerBaseUrl.value)
    const manualProfile = explicitManualProfile(customApiType.value)
    if (manualProfile) payload.extra = manualProfileDefaults(customApiType.value, providerBaseUrl.value)
    payload.models = [{
      provider_id: '',
      model_id: customModelId.value,
      display_name: customModelId.value,
      context_window: known?.contextWindow ?? 0,
      max_output_tokens: known?.maxOutputTokens ?? 4096,
      thinking_supported: known?.thinkingSupported ?? false,
      thinking_budget: known?.thinkingBudget ?? 0,
      temperature: known?.temperature ?? 0,
      ...(known ? {
        capability: known.extra?.capability === 'multimodal' ? 'multimodal' : 'text',
        ...(!manualProfile ? { extra: inferredModelExtra(known) } : {}),
      } : {}),
      is_default: true,
    }]
  }

  error.value = ''
  saving.value = true
  try {
    await props.save(payload)
    modelConnected()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    saving.value = false
  }
}

function modelConnected() {
  localOpen.value = false
  if (props.firstRun) {
    modelSaved.value = true
    apiKey.value = ''
  } else emit('finish')
}

async function saveLocal(payload: CoreSettingsProviderPayload & { onboarding_request_id?: string }) {
  saving.value = true
  try {
    await props.save(payload)
    modelConnected()
  } finally { saving.value = false }
}

function backToPresets() {
  localOpen.value = false
  void nextTick(() => dialog.value?.querySelector<HTMLElement>('[data-local-models]')?.focus())
}

async function selectLanguage(value: string) {
  if (!isUiLanguage(value) || languageSaving.value || value === (selectedLanguage.value ?? uiLanguage.value)) return
  languageSaving.value = true
  languageError.value = ''
  try {
    await props.saveLanguage?.(value)
    selectedLanguage.value = value
  } catch (cause) {
    languageError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    languageSaving.value = false
  }
}

async function readPreferences() {
  preferencesLoading.value = true
  preferenceError.value = ''
  try {
    initialPreferences = props.loadPreferences
      ? await props.loadPreferences()
      : { permissionPreset: 'auto', instructions: '', memoryEnabled: true }
    preferences.value = { ...initialPreferences }
  } catch (cause) {
    preferenceError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    preferencesLoading.value = false
    await nextTick()
    dialog.value?.querySelector<HTMLElement>('[data-onboarding-preferences] button:not(:disabled)')?.focus()
  }
}

async function finishPreferences() {
  if (saving.value || !preferences.value || !initialPreferences) return
  saving.value = true
  preferenceError.value = ''
  try {
    await props.savePreferences?.({ ...preferences.value }, initialPreferences)
    if (voiceAvailable.value) await openVoice(true)
    else emit('finish')
  } catch (cause) {
    preferenceError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    saving.value = false
  }
}

watch(onPreferences, (shown) => { if (shown) void readPreferences() }, { immediate: true })

async function openVoice(afterPreferences: boolean) {
  voiceAfterPreferences = afterPreferences
  voiceOpener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  voiceOpen.value = true
  await nextTick()
  voiceHeading.value?.focus()
}

async function backFromVoice() {
  voiceOpen.value = false
  await nextTick()
  if (voiceOpener?.isConnected) voiceOpener.focus()
  else dialog.value?.querySelector<HTMLElement>(voiceAfterPreferences
    ? '[data-onboarding-preferences] button[type=submit]' : '[data-onboarding-voice-entry]')?.focus()
}

function finishVoice() {
  if (voiceAfterPreferences) emit('finish')
  else skip()
}

function skip() {
  if (!saving.value) emit('skip')
}

onMounted(() => {
  opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.focus()
})
onBeforeUnmount(() => {
  void nextTick(() => {
    if (opener?.isConnected) opener.focus()
  })
})
</script>

<style scoped>
.onboarding-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal);
  --ui-select-layer: var(--z-fullscreen);
  display: grid;
  place-items: center;
  padding: var(--space-4);
  background: color-mix(in srgb, var(--theme-backdrop-text) 20%, transparent);
}

.onboarding-card {
  width: min(100%, 500px);
  max-height: 100%;
  overflow: auto;
  padding: var(--space-6);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-lg);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
  color: var(--theme-main-text);
  box-shadow: var(--shadow-lg);
  outline: none;
}

.onboarding-card h2 {
  margin: 0;
  font-size: 20px;
}

.onboarding-header {
  display: flex;
  align-items: start;
  gap: var(--space-3);
  margin-bottom: var(--space-5);
}

.onboarding-icon {
  display: grid;
  flex: none;
  place-items: center;
  width: var(--interaction-height-lg);
  height: var(--interaction-height-lg);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-control-solid);
  color: var(--theme-control-text);
}

.onboarding-hint {
  margin: var(--space-1) 0 0;
  color: color-mix(in srgb, var(--theme-main-text) 65%, transparent);
  font-size: 13px;
  line-height: 1.5;
}

.onboarding-form, .onboarding-form .field {
  display: grid;
}

.onboarding-form { --onboarding-field-gap: var(--space-3); gap: var(--onboarding-field-gap); }
.onboarding-form .field { min-width: 0; gap: var(--space-1); font-size: 13px; }
.onboarding-service-fields { display: grid; gap: var(--onboarding-field-gap); }

.onboarding-form :is(input, textarea) {
  width: 100%;
  min-height: var(--interaction-height);
  padding: 0 var(--space-2);
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  outline: none;
  font: inherit;
}

.onboarding-links, .onboarding-actions {
  display: flex;
  gap: var(--space-3);
}

.onboarding-links { font-size: 13px; }
.onboarding-links a { color: inherit; text-decoration: underline; }
.onboarding-actions {
  justify-content: space-between;
  flex-wrap: wrap;
  padding-top: var(--space-3);
  border-top: 1px solid var(--theme-main-border);
}
.onboarding-error { margin: 0; color: var(--red); font-size: 13px; overflow-wrap: anywhere; }

/* user:“假设完全没有文字/仅大字/少量小字的情况下，能不能大概猜到要干什么”+(左单一入口，右用图标节点和白色控件表达配置路径。) */
.onboarding-overlay--first {
  padding: 0;
  background: #101010;
}

.onboarding-card--first {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  width: 100%;
  height: 100%;
  padding: 0;
  border: 0;
  border-radius: 0;
  overflow: hidden;
  box-shadow: none;
  font-family: var(--font-sans);
  --onboarding-white: #fff;
  --onboarding-black: #101010;
}

.onboarding-card--first > div {
  min-width: 0;
  min-height: 0;
  overflow: auto;
  padding: clamp(24px, 5vw, 80px);
}

.onboarding-direct {
  container: onboarding-direct / inline-size;
  position: relative;
  display: grid;
  align-items: center;
  background: var(--onboarding-white);
  color: var(--onboarding-black);
  --settings-control-solid: var(--onboarding-black);
  --settings-control-text: var(--onboarding-white);
}

.onboarding-wordmark {
  position: absolute;
  inset: var(--space-6) auto auto clamp(24px, 5vw, 80px);
  font-size: 20px;
  font-weight: 760;
  letter-spacing: -.045em;
}

.onboarding-language {
  --settings-control-solid: var(--onboarding-white);
  --settings-control-text: var(--onboarding-black);
  position: relative;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  width: min(100%, 252px);
  margin: var(--space-5) auto var(--space-3);
  gap: var(--space-2);
}

.onboarding-language-label { display: flex; align-items: center; gap: var(--space-1); font-size: 12px; }
.onboarding-language-label svg { flex: none; }
.onboarding-language-label small { display: block; font-size: var(--type-xs); opacity: .72; }
.onboarding-card--first .onboarding-language :deep(.ui-select-trigger) { min-height: var(--interaction-height); }
.onboarding-language .onboarding-error { grid-column: 1 / -1; text-align: start; }

.onboarding-direct-content {
  align-self: safe center;
  /* user:“有没有都挤在一边或者挤在某一块儿”+(入口图形、标题和按钮围绕白栏自身的中心对齐。) */
  justify-self: center;
  width: min(100%, 296px);
  padding-block: calc(var(--space-6) + var(--space-4)) var(--space-3);
  text-align: center;
}

.onboarding-entry-icon {
  display: grid;
  place-items: center;
  width: 104px;
  height: 104px;
  margin: 0 auto var(--space-6);
  border: 1px solid color-mix(in srgb, currentColor 18%, transparent);
  border-radius: var(--radius-xl);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}

.onboarding-direct h1 {
  margin: 0;
  font-size: clamp(31px, 5vw, 72px);
  font-weight: 760;
  letter-spacing: -.055em;
  line-height: 1.05;
}

.onboarding-heading-en {
  display: block;
  margin-top: var(--space-2);
  font-size: .49em;
  font-weight: 650;
  letter-spacing: -.025em;
  line-height: 1.2;
  color: color-mix(in srgb, currentColor 72%, transparent);
}

.onboarding-direct-content > .btn {
  width: min(100%, 252px);
  white-space: normal;
}
@container onboarding-direct (max-width: 248px) {
  .onboarding-language { grid-template-columns: minmax(0, 1fr); }
  .onboarding-language-label { justify-content: center; }
  .onboarding-language-label small { display: inline; margin-inline-start: 4px; }
  .onboarding-direct-content > .btn.btn--primary { gap: 4px; padding-inline: 6px; }
}

.onboarding-card--first .btn--primary {
  min-height: var(--interaction-height-lg);
  gap: var(--space-3);
  padding-inline: var(--space-4);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  font-weight: 680;
}

.onboarding-card--first .onboarding-setup {
  display: grid;
  align-items: start;
  /* user:“每一页都要按照这种方式处理一下”+(字段增减和切换步骤时，步骤轨道与标题留在同一条水平线上。) */
  /* user:“还是要模糊化然后光学对齐”+(满宽按钮增重后，两步共用稍抬高的起点。) */
  padding-block-start: clamp(var(--space-6), 21vh, 224px);
  padding-block-end: var(--space-5);
  background: var(--onboarding-black);
  color: var(--onboarding-white);
  --settings-control-solid: var(--onboarding-white);
  --settings-control-text: var(--onboarding-black);
  --settings-main-text: var(--onboarding-white);
  --theme-main-text: var(--onboarding-white);
  --theme-main-border: color-mix(in srgb, var(--onboarding-white) 18%, transparent);
}

.onboarding-setup-content { width: min(100%, 440px); margin-inline: auto; container-type: inline-size; }
.onboarding-card--compact {
  grid-template-columns: minmax(0, 1fr);
  background: var(--onboarding-black);
  --quick-start-size: calc(var(--space-6) * 2);
}
.onboarding-card--compact .onboarding-setup {
  padding-block-start: clamp(106px, 17vh, 152px);
}
.onboarding-card--compact .onboarding-setup-content { width: min(100%, 584px); }
.onboarding-card--compact .onboarding-quick-start.btn {
  --settings-control-solid: var(--onboarding-white);
  --settings-control-text: var(--onboarding-black);
  position: absolute;
  z-index: 1;
  inset: var(--space-4) auto auto clamp(24px, 5vw, 80px);
  flex-direction: column;
  width: var(--quick-start-size);
  height: var(--quick-start-size);
  gap: var(--space-1);
  padding: 0 var(--space-1);
  border-radius: 50%;
  corner-shape: round;
  font-size: 11px;
  line-height: 1.15;
  white-space: normal;
}
.onboarding-quick-start svg { flex: none; }
.onboarding-voice-entry.btn { margin-top:var(--space-2); justify-content:center; }
.onboarding-voice-actions { margin-top:var(--space-4); }
.onboarding-header h2[tabindex="-1"]:focus { outline:none; }
.onboarding-voice-actions [data-onboarding-voice-finish] { margin-inline-start:auto; }
.onboarding-card--first .onboarding-icon { display: none; }
.onboarding-card--first .onboarding-header h2 { font-size: clamp(26px, 3.8vw, 46px); line-height: 1.1; letter-spacing: -.045em; }
.onboarding-card--first .onboarding-hint { margin-top: var(--space-3); }
.onboarding-card--first .onboarding-form { --onboarding-field-gap: var(--space-4); }
.onboarding-card--first .field { gap: var(--space-2); }
/* user:“优化现有的，但是不加新功能”+(宽屏中快速开始位于表单左侧，按含本地模型入口的完整表单为各步骤预留相同空间。) */
@media (min-width: 880px) {
  .onboarding-card--compact .onboarding-setup {
    padding-block: clamp(var(--space-4), 50vh - 340px, 152px) var(--space-4);
  }
}
@media (min-width: 880px) and (max-height: 900px) {
  .onboarding-card--compact .onboarding-steps,
  .onboarding-card--compact .onboarding-header { margin-bottom: var(--space-4); }
  .onboarding-card--compact .onboarding-form { --onboarding-field-gap: var(--space-3); }
  .onboarding-card--compact .field { gap: var(--space-1); }
}
@media (width < 880px) {
  /* 窄屏把滚动区域放在快速开始按钮下面，滚动时也不会遮住字段或标题。 */
  .onboarding-card--compact .onboarding-quick-start + .onboarding-setup {
    margin-block-start: calc(var(--space-4) + var(--quick-start-size));
    padding-block-start: var(--space-5);
  }
}
.onboarding-provider-choice--split {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: stretch;
  gap: var(--space-2);
}
.onboarding-custom-service {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-2);
}
.onboarding-custom-service svg { flex: none; }
.onboarding-alternate.btn {
  min-height: var(--interaction-height-lg);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
@container (min-width: 360px) {
  /* user:“你自行优化吧”+(两项短字段并排，地址和验证按钮保持同一整行宽度。) */
  .onboarding-service-fields--compact { grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: var(--space-3); }
  .onboarding-service-fields--compact .onboarding-service-address { grid-column: 1 / -1; }
}
/* Match layout.css's text-field selector specificity; first-run fields use
   a fixed white surface regardless of the app theme. */
.onboarding-card--first .onboarding-form :is(input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=file]):not([type=hidden]):not([type=button]):not([type=submit]):not([type=reset]):not([type=image]), textarea) {
  min-height: var(--interaction-height-lg);
  padding-inline: var(--space-3);
  background: var(--onboarding-white);
  color: var(--onboarding-black);
  caret-color: currentColor;
}
.onboarding-card--first .onboarding-form :is(input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=color]):not([type=file]):not([type=hidden]):not([type=button]):not([type=submit]):not([type=reset]):not([type=image]), textarea)::placeholder {
  color: #626262;
  opacity: 1;
}
.onboarding-card--first :deep(.ui-select-trigger) {
  min-height: var(--interaction-height-lg);
  background: var(--onboarding-white);
  color: var(--onboarding-black);
}
.onboarding-card--first .onboarding-actions .btn {
  /* user:“右下按钮铺满整行，不然不对称”+(底部按钮和上方表单共享两条对齐边。) */
  position: relative;
  width: 100%;
  padding-inline: var(--space-6);
}
.onboarding-card--first .onboarding-actions .btn svg { position: absolute; right: var(--space-4); }

.onboarding-steps {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin: 0 0 var(--space-6);
  padding: 0;
  list-style: none;
}

.onboarding-steps li {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  color: color-mix(in srgb, currentColor 65%, var(--onboarding-black));
  font-size: 13px;
}

.onboarding-steps li + li::before {
  content: '';
  width: clamp(12px, 6vw, 80px);
  height: 1px;
  margin-right: var(--space-1);
  background: var(--theme-main-border);
}

.onboarding-steps li > span {
  display: grid;
  place-items: center;
  width: var(--interaction-height-lg);
  height: var(--interaction-height-lg);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}

.onboarding-steps li[aria-current],
.onboarding-steps li.is-complete { color: var(--onboarding-white); }
.onboarding-steps li[aria-current] > span { color: var(--onboarding-black); background: var(--onboarding-white); }
.onboarding-card--first .onboarding-preference-hint { margin: 0; font-size: 12px; }
.onboarding-card--first textarea { padding-block: var(--space-2); resize: vertical; }
.onboarding-memory { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); font-size: 13px; }

@media (max-width: 720px) {
  .onboarding-card--first:not(.onboarding-card--compact) { grid-template-columns: minmax(0, 3fr) minmax(0, 5fr); }
  .onboarding-card--first > div { padding-inline: var(--space-4); }
  .onboarding-wordmark, .onboarding-card--compact .onboarding-quick-start.btn { inset-inline-start: var(--space-4); }
  .onboarding-entry-icon { width: 80px; height: 80px; }
}
@media (max-width: 560px) {
  .onboarding-card--first:not(.onboarding-card--compact) {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: max-content max-content;
    overflow-y: auto;
  }
  .onboarding-card--first:not(.onboarding-card--compact) > div { overflow: visible; }
  /* (进入本地模型后留出快速开始入口高度，避免窄窗口遮住步骤。) */
  .onboarding-card--first:not(.onboarding-card--compact) .onboarding-setup { padding-block-start: var(--space-6); }
  .onboarding-direct-content { padding-block: var(--space-6) 0; }
  .onboarding-entry-icon { width: 60px; height: 60px; margin-bottom: var(--space-3); }
  .onboarding-entry-icon svg { width: 36px; height: 36px; }
  .onboarding-language { margin-top: var(--space-3); }
}
</style>
