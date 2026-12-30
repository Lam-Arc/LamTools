import { shallowRef } from 'vue'

// Ephemeral view state only; actual tasks and actions belong to the Easy Net service.
export type DownloadReceipt = { gid: string; filename?: string; status?: string; completedBytes?: number; totalBytes?: number; bytesPerSecond?: number }
export function downloadReceipt(value: unknown): DownloadReceipt | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  if (row.cancelled === true || typeof row.gid !== 'string' || !row.gid.trim()) return null
  return {
    gid: row.gid,
    filename: typeof row.filename === 'string' ? row.filename : undefined,
    status: typeof row.status === 'string' ? row.status : undefined,
    ...(typeof row.completedBytes === 'number' ? { completedBytes: row.completedBytes } : {}),
    ...(typeof row.totalBytes === 'number' ? { totalBytes: row.totalBytes } : {}),
    ...(typeof row.bytesPerSecond === 'number' ? { bytesPerSecond: row.bytesPerSecond } : {}),
  }
}
export type DownloadFocus = { gid: string; sequence: number }
type DownloadHandoff = DownloadFocus & { tabId: string }
let sequence = 0
export const localModelDownloadFocus = shallowRef<DownloadHandoff | null>(null)
export function pointToLocalModelDownload(gid: string, tabId: string) {
  localModelDownloadFocus.value = { gid, tabId, sequence: ++sequence }
}
export function requestLocalModelDownload(gid: string) {
  window.dispatchEvent(new CustomEvent('sunday:local-model-download', { detail: { gid } }))
}
export function requestReturnToLocalModel() {
  window.dispatchEvent(new Event('sunday:local-model-download-back'))
}
