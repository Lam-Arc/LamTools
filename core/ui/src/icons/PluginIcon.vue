<script setup lang="ts">
withDefaults(defineProps<{
  size?: number | string
  strokeWidth?: number | string
}>(), { size: 24, strokeWidth: 1.8 })
</script>

<template>
  <!-- user:“现在的插件图标太丑了，你自绘一个吧”+(用圆角拼片的轮廓表示可装入的插件模块)。 -->
  <svg
    data-plugin-icon
    xmlns="http://www.w3.org/2000/svg"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path d="M6 6.5h3.5V5a2.5 2.5 0 0 1 5 0v1.5H18a2 2 0 0 1 2 2v2.75h-1.5a2.5 2.5 0 0 0 0 5H20V19a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8.5a2 2 0 0 1 2-2Z" />
  </svg>
</template>
