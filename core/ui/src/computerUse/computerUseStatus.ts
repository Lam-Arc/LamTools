// Labels are scoped to the same server-generated task_id as the control API.
export const WINDOW_PREFIX = 'computer-use-overlay-'
export const ESCAPE_EVENT = 'sunday:computer-use-stop'
export const REQUEST_TIMEOUT_MS = 3500

export interface ComputerUseStatus {
  task_id: string
  state: 'running' | 'paused' | 'stopping' | 'stopped' | 'failed'
  cursor?: [number, number] | null
  presentation?: 'capsule' | 'cursor-only'
  window_scoped?: boolean
}

export interface ComputerUseSnapshot {
  active: boolean
  session: ComputerUseStatus | null
}

export function isTaskId(value: unknown): value is string {
  return typeof value === 'string' && /^[0-9a-f]{12}$/.test(value)
}

export function readSnapshot(value: unknown): ComputerUseSnapshot | null {
  if (!value || typeof value !== 'object') return null
  const data = value as ComputerUseSnapshot
  if (typeof data.active !== 'boolean') return null
  if (data.session === null) return data.active ? null : data
  if (!isTaskId(data.session?.task_id)) return null
  const { state } = data.session
  if (state === 'running' || state === 'paused' || state === 'stopping') return data.active ? data : null
  if (state === 'stopped' || state === 'failed') return data.active ? null : data
  return null
}
