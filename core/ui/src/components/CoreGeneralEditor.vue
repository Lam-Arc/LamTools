<template>
  <section class="settings-panel">
    <header class="settings-title">
      <h1 data-section-heading>{{ t("通用") }}</h1>
      <p>{{ t("设置界面语言、网络连接与运行偏好。") }}</p>
    </header>

    <p v-if="error" class="general-error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>

    <article class="setting-card">
      <div class="subhead"><span class="muted subhead-title">{{ t("界面语言") }}</span></div>
      <p class="general-hint">{{ t("选择应用界面的显示语言。不会更改对话内容或模型的回答语言。") }}</p>
      <UiSelect
        :model-value="uiLanguage"
        :options="languageOptions"
        :aria-label="t('界面语言')"
        :disabled="languageSaving"
        @update:model-value="changeLanguage"
      />
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("HTTP 代理") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="refreshNetwork">{{ t("刷新") }}</button>
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="saveField('proxy')">{{ t("保存") }}</button>
        </div>
      </div>
      <p class="general-hint">{{ t("填写后优先使用此代理。留空时自动使用 Easy Net 已连接的代理，再尝试 Windows 手动系统代理；均未设置时直连。直连地址保持直连，网页界面仍遵循系统设置。") }}</p>
      <label class="field">
        <input
          v-model="form.proxy"
          type="text"
          spellcheck="false"
          autocomplete="off"
          :placeholder="t('例如 http://127.0.0.1:7890')"
          :aria-label="t('HTTP 代理')"
          :disabled="loading || busy"
          @keyup.enter="saveField('proxy')"
        />
      </label>
      <p v-if="savedField === 'proxy'" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("不使用代理的地址") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="saveField('no_proxy')">{{ t("保存") }}</button>
        </div>
      </div>
      <p class="general-hint">{{ t("匹配这些主机的请求将直连，不经过 HTTP 代理；命令工具按同一份规则写入 NO_PROXY。 多个规则用英文逗号分隔。") }}</p>
      <label class="field">
        <input
          v-model="form.no_proxy"
          type="text"
          spellcheck="false"
          autocomplete="off"
          :placeholder="t('例如 localhost,127.0.0.1,::1,.example.com,*.corp.com')"
          :aria-label="t('不使用代理的地址')"
          :disabled="loading || busy"
          @keyup.enter="saveField('no_proxy')"
        />
      </label>
      <p v-if="savedField === 'no_proxy'" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("自定义证书") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="saveField('ca_cert')">{{ t("保存") }}</button>
        </div>
      </div>
      <p class="general-hint">{{ t("可选。填写 PEM 根证书路径后，模型请求以它为信任根，并以 SSL_CERT_FILE、NODE_EXTRA_CA_CERTS 等变量注入 MCP 与命令工具；留空则使用系统信任链。") }}</p>
      <label class="field">
        <input
          v-model="form.ca_cert"
          type="text"
          spellcheck="false"
          autocomplete="off"
          :placeholder="t('例如 C:\\certs\\root-ca.pem')"
          :aria-label="t('自定义证书')"
          :disabled="loading || busy"
          @keyup.enter="saveField('ca_cert')"
        />
      </label>
      <p v-if="savedField === 'ca_cert'" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("提问自动继续") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="fetchAskAutoContinue">{{ t("刷新") }}</button>
        </div>
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">{{ t("打开后，模型的提问卡超过 5 分钟无人回答，会按「用户跳过」回传，本轮继续往下走。 需要你授权的审批卡不受影响，会一直等你处理。") }}</p>
        <SundaySwitch
          :model-value="askAutoContinue"
          :disabled="loading || busy"
          :label="t('提问自动继续')"
          @update:model-value="toggleAskAutoContinue"
        />
      </div>
    </article>

    <article v-if="keepAwakeSupported" class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("保持电脑运行") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || busy" @click="fetchKeepAwake">{{ t("刷新") }}</button>
        </div>
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">{{ t("打开后阻止系统进入空闲休眠（手动睡眠、合盖休眠不受影响），长任务不会被中断。") }}</p>
        <SundaySwitch
          :model-value="keepAwake"
          :disabled="loading || busy || keepAwakeLoading"
          :label="t('保持电脑运行')"
          @update:model-value="setKeepAwake('enabled', $event)"
        />
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">
          <strong>{{ t("工作时防止自动熄屏") }}</strong><br />
          {{ t("任务执行或实时会话期间保持屏幕开启。工作结束后恢复系统设置，手动锁屏和熄屏不受影响。") }}
        </p>
        <SundaySwitch
          :model-value="displayWhileWorking"
          :disabled="loading || busy || keepAwakeLoading"
          :label="t('工作时防止自动熄屏')"
          @update:model-value="setKeepAwake('display_while_working', $event)"
        />
      </div>
    </article>

    <article v-if="memoryResumeSupported" class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("内存中断自动续跑") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || memoryResumeBusy" @click="thresholdSettingsDraft.requestReplace(() => void fetchMemoryResume())">{{ t("刷新") }}</button>
          <button class="btn btn--ghost" type="button" :disabled="loading || memoryResumeBusy" @click="saveMemoryThreshold">{{ t("保存") }}</button>
        </div>
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">{{ t("机器内存不足导致本轮中断时，Sunday 会说明原因，并写明「可用内存大于多少就自动继续」； 内存回来后在同一会话自动开新一轮接着做，最多连续 3 次。你自己先发了新消息时不再自动继续。") }}</p>
        <SundaySwitch
          :model-value="memoryResume"
          :disabled="loading || memoryResumeBusy"
          :label="t('内存中断自动续跑')"
          @update:model-value="toggleMemoryResume"
        />
      </div>
      <p class="general-hint">{{ t("自动继续的内存阈值（GB）：可用内存 = 物理内存 + 页面文件还能分配的量。调高更保守，但要等更久。") }}</p>
      <label class="field">
        <input
          v-model="memoryThresholdDraft"
          type="number"
          min="0.5"
          max="1024"
          step="0.5"
          inputmode="decimal"
          :aria-label="t('自动继续的内存阈值（GB）')"
          :disabled="loading || memoryResumeBusy"
          @keyup.enter="saveMemoryThreshold"
        />
      </label>
      <p v-if="memoryResumeSaved" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <!-- user:“设置中新增：主动记忆（Memory）…默认状态：开启”+(一个开关同时控制
         核心认知自动注入与后台整理；关闭不删除任何已保存记忆，也不影响手动使用)。 -->
    <article class="setting-card" data-memory-active-card>
      <div class="subhead">
        <span class="muted subhead-title">{{ t("主动记忆") }}</span>
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">{{ t("自动积累和整理对你的认知，并在会话里直接使用：开启时 memory.md 会自动带进每次请求，后台也会持续整理。关闭后不再自动注入、不再整理，已保存的记忆仍然保留，也可以手动查看和编辑。") }}</p>
        <SundaySwitch
          :model-value="memoryActive"
          :disabled="loading || memoryActiveBusy"
          :label="t('主动记忆')"
          data-memory-active-switch
          @update:model-value="toggleActiveMemory"
        />
      </div>
      <p class="general-hint">{{ t("在「记忆」里可以查看与编辑两档的核心认知（memory.md），并查看上次自动整理时间。") }}</p>
      <p v-if="memoryActiveSaved" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <!-- user:“直接enter是引导还是排队的切换在设置通用页面中加上”+
         (通用页用一眼能看懂的开关表达普通 Enter 的落点：开=直接引导，关=排队；
          开关只改之后的发送，Ctrl/Cmd+Enter 永远执行另一种，都不动已排队的项。) -->
    <article class="setting-card" data-send-behavior-card>
      <div class="subhead">
        <span class="muted subhead-title">{{ t("Enter 发送方式") }}</span>
      </div>
      <SundaySegmented
        :model-value="sendBehaviorIsGuide ? 'guide' : 'queue'"
        :options="sendBehaviorOptions"
        :disabled="loading"
        :label="t('Enter 发送方式')"
        data-send-behavior-switch
        @update:model-value="toggleSendBehavior($event === 'guide')"
      />
      <p class="general-hint" data-send-behavior-summary>{{ t("Ctrl+Enter 使用另一种方式。空闲时，两种按法都会开始新一轮。") }}</p>
      <p v-if="sendBehaviorSaved" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <article class="setting-card">
      <div class="subhead">
        <span class="muted subhead-title">{{ t("Assistant 显示") }}</span>
        <div class="subhead-actions">
          <button class="btn btn--ghost" type="button" :disabled="loading || assistantDisplayBusy" @click="saveAssistantIdentity">{{ t("保存") }}</button>
        </div>
      </div>
      <p class="general-hint">{{ t("显示名称：留空时使用默认名称（Assistant）。") }}</p>
      <label class="field">
        <input
          v-model="assistantNameDraft"
          type="text"
          spellcheck="false"
          autocomplete="off"
          :placeholder="t('例如 Sunday')"
          :aria-label="t('显示名称')"
          :disabled="loading || assistantDisplayBusy"
          @keyup.enter="saveAssistantIdentity"
        />
      </label>
      <p class="general-hint">{{ t("头像：上传一张图片并调整裁切；留空时显示名称首字母。") }}</p>
      <!-- user:“助手头像那块别填链接 上传，裁切”+(不再让用户填图片地址，
           改为选择本地图片后当场拖动、缩放裁切，导出正方形头像并立即保存) -->
      <AssistantAvatarField
        :avatar="assistantAvatarDraft"
        :fallback="assistantAvatarInitial"
        :size="assistantAvatarSizeDraft"
        :roundness="assistantAvatarRoundnessDraft"
        :disabled="loading || assistantDisplayBusy"
        @change="applyAssistantAvatar"
      />
      <!-- user:“头上头像显示大小太小了 设成可调节，裁切也是圆角率可调节”+
           (尺寸与圆角率做成可调项；裁切圈与消息区同步按这两个值显示) -->
      <div class="assistant-avatar-tuners">
        <SundayRange
          :model-value="assistantAvatarSizeDraft"
          :min="AVATAR_SIZE_MIN"
          :max="AVATAR_SIZE_MAX"
          :step="1"
          suffix=" px"
          :label="t('头像大小')"
          :disabled="loading"
          @update:model-value="updateAssistantAvatarSize"
        />
        <SundayRange
          :model-value="assistantAvatarRoundnessDraft"
          :min="AVATAR_ROUNDNESS_MIN"
          :max="AVATAR_ROUNDNESS_MAX"
          :step="1"
          suffix="%"
          :label="t('圆角率')"
          :disabled="loading"
          @update:model-value="updateAssistantAvatarRoundness"
        />
      </div>
      <p v-if="assistantDisplaySaved" class="general-saved" role="status">
        <SundayStatusMark kind="success" :size="15" />{{ t("已保存") }}</p>
    </article>

    <article class="setting-card" data-experimental-preview>
      <div class="subhead">
        <span class="muted subhead-title">{{ t("实验性功能") }}</span>
        <span class="general-experimental-badge">{{ t("实验性") }}</span>
      </div>
      <div class="general-toggle-row">
        <p class="general-hint general-hint--inline">{{ t("图片、音视频、PDF、Office 与 Markdown 文件会在内置分屏里直接打开。功能仍在完善，遇到显示异常可以关闭，改回默认应用打开。") }}</p>
        <SundaySwitch
          :model-value="splitPreview.enabled.value"
          :label="t('分屏文件预览（实验性）')"
          data-experimental-preview-switch
          @update:model-value="splitPreview.setEnabled"
        />
      </div>
    </article>

    <p class="general-hint general-hint--foot">{{ t("保存后新发起的模型、MCP 与命令调用立即按新设置走；已连接的 MCP 服务与已运行的后台命令需重启应用。") }}</p>
  </section>
</template>

<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { t } from '@/i18n/index.ts'

import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

import UiSelect from '@/components/UiSelect.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import SundaySegmented from '@/components/SundaySegmented.vue'
import SundayRange from '@/components/SundayRange.vue'
import AssistantAvatarField from '@/components/AssistantAvatarField.vue'
import { UI_LANGUAGES, uiLanguage, saveUiLanguage } from '@/i18n/index.ts'
import { useSettingsDraft } from '@/composables/useSettingsDraftGuard.ts'
import { useSplitPreviewPreference } from '@/split/previewPreference.ts'
import {
  beginCoreSendBehaviorWrite,
  CORE_SEND_BEHAVIOR_DEFAULT_MODE,
  CORE_SEND_BEHAVIOR_NAMESPACE,
  coreSendBehaviorModeRef,
  normalizeCoreSendBehaviorMode,
  setCoreSendBehaviorMode,
} from '@/composables/useCoreSendBehavior.ts'
import type { CoreComposerSendMode } from '@/appServer/workbenchActions.ts'
import {
  ASSISTANT_DISPLAY_NAMESPACE,
  AVATAR_ROUNDNESS_MAX,
  AVATAR_ROUNDNESS_MIN,
  AVATAR_SIZE_MAX,
  AVATAR_SIZE_MIN,
  assistantDisplayPreferences,
  assistantDisplaySnapshot,
  normalizeAssistantDisplayPreferences,
  setAssistantDisplayPreferences,
  type AssistantDisplayPreferences,
} from '@/composables/useAssistantDisplayPreferences.ts'

const languageOptions = [...UI_LANGUAGES]
// user:“设置中把它标记为实验性功能”+(开关直接生效并记住选择，不需要再点保存)。
const splitPreview = useSplitPreviewPreference()
const languageSaving = ref(false)
async function changeLanguage(locale: string) {
  if (languageSaving.value) return
  languageSaving.value = true
  error.value = ''
  try {
    await saveUiLanguage(props.requestRpc, locale)
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    languageSaving.value = false
  }
}

// user:“直接enter是引导还是排队的切换在设置通用页面中加上”+
// (开关只表达普通 Enter 的落点：开=直接引导，关=排队，Ctrl/Cmd+Enter 永远执行另一种。
//   写库串行化：连点开关时后一次意图覆盖前一次；失败只退回到最后一次确认保存的值，
//   启动读库也不能盖掉用户在读完之前的操作。)
const sendBehavior = coreSendBehaviorModeRef
const sendBehaviorIsGuide = computed(() => sendBehavior.value === 'guide')
const sendBehaviorOptions = computed(() => [
  { value: 'guide', label: t('交给当前回合') },
  { value: 'queue', label: t('加入队列') },
])
const sendBehaviorSaved = ref(false)

/** 最近一次确认写进后端（或读到）的模式：写失败时界面退回这里。 */
let sendBehaviorPersisted: CoreComposerSendMode = CORE_SEND_BEHAVIOR_DEFAULT_MODE
/** 串行写库：正在写时新意图只覆盖 pending，不再并发写。 */
let sendBehaviorWriting = false
let sendBehaviorPendingMode: CoreComposerSendMode | null = null
/** 每次用户切换自增：启动时的读库结果不能覆盖用户在读完之前的操作。 */
let sendBehaviorEditVersion = 0

async function fetchSendBehavior(): Promise<void> {
  const version = sendBehaviorEditVersion
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: CORE_SEND_BEHAVIOR_NAMESPACE }))
    // 用户在读库返回前已经切过：以用户刚选的为准，别把旧值翻回去。
    if (sendBehaviorEditVersion !== version) return
    const mode = normalizeCoreSendBehaviorMode(value.mode)
    if (mode) {
      sendBehaviorPersisted = mode
      setCoreSendBehaviorMode(mode)
    } else {
      // 后端还没存过或值不可识别：本地偏好就是当前生效值，保留它。
      sendBehaviorPersisted = sendBehavior.value
    }
  } catch (e) {
    // 读不到就沿用本地偏好（默认直接引导），不拦住其它卡片。
    // 用户在读库途中已经切过时不要动基线：否则后续写失败会退回到一个没存下的值。
    if (sendBehaviorEditVersion !== version) return
    error.value = e instanceof Error ? e.message : String(e)
    sendBehaviorPersisted = sendBehavior.value
  }
}

function toggleSendBehavior(next: boolean): void {
  void changeSendBehavior(next ? 'guide' : 'queue')
}

async function changeSendBehavior(rawMode: unknown): Promise<void> {
  const mode = normalizeCoreSendBehaviorMode(typeof rawMode === 'boolean' ? (rawMode ? 'guide' : 'queue') : rawMode)
  if (!mode || mode === sendBehavior.value) return
  sendBehaviorEditVersion += 1
  sendBehaviorPendingMode = mode
  // 先让发送控制器按新值走：设置面板不能显示一个还没生效的状态。
  setCoreSendBehaviorMode(mode)
  sendBehaviorSaved.value = false
  error.value = ''
  if (sendBehaviorWriting) return
  sendBehaviorWriting = true
  const finishWrite = beginCoreSendBehaviorWrite()
  try {
    while (sendBehaviorPendingMode) {
      const target = sendBehaviorPendingMode
      sendBehaviorPendingMode = null
      try {
        await props.requestRpc('settings.update', { namespace: CORE_SEND_BEHAVIOR_NAMESPACE, value: { mode: target } })
        sendBehaviorPersisted = target
        if (!sendBehaviorPendingMode && sendBehavior.value === target) {
          sendBehaviorSaved.value = true
          error.value = ''
        }
      } catch (e) {
        // 后面还有更新的选择：继续写最新值，不让一次失败吞掉用户的最终意图。
        if (sendBehaviorPendingMode) continue
        // 最新一次写入失败：退回最后一次确认保存的模式，界面不能显示后端没存下的状态。
        setCoreSendBehaviorMode(sendBehaviorPersisted)
        error.value = e instanceof Error ? e.message : String(e)
        sendBehaviorSaved.value = false
      }
    }
  } finally {
    sendBehaviorWriting = false
    setCoreSendBehaviorMode(sendBehaviorPersisted)
    finishWrite()
  }
}

const props = defineProps<{
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  /** Mirrors the settings shell: the keep-awake switch exists on Windows only. */
  platform?: 'windows' | 'linux' | 'mobile' | 'web' | 'other'
}>()

const NAMESPACE = 'core.network'
const KEEP_AWAKE_NAMESPACE = 'core.keepAwake'
const ASK_AUTO_CONTINUE_NAMESPACE = 'core.askAutoContinue'
const MEMORY_RESUME_NAMESPACE = 'core.memoryResume'
/** 主动记忆：后端缺省为开启，文件里只记录明确的选择。 */
const MEMORY_ACTIVE_NAMESPACE = 'core.memory'

// Mirrors the backend defaults in runtime/memory_guard.py: an unset namespace
// means「开着，阈值 4 GB」, so the card must not read an empty value as "off".
const MEMORY_RESUME_DEFAULT_THRESHOLD_GB = 4

type FieldKey = 'proxy' | 'no_proxy' | 'ca_cert'

const form = reactive({ proxy: '', no_proxy: '', ca_cert: '' })
const loading = ref(true)
const busyKeys = ref<FieldKey[]>([])
const savedField = ref<FieldKey | ''>('')
const error = ref('')
const keepAwake = ref(false)
const displayWhileWorking = ref(true)
const keepAwakeLoading = ref(false)
const keepAwakeSaving = ref(false)
const askAutoContinue = ref(false)
const askAutoContinueSaving = ref(false)
const memoryResume = ref(true)
const memoryResumeSaving = ref(false)
const memoryResumeLoading = ref(false)
const memoryThresholdDraft = ref(String(MEMORY_RESUME_DEFAULT_THRESHOLD_GB))
const memoryResumeSaved = ref(false)
const memoryActive = ref(true)
const memoryActiveSaving = ref(false)
const memoryActiveLoading = ref(false)
const memoryActiveSaved = ref(false)

// user:“Assistant 可选择是否使用消息气泡”“支持自定义 Assistant 显示名称和头像”
// “支持开启或关闭自动气泡拆分”+(三项都只是显示偏好：读侧在消息渲染里同步生效，
// 这里负责编辑，并写进既有设置命名空间持久化，不新增存储体系)。
const assistantAppearance = assistantDisplayPreferences
const assistantNameDraft = ref(assistantAppearance.name)
const assistantAvatarDraft = ref(assistantAppearance.avatar)
// user:“头上头像显示大小太小了 设成可调节，裁切也是圆角率可调节”+
// (尺寸/圆角率用草稿值驱动预览，停手 400ms 后合并写一次设置，避免拖动时反复落盘)
const assistantAvatarSizeDraft = ref(assistantAppearance.avatarSize)
const assistantAvatarRoundnessDraft = ref(assistantAppearance.avatarRoundness)
const assistantDisplaySaving = ref(false)
const assistantDisplaySaved = ref(false)
const assistantDisplayBusy = computed(() => busy.value || assistantDisplaySaving.value)

// Keep untouched drafts current without erasing a user's unsaved edits.
watch(() => assistantAppearance.name, (next, previous) => {
  if (assistantNameDraft.value === previous) assistantNameDraft.value = next
}, { flush: 'sync' })
watch(() => assistantAppearance.avatar, (next, previous) => {
  if (assistantAvatarDraft.value === previous) assistantAvatarDraft.value = next
}, { flush: 'sync' })
watch(() => assistantAppearance.avatarSize, (next, previous) => {
  if (assistantAvatarSizeDraft.value === previous) assistantAvatarSizeDraft.value = next
}, { flush: 'sync' })
watch(() => assistantAppearance.avatarRoundness, (next, previous) => {
  if (assistantAvatarRoundnessDraft.value === previous) assistantAvatarRoundnessDraft.value = next
}, { flush: 'sync' })


function syncAssistantDrafts(): void {
  assistantNameDraft.value = assistantAppearance.name
  assistantAvatarDraft.value = assistantAppearance.avatar
  assistantAvatarSizeDraft.value = assistantAppearance.avatarSize
  assistantAvatarRoundnessDraft.value = assistantAppearance.avatarRoundness
}

function applyAssistantAppearance(value: unknown): void {
  setAssistantDisplayPreferences(normalizeAssistantDisplayPreferences(value))
  syncAssistantDrafts()
}

async function persistAssistantAppearance(patch: Partial<AssistantDisplayPreferences>): Promise<boolean> {
  const previous = assistantDisplaySnapshot()
  setAssistantDisplayPreferences(patch)
  assistantDisplaySaving.value = true
  assistantDisplaySaved.value = false
  error.value = ''
  try {
    await props.requestRpc('settings.update', { namespace: ASSISTANT_DISPLAY_NAMESPACE, value: patch })
    assistantDisplaySaved.value = true
    return true
  } catch (e) {
    // 保存失败就退回上一次成功的取值，界面不能显示一个后端没存下的状态
    // Restore only our failed patch, not an unrelated concurrent API change.
    const current = assistantDisplaySnapshot()
    const rollback = Object.fromEntries(
      (Object.keys(patch) as (keyof AssistantDisplayPreferences)[])
        .filter(key => current[key] === patch[key])
        .map(key => [key, previous[key]]),
    ) as Partial<AssistantDisplayPreferences>
    setAssistantDisplayPreferences(rollback)
    error.value = e instanceof Error ? e.message : String(e)
    return false
  } finally {
    assistantDisplaySaving.value = false
  }
}

async function fetchAssistantAppearance(): Promise<void> {
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: ASSISTANT_DISPLAY_NAMESPACE }))
    if (Object.keys(value).length > 0) applyAssistantAppearance(value)
    else syncAssistantDrafts()
  } catch (e) {
    // 设置读不到时沿用本地偏好，不拦住其它卡片的操作
    syncAssistantDrafts()
    error.value = e instanceof Error ? e.message : String(e)
  }
}

async function saveAssistantIdentity(): Promise<boolean> {
  if (loading.value || assistantDisplayBusy.value) return false
  const saved = await persistAssistantAppearance({
    name: assistantNameDraft.value.trim(),
    avatar: assistantAvatarDraft.value.trim(),
  })
  if (saved) syncAssistantDrafts()
  return saved
}

const assistantAvatarInitial = computed(
  () => (assistantNameDraft.value.trim().charAt(0) || 'A').toUpperCase(),
)

// user:“助手头像那块别填链接 上传，裁切”+(裁切按下的“应用”就是头像的确认动作，
// 因此上传/移除都直接保存头像；名称输入仍走卡片右上角的保存，不顺手提交草稿)
async function applyAssistantAvatar(avatar: string): Promise<void> {
  if (assistantDisplayBusy.value) return
  const previous = assistantAvatarDraft.value
  assistantAvatarDraft.value = avatar
  const saved = await persistAssistantAppearance({ avatar })
  if (!saved) assistantAvatarDraft.value = previous
}

let avatarTunerSaveTimer: ReturnType<typeof setTimeout> | null = null

function updateAssistantAvatarSize(value: number): void {
  assistantAvatarSizeDraft.value = value
  scheduleAvatarTunerSave()
}

function updateAssistantAvatarRoundness(value: number): void {
  assistantAvatarRoundnessDraft.value = value
  scheduleAvatarTunerSave()
}

function scheduleAvatarTunerSave(): void {
  if (avatarTunerSaveTimer) clearTimeout(avatarTunerSaveTimer)
  avatarTunerSaveTimer = setTimeout(() => {
    avatarTunerSaveTimer = null
    void persistAvatarTuners()
  }, 400)
}

async function persistAvatarTuners(): Promise<void> {
  const saved = await persistAssistantAppearance({
    avatarSize: assistantAvatarSizeDraft.value,
    avatarRoundness: assistantAvatarRoundnessDraft.value,
  })
  // 保存失败就退回后端仍然生效的外观，滑块不留在没存下的位置。
  if (!saved) {
    assistantAvatarSizeDraft.value = assistantAppearance.avatarSize
    assistantAvatarRoundnessDraft.value = assistantAppearance.avatarRoundness
  }
}

onBeforeUnmount(() => {
  // 关掉设置页前最后一次拖动也要落盘，不能等定时器
  if (avatarTunerSaveTimer) {
    clearTimeout(avatarTunerSaveTimer)
    avatarTunerSaveTimer = null
    void persistAvatarTuners()
  }
})

const busy = computed(() => busyKeys.value.length > 0 || keepAwakeSaving.value || askAutoContinueSaving.value)
const keepAwakeSupported = computed(() => (props.platform ?? 'other') === 'windows')
/** The host-memory reading exists on Windows and Linux; elsewhere the feature is inert. */
const memoryResumeSupported = computed(
  () => (props.platform ?? 'other') === 'windows' || (props.platform ?? 'other') === 'linux',
)
const memoryResumeBusy = computed(() => memoryResumeLoading.value || memoryResumeSaving.value || busy.value)
const memoryActiveBusy = computed(
  () => memoryActiveLoading.value || memoryActiveSaving.value || busy.value,
)
const navigationBusy = computed(() => busy.value || memoryResumeSaving.value || languageSaving.value)
const networkDrafts = Object.fromEntries((['proxy', 'no_proxy', 'ca_cert'] as const).map(key => [key, useSettingsDraft({
  section: 'general', label: () => ({ proxy: t('代理地址'), no_proxy: t('直连地址'), ca_cert: t('CA 证书') })[key],
  read: () => form[key], restore: value => { form[key] = value; error.value = '' },
  save: () => saveField(key), busy: navigationBusy, error,
})])) as Record<FieldKey, ReturnType<typeof useSettingsDraft<string>>>
const thresholdSettingsDraft = useSettingsDraft({
  section: 'general', label: () => t('自动恢复阈值'), read: () => String(memoryThresholdDraft.value),
  restore: value => { memoryThresholdDraft.value = value; error.value = '' },
  save: saveMemoryThreshold, busy: navigationBusy, error,
})
function onPreferenceChange(event: Event) {
  const detail = (event as CustomEvent<{ namespace: string; value: Record<string, unknown> }>).detail
  if (!detail) return
  const { namespace, value } = detail
  if (namespace === CORE_SEND_BEHAVIOR_NAMESPACE && !sendBehaviorWriting) {
    const mode = normalizeCoreSendBehaviorMode(value.mode)
    if (mode) {
      ++sendBehaviorEditVersion
      sendBehaviorPersisted = mode
    }
  } else if (namespace === KEEP_AWAKE_NAMESPACE && !keepAwakeSaving.value) {
    keepAwake.value = !!value.enabled
    displayWhileWorking.value = value.display_while_working !== false
  } else if (namespace === MEMORY_RESUME_NAMESPACE && !memoryResumeSaving.value) {
    memoryResume.value = value.enabled !== false
    const saved = String(readMemoryThreshold(value))
    if (!thresholdSettingsDraft.dirty.value) memoryThresholdDraft.value = saved
    thresholdSettingsDraft.accept(saved)
  }
}
onMounted(() => window.addEventListener('lamtools:preference-changed', onPreferenceChange))
onBeforeUnmount(() => window.removeEventListener('lamtools:preference-changed', onPreferenceChange))

function refreshNetwork() {
  networkDrafts.proxy.requestReplace(() => void fetchConfig(), Object.values(networkDrafts).map(item => item.draft))
}

function readValue(result: Record<string, unknown>): Record<string, unknown> {
  const value = result.value
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {}
}

async function fetchConfig() {
  loading.value = true
  error.value = ''
  savedField.value = ''
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: NAMESPACE }))
    form.proxy = String(value.proxy ?? '')
    form.no_proxy = String(value.no_proxy ?? '')
    form.ca_cert = String(value.ca_cert ?? '')
    for (const draft of Object.values(networkDrafts)) draft.accept()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function saveField(key: FieldKey) {
  if (loading.value || busy.value) return false
  const next = form[key].trim()
  const previous = form[key]
  form[key] = next
  savedField.value = ''
  error.value = ''
  busyKeys.value = [...busyKeys.value, key]
  try {
    await props.requestRpc('settings.update', { namespace: NAMESPACE, value: { [key]: next } })
    networkDrafts[key].accept(next)
    savedField.value = key
    return true
  } catch (e) {
    // The backend validates the field; restore the last known-good value and
    // never claim the draft was stored.
    error.value = e instanceof Error ? e.message : String(e)
    form[key] = previous
    return false
  } finally {
    busyKeys.value = busyKeys.value.filter((item) => item !== key)
  }
}

onMounted(fetchConfig)

async function fetchKeepAwake() {
  if (!keepAwakeSupported.value || keepAwakeLoading.value || keepAwakeSaving.value) return
  keepAwakeLoading.value = true
  error.value = ''
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: KEEP_AWAKE_NAMESPACE }))
    keepAwake.value = !!value.enabled
    displayWhileWorking.value = value.display_while_working !== false
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    keepAwakeLoading.value = false
  }
}

async function setKeepAwake(key: 'enabled' | 'display_while_working', next: boolean) {
  if (!keepAwakeSupported.value || keepAwakeLoading.value || keepAwakeSaving.value) return
  const setting = key === 'enabled' ? keepAwake : displayWhileWorking
  const previous = setting.value
  setting.value = next
  keepAwakeSaving.value = true
  error.value = ''
  try {
    await props.requestRpc('settings.update', {
      namespace: KEEP_AWAKE_NAMESPACE,
      value: { [key]: next },
    })
  } catch (e) {
    setting.value = previous
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    keepAwakeSaving.value = false
  }
}

onMounted(fetchKeepAwake)


async function fetchAskAutoContinue() {
  error.value = ''
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: ASK_AUTO_CONTINUE_NAMESPACE }))
    askAutoContinue.value = !!value.enabled
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  }
}

async function toggleAskAutoContinue() {
  if (askAutoContinueSaving.value) return
  const next = !askAutoContinue.value
  const previous = askAutoContinue.value
  askAutoContinue.value = next
  askAutoContinueSaving.value = true
  error.value = ''
  try {
    await props.requestRpc('settings.update', {
      namespace: ASK_AUTO_CONTINUE_NAMESPACE,
      value: { enabled: next },
    })
  } catch (e) {
    askAutoContinue.value = previous
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    askAutoContinueSaving.value = false
  }
}

onMounted(fetchAskAutoContinue)


function readMemoryThreshold(value: Record<string, unknown>): number {
  const raw = value.threshold_gb
  if (typeof raw !== 'number' || !Number.isFinite(raw) || raw <= 0) {
    return MEMORY_RESUME_DEFAULT_THRESHOLD_GB
  }
  return raw
}

async function fetchMemoryResume() {
  if (!memoryResumeSupported.value) return
  memoryResumeLoading.value = true
  error.value = ''
  memoryResumeSaved.value = false
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: MEMORY_RESUME_NAMESPACE }))
    // Absent namespace = the backend default (on, 4 GB), not "off".
    memoryResume.value = value.enabled === undefined ? true : !!value.enabled
    memoryThresholdDraft.value = String(readMemoryThreshold(value))
    thresholdSettingsDraft.accept()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    memoryResumeLoading.value = false
  }
}

async function toggleMemoryResume() {
  if (!memoryResumeSupported.value || memoryResumeBusy.value) return
  const next = !memoryResume.value
  const previous = memoryResume.value
  memoryResume.value = next
  memoryResumeSaving.value = true
  memoryResumeSaved.value = false
  error.value = ''
  try {
    await props.requestRpc('settings.update', {
      namespace: MEMORY_RESUME_NAMESPACE,
      value: { enabled: next },
    })
  } catch (e) {
    memoryResume.value = previous
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    memoryResumeSaving.value = false
  }
}

async function fetchActiveMemory(): Promise<void> {
  memoryActiveLoading.value = true
  memoryActiveSaved.value = false
  error.value = ''
  try {
    const value = readValue(await props.requestRpc('settings.get', { namespace: MEMORY_ACTIVE_NAMESPACE }))
    // 未写过的命名空间 = 后端默认（开启），不能读成关闭。
    memoryActive.value = value.enabled === undefined ? true : !!value.enabled
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    memoryActiveLoading.value = false
  }
}

async function toggleActiveMemory(): Promise<void> {
  if (memoryActiveBusy.value) return
  const next = !memoryActive.value
  const previous = memoryActive.value
  memoryActive.value = next
  memoryActiveSaving.value = true
  memoryActiveSaved.value = false
  error.value = ''
  try {
    await props.requestRpc('settings.update', {
      namespace: MEMORY_ACTIVE_NAMESPACE,
      value: { enabled: next },
    })
    memoryActiveSaved.value = true
  } catch (e) {
    memoryActive.value = previous
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    memoryActiveSaving.value = false
  }
}

async function saveMemoryThreshold() {
  if (!memoryResumeSupported.value || memoryResumeBusy.value) return false
  const parsed = Number(memoryThresholdDraft.value)
  if (!Number.isFinite(parsed) || parsed < 0.5 || parsed > 1024) {
    error.value = t("阈值需要是 0.5 到 1024 之间的数字（GB）")
    return false
  }
  const previous = memoryThresholdDraft.value
  memoryResumeSaving.value = true
  memoryResumeSaved.value = false
  error.value = ''
  try {
    await props.requestRpc('settings.update', {
      namespace: MEMORY_RESUME_NAMESPACE,
      value: { threshold_gb: parsed },
    })
    memoryThresholdDraft.value = String(parsed)
    thresholdSettingsDraft.accept()
    memoryResumeSaved.value = true
    return true
  } catch (e) {
    // The backend validates; keep the last known-good value rather than
    // pretending the draft was stored.
    memoryThresholdDraft.value = previous
    error.value = e instanceof Error ? e.message : String(e)
    return false
  } finally {
    memoryResumeSaving.value = false
  }
}

onMounted(fetchMemoryResume)
onMounted(fetchActiveMemory)
onMounted(fetchAssistantAppearance)
onMounted(fetchSendBehavior)
</script>

<style scoped>
.general-hint {
  margin: 0 0 var(--space-2);
  color: color-mix(in srgb, var(--settings-main-text, var(--theme-main-text)) 62%, transparent);
  font-size: 12px;
  line-height: 1.6;
}

.general-hint--foot {
  margin: 0;
  padding: 0 var(--space-1);
}

.general-toggle-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: var(--space-3);
  align-items: center;
}


.general-hint--inline {
  margin: 0;
}

.btn--ghost.is-on {
  color: var(--green);
}

.general-saved {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 0;
  color: var(--green);
  font-size: 12px;
}

.assistant-avatar-tuners {
  display: grid;
  gap: var(--space-2);
  max-width: 340px;
}

.general-experimental-badge {
  flex: 0 0 auto;
  padding: 1px var(--space-2);
  border-radius: 999px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--settings-main-text, var(--theme-main-text)) var(--alpha-hover), transparent);
  color: color-mix(in srgb, var(--settings-main-text, var(--theme-main-text)) 65%, transparent);
  font-size: 10px;
  line-height: 1.6;
}

.general-error {
  margin: 0;
  padding: 9px 12px;
  border: 1px solid color-mix(in srgb, var(--red) 22%, transparent);
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--red) 10%, transparent);
  color: color-mix(in srgb, var(--red) 64%, var(--settings-main-text, #fff));
  font-size: 13px;
}
</style>
