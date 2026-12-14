<template>
  <svg :width="size" :height="size" viewBox="0 0 32 32" fill="none" :data-file-icon="icon" aria-hidden="true">
    <template v-if="icon === 'drive' || icon === 'optical'">
      <polygon points="2,18 5,8 7,6 25,6 27,8 30,18" fill="#94a6bd" />
      <polygon points="3.5,17 6,8 7,7 25,7 26,8 28.5,17" fill="#d8e1eb" />
      <rect x="2" y="16" width="28" height="11" rx="3" fill="#7889a0" />
      <rect x="2" y="16" width="28" height="9" rx="3" fill="#abbcd0" />
      <rect x="4" y="18" width="24" height="6" rx="2" fill="#364255" />
      <template v-if="icon === 'optical'">
        <circle cx="20" cy="11" r="9.5" fill="#7f93af" />
        <circle cx="20" cy="11" r="8.5" fill="#e1e7f4" />
        <path :d="art.d" stroke="#b4a8df" stroke-width="3.6" />
        <circle cx="20" cy="11" r="3.2" fill="#8496b3" />
        <circle cx="20" cy="11" r="1.8" fill="#f6f8fd" />
      </template>
      <path v-else :d="art.d" stroke="#8e9fae" stroke-width="1.3" stroke-linecap="round" />
      <circle cx="24" cy="21" r="1.45" fill="#73efb2" />
    </template>
    <template v-else-if="icon === 'folder'">
      <path d="M1.5 8a3 3 0 0 1 3-3h7.2l3.5 3h12.3a3 3 0 0 1 3 3v13a3 3 0 0 1-3 3h-23a3 3 0 0 1-3-3Z" fill="#d58b20" />
      <rect x="4" y="10" width="24" height="11" rx="1.5" fill="#ffedbd" />
      <rect x="1.5" y="12" width="29" height="15" rx="3" fill="#ffbf4c" />
      <rect x="2.2" y="12" width="27.6" height="1.5" rx=".75" fill="#ffda83" />
    </template>
    <template v-else>
      <template v-if="icon === 'application'">
        <rect x="2" y="3" width="28" height="25" rx="4" :fill="art.color" />
        <rect x="2" y="3" width="28" height="8" rx="3" fill="#fff" fill-opacity=".19" />
      </template>
      <template v-else>
        <polygon points="5,3 7,1.5 19,1.5 27,9.5 27,28.5 25,30.5 7,30.5 5,28.5" :fill="art.color" />
        <polygon points="19,1.5 27,9.5 21,9.5 19,7.5" fill="#fff" fill-opacity=".66" />
        <polygon points="5,3 7,1.5 19,1.5 19,7.5 21,9.5 27,9.5 27,14 5,22" fill="#fff" fill-opacity=".08" />
      </template>
      <path :d="art.d" stroke="#fff" stroke-width="2.15" stroke-linecap="round" stroke-linejoin="round" />
    </template>
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { fileArt, fileIcon } from './fluent-file-icon-paths'

const props = withDefaults(defineProps<{ path: string; kind?: string; directory?: boolean; size?: number }>(), { size: 18 })
const icon = computed(() => fileIcon(props.path, props.kind, props.directory))
const art = computed(() => fileArt[icon.value])
</script>