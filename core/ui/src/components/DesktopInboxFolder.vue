<script setup lang="ts">
// (只在电脑本机卡片选择接收位置，保留旧件入口)。
import { onMounted, ref } from 'vue'
import { ChevronDown, FolderOpen, History } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import type { FileHostInvoke } from '@/file-library/client'

interface Inbox { path: string; previous: string[]; available: boolean; custom: boolean }
const props = defineProps<{ invoke?: FileHostInvoke }>()
const current = ref<Inbox | null>(null)
const busy = ref(false)
const error = ref('')
const history = ref(false)

async function action(kind: 'get' | 'choose' | 'reset' | 'open', path?: string) {
  if (!props.invoke || busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (kind === 'open') {
      await props.invoke('p2p_inbox_open', { path })
      return
    }
    const result = await props.invoke('p2p_inbox_' + kind) as Inbox | null
    if (kind === 'choose' && result === null) return // 系统选择器取消，不改变当前路径。
    if (!result?.path || !Array.isArray(result.previous)) throw new Error(t('无法读取接收文件夹'))
    current.value = result
    history.value = false
  } catch (reason) {
    error.value = reason instanceof Error ? reason.message : String(reason)
  } finally {
    busy.value = false
  }
}

onMounted(() => { void action('get') })
</script>

<template>
  <section v-if="invoke" class="inbox" :aria-label="t('接收文件夹')" :aria-busy="busy">
    <div class="inbox__row">
      <div class="inbox__name">
        <strong>{{ t('接收文件夹') }}</strong>
        <button v-if="current" type="button" class="inbox__path" :title="current.path"
          :aria-label="t('打开文件夹') + ' ' + current.path" :disabled="busy"
          @click="action('open', current.path)">
          <FolderOpen :size="15" aria-hidden="true" />
          <bdi data-inbox-path dir="rtl"><span dir="ltr">{{ current.path }}</span></bdi>
        </button>
        <span v-else-if="busy">{{ t('正在读取…') }}</span>
      </div>
      <button class="inbox__choose" type="button" data-inbox-choose :disabled="busy" @click="action('choose')">
        {{ t('更改文件夹') }}
      </button>
    </div>
    <div v-if="current || error" class="inbox__foot">
      <span v-if="error" role="alert">{{ error }}</span>
      <span v-else-if="current && !current.available" role="alert">{{ t('接收文件夹不可用，请连接磁盘或更改位置。') }}</span>
      <span v-else>{{ current?.custom ? t('新文件直接存到这里，旧文件不会移动。') : t('默认按日期分文件夹保存。') }}</span>
      <button v-if="current?.previous.length" type="button" data-inbox-history :aria-expanded="history" @click="history = !history">
        <History :size="14" aria-hidden="true" />{{ t('历史位置') }}
        <ChevronDown :size="13" aria-hidden="true" :class="{ 'is-open': history }" />
      </button>
      <button v-if="current?.custom || (!current && error)" type="button" data-inbox-reset :disabled="busy" @click="action('reset')">{{ t('恢复默认') }}</button>
    </div>
    <ul v-if="history && current?.previous.length" class="inbox__list">
      <li v-for="path in current.previous" :key="path">
        <button class="inbox__path" type="button" data-inbox-previous :disabled="busy" :title="path"
          :aria-label="t('打开文件夹') + ' ' + path" @click="action('open', path)">
          <FolderOpen :size="15" aria-hidden="true" /><bdi dir="rtl"><span dir="ltr">{{ path }}</span></bdi>
        </button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.inbox {
  --ink: var(--device-ink, var(--theme-main-text, currentColor));
  --quiet: color-mix(in srgb, var(--ink) 70%, transparent);
  color: var(--ink);
  display: grid; gap: 3px; min-width: 0; margin: 8px 0; padding: 10px 8px 8px;
  border-block: 1px solid color-mix(in srgb, currentColor 9%, transparent);
  font-size: 13px; line-height: 1.45;
}
.inbox__row { display: flex; gap: 12px; align-items: center; min-width: 0; }
.inbox__name { flex: 1 1 auto; min-width: 0; display: grid; gap: 2px; }
.inbox__name strong { font-weight: 500; }
.inbox button {
  display: inline-flex; align-items: center; gap: 5px; padding: 0; min-height: 28px;
  background: transparent; font: inherit; border: 0; border-radius: 5px; corner-shape: var(--sunday-g2-corner, superellipse(2)); color: inherit;
  cursor: pointer; text-align: start;
}
.inbox button:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
.inbox button:disabled { opacity: .55; cursor: default; }
.inbox button:hover:enabled { text-decoration: underline; text-underline-offset: 3px; }
.inbox .inbox__choose {
  flex: 0 0 auto; min-height: 34px; padding: 0 13px; border-radius: 999px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--device-action, color-mix(in srgb, currentColor 7%, transparent));
}
.inbox .inbox__choose:hover:enabled { background: color-mix(in srgb, currentColor 12%, transparent); text-decoration: none; }
.inbox .inbox__path { min-width: 0; max-width: 100%; color: var(--quiet); }
.inbox__path svg { flex: 0 0 auto; }
.inbox__path bdi { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-align: left; }
.inbox__foot { display: flex; align-items: center; flex-wrap: wrap; gap: 2px 14px; font-size: 12px; }
.inbox__foot span { margin-right: auto; color: var(--quiet); overflow-wrap: anywhere; }
.inbox__foot [role="alert"] { color: var(--theme-danger, #cb494e); }
.inbox__list { display: grid; grid-template-columns: minmax(0,1fr); max-height: 160px; overflow: auto; list-style: none; margin: 0; padding: 3px 5px; }
.is-open { transform: rotate(180deg); }
</style>
