import type { InjectionKey } from 'vue'

export const errorFeedbackKey: InjectionKey<(draft: string) => void> = Symbol('sunday-error-feedback')

// Keep the report local until a person explicitly chooses to share it.
export const feedbackUrl = 'https://github.com/Lam-Arc/LamTools/issues/new'

export function redactFeedbackError(error: string): string {
  return error
    .replace(/https?:\/\/[^\s<>"']+/gi, '[URL hidden]')
    .replace(/\bBearer\s+[^\s,;]+/gi, 'Bearer [hidden]')
    .replace(/\b(api[-_ ]?key|access[-_ ]?token|refresh[-_ ]?token|authorization|password|secret|ticket)\b["']?\s*[:=]\s*(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)/gi, '$1=[hidden]')
    .replace(/\bsun_[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])/g, '[token hidden]')
    .replace(/\b(?:sk-|ghp_|github_pat_)[A-Za-z0-9_-]+/g, '[token hidden]')
    .replace(/\b[A-Z]:[\\/](?:[^\r\n"'<>|]*?)(?=\s(?:at |failed|error|not found)|[\r\n"'<>|]|$)/gi, '[path hidden]')
    .replace(/\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b/g, '[email hidden]')
    .slice(0, 5000)
}

export function buildErrorFeedback(input: {area: string; error: string; version: string; platform: string; diagnostics?: string}, now = new Date()): string {
  return [
    'Sunday · Error report',
    'Area: ' + input.area,
    'Version: ' + input.version,
    'Platform: ' + input.platform,
    'Report time (UTC): ' + now.toISOString(),
    '',
    'Error:',
    redactFeedbackError(input.error),
    ...(input.diagnostics?.trim() ? ['', 'Diagnostic log (redacted):', redactFeedbackError(input.diagnostics)] : []),
    '',
    'Steps to reproduce / expected behavior:',
    '',
  ].join('\n')
}
