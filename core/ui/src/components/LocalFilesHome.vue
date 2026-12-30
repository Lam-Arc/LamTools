<template>
  <!-- (首屏可直接进入磁盘，容量未知时不虚构进度)。 -->
  <section class="drive-section" :aria-label="t('设备和驱动器')" :aria-busy="busy">
    <h3>{{ t('设备和驱动器') }}</h3>
    <div v-if="drives.length" class="home-grid">
      <button v-for="disk in disks" :key="disk.path" type="button" class="location disk" data-home-drive
        :title="disk.path" @click="emit('navigate', disk.path)">
        <FluentFileIcon :path="disk.path" :kind="disk.type === 'optical' ? 'optical' : 'drive'" :size="44" />
        <span class="location-copy">
          <span class="location-name">{{ disk.label }}</span>
          <template v-if="disk.used != null">
            <progress :class="{ low: disk.low }" :value="disk.used" max="100" :aria-label="disk.label"
              :aria-valuetext="disk.caption" />
            <span class="location-detail">{{ disk.caption }}</span>
          </template>
          <span v-else class="location-detail">{{ disk.path }}</span>
        </span>
      </button>
    </div>
    <p v-else class="hint" role="status">{{ busy ? t('正在读取磁盘…') : failed ? t('无法读取磁盘，请刷新重试。') : t('暂无可用磁盘') }}</p>
  </section>
  <section v-if="shortcuts.length" class="shortcut-section" :aria-label="t('Sunday 文件夹')">
    <h3>{{ t('Sunday 文件夹') }}</h3>
    <div class="home-grid">
      <button v-for="folder in shortcuts" :key="folder.key" type="button" class="location folder"
        :data-home-folder="folder.key" :title="folder.path" @click="emit('navigate', folder.path)">
        <span class="folder-symbol" aria-hidden="true">
          <FluentFileIcon :path="folder.path" directory :size="42" />
          <span class="folder-badge">
            <Download v-if="folder.key === 'download'" />
            <ArrowLeftRight v-else-if="folder.key === 'transfer'" />
            <BriefcaseBusiness v-else />
          </span>
        </span>
        <span class="location-copy">
          <span class="location-name">{{ folder.label }}</span>
          <span class="location-detail">{{ compactLocation(folder.path) }}</span>
        </span>
      </button>
    </div>
  </section>
  <section class="recent-section" :aria-label="t('最近使用')">
    <div class="recent-title">
      <h3>{{ t('最近使用') }}</h3>
      <div v-if="hasRecent && confirming" class="clear-actions">
        <span>{{ t('只清除记录，不删除文件。') }}</span>
        <button type="button" data-home-clear-confirm @click="confirming = false; emit('clear')">{{ t('确认清除') }}</button>
        <button type="button" @click="confirming = false">{{ t('取消') }}</button>
      </div>
      <button v-else-if="hasRecent" type="button" data-home-clear @click="confirming = true">{{ t('清除记录') }}</button>
    </div>
    <p v-if="!hasRecent" class="hint">{{ t('在库中预览或操作过的文件会显示在这里。') }}</p>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowLeftRight, BriefcaseBusiness, Download } from 'lucide-vue-next'
import FluentFileIcon from '@/icons/FluentFileIcon.vue'
import type { RootEntry } from '@/composables/useLocalFileHome'
import { t } from '@/i18n'
import { compactLocation } from '@/helpers/localFileActivity'

const props = defineProps<{
  drives: RootEntry[]
  shortcuts: Array<{ key: string; path: string; label: string }>
  busy: boolean
  failed: boolean
  hasRecent: boolean
  formatSize: (size: number) => string
}>()
const emit = defineEmits<{ navigate: [path: string]; clear: [] }>()
const confirming = ref(false)
const disks = computed(() => props.drives.map(disk => {
  const { name, path, free_bytes: free, total_bytes: total } = disk
  const known = typeof total === 'number' && total > 0 && typeof free === 'number' && free >= 0 && free <= total
  const used = known ? Math.round(100 * (total - free) / total) : null
  const caption = known ? t('{0} 可用，共 {1}', { 0: props.formatSize(free), 1: props.formatSize(total) }) : ''
  const type = disk.drive_type
  const pattern = type === 'optical' ? '光驱 ({0})' : type === 'removable' ? '可移动磁盘 ({0})'
    : type === 'network' ? '网络驱动器 ({0})' : type === 'fixed' ? '本地磁盘 ({0})' : '磁盘 ({0})'
  const label = /^[a-z]:$/i.test(name) ? t(pattern, { 0: name }) : name
  return { label, path, type, caption, used, low: known && free / total < 0.1 }
}))
</script>

<style scoped>
section { color: var(--theme-main-text, var(--text)); padding: 5px 0 20px; }
h3 { margin: 0; font-size: 14px; font-weight: 600; line-height: 24px; }
.home-grid { display: grid; gap: 6px 12px; grid-template-columns: repeat(auto-fit, minmax(min(100%, 226px), 1fr)); margin-top: 7px; }
.location { display: flex; max-width: 480px; align-items: center; gap: 12px; padding: 11px 13px; border: 0; border-radius: 10px; corner-shape: var(--sunday-g2-corner, superellipse(2)); background: transparent; color: inherit; min-width: 0; text-align: left; }
.disk { background: color-mix(in srgb, currentColor 4%, transparent); }
.location:hover, .recent-section button:hover { background: color-mix(in srgb, currentColor 8%, transparent); }
button:focus-visible { outline: 2px solid var(--accent, #5599ee); outline-offset: -2px; }
.location > svg, .folder-symbol { flex: 0 0 auto; }
.location-copy { display: flex; flex-direction: column; gap: 5px; flex: 1 1 0; min-width: 0; }
.location-name, .location-detail { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.location-name { font-size: 13px; font-weight: 500; line-height: 19px; }
.location-detail { font-size: 11px; line-height: 17px; opacity: .74; font-variant-numeric: tabular-nums; }
progress { width: 100%; height: 5px; border: 0; border-radius: 999px; corner-shape: round; overflow: hidden; appearance: none; background: color-mix(in srgb, currentColor 13%, transparent); color: inherit; }
progress::-webkit-progress-bar { background: transparent; }
progress::-webkit-progress-value { background: #5896e9; border-radius: 999px; corner-shape: round; }
progress.low::-webkit-progress-value { background: #e56556; }
.folder-symbol { position: relative; display: grid; place-items: center; width: 44px; }
.folder-badge { display: grid; place-items: center; width: 21px; height: 21px; border-radius: 7px; corner-shape: var(--sunday-g2-corner, superellipse(2)); position: absolute; bottom: 1px; right: -1px; color: #fff; background: #3b84d9; }
.folder-badge svg { width: 14px; height: 14px; stroke-width: 2.3; }
[data-home-folder="transfer"] .folder-badge { background: #1d9d88; }
[data-home-folder="project"] .folder-badge { background: #8761ca; }
.recent-section { padding-bottom: 6px; }
.recent-title, .clear-actions { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 4px; }
.clear-actions, .recent-section button { color: color-mix(in srgb, var(--theme-main-text, var(--text)) 70%, transparent); font-size: 12px; }
.recent-section button { background: transparent; border: 0; border-radius: 6px; corner-shape: var(--sunday-g2-corner, superellipse(2)); padding: 4px 8px; }
.hint { margin: 12px 0; opacity: .62; font-size: 12px; }
</style>