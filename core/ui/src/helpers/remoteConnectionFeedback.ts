import { redactFeedbackError } from './errorFeedback'
import type { LayeredStatus } from '@/app/remoteReconnect'

export class RemotePreparationFailure extends Error {
  constructor(readonly stage: string, readonly reason: string, message: string, readonly diagnostic = '') {
    super(message)
    this.name = 'RemotePreparationFailure'
  }
}
export type RemotePreparationResult = 'opened' | 'not-ready' | 'dial-in-progress' |
  { state: 'not-ready'; diagnostic: string }

function known(value: unknown, choices: readonly string[]): string {
  return typeof value === 'string' ? (choices.includes(value) ? value : 'unrecognized') : 'unreported'
}
function flag(value: unknown): string { return typeof value === 'boolean' ? String(value) : 'unreported' }
export function remoteLinkDiagnostic(status: LayeredStatus | null, peer: string): string {
  if (!status) return 'Native connection status: unavailable'
  return [
    'Native connection status: available',
    'connected=' + flag(status.connected),
    'connecting=' + flag(status.connecting),
    'selectedPeerMatches=' + (status.peer ? String(status.peer === peer) : 'unreported'),
    'view=' + known(status.view, ['connected','connecting','degraded','waiting','offline','idle']),
    'reason=' + known(status.reason, ['core_unavailable','device_rejected','session_not_resumed','transport_down','no_device','start_failed','']),
    'transport=' + flag(status.layers?.transport),
    'device=' + known(status.layers?.device, ['authenticated','rejected','waiting','unknown','none','disconnected']),
    'core=' + known(status.layers?.core, ['ready','unavailable','unknown','starting','offline']),
    'session=' + known(status.layers?.session, ['resumed','not_resumed','unknown','pending','ready']),
  ].join('; ')
}

// The trace consists only of this attempt's actual phases. Native error text is
// useful (especially the native P2P_DIAG suffix); hide addresses and identities
// before it even enters the in-memory feedback draft.
export function remoteDiagnosticError(error: unknown): string {
  const value = error instanceof Error ? error.message : typeof error === 'string' ? error : 'Unreported native error'
  return redactFeedbackError(value)
    .replace(/\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?\b/g, '[address hidden]')
    .replace(/\[[0-9a-f]*:[0-9a-f:]+(?:%[a-z0-9_-]+)?\](?::\d+)?/gi, '[address hidden]')
    .replace(/\b(?:[0-9a-f]{1,4}:){2,}[0-9a-f:]{0,39}\b/gi, '[address hidden]')
}
export class RemoteConnectionFeedback {
  private readonly started = performance.now()
  private entries: string[] = []
  private omitted = 0
  constructor(readonly operation: string) {}
  note(stage: string, result: string, details?: string): void {
    // Keep the latest exact phases and never add arbitrary payload objects.
    const line = `+${Math.max(0, Math.round(performance.now() - this.started))}ms ${stage}: ${result}`
    this.entries.push(line + (details ? '\n  ' + remoteDiagnosticError(details).slice(0, 1500) : ''))
    if (this.entries.length > 16) { this.entries.splice(4, 1); this.omitted++ }
  }
  report(): string {
    const last = this.entries.at(-1) ?? ''
    const first = this.entries.slice(0, -1)
    if (this.omitted) first.splice(4, 0, '(' + this.omitted + ' earlier intermediate stages omitted)')
    const preceding = first.join('\n')
    const budget = 4700 - last.length
    const bounded = preceding.length > budget ? preceding.slice(0, Math.max(0, budget - 32)) + '\n(intermediate details omitted)' : preceding
    return [bounded, last].filter(Boolean).join('\n')
  }
  steps(): string { return this.operation }
}
export const remoteExpected = 'Open the selected, authenticated computer in Sunday Remote Desktop; if that fails, show the actual failing connection stage.'
