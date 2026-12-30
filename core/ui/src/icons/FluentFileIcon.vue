<template>
  <svg :width="size" :height="size" viewBox="0 0 24 24" fill="currentColor" :data-file-icon="icon" aria-hidden="true">
    <path :d="fluentFileIconPaths[icon]" />
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { fileExtension, NATIVE_MIME } from '@/preview/route'
import { fluentFileIconPaths } from './fluent-file-icon-paths'

type FileIcon = keyof typeof fluentFileIconPaths
const props = withDefaults(defineProps<{ path: string; kind?: string; directory?: boolean; size?: number }>(), { size: 18 })

// user:“所有的文档都长成这样吗？”+(按扩展名区分程序和文档，再使用文件类别补齐媒体和压缩包)。
const byExtension = new Map<string, FileIcon>([
  ['exe', 'application'], ['com', 'application'], ['msi', 'application'],
  ['dll', 'library'], ['pyd', 'library'], ['ocx', 'library'], ['sys', 'library'],
  ['pdf', 'pdf'], ['md', 'markdown'], ['markdown', 'markdown'],
  ['xlsx', 'spreadsheet'], ['xls', 'spreadsheet'], ['xlsm', 'spreadsheet'], ['ods', 'spreadsheet'],
  ['csv', 'spreadsheet'], ['tsv', 'spreadsheet'],
  ['pptx', 'presentation'], ['ppt', 'presentation'], ['odp', 'presentation'],
  ['zip', 'archive'], ['7z', 'archive'], ['rar', 'archive'], ['tar', 'archive'], ['gz', 'archive'],
])
const icon = computed<FileIcon>(() => {
  if (props.kind === 'drive') return 'drive'
  if (props.directory || props.kind === 'folder') return 'folder'
  const extension = fileExtension(props.path)
  const exact = byExtension.get(extension)
  if (exact) return exact
  if (props.kind === 'archive') return 'archive'
  const family = props.kind || NATIVE_MIME[extension]?.split('/')[0]
  if (family === 'image' || family === 'video' || family === 'audio') return family
  return 'document'
})
</script>
