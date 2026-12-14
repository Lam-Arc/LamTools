import { computed, inject, onBeforeUnmount, ref, type InjectionKey } from 'vue'
import { createLibraryActivity, isDesktopPath } from '@/helpers/localFileActivity'
import { t } from '@/i18n'

export interface RootEntry {
  path: string
  name: string
  kind: string
  drive_type?: 'fixed' | 'removable' | 'network' | 'optical' | 'ram' | 'unknown'
  total_bytes?: number
  free_bytes?: number
}
type Rpc = (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
type LocalHomeHost = { inbox: () => Promise<unknown>; storage: Storage | null }
export const localHomeHost: InjectionKey<LocalHomeHost> = Symbol('library.desktop.home')

function desktopHost(): LocalHomeHost {
  const bridge = (window as unknown as { __TAURI_INTERNALS__?: { invoke: (command: string) => Promise<unknown> } }).__TAURI_INTERNALS__
  let storage: Storage | null = null
  try { storage = window.localStorage } catch { /* private mode: keep only this visit */ }
  return { storage, inbox: async () => bridge?.invoke('p2p_inbox_get') }
}

export function useLocalFileHome(rpc: Rpc) {
  const host = inject(localHomeHost, desktopHost, true)
  const activity = createLibraryActivity(host.storage)
  const roots = ref<RootEntry[]>([])
  const loadingDrives = ref(false)
  const drivesError = ref(false)
  const download = ref('')
  const transfer = ref('')
  const project = ref('')
  const drives = computed(() => roots.value.filter(root => root.kind === 'drive'))
  const shortcuts = computed(() => [
    { key: 'download', label: t('快速下载'), path: download.value },
    { key: 'transfer', label: t('文件传输'), path: transfer.value },
    { key: 'project', label: t('默认项目'), path: project.value },
  ].filter(folder => folder.path))
  let request = 0
  onBeforeUnmount(() => { ++request })

  // Index availability, optional EasyNet and the native inbox must never block navigating a drive.
  async function loadRoots() {
    const id = ++request
    loadingDrives.value = true
    drivesError.value = false
    void Promise.resolve().then(() => rpc('easynet.status', {})).then(data => {
      if (id === request) download.value = isDesktopPath(data?.download_default) ? data.download_default : ''
    }).catch(() => { if (id === request) download.value = '' })
    void Promise.resolve().then(() => host.inbox()).then(result => {
      const inbox = result as { available?: boolean; path?: string } | undefined
      if (id === request) transfer.value = inbox?.available && isDesktopPath(inbox.path) ? inbox.path : ''
    }).catch(() => { if (id === request) transfer.value = '' })
    try {
      const data = await rpc('libraryfs.roots', { include_home: true })
      if (id !== request) return
      if (!Array.isArray(data.roots)) throw new Error('Missing drive list')
      roots.value = data.roots as RootEntry[]
      project.value = isDesktopPath(data.default_project) ? data.default_project : ''
    } catch {
      if (id !== request) return
      roots.value = []
      project.value = ''
      drivesError.value = true
    } finally {
      if (id === request) loadingDrives.value = false
    }
  }
  return { roots, drives, shortcuts, activity, loadRoots, loadingDrives, drivesError }
}
