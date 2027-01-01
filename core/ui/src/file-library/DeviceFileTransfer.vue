<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import { ArrowDownToLine, ArrowUpFromLine, ChevronRight, X  } from 'lucide-vue-next'
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { MAX_TRANSFER_BYTES } from '@/transfer/send'
import { fileLibraryClient, type FileHostInvoke, type TransferFileRef, type ProjectFileEntry } from './client'
import DeviceFiles from './DeviceFiles.vue'
import { deviceFileTransfer, type TransferDirection } from './device-transfer'

const props = defineProps<{
  embedded?: boolean
  peer: string
  name: string
  invoke: FileHostInvoke
  connect: (signal: AbortSignal) => Promise<void>
}>()
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const heading = ref<HTMLElement>()
const libraryView = ref<InstanceType<typeof DeviceFiles>>()
const closeButton = ref<HTMLButtonElement>()
const source = deviceFileTransfer(props.invoke, props.peer)
const library = fileLibraryClient(props.invoke, 'mobile')
const lifetime = new AbortController()
const mode = ref<TransferDirection>()
const active = ref('')
const inNativeOperation = ref(false)
const error = ref('')
const notice = ref('')
const attempts = new Map<string, string>()
const pendingReceipts = new Map<string, { id: string; name: string; key: string }>()
type Selection = { file: TransferFileRef; entry: ProjectFileEntry }
let current: AbortController | undefined

const title = computed(() => mode.value === 'send' ? '上传到对方' : mode.value === 'download' ? '下载到本机' : '文件传输')

function announceHeading() {
  void nextTick(() => heading.value?.focus())
}

onMounted(() => {
  // The panel lives inside the workbench, but the modal is in the browser's top layer.
  if (!props.embedded) dialog.value?.showModal()
  closeButton.value?.focus()
})
onUnmounted(() => {
  lifetime.abort()
  current?.abort()
  if (!props.embedded) dialog.value?.close()
})

function navigateBack() {
  if (!mode.value) { close(); return }
  if (libraryView.value?.handleBack()) return
  back()
}

defineExpose({navigateBack})
function close() {
  lifetime.abort()
  current?.abort()
  emit('close')
}

function resetTask() {
  current?.abort()
  current = undefined
  active.value = ''
  inNativeOperation.value = false
  error.value = ''
  notice.value = ''
}

function choose(next: TransferDirection) {
  resetTask()
  mode.value = next
  announceHeading()
}

function back() {
  if (inNativeOperation.value) return
  resetTask()
  mode.value = undefined
  announceHeading()
}

async function action(
  label: string,
  run: (scope: { signal: AbortSignal; stillHere(): boolean; setLabel(value: string): void; protectBack(): void }) => Promise<void>,
) {
  if (active.value || lifetime.signal.aborted) return
  const task = new AbortController()
  const stillHere = () => current === task && !task.signal.aborted && !lifetime.signal.aborted
  current = task
  error.value = ''
  notice.value = ''
  active.value = label
  try {
    await run({
      signal: task.signal, stillHere,
      setLabel: value => { if (stillHere()) active.value = value },
      protectBack: () => { if (stillHere()) inNativeOperation.value = true },
    })
  }
  catch (cause) {
    if (stillHere()) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (stillHere()) { current = undefined; active.value = ''; inNativeOperation.value = false }
  }
}

async function sendPicked() {
  await action('正在连接目标设备…', async task => {
    await props.connect(task.signal)
    if (!task.stillHere()) return
    task.protectBack()
    task.setLabel('正在选择或发送文件…')
    const result = await source.sendPicked()
    if (task.stillHere()) notice.value = result === 'sent' ? '已发送到「' + props.name + '」。' : '已取消选择或发送文件。'
  })
}

async function save(task: { stillHere(): boolean; setLabel(value: string): void; protectBack(): void }, received: { id: string; name: string; key: string }) {
  task.protectBack()
  task.setLabel('正在打开保存位置…')
  const result = await source.save(received.id)
  if (!task.stillHere()) return false
  if (result === 'saved') {
    attempts.delete(received.key)
    pendingReceipts.delete(received.key)
    notice.value = '「' + received.name + '」已保存到此设备。'
    return true
  } else {
    notice.value = '已收到「' + received.name + '」，但尚未保存到所选位置。'
    return false
  }
}

async function transferMany(items: Selection[]): Promise<string[]> {
  const direction = mode.value
  if (!direction || active.value || !items.length || lifetime.signal.aborted) return []
  if (items.length > 100) { error.value = '一次最多选择 100 个文件。'; return [] }
  const expectedOwner = direction === 'send' ? 'local' : 'paired'
  const snapshot = items.map(({ file, entry }) => ({ file: { ...file }, entry: { ...entry } }))
  if (snapshot.some(({ file, entry }) => entry.type !== 'file' || file.owner.kind !== expectedOwner
    || (file.owner.kind === 'paired' && file.owner.peer !== props.peer))) {
    error.value = '文件来源与当前传输方向不一致，未开始传输。'; return []
  }
  if (snapshot.some(({ entry }) => entry.size > MAX_TRANSFER_BYTES)) {
    error.value = '所选文件中有文件超过单文件 8 GiB 上限，未开始传输。'; return []
  }
  const completed: string[] = []
  await action('正在连接目标设备…', async task => {
    await props.connect(task.signal)
    if (!task.stillHere()) return
    task.protectBack()
    for (const { file, entry } of snapshot) {
      if (!task.stillHere()) return
      const key = JSON.stringify([direction, 'source' in file ? null : file.projectId, file.path])
      const position = completed.length + 1
      task.setLabel((direction === 'send' ? '正在上传 ' : '正在下载 ') + position + '/' + snapshot.length + '：' + entry.name)
      try {
        let received = pendingReceipts.get(key)
        if (!received) {
          const id = attempts.get(key) ?? source.newId()
          attempts.set(key, id)
          if ('source' in file) await source.downloadHost(file.path, id, task.signal)
          else await source.transfer(direction, { projectId: file.projectId, path: file.path }, id, task.signal)
          if (!task.stillHere()) return
          if (direction === 'download') {
            received = { id, name: entry.name, key }
            pendingReceipts.set(key, received)
          } else {
            attempts.delete(key)
          }
        }
        if (direction === 'download' && received) {
          if (!await save(task, received)) {
            if (task.stillHere()) notice.value += ' 本次已完成 ' + completed.length + ' 项，其余选择保留，可继续下载。'
            return
          }
        }
        if (!task.stillHere()) return
        completed.push(file.path)
      } catch (cause) {
        if (task.stillHere()) notice.value = '已完成 ' + completed.length + '/' + snapshot.length + ' 项；未完成项保留，可重试。'
        throw cause
      }
    }
    if (!task.stillHere()) return
    notice.value = (direction === 'send' ? '已上传 ' : '已下载并保存 ') + completed.length + ' 项。'
  })
  return completed
}

</script>

<template>
  <component :is="embedded ? 'section' : 'dialog'" ref="dialog" :class="['device-file-sheet', { 'device-file-sheet--full': mode, 'device-file-sheet--inline':embedded }]" :aria-label="title"
    @cancel.prevent="navigateBack" @click.self="!embedded && close()">
    <div class="device-file-sheet__content">
      <header v-if="!mode" class="device-file-sheet__header">
        <div class="device-file-sheet__title">
          <h2 id="device-file-title" ref="heading" tabindex="-1">{{ title }}</h2>
          <p :title="name">{{ mode === 'send' ? '此设备 → ' + name : mode === 'download' ? name + ' → 此设备' : name }}</p>
        </div>
        <button ref="closeButton" type="button" aria-label="关闭文件传输" class="device-file-sheet__icon-control sunday-action" @click="close">
          <X :size="20" aria-hidden="true" />
        </button>
      </header>


      <div v-if="!mode" class="device-file-sheet__directions">
        <button type="button" class="device-file-sheet__option sunday-action" data-file-direction="send" @click="choose('send')">
          <span class="device-file-sheet__tile"><ArrowUpFromLine :size="23" aria-hidden="true" /></span>
          <span><strong>上传</strong><small>本机 → 对方</small></span>
          <ChevronRight class="device-file-sheet__chevron" :size="18" aria-hidden="true" />
        </button>
        <button type="button" class="device-file-sheet__option sunday-action" data-file-direction="download" @click="choose('download')">
          <span class="device-file-sheet__tile"><ArrowDownToLine :size="23" aria-hidden="true" /></span>
          <span><strong>下载</strong><small>对方 → 本机</small></span>
          <ChevronRight class="device-file-sheet__chevron" :size="18" aria-hidden="true" />
        </button>
      </div>

      <div v-else class="device-file-sheet__body">
        <div v-if="active" class="device-file-sheet__info" role="status"><SundayStatus kind="loading">{{ active }}</SundayStatus></div>
        <div v-if="error" class="device-file-sheet__error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></div>
        <div v-if="notice" class="device-file-sheet__info" role="status"><SundayStatus kind="notice">{{ notice }}</SundayStatus></div>
        <DeviceFiles ref="libraryView" :key="mode" :client="library" :invoke="invoke"
          :transfer="{ direction: mode, peer, name, connect }" :transfer-busy="Boolean(active)" :transfer-selection="transferMany"
          @pick-system="sendPicked" @back="back" />
      </div>
    </div>
  </component>
</template>

<style scoped>
.device-file-sheet {
  box-sizing: border-box; position: fixed; inset: auto 0 max(12px, env(safe-area-inset-bottom));
  margin: auto; width: min(calc(100% - 24px), 440px);
  max-width: none; max-height: calc(100% - max(24px, env(safe-area-inset-top)) - max(24px, env(safe-area-inset-bottom)));
  padding: 0; border: 1px solid var(--theme-main-border, #3c4352);
  border-radius: 24px;
  corner-shape: var(--sunday-g2-corner, superellipse(2)); background: var(--theme-surface, var(--theme-main-background, #20242c));
  color: var(--theme-main-text, #eff2f6); box-shadow: 0 18px 70px #0005;
  overflow: auto;
}
.device-file-sheet::backdrop { background: rgba(12, 15, 22, .48); }
.device-file-sheet__content { padding: 16px; }
.device-file-sheet__header { display: flex; align-items: center; gap: 8px; margin: 0 0 14px; }
.device-file-sheet__title { flex: 1; min-width: 0; padding-inline: 4px; }
.device-file-sheet h2 { margin: 0; font-size: 20px; font-weight: 675; color: inherit; }
.device-file-sheet__title p { margin: 4px 0 0; font-size: 13px; }
.device-file-sheet__title p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.device-file-sheet__title p, .device-file-sheet small, .device-file-sheet__hint { color: color-mix(in srgb, currentColor 72%, transparent); }
.device-file-sheet__icon-control {
  box-sizing: border-box; display: grid; place-items: center; width: 44px; height: 44px; padding: 0; flex-shrink: 0;
  border: 1px solid var(--theme-main-border, #3c4352); border-radius: 50%; corner-shape: round; background: transparent; color: inherit;
}
.device-file-sheet__directions, .device-file-sheet__local, .device-file-sheet__body { display: grid; gap: 8px; }
.device-file-sheet__option {
  box-sizing: border-box; display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 12px;
  width: 100%; min-height: 76px; padding: 11px; text-align: left; border-radius: 16px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: inherit; background: color-mix(in srgb, currentColor 5%, transparent);
  border: 1px solid var(--theme-main-border, #3c4352);
}
.device-file-sheet__option strong, .device-file-sheet__option small { display: block; }
.device-file-sheet__option strong { font-size: 15px; font-weight: 640; }
.device-file-sheet__option small { margin-top: 4px; font-size: 12px; line-height: 1.4; overflow-wrap: anywhere; }
.device-file-sheet__tile {
  display: grid; place-items: center; width: 42px; height: 42px; border-radius: 13px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  color: var(--theme-ui-accent, var(--theme-accent, currentColor));
  background: color-mix(in srgb, currentColor 10%, transparent);
}
.device-file-sheet__chevron { opacity: .55; }
.device-file-sheet button { -webkit-tap-highlight-color: transparent; }
.device-file-sheet button:not(:disabled) { cursor: pointer; }
.device-file-sheet button:not(:disabled):hover { background-color: color-mix(in srgb, currentColor 10%, transparent); }
.device-file-sheet button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.device-file-sheet button:disabled { opacity: .58; }
.device-file-sheet h3 { margin: 8px 0; font-size: 13px; font-weight: 670; overflow-wrap: anywhere; }
.device-file-sheet h3 span { opacity: .78; }
.device-file-sheet__hint, .device-file-sheet__error, .device-file-sheet__info { margin: 0; font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.device-file-sheet__error { color: var(--theme-danger, #e27679); }
.device-file-sheet__list { margin: 0; padding: 0; list-style: none; }
.device-file-sheet__list li + li { border-top: 1px solid var(--theme-main-border, #3c4352); }
.device-file-sheet__row {
  display: flex; align-items: center; gap: 10px; width: 100%; min-height: 46px; text-align: start; padding: 8px;
  border: 0; border-radius: 10px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background: transparent; color: inherit;
}
.device-file-sheet__row span { flex: 1; overflow-wrap: anywhere; }
.device-file-sheet__row svg, .device-file-sheet__row small { flex-shrink: 0; }
@media (max-width: 345px) { .device-file-sheet__content { padding: 12px; } .device-file-sheet__option { gap: 8px; } }
.device-file-sheet__directions { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
.device-file-sheet__directions .device-file-sheet__option { display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between; min-height: 160px; padding: 16px; }
.device-file-sheet__directions strong { font-size: 20px; }
.device-file-sheet__directions .device-file-sheet__chevron { display: none; }
.device-file-sheet--full { inset: 0; width: 100%; height: 100%; height: 100dvh; max-height: none; margin: 0; border: 0; border-radius: 0; box-shadow: none; overflow: hidden; }
.device-file-sheet--full .device-file-sheet__content { box-sizing: border-box; display: flex; flex-direction: column; height: 100%; padding: max(12px, env(safe-area-inset-top)) 0 max(8px, env(safe-area-inset-bottom)); }
.device-file-sheet--full .device-file-sheet__header { margin: 0; padding: 0 14px 8px; }
.device-file-sheet--full .device-file-sheet__body { display: flex; flex-direction: column; flex: 1; min-height: 0; }
.device-file-sheet--full .device-file-sheet__hint, .device-file-sheet--full .device-file-sheet__info, .device-file-sheet--full .device-file-sheet__error { margin: 0 18px; }
.device-file-sheet.device-file-sheet--inline{position:static!important;inset:auto!important;margin:0!important;width:100%!important;max-width:none!important;max-height:none!important;height:auto!important;border:0;border-radius:0;box-shadow:none;background:transparent;overflow:visible;}
.device-file-sheet--inline .device-file-sheet__content{padding:0;}
</style>
