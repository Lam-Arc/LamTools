<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { hasSplitNative, splitNative } from '@/split/native'

type Request = { id: string; peer: string }
type Status = { active: Request | null }
const active = ref<Request>()
const busy = ref(false)
let disposed = false
let timer: ReturnType<typeof setTimeout>

async function refresh() {
  try {
    const status = await splitNative<Status>('native_remote_desktop_host', {})
    if (disposed) return
    active.value = status.active || undefined
  } catch {
    // Startup and backend restarts are normal; the next poll will recheck.
  }
}
async function poll() {
  await refresh()
  if (!disposed) timer = setTimeout(poll, 1100)
}
async function end(request: Request) {
  if (busy.value) return
  busy.value = true
  try {
    await splitNative('native_remote_desktop_host', { id: request.id, allow: false })
  } catch { /* The session may already have expired. */ }
  finally {
    await refresh()
    busy.value = false
  }
}
onMounted(() => { if (hasSplitNative()) void poll() })
onBeforeUnmount(() => { disposed = true; clearTimeout(timer) })
</script>

<template>
  <aside v-if="active" class="remote-control-consent" aria-label="远程桌面状态">
    <span class="remote-control-dot" aria-hidden="true" />
    <span role="status">已配对设备正在控制这台电脑</span>
    <button class="quiet-button" type="button" :disabled="busy" @click="end(active)">结束远控</button>
  </aside>
</template>

<style scoped>
.remote-control-consent {
  position: fixed;
  inset: 56px auto auto 50%;
  transform: translateX(-50%);
  max-width: calc(100% - 32px);
  width: max-content;
  z-index: var(--z-modal);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
  color: var(--theme-main-text);
  border: 1px solid color-mix(in srgb, currentColor 18%, transparent);
  box-shadow: 0 4px 24px #0005;
}
.remote-control-dot { width: 8px; height: 8px; flex: 0 0 8px; border-radius: 50%; corner-shape: round; background: #36a56b; }
</style>
