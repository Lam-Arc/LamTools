// A compact preview never replaces the original diagnostic. Keep the first
// explanatory line and leave framework stack/SQL metadata in the detail view.
export function coreDiagnosticSummary(text: string, limit = 120): string {
  const first = text.trim().split(/\r?\n/, 1)[0]?.trim() || ''
  const metadata = first.indexOf(' [SQL:')
  const explanation = metadata >= 0 ? first.slice(0, metadata).trim() : first
  // Exception classes are useful in the full detail; the compact preview leads
  // with the cause instead of spending both lines on a Python class name.
  const preview = explanation.replace(/^\([A-Za-z0-9_.]*(?:Error|Exception)\)\s+/, '') || explanation
  const points = Array.from(preview)
  return points.length > limit ? points.slice(0, limit).join('') + '…' : preview
}
