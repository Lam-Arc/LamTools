import { DICTATION_MODULE } from '@/composer/dictationPreferences'
import { trainedVoiceId, trainedVoiceStatus } from '@/speech/replyPlayback'

export const downloadIds = ['recognition', 'reading', 'workshop', 'update'] as const
export type DownloadId = typeof downloadIds[number]
export type DownloadStage = 'checking' | 'ready' | 'missing' | 'download' | 'verify' | 'extract' | 'prepare' | 'failed' | 'cancelled' | 'training' | 'unsupported' | 'idle' | 'install'
export type DownloadPayload = Record<string, unknown>
export type DownloadAction = 'start' | 'cancel' | 'check' | 'install'
export interface ManagedDownloadRow {
  id: DownloadId
  stage: DownloadStage
  issue: string
  failedPhase?: unknown
  missing?: number
  additional?: boolean
  progress?: { received?: number; total?: number }
  currentFile?: boolean
  version?: string
  action?: DownloadAction
  cancel?: boolean
}

const payload = (v: unknown): DownloadPayload => typeof v === 'object' && v !== null && !Array.isArray(v) ? v as DownloadPayload : {}
export const byteCount = (v: unknown): number | undefined => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0 ? v : undefined
const str = (v: unknown): string => typeof v === 'string' ? v : ''
function transfer(received: unknown, total: unknown) {
  const r = byteCount(received)
  const t = byteCount(total)
  return { received: r !== undefined && (t === undefined || t === 0 || r <= t) ? r : undefined, total: t || undefined }
}
function issueStage(issue: string): DownloadStage { return issue === 'unsupported' ? 'unsupported' : issue === 'cancelled' ? 'cancelled' : 'failed' }
function transferStage(phase: unknown, received: unknown, total: unknown): DownloadStage {
  if (phase === 'verify' || phase === 'import') return 'verify'
  if (phase === 'extract') return 'extract'
  if (phase === 'prepare' || phase === 'reuse' || !phase) return 'prepare'
  const bytes = transfer(received, total)
  if (bytes.total && bytes.received === bytes.total) return 'verify'
  return 'download'
}

// A real queue row owns transfer controls. Keep the install/verification handoff
// and every legacy download visible here when there is no shared transfer row.
export function updateIsInSharedTransferList(input?: DownloadPayload): boolean {
  const row = payload(input?.transfer)
  return Boolean(str(row.gid).trim()) && ['waiting', 'active', 'paused', 'recoverable', 'error'].includes(str(row.status))
}

export function projectManagedDownload(id: DownloadId, input?: DownloadPayload, rawCheck?: DownloadPayload): ManagedDownloadRow {
  const row: ManagedDownloadRow = { id, stage: 'checking', issue: '' }
  if (!input || input.checking === true) return row
  if (id === 'update') {
    row.issue = str(input.error)
    row.failedPhase = input.phase
    row.version = str(input.version || rawCheck?.latest_version)
    switch (input.state) {
      case 'downloading':
        return { ...row, stage: transferStage(input.phase || 'download', input.received, input.total),
          progress: transfer(input.received, input.total), cancel: true }
      case 'verified': return { ...row, stage: 'ready', action: 'install' }
      case 'installing': return { ...row, stage: 'install' }
      case 'failed': return { ...row, stage: 'failed', action: 'start', missing: byteCount(rawCheck?.missing_bytes) }
      case 'cancelled': return { ...row, stage: 'cancelled', action: 'start', missing: byteCount(rawCheck?.missing_bytes) }
    }
    if (rawCheck?.status === 'update_available') {
      return { ...row, stage: rawCheck.install_supported === true ? 'missing' : 'unsupported',
        action: rawCheck.install_supported === true ? 'start' : 'check',
        missing: byteCount(rawCheck.missing_bytes ?? rawCheck.size) }
    }
    if (rawCheck?.status === 'up_to_date') return { ...row, stage: 'ready', action: 'check' }
    if (rawCheck?.status === 'check_failed') return { ...row, stage: 'failed', action: 'check', issue: str(rawCheck.error) }
    return { ...row, stage: 'idle', action: 'check' }
  }
  if (id === 'workshop') {
    const setup = payload(input.setup)
    row.issue = str(setup.issue || input.issue)
    row.failedPhase = setup.failedPhase
    if (setup.state === 'preparing') {
      const activePhase = setup.step ?? setup.phase
      return { ...row, stage: transferStage(activePhase, setup.currentBytes, setup.currentTotal), cancel: true,
        currentFile: true, progress: transfer(setup.currentBytes, setup.currentTotal) }
    }
    // Training stays in the Workshop and is never described or cancelled as a download here.
    if (input.busy === true) return { ...row, stage: 'training' }
    if (setup.state === 'waiting_for_playback') return { ...row, stage: 'prepare' }
    if (setup.state === 'ready') return { ...row, stage: 'ready' }
    if (!setup.state && !row.issue) return row
    return { ...row, stage: row.issue ? issueStage(row.issue) : setup.state === 'unknown' ? 'idle' : 'missing',
      action: row.issue === 'unsupported' ? undefined : 'start',
      missing: byteCount(setup.knownBytes), additional: setup.additional === true }
  }
  const reading = id === 'reading'
  const trained = reading ? trainedVoiceStatus(input, trainedVoiceId) : undefined
  row.issue = str(input.issue)
  row.failedPhase = input.failedPhase
  if (input.busy === true) return { ...row,
    stage: transferStage(input.phase, input.downloadReceivedBytes, input.downloadTotalBytes),
    cancel: true, progress: transfer(input.downloadReceivedBytes, input.downloadTotalBytes) }
  if (reading ? trained?.ready === true : Array.isArray(input.ready) && input.ready.includes(DICTATION_MODULE)) {
    return { ...row, stage: 'ready', issue: '' }
  }
  if (input.supported === false || trained?.available === false || row.issue === 'unsupported') {
    return { ...row, stage: 'unsupported', issue: '' }
  }
  if (reading && input.waitingForWorkshop === true) return { ...row, stage: 'prepare', issue: '' }
  const missing = reading ? trained?.bytes : payload(input.downloads)[DICTATION_MODULE]
  return { ...row, stage: row.issue ? issueStage(row.issue) : 'missing', action: 'start', missing: byteCount(missing) }
}
