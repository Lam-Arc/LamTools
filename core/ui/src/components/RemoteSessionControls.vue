<script setup lang="ts">
import UiSelect from '@/components/UiSelect.vue'
import SundayStatus from '@/components/SundayStatus.vue'
import { ArrowLeft, ChevronRight, Eye, Expand, FileUp, Gamepad2, Gauge, Globe2, Keyboard, LockKeyhole, Maximize, Mic, Monitor, Mouse, Power, RotateCw, SlidersHorizontal, Unplug, X } from 'lucide-vue-next'
import { computed, nextTick, ref } from 'vue'
import CoreConfirmDialog from './CoreConfirmDialog.vue'
import CoreMessageSurface from './CoreMessageSurface.vue'
import RemoteNetworkStats from './RemoteNetworkStats.vue'
import SundayRange from './SundayRange.vue'
import SundaySegmented from './SundaySegmented.vue'
import SundaySwitch from './SundaySwitch.vue'
import { isPeripheralPage, type PeripheralPage } from '@/remote-desktop/peripherals'
import { initialRemoteSafetySettings, type RemoteSafetySettings } from '@/remote-desktop/safety-settings'
import '@/styles/remote-message-surface.css'

type Page = '' | 'operation' | 'display' | 'network' | 'keyboard' | 'peripherals' | 'guide' | 'more' | 'safety' | 'advanced' | 'system' | PeripheralPage
const systemActions = [{ id: 'shutdown', label: '关机', icon: Power }, { id: 'restart', label: '重启', icon: RotateCw }, { id: 'lock', label: '锁屏', icon: LockKeyhole }] as const
const confirmSystemAction = ref<(typeof systemActions)[number]>()
const panel = defineModel<Page>('panel', { required: true })
const viewOnly = defineModel<boolean>('viewOnly', { required: true })
const pointerMode = defineModel<'trackpad' | 'pointer'>('pointerMode', { required: true })
const showMouse = defineModel<boolean>('showMouse', { required: true })
const smartMouse = defineModel<boolean>('smartMouse', { required: true })
const hideToolbar = defineModel<boolean>('hideToolbar', { default: false })
const showStats = defineModel<boolean>('showStats', { required: true })
// 说明：(仅在电脑支持可确认的帧率控制时提供自适应选项)。
const adaptive = defineModel<boolean>('adaptive', { default: true })
const full = defineModel<boolean>('full', { required: true })
const pace = defineModel<number>('pace', { required: true })
const clipboardDraft = defineModel<string>('clipboardDraft', { default: '' })
const safety = defineModel<RemoteSafetySettings>('safety', { default: initialRemoteSafetySettings })
const mouseSensitivity = defineModel<number>('mouseSensitivity', { default: 100 })
const microphone = defineModel<boolean>('microphone', { default: false })
const privacyOptions = [{ value: 'off', label: '关闭' }, { value: 'screen-off', label: '息屏' }, { value: 'screensaver', label: '屏保' }]

function setSafety<K extends keyof RemoteSafetySettings>(field: K, value: RemoteSafetySettings[K]) {
  safety.value = { ...safety.value, [field]: value }
}
const props = defineProps<{
  enhanced: boolean
  zoomed: boolean
  nativeMedia?: boolean
  originalNative?: boolean
  videoRate?: number
  videoRates?: number[]
  displayBusy?: boolean
  hostActionsDisabled?: boolean
  dockSide?: 'left' | 'right'
  videoBitrateOverride?: number | null
  videoBitrateTarget?: number
  clipboardOffered?: boolean
  clipboardReady?: boolean
  clipboardBusy?: boolean
  clipboardManual?: boolean
  clipboardHint?: string
  peripheralDevices?: Partial<Record<PeripheralPage, string[]>>
  feedback: string
  preset: string
  monitor: number | null
  displays: { id: number; width: number; height: number; primary: boolean }[]
  dimensions: string
  nativeStats?: { fps: number; videoMbps: number }
  nativeStatsReady?: boolean
  videoRoundTrip?: number
  stats: { fps: number; kbps: number; ms: number; seconds: number; hostCaptureMs?: number | null; hostEncodeMs?: number | null }
}>()
const emit = defineEmits<{
  zoom: []; close: []; display: [monitor: number | null, preset: string, fps?: number, bitrate?: number | null]
  command: [op: string, data?: Record<string, unknown>]; navigate: [page: Page]
  clipboard: [direction: 'send' | 'read' | 'manual']
  files: []
  systemAction: [action: (typeof systemActions)[number]['id']]
}>()
const scroller = ref<HTMLElement>()
const titles: Record<Page, string> = { '': '', operation: '操作', display: '显示', network: '网络状态', keyboard: '键盘', peripherals: '外设', guide: '操控指南', more: '更多', safety: '安全', advanced: '高级选项', system: '系统快捷操作', mouse: '鼠标', 'peripheral-keyboard': '键盘', gamepad: '手柄' }
const peripheralLinks = [{ page: 'mouse', icon: Mouse }, { page: 'peripheral-keyboard', icon: Keyboard }, { page: 'gamepad', icon: Gamepad2 }] as const
const peripheralDetail = computed(() => isPeripheralPage(panel.value) ? panel.value : undefined)
const connectedDevices = computed(() => peripheralDetail.value ? props.peripheralDevices?.[peripheralDetail.value] ?? [] : [])
const groups = [
  { page: 'display', icon: Monitor },
  { page: 'safety', icon: Eye },
  { page: 'peripherals', icon: Mouse },
  { page: 'system', icon: Power },
  { page: 'more', icon: SlidersHorizontal },
] as const
const qualityPresets = computed(() => props.nativeMedia
  ? [{ id: 'data', text: '流畅 720p' }, { id: 'balanced', text: '清晰 1080p' }, { id: 'detail', text: '原画' }]
  : [{ id: 'data', text: '省流' }, { id: 'balanced', text: '均衡' }, { id: 'detail', text: '清晰' }])
const frameRateOptions = computed(() => (props.nativeMedia ? props.videoRates ?? [] : [2, 3, 5])
  .map(rate => ({ value: String(rate), label: String(rate) })))
const frameRateValue = computed(() => String((props.nativeMedia ? props.videoRate : pace.value) ?? ''))

function changeFrameRate(value: string) {
  const fps = Number(value)
  if (props.nativeMedia) emit('display', props.monitor, props.preset, fps)
  else pace.value = fps
}

const canSetBitrate = computed(() => props.nativeMedia && props.videoBitrateOverride !== undefined)
const manualRates = [1, 2, 4, 8, 12, 16]
const qualityValue = computed(() => canSetBitrate.value && props.videoBitrateOverride != null
  ? `bitrate:${props.videoBitrateOverride}` : props.preset)

const qualityOptions = computed(() => {
  if (props.originalNative) return [{ value: '', label: '本次不可调整' }]
  const presets = qualityPresets.value.map(item => ({
    value: item.id,
    label: item.text + (canSetBitrate.value ? ' · 自动' : '')
      + (canSetBitrate.value && props.videoBitrateOverride === null && item.id === props.preset && props.videoBitrateTarget
        ? ' ' + props.videoBitrateTarget / 1_000_000 + ' Mbps' : ''),
  }))
  if (!canSetBitrate.value) return presets
  const rates = manualRates.map(mbps => ({ value: 'bitrate:' + mbps * 1_000_000, label: mbps + ' Mbps', group: '手动码率' }))
  if (props.videoBitrateOverride != null && !manualRates.includes(props.videoBitrateOverride / 1_000_000)) {
    rates.push({ value: 'bitrate:' + props.videoBitrateOverride, label: props.videoBitrateOverride / 1_000_000 + ' Mbps', group: '手动码率' })
  }
  return [...presets, ...rates]
})
const monitorOptions = computed(() => props.originalNative
  ? [{ value: 'unknown', label: '未确认显示器' }]
  : [{ value: '', label: '主屏幕' }, ...props.displays.map((display, i) => ({ value: String(display.id), label: '屏幕 ' + (i + 1) + ' · ' + display.width + '×' + display.height }))])

function changeQuality(value: string) {
  if (qualityPresets.value.some(item => item.id === value)) {
    emit('display', props.monitor, value, undefined, canSetBitrate.value ? null : undefined)
  } else if (canSetBitrate.value && value.startsWith('bitrate:')) {
    emit('display', props.monitor, props.preset, undefined, Number(value.slice('bitrate:'.length)))
  }
}
async function navigate(next: Page) {
  emit('navigate', next)
  await nextTick()
  if (scroller.value) scroller.value.scrollTop = 0
}
function back() {
  if (peripheralDetail.value) void navigate('peripherals')
  else if (panel.value === 'network' || panel.value === 'guide' || panel.value === 'advanced') void navigate('more')
  else if (panel.value !== 'keyboard' && panel.value !== 'operation') void navigate('operation')
  else panel.value = ''
}

function submitSystemAction() {
  if (!confirmSystemAction.value) return
  emit('systemAction', confirmSystemAction.value.id)
  confirmSystemAction.value = undefined
}
</script>

<template>
  <!-- 说明：(底部工具栏与分级面板，能力与实测数据按当前连接显示)。 -->
  <button class="remote-sheet-scrim" :class="{ 'remote-sheet-scrim--docked': dockSide }" type="button" aria-label="收起面板" @click="panel = ''" />
  <CoreMessageSurface class="remote-sheet remote-message-glass" role="region" :aria-label="titles[panel]"
    :class="{ 'remote-sheet--native-display': nativeMedia && panel === 'display', 'remote-sheet--operation': panel === 'operation', 'remote-sheet--safety': panel === 'safety', 'remote-sheet--compact': panel === 'peripherals' || peripheralDetail || panel === 'more' || panel === 'system', 'remote-sheet--docked': dockSide, 'remote-sheet--dock-left': dockSide === 'left', 'remote-sheet--dock-right': dockSide === 'right' }">
    <header class="remote-sheet__head">
      <!-- 说明：(首层只留关闭与退出，进入子页才显示上一级)。 -->
      <button v-if="panel !== 'operation'" type="button" aria-label="返回上一级" @click="back"><ArrowLeft :size="19" aria-hidden="true" /></button>
      <h3>{{ titles[panel] }}</h3>
      <!-- 说明：(用断开连接图标保留退出入口及无障碍名称) -->
      <button v-if="panel === 'operation'" class="remote-operation-stop" type="button" aria-label="退出远控" title="退出远控" @click="emit('close')">
        <Unplug :size="19" aria-hidden="true" />
      </button>
      <button type="button" aria-label="收起面板" @click="panel = ''"><X :size="20" aria-hidden="true" /></button>
    </header>
    <div ref="scroller" class="remote-sheet__body">
      <p v-if="feedback" class="remote-sheet__error" role="alert"><SundayStatus kind="error">{{ feedback }}</SundayStatus></p>
      <template v-if="panel === 'operation'">
        <div class="remote-operation-input">
          <h4>输入方式</h4>
          <!-- 说明：(只显示两种输入方式，用短句明确定位与点按的区别)。 -->
          <div class="remote-segment" aria-label="输入方式">
            <button type="button" :aria-pressed="!enhanced || pointerMode === 'trackpad'" :disabled="viewOnly" @click="pointerMode = 'trackpad'; panel = ''">屏幕触控</button>
            <button type="button" :aria-pressed="enhanced && pointerMode === 'pointer'" :disabled="!enhanced || viewOnly" @click="pointerMode = 'pointer'; panel = ''">鼠标指针模式</button>
          </div>
          <p class="remote-note">{{ enhanced ? (pointerMode === 'trackpad' ? '滑动移动指针，轻点左击。' : '点画面定位，用左右键点击。') : '此电脑版本仅支持点哪里就点击哪里。' }}</p>
          <SundaySwitch v-if="pointerMode === 'trackpad'" v-model="showMouse" class="remote-show-mouse"
            label="显示鼠标按键" :disabled="!enhanced || viewOnly">显示鼠标按键</SundaySwitch>
        </div>
        <div class="remote-settings remote-operation-pages">
          <button v-for="item in groups" :key="item.page" class="remote-row" type="button" @click="navigate(item.page)"><component :is="item.icon" :size="17" aria-hidden="true" /><span>{{ titles[item.page] }}</span><ChevronRight :size="16" aria-hidden="true" /></button>
        </div>
        <div class="remote-operation-shortcuts">
          <button type="button" :aria-pressed="viewOnly" @click="viewOnly = !viewOnly"><Eye :size="17" aria-hidden="true" />仅观看</button>
          <button type="button" :aria-pressed="full" @click="full = !full; panel = ''"><Expand :size="17" aria-hidden="true" />全屏窗口</button>
          <button type="button" :aria-pressed="zoomed" data-remote-desktop-zoom @click="emit('zoom')"><Maximize :size="17" aria-hidden="true" />{{ zoomed ? '适应屏幕' : '放大画面' }}</button>
        </div>
      </template>
      <template v-else-if="panel === 'display'">
        <!-- 说明：(显示页只保留三个设置，画质档和手动码率共用一个选择器)。 -->
        <div class="remote-settings remote-display-settings">
          <div class="remote-row"><span>帧率</span>
            <!-- 说明：(帧率沿用 Sunday 分段控件，仅选中档位有填色) -->
            <fieldset v-if="frameRateOptions.length" class="remote-frame-rates" :disabled="nativeMedia && (!enhanced || displayBusy)">
              <SundaySegmented class="remote-rounded-segment" label="目标帧率"
                :options="frameRateOptions" :model-value="frameRateValue" @update:model-value="changeFrameRate" />
            </fieldset>
            <small v-else-if="originalNative">电脑未提供可确认的帧率设置</small>
            <small v-else>正在读取…</small>
          </div>
          <div v-if="originalNative && frameRateOptions.length" class="remote-row">
            <span>弱网自动调节帧率</span>
            <SundaySwitch v-model="adaptive" label="弱网自动调节帧率" :disabled="displayBusy" />
          </div>
          <label v-if="!originalNative" class="remote-row"><span>码率（画质）</span>
            <UiSelect aria-label="码率（画质）" class="remote-select" :model-value="originalNative ? '' : qualityValue"
              :options="qualityOptions" :disabled="originalNative || !enhanced || displayBusy" :menu-min-width="248" @update:model-value="changeQuality" />
          </label>
          <label v-if="!originalNative" class="remote-row"><span>显示器</span>
            <UiSelect aria-label="显示器" class="remote-select" :model-value="originalNative ? 'unknown' : String(monitor ?? '')"
              :options="monitorOptions" :disabled="originalNative || displayBusy || !displays.length" :menu-min-width="248"
              @update:model-value="emit('display', $event === '' ? null : Number($event), preset)" />
          </label>
        </div>
      </template>
      <template v-else-if="panel === 'peripherals'">
        <!-- 说明：(三个设备入口和一个麦克风开关)。 -->
        <div class="remote-settings remote-peripheral-links">
          <button v-for="item in peripheralLinks" :key="item.page" class="remote-row" type="button" @click="navigate(item.page)">
            <component :is="item.icon" :size="17" aria-hidden="true" /><span>{{ titles[item.page] }}</span><ChevronRight :size="16" aria-hidden="true" />
          </button>
          <div class="remote-row"><Mic :size="17" aria-hidden="true" /><span>麦克风</span><SundaySwitch v-model="microphone" label="麦克风" /></div>
        </div>
      </template>
      <template v-else-if="peripheralDetail">
        <h4>已连接</h4>
        <ul v-if="connectedDevices.length" class="remote-settings remote-peripheral-devices">
          <li v-for="(device, index) in connectedDevices" :key="index" class="remote-row"><span>{{ device }}</span></li>
        </ul>
        <p v-else class="remote-note">未检测到{{ titles[peripheralDetail] }}</p>
        <div v-if="peripheralDetail === 'mouse'" class="remote-settings remote-peripheral-sensitivity">
          <SundayRange v-model="mouseSensitivity" label="传递灵敏度" :min="50" :max="200" :step="10" suffix="%" />
        </div>
      </template>
      <template v-else-if="panel === 'safety'">
        <!-- 说明：(安全页呈现完整设置和依赖状态，选择由当前远控界面保存)。 -->
        <div class="remote-settings remote-safety-settings">
          <div class="remote-row"><span>自动解锁被控端</span>
            <SundaySwitch label="自动解锁被控端" :model-value="safety.autoUnlock" @update:model-value="setSafety('autoUnlock', $event)" />
          </div>
          <div class="remote-row"><span>远控结束后锁屏</span>
            <SundaySwitch label="远控结束后锁屏" :disabled="hostActionsDisabled" :model-value="safety.lockOnExit" @update:model-value="setSafety('lockOnExit', $event)" />
          </div>
          <div class="remote-row"><span>静音</span>
            <SundaySwitch label="静音" :disabled="hostActionsDisabled" :model-value="safety.mute" @update:model-value="setSafety('mute', $event)" />
          </div>
          <div class="remote-row remote-safety-restore"><span>结束后恢复声音</span>
            <SundaySwitch label="结束后恢复声音" size="sm" :disabled="hostActionsDisabled || !safety.mute"
              :model-value="safety.restoreSound" @update:model-value="setSafety('restoreSound', $event)" />
          </div>
          <div class="remote-row"><span>防窥模式</span>
            <SundaySegmented class="remote-rounded-segment" label="防窥模式" :options="privacyOptions" :model-value="safety.privacy"
              @update:model-value="setSafety('privacy', $event)" />
          </div>
          <div v-if="!originalNative || clipboardOffered" class="remote-row"><span>同步剪贴板</span>
            <SundaySwitch label="同步剪贴板" :disabled="originalNative && !clipboardReady" :model-value="safety.syncClipboard" @update:model-value="setSafety('syncClipboard', $event)" />
          </div>
          <p v-else class="remote-note">电脑端尚未提供剪贴板同步，可在本机键盘中粘贴文字。</p>
        </div>
        <section v-if="clipboardOffered" class="remote-safety-clipboard" aria-label="远控剪贴板">
          <div v-if="clipboardReady" class="remote-segment">
            <button type="button" :disabled="clipboardBusy" data-clipboard-send @click="emit('clipboard','send')">发送到电脑</button>
            <button type="button" :disabled="clipboardBusy" data-clipboard-read @click="emit('clipboard','read')">读取到本机</button>
          </div>
          <p v-else class="remote-note">手动收发需要电脑授权。</p>
          <form v-if="clipboardReady && clipboardManual" @submit.prevent="emit('clipboard','manual')">
            <textarea v-model="clipboardDraft" maxlength="1536" aria-label="粘贴要发送的文字" />
            <button type="submit" :disabled="clipboardBusy || !clipboardDraft">发送这段文字</button>
          </form>
          <p v-if="clipboardHint" class="remote-note" role="status"><SundayStatus kind="notice">{{ clipboardHint }}</SundayStatus></p>
        </section>
      </template>
      <template v-else-if="panel === 'more'">
        <!-- 说明：(更多仅保留两个入口)。 -->
        <div class="remote-settings">
          <button class="remote-row" type="button" @click="navigate('network')"><Globe2 :size="17" aria-hidden="true" /><span>网络状态</span><ChevronRight :size="16" aria-hidden="true" /></button>
          <button class="remote-row" type="button" @click="emit('files')"><FileUp :size="17" aria-hidden="true" /><span>文件传输</span><ChevronRight :size="16" aria-hidden="true" /></button>
        </div>
      </template>
      <template v-else-if="panel === 'system'">
        <!-- 说明：(系统操作各自确认，文件传输保留独立入口)。 -->
        <div class="remote-settings">
          <button v-for="action in systemActions" :key="action.id" class="remote-row" type="button" :disabled="hostActionsDisabled" @click="confirmSystemAction = action">
            <component :is="action.icon" :size="17" aria-hidden="true" /><span>{{ action.label }}</span><ChevronRight :size="16" aria-hidden="true" />
          </button>
        </div>
      </template>
      <template v-else-if="panel === 'network'">
        <div class="remote-settings">
          <div class="remote-row">
            <RemoteNetworkStats :fps="nativeMedia ? nativeStats?.fps : stats.fps"
              :latency-ms="nativeMedia ? videoRoundTrip : stats.ms" :mbps="nativeMedia ? nativeStats?.videoMbps : stats.kbps / 1000"
              :latency-label="originalNative ? '连接往返延迟' : nativeMedia ? undefined : '整帧请求耗时'" />
          </div>
          <div class="remote-row"><span>常驻显示网络状态</span><SundaySwitch v-model="showStats" label="常驻显示网络状态" /></div>
        </div>
      </template>
      <template v-else-if="panel === 'advanced'">
        <div class="remote-settings">
          <label class="remote-row"><Mouse :size="17" aria-hidden="true" /><span>智能鼠标 <small>指针模式支持实体鼠标右键</small></span><input v-model="smartMouse" type="checkbox" :disabled="!enhanced || viewOnly"></label>
          <label class="remote-row"><Gauge :size="17" aria-hidden="true" /><span>显示性能浮层</span><input v-model="showStats" type="checkbox"></label>
        </div>
      </template>
      <template v-else>
        <div class="remote-settings"><p class="remote-guide">屏幕触控：单指滑动移动指针，轻点在指针处左击。<br>双指上下滑动滚动，双指轻点右击。<br><template v-if="originalNative">长按后松手右击，长按后滑动并松手完成拖拽。<br>双指分开放大，合拢缩小，放大后双指平移。<br></template><br>鼠标指针模式：点画面放置指针，再按左键或右键；放大后仍可拖动画面。<br>仅观看：保留画面，不发送鼠标和键盘输入。</p></div>
      </template>
    </div>
  </CoreMessageSurface>
  <CoreConfirmDialog v-if="panel === 'system'" :open="Boolean(confirmSystemAction)"
    :title="confirmSystemAction ? '让被控电脑' + confirmSystemAction.label + '？' : ''"
    :confirm-label="confirmSystemAction?.label" detail="此操作会中断当前远控。"
    @confirm="submitSystemAction" @cancel="confirmSystemAction = undefined" />
</template>

<style scoped>
/* 说明：(操作卡内的分组、切换项与按钮采用统一的大圆角) */
.remote-sheet {
  --remote-control-radius: 18px;
  --remote-segment-item-radius: 999px;
  --settings-main-text: var(--viewer-text);
  --settings-control-solid: var(--remote-selected);
  --settings-control-text: var(--remote-selected-ink);
  color-scheme: dark;
}
.remote-sheet-scrim { position:absolute; inset:0 0 calc(var(--native-safe-area-bottom,0px) + 68px); z-index:2; border:0; background:#0002; }
.remote-sheet.message-surface { position:absolute; z-index:3; inset:auto max(8px, env(safe-area-inset-right, 0px)) calc(var(--native-safe-area-bottom,0px) + 68px) max(8px, env(safe-area-inset-left, 0px)); display:flex; flex-direction:column; max-height:min(53%,460px); }
.remote-sheet :deep(.message-surface__body) { display: flex; flex-direction: column; min-height: 0; max-height: inherit; overflow: hidden; }
.remote-sheet__head { flex:none; display:grid; grid-template-columns:44px 1fr 44px; align-items:center; padding:4px 8px; border-bottom:1px solid var(--remote-hairline); }
.remote-sheet__head h3 { margin:0; text-align:center; font-size:16px; font-weight:600; }
.remote-sheet button { color:inherit; font-family:inherit; cursor:pointer; }
.remote-sheet button:focus-visible, .remote-sheet input:focus-visible, .remote-sheet :deep(.ui-select-trigger:focus-visible) { outline:2px solid #a3c5ff; outline-offset:-2px; }
.remote-sheet button:disabled { opacity:.45; cursor:default; }
/* 说明：(用跟随按钮圆角的按压反馈替代系统蓝色触摸底色) */
.remote-sheet__head button {
  min-height: 44px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 999px;
  background: transparent;
  -webkit-tap-highlight-color: transparent;
}
.remote-sheet__head button:active {
  background: color-mix(in srgb, currentColor var(--alpha-active, 12%), transparent);
}
.remote-sheet__head button:focus-visible { outline-color: currentColor; }
.remote-sheet__body { overflow:auto; overscroll-behavior:contain; overflow-wrap:anywhere; padding:14px max(14px,env(safe-area-inset-right)) 18px max(14px,env(safe-area-inset-left)); }
.remote-sheet__body > * { max-width:820px; margin-inline:auto; }
.remote-sheet h4 { margin:12px auto 6px; font-size:12px; color:#b8c3d5; font-weight:500; }
.remote-segment {
  display: flex;
  gap: 2px;
  padding: 3px;
  background: var(--remote-control-rest);
  border-radius: 999px;
}
.remote-segment button {
  flex: 1;
  min-height: 44px;
  min-width: 0;
  padding: 4px 2px;
  border: 0;
  background: transparent;
  border-radius: var(--remote-segment-item-radius);
  font-size: 13px;
  font-weight: 500;
}
.remote-sheet button[aria-pressed=true] { color: var(--remote-selected-ink); background: var(--remote-selected); }
.remote-settings {
  border-radius: var(--remote-control-radius);
  overflow: hidden;
  margin-block: 0;
  background: color-mix(in srgb, currentColor 6%, transparent);
}
.remote-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  min-height: 46px;
  text-align: start;
  padding: 6px 14px;
  border: 0;
  background: transparent;
  font-size: 14px;
  box-sizing: border-box;
}
.remote-row + .remote-row { border-top: 1px solid color-mix(in srgb, currentColor 9%, transparent); }
.remote-row > span { flex: 1; min-width: 0; }
.remote-row small { color: #c1ccdf; font-size: 12px; text-align: end; }
.remote-row > svg:first-child { color: var(--remote-selected); }
.remote-row > svg:last-child { color: var(--viewer-muted); }
.remote-row .remote-network-stats { flex-wrap: wrap; justify-content: space-between; }
.remote-row .sunday-switch { min-height: 44px; }
.remote-row:enabled:active, .remote-operation-shortcuts button:enabled:active { background: var(--remote-control-down); }
@media (hover: hover) {
  .remote-row:enabled:hover, .remote-operation-shortcuts button:not([aria-pressed=true]):hover { background: var(--remote-control-rest); }
}
.remote-row > input[type=checkbox] { appearance:none; display:grid; align-items:center; width:38px; height:23px; flex:none; margin:0; padding:2px; border:1px solid #73819a; border-radius:999px; background:#343e50; cursor:pointer; }
.remote-row > input[type=checkbox]::before { content:''; width:15px; height:15px; border-radius:50%; background:#e9f1ff; }
.remote-row > input[type=checkbox]:checked { background:#2e589b; border-color:#799de2; justify-items:end; }
.remote-row > input[type=checkbox]:disabled { opacity:.45; cursor:default; }
.remote-row button { min-height:38px; border-radius:var(--remote-control-radius); border:0; background:var(--remote-control-rest); color:inherit; padding:4px 8px; }
.remote-note,.remote-guide,.remote-sheet__error { margin-block:8px; color:#c1ccdf; line-height:1.55; font-size:12px; }
.remote-guide { padding:8px 12px; }
.remote-sheet__error { color:#ffc5c5; }
@media (orientation:landscape) { .remote-sheet { max-height:min(58%,470px); } }
/* The same stop action stays above the scrolling body. Input and page
   links have priority; uncommon window and view controls stay in the sheet. */
.remote-sheet--operation { width: min(100%, 720px); margin-inline: auto; max-height: min(65%, 430px); }
.remote-sheet--operation .remote-sheet__head { grid-template-columns: minmax(0,1fr) 44px 44px; }
.remote-sheet--operation .remote-sheet__head h3 { text-align: start; padding-inline-start: 12px; }
.remote-sheet__head .remote-operation-stop { color: #ffb9b6; }
.remote-sheet__head .remote-operation-stop:hover { background: rgb(255 163 146 / .12); }
.remote-sheet--operation .remote-sheet__body {
  display: grid;
  grid-auto-rows: max-content;
  align-content: start;
  gap: 12px;
  padding-block: 12px;
}
.remote-sheet--operation .remote-sheet__body > * { margin: 0; min-width: 0; }
.remote-operation-input h4 { margin: 0 8px 8px; color: var(--viewer-muted); font-size: 12px; line-height: 1.4; font-weight: 500; }
.remote-operation-input .remote-note { margin: 7px 8px 0; }
.remote-operation-input .remote-show-mouse {
  display: flex;
  flex-direction: row-reverse;
  justify-content: space-between;
  align-items: center;
  min-height: 44px;
  margin: 4px 8px -7px;
  font-size: 14px;
}
.remote-operation-shortcuts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; }
.remote-operation-shortcuts button {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 5px;
  min-height: 58px;
  padding: 5px 2px;
  border: 0;
  border-radius: 16px;
  background: var(--remote-control-rest);
  font-size: 12px;
  line-height: 1.3;
}
@media (min-width: 640px) {
  .remote-sheet--operation .remote-sheet__body { grid-template-columns: repeat(2, minmax(0,1fr)); }
  .remote-sheet--operation .remote-sheet__error, .remote-operation-shortcuts { grid-column: 1 / -1; }
}
@media (min-width: 640px) and (orientation: landscape) {
  .remote-sheet--operation { max-height: min(60%, 430px); }
}
.remote-sheet--native-display { width: min(100%, 720px); margin-inline: auto; max-height: min(62%, 440px); }
.remote-display-settings { margin-block: 0; }
.remote-display-settings .remote-row { padding-block: var(--space-1, 4px); }
.remote-display-settings .remote-row > :is(.remote-select, .remote-frame-rates) { width: min(68%, 220px); }
/* Remote viewing can itself occupy the modal layer. Its portalled menu must stay above it. */
.remote-select {
  --ui-select-layer: calc(var(--z-modal, 700) + 1);
  --settings-control-solid: #222c3c;
  --settings-control-text: #f3f6fc;
}
.remote-select :deep(.ui-select-trigger) {
  min-height: 44px; border-radius: var(--remote-control-radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.remote-frame-rates { min-inline-size: 0; margin: 0; padding: 0; border: 0; }
.remote-frame-rates .remote-rounded-segment { width: 100%; }
.remote-frame-rates:disabled { opacity: .45; }
.remote-frame-rates:disabled :deep(.sunday-segmented__item) { opacity: 1; }
.remote-sheet--safety { width: min(100%, 720px); margin-inline: auto; max-height: min(75%, 440px); }
.remote-safety-settings { margin-block: 0; }
.remote-safety-settings .remote-safety-restore { padding-inline-start: calc(var(--space-4, 16px) + var(--space-3, 12px)); }
.remote-safety-settings .remote-safety-restore:has(input:disabled) > span { opacity: .68; }
.remote-sheet :deep(.sunday-switch__track) { border-radius: calc(var(--sunday-h) / 2); }
.remote-sheet :deep(.sunday-switch__thumb) { border-radius: 50%; }
.remote-safety-settings .sunday-segmented { width: min(68%, 220px); }
.remote-sheet .remote-rounded-segment { border-radius: var(--remote-segment-item-radius); }
.remote-rounded-segment :deep(:is(.sunday-segmented__indicator, .sunday-segmented__item)) {
  border-radius: var(--remote-segment-item-radius);
}
.remote-rounded-segment :deep(.sunday-segmented__item) {
  flex: 1;
  min-width: 0;
  min-height: var(--interaction-height-lg, 42px);
}
.remote-frame-rates :deep(.sunday-segmented__item) { padding-inline: var(--space-1, 4px); }
.remote-sheet--compact { width: min(100%, 720px); margin-inline: auto; max-height: min(65%, 440px); }
.remote-peripheral-links { margin-block: 0; }
.remote-peripheral-devices { list-style: none; padding: 0; }
.remote-peripheral-sensitivity { padding: var(--space-3, 12px); }
.remote-safety-clipboard { margin-block-start: var(--space-3, 12px); }
/* 说明：(卡片紧贴工具胶囊并向画面内侧展开)。 */
.remote-sheet-scrim--docked { inset: 0; background: transparent; }
.remote-sheet.message-surface.remote-sheet--docked {
  --dock-card-inset: calc(max(var(--remote-dock-inset, 12px), env(safe-area-inset-left, 0px), env(safe-area-inset-right, 0px)) + var(--remote-dock-width, 64px) + var(--space-2, 8px));
  inset: var(--remote-dock-center, 50%) auto auto;
  transform: translateY(-50%);
  width: min(390px, calc(100% - var(--dock-card-inset) - var(--space-3, 12px)));
  max-height: min(82%, 580px);
  margin: 0;
}
.remote-sheet.message-surface.remote-sheet--dock-left { left: var(--dock-card-inset); }
.remote-sheet.message-surface.remote-sheet--dock-right { right: var(--dock-card-inset); }
.remote-sheet--docked.remote-sheet--operation .remote-sheet__body { grid-template-columns: minmax(0, 1fr); }
.remote-sheet--docked .remote-sheet__body { padding: 12px; }
@media (max-width: 352px) {
  .remote-sheet--docked .remote-sheet__body { padding-inline: 8px; }
  .remote-sheet--docked .remote-row { padding-inline: 10px; gap: 6px; }
  .remote-segment button { font-size: 12px; }
  .remote-safety-settings .remote-row:has(.sunday-segmented) { flex-wrap: wrap; }
  .remote-safety-settings .sunday-segmented { width: 100%; }
}
@media (prefers-reduced-motion:no-preference) { button { transition:background-color .15s ease-out; } }
</style>
