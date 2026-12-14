import { invoke } from '@tauri-apps/api/core'
import { onBeforeUnmount, onMounted } from 'vue'
import { windowsNativeMediaEnabled } from '@/remote-desktop/windows-native-media'
import { readExternalControl } from './controlSources'
import { REQUEST_TIMEOUT_MS, readSnapshot } from './computerUseStatus'

const POLL_INTERVAL_MS = 1500

/** One capsule for both sources. An external-only window never owns an Agent task. */
export function useComputerUseOverlay(enabled = true): void {
  let timer: ReturnType<typeof setInterval> | undefined
  let base: string | undefined
  let disposed = false
  let polling = false
  let remoteEnabled = false
  let externalActive = false
  let agentId: string | null = null
  let currentWindow: string | null = null

  async function readAgent() {
    base ||= await invoke<string>('get_api_base')
    const response = await fetch(`${base}/api/core/computer-use/status`, {
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    })
    if (!response.ok) throw Error('电脑操控状态不可用')
    return readSnapshot(await response.json())
  }

  async function poll() {
    if (disposed || polling) return
    polling = true
    try {
      const [agent, external] = await Promise.allSettled([
        readAgent(),
        remoteEnabled ? readExternalControl() : null,
      ])
      if (disposed) return
      // A failed read is not a stop confirmation. Retain each source independently.
      if (agent.status === 'fulfilled' && agent.value) {
        agentId = agent.value.active ? agent.value.session?.task_id ?? null : null
      } else {
        base = undefined
      }
      if (external.status === 'fulfilled') externalActive = Boolean(external.value)
      const next = agentId ?? (externalActive ? 'external' : null)
      if (currentWindow === next) return
      if (currentWindow) {
        await invoke('computer_use_overlay_close', { taskId: currentWindow })
        currentWindow = null
      }
      if (next && !disposed) {
        await invoke('computer_use_overlay_open', { taskId: next })
        currentWindow = next
      }
    } catch {
      // The next tick retries the same transition if the host was not ready.
    } finally {
      polling = false
    }
  }

  onMounted(async () => {
    if (!enabled || !('__TAURI_INTERNALS__' in window)) return
    remoteEnabled = await windowsNativeMediaEnabled()
    if (disposed) return
    void poll()
    timer = setInterval(() => void poll(), POLL_INTERVAL_MS)
  })

  onBeforeUnmount(() => {
    disposed = true
    if (timer !== undefined) clearInterval(timer)
  })
}
