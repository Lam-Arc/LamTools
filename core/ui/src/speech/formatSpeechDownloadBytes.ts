import { uiLanguage } from '@/i18n/index.ts'

export function formatSpeechDownloadBytes(bytes: number) {
  const [unit, divisor] = bytes >= 1_000_000_000 ? ['G', 1_000_000_000] as const
    : ['MB', 1_000_000] as const
  return new Intl.NumberFormat(uiLanguage.value, { maximumFractionDigits: unit === 'G' ? 2 : 1 })
    .format(bytes / divisor) + ' ' + unit
}
