<template>
  <!-- user:“好他妈丑，重做，按照最优秀的标准，全力以赴”+(工坊以素材准备为主线，训练动作和已有音色始终可见，保留全部原生训练行为)。 -->
  <dialog ref="dialog" class="workshop" aria-label="音色工坊" @close="emit('close')">
    <header class="workshop-header">
      <div class="workshop-title"><span class="workshop-mark" aria-hidden="true"><AudioLines :size="24" :stroke-width="1.5" /></span><div><h2>音色工坊</h2><p>在本机训练新音色，共用一份底模。已有音色仍可试听和使用。</p></div></div>
      <button type="button" class="btn btn--ghost close-button" aria-label="关闭音色工坊" @click="emit('close')"><X :size="19" aria-hidden="true" /></button>
    </header>
    <div class="workshop-layout">
      <form class="training-pane" @submit.prevent="start">
        <div class="workshop-body">
          <div class="workflow" aria-label="训练流程"><span :class="{current: !rows.length}"><b>1</b>导入录音</span><ArrowRight :size="13" aria-hidden="true" /><span :class="{current: rows.length && !busy}"><b>2</b>核对台词</span><ArrowRight :size="13" aria-hidden="true" /><span :class="{current: busy}"><b>3</b>训练音色</span></div>
          <label class="name-field"><span>音色名称 <small>最多 48 字</small></span><input v-model.trim="name" :maxlength="maxName" placeholder="给这个声音取个名字" :disabled="busy || pending" /></label>
          <div v-if="!rows.length" class="import-empty">
            <span class="import-symbol" aria-hidden="true"><FileAudio :size="28" :stroke-width="1.3" /></span>
            <h3>从一组清晰录音开始</h3>
            <p>同一个人的声音，台词可自动生成并核对。</p>
            <button data-workshop-import class="btn btn--primary" type="button" :disabled="busy || pending" @click="pick"><Plus :size="16" aria-hidden="true" />添加录音</button>
            <small>也可同时选中同名 TXT，自动匹配台词</small>
          </div>
          <div v-else class="sample-review">
            <div class="sample-heading"><div><h3>录音与台词 <span>{{ rows.length }}</span></h3><p>{{ ready }} 段已有台词<span v-if="transcribing"> · 正在自动生成</span></p></div><button data-workshop-import class="btn btn--secondary" type="button" :disabled="busy || pending" @click="pick"><Plus :size="14" aria-hidden="true" />添加录音</button></div>
            <ol class="samples">
              <li v-for="(row, index) in rows" :key="row.path">
                <div class="sample-title"><span class="sample-number">{{ String(index + 1).padStart(2, '0') }}</span><label :for="'voice-transcript-'+index">{{ row.name }}</label><button class="btn btn--ghost remove-sample" type="button" :disabled="busy || pending" :aria-label="'移除 '+row.name" @click="rows = rows.filter(x => x.path !== row.path)"><X :size="14" aria-hidden="true" /></button></div>
                <textarea :id="'voice-transcript-'+index" v-model.trim="row.text" @input="edited.add(row.path)" rows="2" :maxlength="maxTranscript" placeholder="填写这段音频的原话" :disabled="busy || pending" />
                <small v-if="row.note">{{ row.note }}</small>
                <small v-if="row.text.length > maxTranscript">台词超过 2000 字，请缩短或拆分录音后重新导入。</small>
              </li>
            </ol>
          </div>
          <div class="material-guide"><span>素材要求</span><p>10–200 段不重复的录音，每段 0.75–50 秒。<br />每段台词最多 2000 字，保持与录音一致。</p></div>
          <p v-if="transcribing && !rows.length" role="status">正在生成台词稿，可以边等边核对。</p>
          <p v-if="issue || previewError" class="issue" role="alert">{{ issue || previewError }} <ErrorFeedback area="Voice workshop" :error="issue || previewError" /></p>
        </div>
        <footer class="training-footer">
          <section v-if="(setup || checkingAssets) && (!busy || preparingSetup)" class="workshop-setup" aria-live="polite">
            <div>
              <p>{{ setupTitle }}</p>
              <small>{{ setupDetail }}</small>
            </div>
            <div v-if="setup && !checkingAssets && !busy && !unsupportedSetup && (setup.state === 'missing' || setup.state === 'failed')" class="setup-actions">
              <button class="btn btn--ghost" type="button" :disabled="pending" @click="importTrainingAssets(false)">使用已有官方文件</button>
              <button v-if="setup.issue === 'temporary_asset'" class="btn btn--ghost" type="button"
                      :disabled="pending" @click="importTrainingAssets(true)">复制临时文件到 Sunday</button>
              <button class="btn btn--secondary" type="button" :disabled="pending" @click="prepareTraining">{{ setup.state === 'failed' ? '继续准备' : (setup.knownBytes || setup.additional ? '下载训练组件' : '准备训练组件') }}</button>
            </div>
            <div v-else-if="preparingSetup && setup?.currentTotal" class="sunday-progress" role="progressbar"
                 aria-label="当前组件进度" :aria-valuenow="setupPercent" aria-valuemin="0" aria-valuemax="100">
              <span :style="{width: setupPercent + '%'}" />
            </div>
          </section>
          <div v-if="busy && !preparingSetup" class="training-progress" aria-live="polite"><p>{{ phaseLabel }} <span>{{ progress }}%</span></p><div class="sunday-progress" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100" aria-label="训练进度"><span :style="{width: progress + '%'}" /></div></div>
          <div class="training-action"><p id="voice-training-hint">{{ trainingHint }}</p><button v-if="busy" class="btn btn--secondary" type="button" :disabled="pending" @click="cancel">{{ preparingSetup ? '取消准备' : '取消训练' }}</button><button v-else data-voice-train class="btn btn--primary" type="submit" :disabled="pending || !canTrain" aria-describedby="voice-training-hint">开始训练<ArrowRight :size="15" aria-hidden="true" /></button></div>
        </footer>
      </form>
      <aside class="workshop-result" aria-label="我的音色">
        <div class="library-heading"><h3>我的音色</h3><span>{{ saved.length }}</span></div>
        <p class="library-description">训练或导入的音色，共用本地播报资源。</p>
        <div class="import-lora-actions" role="group" aria-label="导入 LoRA">
          <button data-workshop-import-lora class="btn btn--secondary import-lora" type="button" :disabled="pending"
                  aria-label="从文件或 ZIP 导入 LoRA" aria-describedby="workshop-import-lora-hint" @click="importVoice('files')">文件 / ZIP</button>
          <button data-workshop-import-lora-folder class="btn btn--secondary import-lora" type="button" :disabled="pending"
                  aria-label="从文件夹导入 LoRA" aria-describedby="workshop-import-lora-hint" @click="importVoice('folder')"><FolderOpen :size="15" aria-hidden="true" />文件夹</button>
        </div>
        <small id="workshop-import-lora-hint" class="import-lora-hint">导入 LoRA：选择音色文件夹、ZIP，或 adapter.lora 和 speaker.spk（也可选择 manifest.json）。</small>
        <p v-if="voiceImportIssue" class="issue" role="alert">{{ voiceImportIssue }} <ErrorFeedback area="Voice workshop / Import" :error="voiceImportIssue" /></p>
        <p v-if="voiceImportNote" data-lora-note class="completion-note" role="status">{{ voiceImportNote }}</p>
        <p v-if="previewError" class="issue" role="alert">{{ previewError }} <ErrorFeedback area="Voice workshop / Preview" :error="previewError" /></p>
        <p v-else-if="previewStatus" class="preview-status" role="status">{{ previewStatus }}</p>
        <button v-if="previewNeedsPreparation" data-workshop-prepare-preview class="btn btn--primary stop-preview" type="button" @click="emit('prepare-preview')">{{ previewPrepareLabel || '准备并试听' }}</button>
        <button v-if="previewing" class="btn btn--secondary stop-preview" type="button" @click="emit('stop-preview')"><Square :size="13" aria-hidden="true" />停止试听</button>
        <p v-if="newVoice && !busy" class="completion-note" role="status"><Check :size="15" aria-hidden="true" />训练完成，可以试听新音色。</p>
        <div v-if="!saved.length" class="library-empty"><AudioLines :size="22" :stroke-width="1.4" aria-hidden="true" /><p>第一个声音<br />从左侧的录音开始。</p></div>
        <div v-else class="saved-voices">
          <div v-for="voice in saved" :key="voice.id" class="saved-voice">
            <span class="saved-symbol" aria-hidden="true"><AudioLines :size="22" :stroke-width="1.5" /></span>
            <div class="saved-info"><strong>{{ voice.label }}</strong><small>{{ playbackDetail(voice) }}</small></div>
            <div class="saved-actions"><button class="btn btn--secondary" type="button" :disabled="(busy && !preparingSetup) || pending" @click="previewVoice(voice)"><Play :size="13" aria-hidden="true" />{{ needsPlayback(voice) ? (playback?.bytes ? '下载并试听' : '准备并试听') : '试听' }}</button><button class="btn btn--ghost use-voice" type="button" :disabled="(busy && !preparingSetup) || pending" @click="apply(voice.id)">用这个音色朗读<ArrowRight :size="13" aria-hidden="true" /></button></div>
          </div>
        </div>
        <p class="local-note"><AudioLines :size="13" aria-hidden="true" /> 训练与合成均在本机完成</p>
      </aside>
    </div>
  </dialog>
</template>
<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowRight, AudioLines, Check, FileAudio, FolderOpen, Plus, Play, Square, X } from 'lucide-vue-next'
import '@/styles/sunday-controls.css'
import { splitNative } from '@/split/native'
import { isWorkshopVoice, saveWorkshopVoice, sharedPlaybackMissing, type SharedPlaybackStatus } from '@/speech/replyPlayback'
import { speechLabel } from '@/composer/dictationSettingsLabels'
import { formatSpeechDownloadBytes } from '@/speech/formatSpeechDownloadBytes'

interface Sample { path: string; name: string; text: string; note?: string }
interface Voice { id: string; label: string; sharedPlayback?: boolean }
interface Setup { state: 'ready' | 'missing' | 'unknown' | 'preparing' | 'failed'; knownBytes: number; additional: boolean; issue?: string; phase?: string; currentBytes?: number; currentTotal?: number; playbackReady?: boolean; playbackBytes?: number }
interface Reply { setup?: Setup; checking?: boolean; busy?: boolean; phase?: string; progress?: number; issue?: string; voices?: Voice[]; transcript?: string; transcriptJob?: string; previewVoice?: string; importedVoice?: string; importedLabel?: string; existing?: boolean }
const emit = defineEmits<{ close: []; applied: [voice: string]; preview: [voice: string, prepare?: boolean]; 'stop-preview': []; 'prepare-preview': [] }>()
const props = defineProps<{
  previewing?: boolean; previewError?: string; previewStatus?: string
  previewNeedsPreparation?: boolean; previewPrepareLabel?: string; playback?: SharedPlaybackStatus
}>()
function needsPlayback(voice: Voice) {
  return Boolean(voice.sharedPlayback && props.playback?.available && !props.playback.ready)
}
function playbackDetail(voice: Voice) {
  if (!voice.sharedPlayback) return '本地音色'
  const info = props.playback
  if (!info) return '本地音色 · 正在检查播报资源'
  if (info.issue === 'integrity') return '未能校验本地播报组件'
  if (!info.available) return '此设备不支持本地播报'
  if (info.ready) return '本地音色 · 播报组件已就绪'
  const missing = sharedPlaybackMissing(info.missing ?? [])
  return (missing ? '缺少' + missing : '本地播报资源未就绪') +
    (info.bytes ? ' · 约 ' + formatSpeechDownloadBytes(info.bytes) : '')
}
function previewVoice(voice: Voice) {
  if (needsPlayback(voice)) emit('preview', voice.id, true)
  else emit('preview', voice.id)
}
const dialog = ref<HTMLDialogElement>()
const name = ref('')
const rows = ref<Sample[]>([])
const saved = ref<Voice[]>([])
const voiceImportIssue = ref('')
const voiceImportNote = ref('')
const busy = ref(false)
const setup = ref<Setup>()
const checkingAssets = ref(false)
const preparingSetup = computed(() => setup.value?.state === 'preparing')
const unsupportedSetup = computed(() => setup.value?.state === 'failed' && setup.value.issue === 'unsupported')
const pending = ref(false)
const transcribing = ref(false)
const attempted = new Set<string>()
const edited = new Set<string>()
const phase = ref('')
const progress = ref(0)
const issue = ref('')
const newVoice = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let disposed = false
let statusRevision = 0
let statusReadFailed = false
let statusRequestPending = false
let needsStatusRefresh = false
const minSamples = 10
const maxSamples = 200
const maxName = 48
const maxTranscript = 2000
const ready = computed(() => rows.value.filter(x => x.text.trim() && x.text.length <= maxTranscript).length)
const setupReady = computed(() => setup.value?.state === 'ready' && setup.value.playbackReady !== false)
const canTrain = computed(() => setupReady.value && name.value.trim() && name.value.length <= maxName &&
  rows.value.length >= minSamples && rows.value.length <= maxSamples && ready.value === rows.value.length)
const trainingHint = computed(() => {
  if (preparingSetup.value) return '组件就绪后可以开始训练。'
  if (busy.value) return phaseLabel.value
  if (unsupportedSetup.value) return '此设备暂不支持本地训练音色。'
  if (!setupReady.value) return '开始训练前，请准备本地训练组件。'
  if (!rows.value.length) return '添加至少 10 段录音后，即可开始。'
  if (rows.value.length < minSamples) return `还需 ${minSamples - rows.value.length} 段录音。`
  if (ready.value < rows.value.length) return `还有 ${rows.value.length - ready.value} 段台词待填写。`
  if (!name.value.trim()) return '给这个音色取个名字，即可开始。'
  return `${rows.value.length} 段素材已准备好。`
})
const phases: Record<string, string> = {
  prepare: '正在检查素材', inspect: '正在检查素材', prepare_assets: '正在准备训练工具',
  download: '正在下载训练文件', encode: '正在处理录音', preprocess: '正在处理录音',
  train: '正在学习音色', training: '正在学习音色', export: '正在保存音色', verify: '正在检查训练结果',
  preview: '正在合成试听',
}
const phaseLabel = computed(() => phases[phase.value] ?? '正在处理')
const issues: Record<string, string> = {
  few_samples: '录音太少，请再添加几段清晰的录音。',
  invalid: '请检查录音、台词和音色名称。', insufficient: '可用录音太少，请再添加一些。',
  unsupported: '此设备暂不能在本机训练音色。', memory: '电脑当前没有足够的可用显存，请关闭占用显存的程序后重试。',
  space: '存储空间不足，请腾出空间后重试。', busy: '已经有一项训练在运行。',
  setup_required: '请先下载训练所需组件。',
  cancelled: '训练已取消。', network: '下载中断，请检查网络后重试。',
  preview: '试听未通过，没有保存新音色。',
  missing: '暂时无法使用这个音色，请在语音设置中准备本地播报组件。',
}
function issueMessage(issue: string) {
  if (issue === 'speech_setup_required') return speechLabel('installInSettings')
  if (issue === 'setup_required') return '请先下载训练所需组件。'
  const sample = /^sample_(\d+)_(audio|audio_duration|text_match)$/.exec(issue)
  if (!sample) return issues[issue]
  const detail: Record<string, string> = {
    audio: '无法读取，请换一份可播放的录音。',
    audio_duration: '时长不合适，请换一段完整的短句录音。',
    text_match: '的台词和录音对不上，请听写并校对原话。',
  }
  return `第 ${sample[1]} 段录音${detail[sample[2]]}`
}
const setupStages: Record<string, string> = {
  import: '校验已有官方文件', audio: '音频处理组件', python: '本地运行环境', torch: '训练运行库', dependency: '运行依赖',
  verify: '校验组件文件', extract: '解压与安装', reuse: '复用已安装的音频编码模型', native: '音色工具', runtime: '本地播报组件', base: '训练底模', codec: '音频编码模型',
}
const setupTitle = computed(() => checkingAssets.value ? '正在校验本地组件' : unsupportedSetup.value ? '此设备不支持本地训练'
  : setup.value?.state === 'ready' && !setupReady.value ? '本地播报组件未就绪' : ({
  ready: '训练组件已就绪', missing: '训练组件尚未准备', preparing: '正在准备训练组件',
  failed: '训练组件尚未准备完成', unknown: '暂时无法检查训练组件',
})[setup.value?.state ?? 'unknown'])
const setupPercent = computed(() => Math.max(0, Math.min(100, Math.floor(
  (setup.value?.currentBytes ?? 0) / (setup.value?.currentTotal || 1) * 100,
))))
const setupDetail = computed(() => {
  if (checkingAssets.value) return '先显示已有音色，组件在后台校验。'
  const info = setup.value
  if (!info) return ''
  if (unsupportedSetup.value) return issues.unsupported
  if (info.state === 'ready') return setupReady.value ? '导入录音、核对台词后即可开始训练。' : '暂时无法确认本地播报组件已就绪。'
  if (info.state === 'unknown') return '稍后再打开音色工坊检查。'
  if (info.state === 'preparing') {
    const phase = setupStages[info.phase ?? ''] ?? '检查本地文件'
    if (!info.currentTotal) return phase
    const current = info.currentBytes
    const total = info.currentTotal
    const transferred = typeof current === 'number' && Number.isSafeInteger(current) && Number.isSafeInteger(total)
      && current >= 0 && current <= total
      ? '（' + formatSpeechDownloadBytes(current) + ' / ' + formatSpeechDownloadBytes(total) + '）' : ''
    return phase + ' · 当前文件 ' + setupPercent.value + '%' + transferred
  }
  const size = info.knownBytes ? (info.additional ? '已知至少需下载约 ' : '预计需下载约 ') + formatSpeechDownloadBytes(info.knownBytes) : ''
  const extra = info.additional ? '部分依赖大小将在下载时确认。' : ''
  const estimate = [size, extra].filter(Boolean).join('；')
  if (info.state === 'failed') {
    const error = info.issue === 'cancelled' ? '已停止。' :
      info.issue === 'temporary_asset' ? '临时目录里的文件不适合长期登记，可选择复制到 Sunday。' :
      info.issue === 'unrecognized_asset' || info.issue === 'invalid' ? '文件不符合所需官方版本。' :
      (issues[info.issue ?? ''] ?? '准备失败，请重试。')
    return error + (estimate ? ' ' + estimate : '')
  }
  return estimate || '点击后检查并下载缺失组件。'
})
const voiceImportErrors: Record<string, string> = {
  import_files: '请选择音色文件夹、一个 ZIP，或 adapter.lora 和 speaker.spk（也可选择 manifest.json）。',
  import_archive: 'ZIP 结构不正确，请选择包含完整音色文件的原生 LoRA 压缩包。',
  import_size: '音色文件或压缩包超过大小限制，请选择原生 LoRA 音色。',
  import_format: '这不是 Sunday 原生 LoRA，或模型参数不兼容。不支持整模和第三方 LoRA。',
  import_base: '这个 LoRA 使用的底模不同，需要 Sunday 的共享 Qwen Base。',
  import_speaker: '声纹文件不正确，请选用同一音色的 speaker.spk。',
  import_integrity: '文件与清单不一致，请选用同一份音色里的文件。',
  import_storage: '无法写入本机音色目录，请检查存储空间后重试。',
}
function importVoice(source: 'files' | 'folder') {
  return act(async () => {
    voiceImportNote.value = ''
    voiceImportIssue.value = ''
    try {
      const folder = source === 'folder' ? await splitNative<string | null>('pick_directory', {}) : null
      const paths = source === 'folder' ? (typeof folder === 'string' && folder.trim() ? [folder] : null)
        : await splitNative<string[] | null>('pick_files', {})
      if (disposed || !paths?.length) return
      if (paths.length > 3) { voiceImportIssue.value = voiceImportErrors.import_files; return }
      const result = await call('workshop_import_voice', { paths })
      if (disposed) return
      if (result.issue || !isWorkshopVoice(result.importedVoice)) {
        voiceImportIssue.value = voiceImportErrors[result.issue ?? ''] ?? '导入音色失败，请重试。'
        return
      }
      if (Array.isArray(result.voices)) saved.value = result.voices.filter(v => isWorkshopVoice(v?.id) && typeof v.label === 'string')
      voiceImportNote.value = result.existing ? '此音色已在列表中。' : '已导入。'
    } catch {
      if (!disposed) voiceImportIssue.value = '暂时无法导入音色，请重试。'
    }
  })
}
function importTrainingAssets(copyTemporary: boolean) {
  return act(async () => {
    const paths = await splitNative<string[] | null>('pick_files', {})
    if (disposed || !paths?.length) return
    if (paths.length > 4) { issue.value = '一次最多选择 4 个官方组件文件。'; return }
    const result = await call('workshop_import_assets', { paths, copyTemporary })
    if (!disposed) update(result)
  })
}
function prepareTraining() {
  return act(async () => {
    const result = await call('workshop_prepare')
    if (!disposed) update(result)
  })
}
function call(kind: string, fields: Record<string, unknown> = {}) {
  return splitNative<Reply>('native_read_aloud', { request: { kind, ...fields } })
}
function update(r: Reply) {
  busy.value = !!r.busy
  checkingAssets.value = r.checking === true
  if (r.setup) setup.value = r.setup
  phase.value = r.phase ?? ''
  progress.value = Math.max(0, Math.min(100, Math.round(r.progress ?? 0)))
  if (Array.isArray(r.voices)) saved.value = r.voices.filter(v => isWorkshopVoice(v?.id) && typeof v.label === 'string')
  if (isWorkshopVoice(r.previewVoice)) newVoice.value = r.previewVoice
  if (busy.value && !preparingSetup.value) newVoice.value = ''
  if (r.issue) issue.value = issueMessage(r.issue) ?? '训练未完成，请检查素材或稍后重试。'
  clearTimeout(timer)
  if (!disposed && (busy.value || checkingAssets.value)) timer = setTimeout(refresh, 800)
}
async function refresh() {
  if (disposed || pending.value) return
  const revision = ++statusRevision
  statusRequestPending = true
  needsStatusRefresh = false
  try {
    const r = await call('workshop_status')
    if (disposed || pending.value || revision !== statusRevision) return
    if (statusReadFailed) { issue.value = ''; statusReadFailed = false }
    update(r)

  }
  catch {
    if (!disposed && !pending.value && revision === statusRevision) {
      statusReadFailed = true
      issue.value = '暂时无法读取训练进度，正在重试。'
      clearTimeout(timer)
      timer = setTimeout(refresh, 1600)
    }
  }
  finally { if (revision === statusRevision) statusRequestPending = false }
}
async function act(operation: () => Promise<void>) {
  if (pending.value) return
  // user:“优化现有的，但是不加新功能”+(操作开始后丢弃较早的状态查询，保留刚导入的音色)。
  if (statusRequestPending) { needsStatusRefresh = true; statusRequestPending = false }
  ++statusRevision
  statusReadFailed = false
  pending.value = true
  issue.value = ''
  try { await operation() }
  catch { if (!disposed) issue.value = '暂时无法完成操作，请重试。' }
  finally {
    pending.value = false
    if (needsStatusRefresh && !disposed) void refresh()
    if ((busy.value || checkingAssets.value) && !disposed) { clearTimeout(timer); timer = setTimeout(refresh, 800) }
  }
}
function pick() {
  return act(async () => {
    const files = await splitNative<Sample[]>('native_pick_voice_samples', {})
    if (disposed || !files.length) return
    const merged = new Map(rows.value.map(row => [row.path, row]))
    let excess = false
    for (const f of files) {
      const previous = merged.get(f.path)
      if (previous) { if (!previous.text && f.text) previous.text = f.text }
      else if (merged.size < maxSamples) merged.set(f.path, f)
      else excess = true
    }
    rows.value = [...merged.values()]
    if (excess) issue.value = '最多导入 200 段，超出的录音未加入。'
    void transcribe()
  })
}
async function transcribeSample(path: string): Promise<Reply> {
  let result = await call('workshop_transcribe', { path })
  if (!result.busy || result.issue) return result
  const transcriptJob = result.transcriptJob
  if (!transcriptJob || !/^[0-9a-f]{32}$/.test(transcriptJob)) return { issue: 'unavailable' }
  const deadline = Date.now() + 10 * 60 * 1000
  let failures = 0
  while (!disposed && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 500))
    if (disposed) break
    try {
      result = await call('workshop_transcript', { transcriptJob })
      failures = 0
      if (!result.busy || result.issue) return result
    } catch {
      if (++failures >= 3) break
    }
  }
  return { issue: 'unavailable' }
}
async function transcribe() {
  if (transcribing.value) return
  transcribing.value = true
  try {
    while (!disposed && !busy.value) {
      const row = rows.value.find(x => !x.text.trim() && !edited.has(x.path) && !attempted.has(x.path))
      if (!row) break
      attempted.add(row.path)
      const r = await transcribeSample(row.path).catch(() => ({ issue: 'unavailable' }) as Reply)
      if (disposed || !rows.value.includes(row) || edited.has(row.path) || row.text.trim()) continue
      if (r.transcript?.trim()) {
        row.text = r.transcript.trim()
        row.note = '自动生成，请核对。如无误可直接训练。'
      } else {
        row.note = issueMessage(r.issue ?? '') ?? '未能自动生成台词，可以直接填写。'
        if (r.issue === 'speech_setup_required') {
          attempted.delete(row.path)
          issue.value = speechLabel('installInSettings')
          break
        }
      }
    }
  } finally { transcribing.value = false }
}
function start() {
  if (busy.value || !canTrain.value) return
  return act(async () => update(await call('workshop_start', {
    name: name.value, examples: rows.value.map(({ path, text }) => ({ path, text })),
  })))
}
function cancel() { return act(async () => update(await call('workshop_cancel'))) }
function apply(id: string) {
  return act(async () => {
    const r = await call('workshop_apply', { voice: id })
    update(r)
    if (!r.issue && !disposed) { saveWorkshopVoice(id); emit('applied', id) }
  })
}
onMounted(() => {
  if (typeof dialog.value?.showModal === 'function') dialog.value.showModal()
  else dialog.value?.setAttribute('open', '')
  void refresh()
})
onBeforeUnmount(() => { disposed = true; clearTimeout(timer) })
</script>
<style scoped>
.workshop { position:fixed; inset:0; margin:auto; box-sizing:border-box; inline-size:min(960px,calc(100vw - 48px)); max-block-size:calc(100dvh - 48px); overflow:hidden; padding:0; border-radius:var(--radius-lg); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:var(--theme-main-solid,Canvas); color:var(--theme-main-text,CanvasText); border:1px solid color-mix(in srgb,var(--theme-main-text) 16%,transparent); font-family:var(--font-sans); font-size:var(--type-base); line-height:1.5 }
.workshop[open] { display:flex; flex-direction:column }
.workshop::backdrop { background:color-mix(in srgb,var(--theme-backdrop-text) 32%,transparent) }
h2,h3,p { margin:0 }
h2 { font-size:var(--type-3xl); font-weight:650; letter-spacing:-.02em }
h3 { font-size:var(--type-base); font-weight:600 }
.workshop-header { display:flex; align-items:center; justify-content:space-between; gap:24px; padding:26px 30px; border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent); flex:none }
.workshop-title { display:flex; align-items:center; gap:15px }
.workshop-title p { margin-top:3px; font-size:var(--type-md); color:color-mix(in srgb,currentColor 68%,transparent) }
.workshop-mark { display:grid; place-items:center; inline-size:46px; block-size:46px; border:1px solid color-mix(in srgb,currentColor 22%,transparent); border-radius:50%; corner-shape: round; flex:none }
.close-button { inline-size:34px; block-size:34px; padding:0 }
.workshop-layout { display:grid; grid-template-columns:minmax(0,1fr) 280px; min-block-size:0; overflow:hidden }
.training-pane { min-inline-size:0; min-block-size:0; display:flex; flex-direction:column }
.workshop-body { padding:24px 30px 20px; min-block-size:0; overflow:auto; overscroll-behavior:contain }
.workflow { display:flex; align-items:center; justify-content:space-between; gap:10px; padding-bottom:24px; font-size:var(--type-sm); color:color-mix(in srgb,currentColor 62%,transparent) }
.workflow > span { display:flex; align-items:center; gap:7px; white-space:nowrap }
.workflow b { display:grid; place-items:center; font-size:var(--type-xs); font-weight:500; inline-size:20px; block-size:20px; border:1px solid color-mix(in srgb,var(--theme-main-text) 20%,transparent); border-radius:50%; corner-shape: round; }
.workflow .current { color:var(--theme-main-text) }
.workflow .current b { color:var(--theme-control-text); background:var(--theme-control-solid); border-color:transparent }
.name-field { display:grid; gap:9px; margin-bottom:22px }
.name-field > span { display:flex; justify-content:space-between; font-size:var(--type-md); font-weight:600 }
.name-field small { font-size:var(--type-sm); font-weight:400; color:color-mix(in srgb,var(--theme-main-text) 60%,transparent) }
input,textarea { box-sizing:border-box; inline-size:100%; padding:10px 12px; border:1px solid color-mix(in srgb,var(--theme-main-text) 12%,transparent); border-radius:var(--radius-sm); corner-shape: var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,var(--theme-main-text) 4%,transparent); color:inherit; font:inherit; outline:none }
input::placeholder,textarea::placeholder { color:color-mix(in srgb,var(--theme-main-text) 60%,transparent) }
input:focus,textarea:focus { outline:none }
textarea { resize:vertical; min-block-size:66px; line-height:1.6 }
.import-empty { display:flex; flex-direction:column; align-items:center; padding:25px 18px 24px; border:1px dashed color-mix(in srgb,currentColor 23%,transparent); border-radius:var(--radius); corner-shape: var(--sunday-g2-corner, superellipse(2)); text-align:center }
.import-symbol { display:grid; place-items:center; inline-size:50px; block-size:50px; margin-bottom:14px; color:color-mix(in srgb,currentColor 84%,transparent) }
.import-empty h3 { font-size:var(--type-lg); font-weight:600 }
.import-empty p { font-size:var(--type-md); color:color-mix(in srgb,currentColor 72%,transparent); margin-top:7px }
.import-empty .btn { margin-top:20px; padding-inline:17px }
.import-empty > small { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 63%,transparent); margin-top:12px }
.material-guide { display:flex; align-items:flex-start; gap:14px; margin-top:19px; font-size:var(--type-sm); line-height:1.7; color:color-mix(in srgb,currentColor 67%,transparent) }
.material-guide > span { flex:none; color:color-mix(in srgb,currentColor 82%,transparent) }
.sample-heading { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:14px }
.sample-heading h3 span { margin-inline-start:7px; font-size:var(--type-sm); font-weight:400; color:color-mix(in srgb,currentColor 65%,transparent) }
.sample-heading p { margin-top:3px; font-size:var(--type-sm); color:color-mix(in srgb,currentColor 67%,transparent) }
.samples { margin:0; padding:0; list-style:none; display:grid; gap:16px }
.samples li { padding-bottom:16px; border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.sample-title { display:flex; gap:8px; align-items:center; margin-bottom:6px }
.sample-number { font-size:var(--type-xs); color:color-mix(in srgb,currentColor 55%,transparent); font-variant-numeric:tabular-nums }
.sample-title label { flex:1; min-inline-size:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:var(--type-md) }
.remove-sample { inline-size:26px; min-height:26px }
.samples small { display:block; font-size:var(--type-sm); margin-top:5px; color:color-mix(in srgb,currentColor 68%,transparent) }
.training-footer { flex:none; padding:17px 30px; border-top:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.workshop-setup { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px 14px; margin-block-end:14px }
.setup-actions { display:flex; flex-wrap:wrap; gap:6px }
.workshop-setup > .sunday-progress { flex:1 0 100% }
.workshop-setup > .sunday-progress span { display:block; height:100%; background:var(--theme-control-solid) }
.workshop-setup p { font-size:var(--type-md); font-weight:600 }
.workshop-setup small { display:block; margin-top:3px; color:color-mix(in srgb,currentColor 70%,transparent) }
.training-action { display:flex; align-items:center; justify-content:space-between; gap:16px }
.training-action p { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 70%,transparent) }
.training-action .btn { flex:none }
.training-progress { margin-bottom:14px }
.training-progress p { display:flex; justify-content:space-between; font-size:var(--type-md); margin-bottom:8px }
.training-progress .sunday-progress span { display:block; height:100%; background:var(--theme-control-solid) }
.workshop-result { min-inline-size:0; overflow:auto; border-left:1px solid color-mix(in srgb,currentColor 10%,transparent); padding:26px 22px; display:flex; flex-direction:column; background:color-mix(in srgb,var(--theme-main-text) 2%,transparent) }
.library-heading { display:flex; align-items:center; justify-content:space-between }
.library-heading span { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 64%,transparent) }
.library-description { font-size:var(--type-sm); color:color-mix(in srgb,currentColor 68%,transparent); margin-top:7px; margin-bottom:23px }
.library-empty { display:flex; flex-direction:column; align-items:center; text-align:center; gap:14px; padding:36px 0; color:color-mix(in srgb,currentColor 62%,transparent); font-size:var(--type-md) }
.saved-voices { display:grid; gap:20px }
.saved-voice { display:grid; grid-template-columns:38px minmax(0,1fr); gap:10px; align-items:center; padding-bottom:20px; border-bottom:1px solid color-mix(in srgb,currentColor 10%,transparent) }
.saved-symbol { display:grid; place-items:center; inline-size:36px; block-size:36px; border-radius:50%; corner-shape: round; background:color-mix(in srgb,currentColor 6%,transparent) }
.saved-info { min-inline-size:0 }.saved-info strong { display:block; font-size:var(--type-md); font-weight:600; overflow-wrap:anywhere }.saved-info small { display:block; margin-top:2px; font-size:var(--type-sm); color:color-mix(in srgb,currentColor 62%,transparent) }
.saved-actions { display:flex; gap:5px; flex-wrap:wrap; grid-column:1/-1; margin-top:3px }
.import-lora-actions { display:flex; flex-wrap:wrap; gap:6px }
.import-lora { align-self:flex-start }
.import-lora-hint { display:block; margin-block:6px 12px; font-size:var(--type-sm); overflow-wrap:anywhere; opacity:.75 }
.saved-actions .btn { font-size:var(--type-sm) }.saved-actions .use-voice { padding-inline:5px }
.local-note { display:flex; gap:6px; align-items:center; margin-top:auto; padding-top:28px; font-size:var(--type-xs); color:color-mix(in srgb,currentColor 60%,transparent) }
.stop-preview { align-self:flex-start; margin-bottom:15px }
.preview-status { font-size:var(--type-sm); margin-bottom:8px; overflow-wrap:anywhere }
.completion-note { display:flex; gap:6px; font-size:var(--type-sm); margin-bottom:16px }
.issue { padding:12px 0 0; font-size:var(--type-md); color:var(--red) }
@media(max-width:800px) { .workshop { inline-size:calc(100vw - 24px); max-block-size:calc(100dvh - 24px) }.workshop-layout { grid-template-columns:minmax(0,1fr) 224px }.workshop-header { padding:20px }.workshop-body { padding:20px }.training-footer { padding:16px 20px }.workshop-result { padding:22px 16px }.workflow { gap:6px }.workflow > span { gap:4px } }
@media(max-width:620px) { .workshop-layout { display:flex; flex-direction:column; overflow:auto }.training-pane { flex:none }.workshop-result { border-left:0; border-top:1px solid color-mix(in srgb,currentColor 10%,transparent); flex:none; max-block-size:240px }.workshop-body { overflow:visible }.training-action { flex-wrap:wrap }.library-empty { padding:12px 0 }.local-note { padding-top:14px } }
@media(prefers-reduced-motion:reduce) { .btn { transition:none } }
</style>
