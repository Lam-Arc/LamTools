/**
 * 资源卡缺失上下文占用时的诊断日志。
 *
 * user:“不应该有任何理由出现暂无上下文，以后遇到这个记得在日志内报错”+
 * (面板和输入区各挂一份资源卡；同一条缺失只记一次，避免重复刷屏。)
 */
const reported = new Set<string>()

export interface MissingContextDiagnostics {
  /** 哪一份资源卡（面板 / 输入区）。 */
  surface: string
  sessionId?: string | null
  messageId?: string
  turnId?: string
  messageCount: number
  contextWindow?: number | null
  hasContextMetrics: boolean
  hasUsageMetrics: boolean
  usageKeys: string[]
}

export function reportMissingContext(details: MissingContextDiagnostics): void {
  // user:“检修”+(同一会话回合只报一次，另一会话即使用量字段完全相同也独立报错)。
  const turn = details.turnId || details.messageId
  const key = turn ? JSON.stringify([details.sessionId, turn]) : [
    details.surface,
    details.messageCount,
    details.contextWindow ?? '',
    details.hasContextMetrics ? 'ctx' : '-',
    details.usageKeys.join(','),
  ].join('|')
  if (reported.has(key)) return
  if (reported.size > 64) reported.clear()
  reported.add(key)
  console.error('[core-resources] context metrics missing: showing 暂无上下文', details)
}
