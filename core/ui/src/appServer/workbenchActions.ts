import type { CoreQuestionAnswers } from '@/composables/useCoreApprovalController.ts'
import type { CoreCommandCatalogItem, CoreInputItem, MessagePart } from '@/types.ts'
import { buildCoreComposerInputItems } from '@/composer/inputItems.ts'
import { parseComposerInput, resolveComposerCommandKind } from '@/composer/syntax.ts'

export type CoreComposerActionMode = 'send' | 'stop' | 'resume'
export type CoreWorkbenchTurnStatus = 'idle' | 'running' | 'waiting' | 'interrupting' | 'completed' | 'failed' | string

/** Outcome of a start-turn attempt. `busy` marks the runtime's "session has an
 *  active turn" refusal, which the composer turns into a queue fallback instead
 *  of a user-visible error. */
export interface CoreStartTurnOutcome {
  ok: boolean
  busy?: boolean
}

/** Outcome of a steer attempt. `queued` marks the refusals where the runtime
 *  already put the message into the queue for the next turn, so the composer
 *  reports it as queued without issuing a second queue write. `submitted` marks
 *  the refusals where the runtime already opened a NEW turn whose user message is
 *  that text: the composer must neither queue it again nor claim it was guidance. */
export interface CoreSteerAttempt {
  ok: boolean
  queued?: boolean
  submitted?: boolean
}

export interface SubmitCoreComposerTaskOptions {
  threadId: string
  activeTurnId?: string
  text: string
  status: CoreWorkbenchTurnStatus
  commandCatalog?: CoreCommandCatalogItem[]
  attachments?: CoreInputItem[]
  executeCommand?: (command: string, argumentsText?: string) => Promise<boolean>
  steerTurn?: (threadId: string, turnId: string, inputItems: CoreInputItem[], clientMessageId?: string, questionAnswers?: CoreQuestionAnswers) => Promise<boolean | CoreSteerAttempt>
  queueInput: (
    threadId: string,
    inputItems: CoreInputItem[],
    turnOptions?: Record<string, unknown>,
    clientMessageId?: string,
  ) => Promise<void>
  startTurn: (
    threadId: string,
    inputItems: CoreInputItem[],
    workRoot?: string,
    turnOptions?: Record<string, unknown>,
    clientMessageId?: string,
  ) => Promise<boolean | CoreStartTurnOutcome>
  workRoot?: string
  turnOptions?: Record<string, unknown>
  questionAnswers?: CoreQuestionAnswers
  forceGuide?: boolean
  /** user:“全做”+(外部提交和历史编辑的正文不能触发输入框命令)。 */
  allowCommand?: boolean
  /** One identity for the whole submission: the start attempt and its queue
   *  fallback carry it, so a repeated write dedupes on the server instead of
   *  sending the message twice. */
  clientMessageId?: string
}

export type SubmitCoreComposerTaskResult =
  | { status: 'ignored' }
  | { status: 'command'; command: string; arguments?: string; ok: boolean }
  | { status: 'guided'; inputItems: CoreInputItem[] }
  | { status: 'queued'; inputItems: CoreInputItem[] }
  /** The refused steer already became a real user message in a NEW turn. */
  | { status: 'submitted'; inputItems: CoreInputItem[]; ok: true }
  | { status: 'started'; inputItems: CoreInputItem[]; ok: boolean }
  | { status: 'resumed'; inputItems: CoreInputItem[]; ok: true }

export interface CoreComposerSubmissionEffectOptions {
  clearComposer?: boolean
  submittedText: string
  queuedStatusText?: string
  guidedStatusText?: string
}

export interface CoreComposerSubmissionEffectPlan {
  clearComposer: boolean
  clearAttachments: boolean
  clearComposerText?: string
  restoreText?: string
  statusText?: string
}

export interface CoreDecisionSelectionPayload {
  partId: string
  option: { id?: string; label?: string; response?: string }
  response: string
}

export type CoreDecisionSelectionPlan =
  | { status: 'approval'; requestId: string; decision: string; guidance: string }
  | { status: 'text'; text: string }
  | { status: 'ignored' }

export function isCoreActiveTurnStatus(status: CoreWorkbenchTurnStatus): boolean {
  return status === 'running' || status === 'waiting' || status === 'interrupting'
}

/** A turn the user paused. It owns the session, but nothing is executing, so it
 *  is not active; it stays resumable until the user continues or terminates. */
export function isCorePausedTurnStatus(status: CoreWorkbenchTurnStatus): boolean {
  return status === 'paused'
}

export function isCoreGuidableTurnStatus(status: CoreWorkbenchTurnStatus): boolean {
  return status === 'running' || status === 'waiting'
}

export function coreComposerActionMode(params: {
  status: CoreWorkbenchTurnStatus
  text: string
  pendingAttachmentCount?: number
}): CoreComposerActionMode {
  return isCoreActiveTurnStatus(params.status)
    && !params.text.trim()
    && (params.pendingAttachmentCount || 0) === 0
    ? 'stop'
    : 'send'
}

/** 会话运行中一次发送的落点：直接引导（steer 进当前回合）或排队（本轮结束后发）。 */
export type CoreComposerSendMode = 'guide' | 'queue'

export type CoreComposerSendIntent = 'start' | 'guide' | 'queue' | 'none'

// user:“设置中可调消息发送后直接引导或排队，默认直接引导，默认为enter，特殊发送为ctrl enter”
// +(回合运行中按设置决定普通发送键的落点，Ctrl/Cmd+Enter 永远执行另一种；空闲会话
//   两个键都是开新回合；输入框为空时两个键都不发送、不排队、不引导，也不动已排队的项)。
export function coreComposerSendIntent(params: {
  status: CoreWorkbenchTurnStatus
  text: string
  pendingAttachmentCount?: number
  sendMode?: CoreComposerSendMode
  /** Ctrl/Cmd+Enter 的“特殊发送”：执行与设置相反的落点。 */
  specialSend?: boolean
}): CoreComposerSendIntent {
  if (!params.text.trim() && (params.pendingAttachmentCount || 0) === 0) return 'none'
  if (!isCoreActiveTurnStatus(params.status)) return 'start'
  const mode: CoreComposerSendMode = params.sendMode === 'queue' ? 'queue' : 'guide'
  const wanted = params.specialSend ? (mode === 'guide' ? 'queue' : 'guide') : mode
  return wanted
}

export async function submitCoreComposerTask(
  options: SubmitCoreComposerTaskOptions,
): Promise<SubmitCoreComposerTaskResult> {
  const cleaned = options.text.trim()
  const attachments = options.attachments || []
  if (!cleaned && attachments.length === 0) return { status: 'ignored' }

  const commandCatalog = options.commandCatalog || []
  const parsed = options.allowCommand !== false && attachments.length === 0
    ? parseComposerInput(cleaned, commandCatalog) : null
  if (parsed?.kind === 'action') {
    const definition = commandCatalog.find((item) => (
      item.name.trim().replace(/^\/+/, '').toLowerCase() === parsed.name
      && resolveComposerCommandKind(item) === 'action'
    ))
    if (parsed.arguments && !definition?.accepts_args) {
      throw new Error(`Command "${parsed.name}" does not accept arguments`)
    }
    const ok = await options.executeCommand?.(parsed.name, parsed.arguments)
    return { status: 'command', command: parsed.name, arguments: parsed.arguments, ok: ok === true }
  }

  // Guidance mode reaches for the live turn first; every refusal ends in the
  // queue rather than in a dropped message.
  const guideOrQueue = async (inputItems: CoreInputItem[]): Promise<SubmitCoreComposerTaskResult> => {
    if (!options.forceGuide || !options.activeTurnId || !options.steerTurn) {
      await options.queueInput(options.threadId, inputItems, options.turnOptions, options.clientMessageId)
      return { status: 'queued', inputItems }
    }
    // user:“做吧”+(引导与排队、重试使用同一请求身份，回执丢失不重复发送)。
    const steered = options.questionAnswers
      ? await options.steerTurn(options.threadId, options.activeTurnId, inputItems, options.clientMessageId, options.questionAnswers)
      : await options.steerTurn(options.threadId, options.activeTurnId, inputItems, options.clientMessageId)
    const steerOutcome = typeof steered === 'boolean' ? { ok: steered } : steered
    if (steerOutcome.ok) return { status: 'guided', inputItems }
    // user:“引导在结束边界之后被接收：原回合结束，创建一条真实用户消息并开启新
    // 回合”+(后端已经把这条文字建成新回合里的用户消息：这里既不能再排一次队，
    // 也不能显示成"已引导/已排队"，否则界面和真实执行对不上)。
    if (steerOutcome.submitted) return { status: 'submitted', inputItems, ok: true }
    // A refusal is a success response with `applied: false` (or a failed call).
    // There is no live run to steer in that moment, so the message waits in the
    // queue for the next turn. If the runtime already queued it, do not write a
    // second copy.
    if (!steerOutcome.queued) {
      await options.queueInput(options.threadId, inputItems, options.turnOptions, options.clientMessageId)
    }
    return { status: 'queued', inputItems }
  }

  if (isCoreActiveTurnStatus(options.status)) {
    return await guideOrQueue(buildCoreComposerInputItems(cleaned, attachments, commandCatalog))
  }

  const inputItems = buildCoreComposerInputItems(cleaned, attachments, commandCatalog)
  const started = await options.startTurn(
    options.threadId,
    inputItems,
    options.workRoot,
    options.turnOptions,
    options.clientMessageId,
  )
  const outcome = typeof started === 'boolean' ? { ok: started } : started
  if (!outcome.ok && outcome.busy) {
    // The runtime still considers a turn active even though this client thinks
    // it is over (a short window after the main agent stops, or any transient
    // busy). A new turn would be refused: fall back to the mode-appropriate
    // path instead of showing an error. The shared client message id keeps a
    // repeat from double-sending.
    return await guideOrQueue(inputItems)
  }
  return { status: 'started', inputItems, ok: outcome.ok }
}

/**
 * The runtime's refusal when a turn is already active for the session
 * (`SESSION_BUSY` / "session has an active turn"). The composer falls back to
 * the queue path for this and never surfaces it as a failure.
 */
export function isCoreSessionBusyError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  const record = error as { code?: unknown; data?: unknown; message?: unknown }
  if (record.code === 'SESSION_BUSY') return true
  const data = isRecord(record.data) ? record.data : null
  if (data?.code === 'SESSION_BUSY' || data?.reason === 'active_turn_exists') return true
  return typeof record.message === 'string' && /session has an active turn/i.test(record.message)
}

/**
 * user:“修吧 让用户更易用”+(会话仍停在暂停回合时，发送不该报错：先继续那一轮，
 * 让用户像没暂停过一样把话说完)。
 *
 * The runtime refuses a new turn while a paused turn owns the session
 * (`SESSION_PAUSED` / "session has a paused turn"). The composer continues that
 * turn instead, carrying the text as its supplement.
 */
export function isCorePausedSessionError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  const record = error as { code?: unknown; data?: unknown; message?: unknown }
  if (record.code === 'SESSION_PAUSED') return true
  const data = isRecord(record.data) ? record.data : null
  if (data?.code === 'SESSION_PAUSED' || data?.reason === 'paused_turn_exists') return true
  return typeof record.message === 'string' && /session has a paused turn/i.test(record.message)
}

/** The paused turn a refusal names, so the composer can continue it. */
export function corePausedTurnIdFromError(error: unknown): string {
  if (!error || typeof error !== 'object') return ''
  const record = error as { data?: unknown }
  const data = isRecord(record.data) ? record.data : null
  return String(data?.paused_turn_id || data?.pausedTurnId || '')
}

export function coreComposerSubmissionEffects(
  result: SubmitCoreComposerTaskResult,
  options: CoreComposerSubmissionEffectOptions,
): CoreComposerSubmissionEffectPlan {
  if (result.status === 'ignored') {
    return { clearComposer: false, clearAttachments: false }
  }
  if (result.status === 'command') {
    return result.ok
      ? _clearablePlan(options, { clearAttachments: false })
      : { clearComposer: false, clearAttachments: false, restoreText: options.submittedText }
  }
  if (result.status === 'queued') {
    return _clearablePlan(options, {
      clearAttachments: false,
      statusText: options.queuedStatusText || 'Queued',
    })
  }
  if (result.status === 'guided') {
    return _clearablePlan(options, {
      clearAttachments: false,
      statusText: options.guidedStatusText || 'Guidance sent',
    })
  }
  if (result.status === 'submitted') {
    // user:“新回合必须与用户正常发送消息的行为完全一致”+(引导转成新回合时，
    // 输入框、附件与提示都按一次正常发送处理：这条用户消息已经由后端落库)。
    return _clearablePlan(options, {
      clearAttachments: true,
    })
  }
  if (result.ok) {
    return _clearablePlan(options, {
      clearAttachments: true,
    })
  }
  return {
    clearComposer: false,
    clearAttachments: false,
    restoreText: options.clearComposer === true ? options.submittedText : undefined,
  }
}

function _clearablePlan(
  options: CoreComposerSubmissionEffectOptions,
  plan: Omit<CoreComposerSubmissionEffectPlan, 'clearComposer' | 'clearComposerText'>,
): CoreComposerSubmissionEffectPlan {
  const clearComposer = options.clearComposer === true
  return {
    clearComposer,
    ...(clearComposer ? { clearComposerText: options.submittedText } : {}),
    ...plan,
  }
}

export function normalizeCoreCommandCatalogItem(item: unknown): CoreCommandCatalogItem | null {
  if (!isRecord(item)) return null
  const name = String(item.name || '').trim().replace(/^\/+/, '')
  if (!name) return null
  const rawAction = String(item.action || 'run_action')
  const action: CoreCommandCatalogItem['action'] =
    rawAction === 'insert_token' || rawAction === 'expand_on_send' ? rawAction : 'run_action'
  const source: CoreCommandCatalogItem['source'] = item.source === 'member'
    ? 'member'
    : item.source === 'plugin'
      ? 'plugin'
      : 'core'
  const rawKind = String(item.kind || '').toLowerCase()
  const kind: CoreCommandCatalogItem['kind'] = rawKind === 'action' || rawKind === 'skill'
    ? rawKind
    : action === 'insert_token' || action === 'expand_on_send' ? 'skill' : 'action'
  return {
    name,
    title: String(item.title || name),
    description: String(item.description || ''),
    icon: String(item.icon || '/'),
    source,
    action,
    kind,
    accepts_args: Boolean(item.accepts_args),
    ...(isRecord(item.metadata) ? { metadata: { ...item.metadata } } : {}),
  }
}

export function coreAppServerDecision(value: string): string {
  const normalized = value.trim().toLowerCase()
  // user:“一次性处理干净 不要留尾巴”+(保留明确的信任选择，不降成普通引导消息)。
  if (normalized === 'trust') return 'trust'
  if (normalized === 'approve' || normalized === 'accept' || normalized === 'approve_once') return 'approve_once'
  if (normalized === 'approve_for_session' || normalized === 'acceptforsession') return 'approve_for_session'
  if (normalized === 'deny' || normalized === 'decline' || normalized === 'cancel') return 'deny'
  // A question option may deliberately be labelled "cancel"; its stable id is
  // option-N, so only the explicit skip option reaches this branch.
  if (normalized === 'skip' || normalized === 'option-skip' || normalized === 'skipped') return 'skip'
  return 'other_guidance'
}

export function coreDecisionSelectionPlan(
  part: MessagePart | null | undefined,
  payload: CoreDecisionSelectionPayload,
): CoreDecisionSelectionPlan {
  const waitingRequest = isRecord(part?.metadata?.waitingRequest) ? part?.metadata?.waitingRequest : null
  const requestId = String(waitingRequest?.request_id || '')
  if (requestId) {
    const response = String(payload.response || '')
    return {
      status: 'approval',
      requestId,
      decision: coreAppServerDecision(String(payload.option?.id || response)),
      guidance: response,
    }
  }
  const text = String(payload.response || '').trim()
  return text ? { status: 'text', text } : { status: 'ignored' }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}
