import { describe, expect, it } from 'vitest'
import { applyCoreAppEvent } from '../src/appServer/store'
import { selectChatMessages } from '../src/appServer/selectors'
import { selectCoreWorkbenchMessages } from '../src/appServer/workbenchProjection'
import type { CoreAppEvent, CoreAppSnapshot } from '../src/appServer/protocol'

/**
 * 暂停会把没写完的回答整个丢掉（内核 `_stream_model` 中途停下不留半截答案，
 * 继续时向模型重新要这一步）。直播流里的半截回答是瞬时事件、没有持久 seq，
 * 客户端如果照旧留着它，继续后的回答会和这半截拼接在同一段回复里 —— 同一段话显示两遍。
 * 这里用真实的事件形状复现：直播增量（seq=0, transient）→ paused → resumed → 新回答。
 */

const THREAD = 'thread-1'
const TURN = 'turn-1'
const USER_ITEM = `${TURN}:user`
const RUN_A = 'run-a'
const RUN_B = 'run-b'
const PART_A = `${RUN_A}:response-1:text`
const PART_B = `${RUN_B}:response-1:text`
const STALE_TEXT = '我先看一下项目结构，'

function runningSnapshot(): CoreAppSnapshot {
  return {
    thread_id: THREAD,
    snapshot_seq: 1,
    revision: 1,
    status: 'running',
    turns: { [TURN]: { turn_id: TURN, status: 'running', items: [USER_ITEM] } },
    items: {},
    item_order: [],
    requests: {},
    queue: [],
    core: {
      thread_id: THREAD,
      snapshot_seq: 1,
      revision: 1,
      status: 'running',
      turns: { [TURN]: { turn_id: TURN, status: 'running', items: [USER_ITEM] } },
      items: {
        [USER_ITEM]: {
          item_id: USER_ITEM,
          turn_id: TURN,
          kind: 'item',
          status: 'completed',
          seq: 1,
          type: 'userMessage',
          payload: { type: 'userMessage', content: [{ type: 'text', text: '开始吧' }] },
        },
      },
      item_order: [USER_ITEM],
      requests: {},
      artifacts: {},
    },
  }
}

function streamDelta(eventId: string, itemId: string, delta: string): CoreAppEvent {
  return {
    event_id: eventId,
    thread_id: THREAD,
    seq: 0,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:00Z',
    transient: true,
    item_id: itemId,
    turn_id: TURN,
    payload: {
      event_id: eventId,
      thread_id: THREAD,
      item_id: itemId,
      turn_id: TURN,
      kind: 'message',
      status: 'running',
      payload: { type: 'agentMessage', delta },
    },
  }
}

function pausedStatus(seq: number): CoreAppEvent {
  return {
    event_id: 'pause-1',
    thread_id: THREAD,
    seq,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:01Z',
    item_id: `${TURN}:exec:paused`,
    turn_id: TURN,
    payload: {
      event_id: 'pause-1',
      thread_id: THREAD,
      item_id: `${TURN}:exec:paused`,
      turn_id: TURN,
      kind: 'status',
      status: 'paused',
      payload: { type: 'turn', status: 'paused', raw_end_reason: 'user_pause' },
    },
  }
}

function resumedStart(seq: number): CoreAppEvent {
  return {
    event_id: 'resume-1',
    thread_id: THREAD,
    seq,
    method: 'turn/started',
    created_at: '2026-07-15T00:00:02Z',
    turn_id: TURN,
    payload: { status: 'running', resumed: true, run_id: RUN_B },
  }
}

function persistedMessage(seq: number, itemId: string, content: string): CoreAppEvent {
  return {
    event_id: 'final-1',
    thread_id: THREAD,
    seq,
    method: 'core/runItem',
    created_at: '2026-07-15T00:00:03Z',
    item_id: itemId,
    turn_id: TURN,
    payload: {
      event_id: 'final-1',
      thread_id: THREAD,
      item_id: itemId,
      turn_id: TURN,
      kind: 'message',
      status: 'completed',
      payload: { type: 'agentMessage', content },
    },
  }
}

/**
 * 一段回复由若干模型正文分片组成（selectChatMessages 的 parts 仍是快照条目）。
 * 平铺的 answer 字段只是最后一片的副本，界面上不会重复渲染，所以只统计分片。
 */
function modelTexts(snapshot: CoreAppSnapshot): string[] {
  return selectChatMessages(snapshot)
    .filter(message => message.role === 'assistant')
    .flatMap(message => message.parts
      .filter(part => String(part.type || '') === 'agentMessage')
      .map(part => String(part.content || '')))
    .filter(Boolean)
}

describe('pause then resume', () => {
  it('drops the half-written answer of the paused run so the reply is not shown twice', () => {
    let snapshot = runningSnapshot()
    // 暂停前已经流出了一段正文（瞬时事件，没有落库）。
    snapshot = applyCoreAppEvent(snapshot, streamDelta('live-a-1', PART_A, STALE_TEXT))
    expect(snapshot.core?.items?.[PART_A]?.content).toBe(STALE_TEXT)

    snapshot = applyCoreAppEvent(snapshot, pausedStatus(10))
    snapshot = applyCoreAppEvent(snapshot, resumedStart(11))
    // 继续后模型重新生成这一步：先直播，再落最终正文。
    snapshot = applyCoreAppEvent(snapshot, streamDelta('live-b-1', PART_B, STALE_TEXT))
    snapshot = applyCoreAppEvent(snapshot, persistedMessage(12, PART_B, `${STALE_TEXT}然后给出方案。`))

    const parts = modelTexts(snapshot)
    const occurrences = parts.filter(text => text.includes(STALE_TEXT)).length
    expect(occurrences).toBe(1)
    expect(parts.join('')).not.toContain(`${STALE_TEXT}${STALE_TEXT}`)

    // 用户实际看到的投影：同一段话只出现一次。
    const rendered = selectCoreWorkbenchMessages(snapshot)
      .filter(message => message.role === 'assistant')
      .flatMap(message => (message.parts || [])
        .filter(part => part.partType === 'model_text')
        .map(part => String(part.content || '')))
      .join('\n')
    expect(rendered.split(STALE_TEXT).length - 1).toBe(1)
  })

  it('does not leave the abandoned half-answer visible while the turn is parked', () => {
    let snapshot = runningSnapshot()
    snapshot = applyCoreAppEvent(snapshot, streamDelta('live-a-1', PART_A, STALE_TEXT))
    snapshot = applyCoreAppEvent(snapshot, pausedStatus(10))

    expect(snapshot.core?.items?.[PART_A]).toBeUndefined()
    expect(modelTexts(snapshot)).toEqual([])
  })

  it('keeps the committed parts of the paused turn', () => {
    const toolItem = `${TURN}:call-1:tool`
    let snapshot = runningSnapshot()
    snapshot = applyCoreAppEvent(snapshot, {
      event_id: 'tool-1',
      thread_id: THREAD,
      seq: 5,
      method: 'core/runItem',
      created_at: '2026-07-15T00:00:00Z',
      item_id: toolItem,
      turn_id: TURN,
      payload: {
        event_id: 'tool-1', thread_id: THREAD, item_id: toolItem, turn_id: TURN,
        kind: 'tool_call', status: 'completed',
        payload: { type: 'dynamicToolCall', tool_name: 'read_file', tool_result: 'done' },
      },
    })
    snapshot = applyCoreAppEvent(snapshot, streamDelta('live-a-1', PART_A, STALE_TEXT))
    snapshot = applyCoreAppEvent(snapshot, pausedStatus(10))

    expect(snapshot.core?.items?.[toolItem]).toBeDefined()
    expect(snapshot.core?.items?.[PART_A]).toBeUndefined()
  })
})
