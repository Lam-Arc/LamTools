// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest'
import {
  RemoteAttemptDiagnostics, type RemoteAttemptDiagnosticBody, type RemoteAttemptPhase,
} from '../src/remote-desktop/attempt-diagnostics'

const peer = 'paired-computer-A'
const other = 'paired-computer-B'
const current = () => true
const acknowledge = async (body: RemoteAttemptDiagnosticBody) => ({
  crossDeskAttemptDiagnosticsVersion: 1,
  ackedThrough: body.crossDeskAttemptDiagnostics.rows.length,
})
function storage() {
  return {
    value: null as string | null,
    getItem(_key: string) { return this.value },
    setItem(_key: string, data: string) { this.value = data },
    removeItem(_key: string) { this.value = null },
  }
}
function failed(book: RemoteAttemptDiagnostics, device = peer) {
  const h = book.begin(device)
  book.note(h, 'device-open-start')
  book.note(h, 'device-link-timeout')
  book.finish(h)
  return h
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

it('persists before a lease or finish; only a later authenticated connection to that peer drains it', async () => {
  const disk = storage(), first = new RemoteAttemptDiagnostics(disk)
  const sender = vi.fn(acknowledge)
  const h = first.begin(peer)
  first.note(h, 'device-open-start')
  first.note(h, 'request-start')
  // Force completion of digest/write work. An in-progress attempt is not transmitted.
  expect(await first.flush(peer, sender, current)).toBe(true)
  expect(sender).not.toHaveBeenCalled()
  const beforeDeath = String(disk.value)
  expect(beforeDeath).not.toContain(peer)
  expect(JSON.parse(beforeDeath)[0].bucket).toMatch(/^[0-9a-f]{64}$/)
  const next = new RemoteAttemptDiagnostics(disk)
  expect(await next.flush(other, sender, current)).toBe(true)
  expect(await next.flush(peer, sender, () => false)).toBe(false)
  expect(disk.value).toBe(beforeDeath)
  expect(sender).not.toHaveBeenCalled()
  expect(await next.flush(peer, sender, current)).toBe(true)
  expect(sender).toHaveBeenCalledExactlyOnceWith({
    crossDeskAttemptDiagnostics: {
      version: 1, stream: expect.stringMatching(/^[a-f0-9]{24}$/), firstSeq: 1,
      rows: [
        { kind: 'phase', stage: 'device-open-start', ms: expect.any(Number) },
        { kind: 'phase', stage: 'request-start', ms: expect.any(Number) },
      ],
    },
  })
  expect(disk.value).toBeNull()
  const clean = new RemoteAttemptDiagnostics(disk)
  await clean.flush(peer, sender, current)
  expect(sender).toHaveBeenCalledTimes(1)
})

it('keeps an exact immutable batch after loss, wrong version, short, string or over ACK; serializes concurrent retries', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const h = failed(book)
  book.note(h, 'viewer-closed') // sealed means no more mutation
  const packets: string[] = []
  expect(await book.flush(peer, async body => {
    packets.push(JSON.stringify(body))
    body.crossDeskAttemptDiagnostics.rows.pop()
    throw Error('offline')
  }, current)).toBe(false)
  const persisted = disk.value
  for (const ack of [
    null, {}, { crossDeskAttemptDiagnosticsVersion: 2, ackedThrough: 2 },
    { crossDeskAttemptDiagnosticsVersion: 1, ackedThrough: 1 },
    { crossDeskAttemptDiagnosticsVersion: 1, ackedThrough: '2' },
    { crossDeskAttemptDiagnosticsVersion: 1, ackedThrough: 3 },
  ]) {
    const reopened = new RemoteAttemptDiagnostics(disk)
    expect(await reopened.flush(peer, async body => {
      packets.push(JSON.stringify(body))
      return ack
    }, current)).toBe(false)
    expect(disk.value).toBe(persisted)
  }
  const next = new RemoteAttemptDiagnostics(disk)
  const sender = vi.fn(async (body: RemoteAttemptDiagnosticBody) => {
    packets.push(JSON.stringify(body))
    return acknowledge(body)
  })
  expect(await Promise.all([next.flush(peer, sender, current), next.flush(peer, sender, current)])).toEqual([true, true])
  expect(sender).toHaveBeenCalledTimes(1)
  expect(new Set(packets).size).toBe(1)
  expect(disk.value).toBeNull()
})

it('keeps a late ACK from a displaced connection from deleting history; refresh sends to the original peer only', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const a = failed(book)
  const b = failed(book, other)
  let alive = true
  const old = vi.fn(async (body: RemoteAttemptDiagnosticBody) => {
    alive = false
    return acknowledge(body)
  })
  expect(await book.flush(peer, old, () => alive)).toBe(false)
  const next = new RemoteAttemptDiagnostics(disk)
  const sender = vi.fn(acknowledge)
  await next.flush(other, sender, current)
  await next.flush(peer, sender, current)
  expect(sender.mock.calls.map(([p]) => p.crossDeskAttemptDiagnostics.stream)).toEqual([b!.stream, a!.stream])
  expect(sender.mock.calls[1]).toEqual(old.mock.calls[0])
  expect(disk.value).toBeNull()
})

it('discards successful attempts both before and after persistence and never duplicates normal media reports', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const sender = vi.fn(acknowledge)
  const h = book.begin(peer)
  book.note(h, 'request-response')
  book.finish(h, true)
  const later = book.begin(peer)
  book.note(later, 'native-open-return')
  await book.flush(peer, sender, current)
  expect(JSON.parse(disk.value!)).toHaveLength(1)
  book.discard(later)
  book.finish(later)
  await new RemoteAttemptDiagnostics(disk).flush(peer, sender, current)
  expect(sender).not.toHaveBeenCalled()
  expect(disk.value).toBeNull()
})

it('rejects untrusted phases and removes fields not in the wire schema from local records', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const h = book.begin(peer)
  book.note(h, 'free-form text' as RemoteAttemptPhase)
  book.note(h, 'native-bridge-unavailable')
  book.finish(h)
  await book.flush(other, acknowledge, current)
  expect(disk.value).not.toContain('free-form text')
  const json = JSON.parse(disk.value!)
  json[0].rows[0].extra = 'must never leave this browser'
  json.push({ ...json[0], stream: 'a'.repeat(24), rows: [{ kind: 'phase', stage: 'untrusted', ms: 0 }] })
  disk.value = JSON.stringify(json)
  const sender = vi.fn(acknowledge)
  await new RemoteAttemptDiagnostics(disk).flush(peer, sender, current)
  expect(sender).toHaveBeenCalledTimes(1)
  expect(sender.mock.calls[0][0].crossDeskAttemptDiagnostics.rows).toEqual([
    { kind: 'phase', stage: 'native-bridge-unavailable', ms: expect.any(Number) },
  ])
  expect(JSON.stringify(sender.mock.calls)).not.toContain('must never')
})

it('bounds queued attempts, notes and retention; retains the final terminal stage during abnormal bursts', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const wall = vi.spyOn(Date, 'now').mockReturnValue(123456789)
  for (let i = 0; i < 40; i++) failed(book)
  const h = book.begin(peer)
  for (let i = 0; i < 100; i++) book.note(h, 'request-start')
  book.note(h, 'first-frame-timeout')
  book.finish(h)
  await book.flush(other, acknowledge, current)
  const saved = JSON.parse(disk.value!)
  expect(saved).toHaveLength(32)
  const storm = saved.find((e: {stream: string}) => e.stream === h!.stream)
  expect(storm.rows).toHaveLength(32)
  expect(storm.rows.at(-1).stage).toBe('first-frame-timeout')
  wall.mockReturnValue(123456789 + 3 * 86_400_000)
  const sender = vi.fn(acknowledge)
  await new RemoteAttemptDiagnostics(disk).flush(peer, sender, current)
  expect(sender).not.toHaveBeenCalled()
  expect(disk.value).toBeNull()
})

it('resumes one same-tab workbench switch on the correct peer with continuous timing before the link callback', async () => {
  const wall = vi.spyOn(Date, 'now').mockReturnValue(1_000_000)
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const h = book.begin(peer)
  book.note(h, 'device-open-start')
  const stream = await book.handoff(h)
  expect(stream).toBe(h!.stream)
  const sender = vi.fn(acknowledge)
  book.note(h, 'viewer-closed')
  book.finish(h)
  await book.flush(peer, sender, current)
  expect(sender).not.toHaveBeenCalled()

  wall.mockReturnValue(1_000_400)
  const next = new RemoteAttemptDiagnostics(disk)
  expect(await next.resume(other, stream!)).toBeUndefined()
  expect(await next.resume(peer, '0'.repeat(24))).toBeUndefined()
  const resumed = await next.resume(peer, stream!)
  expect(resumed?.stream).toBe(stream)
  expect(await next.resume(peer, stream!)).toBeUndefined()
  await next.flush(peer, sender, current)
  expect(sender).not.toHaveBeenCalled()
  next.note(resumed, 'request-start')
  next.note(resumed, 'native-open-failed')
  next.finish(resumed)
  await next.flush(peer, sender, current)
  expect(sender).toHaveBeenCalledTimes(1)
  const payload = sender.mock.calls[0][0].crossDeskAttemptDiagnostics
  expect(payload.stream).toBe(stream)
  expect(payload.rows.map(row => row.stage)).toEqual(['device-open-start', 'request-start', 'native-open-failed'])
  expect(payload.rows[1].ms).toBeGreaterThanOrEqual(400)
  expect(disk.value).toBeNull()
})

it('does not resume old, closed or previously dispatched streams when an ACK was lost', async () => {
  const wall = vi.spyOn(Date, 'now').mockReturnValue(1_000_000)
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  const failure = failed(book)
  const h = book.begin(peer)
  book.note(h, 'device-open-start')
  const stream = (await book.handoff(h))!
  const next = new RemoteAttemptDiagnostics(disk)
  expect(await next.resume(peer, failure!.stream)).toBeUndefined()
  wall.mockReturnValue(1_030_001)
  expect(await next.resume(peer, stream)).toBeUndefined()
  const delivered = vi.fn(async (body: RemoteAttemptDiagnosticBody) =>
    body.crossDeskAttemptDiagnostics.stream === stream ? null : acknowledge(body))
  expect(await next.flush(peer, delivered, current)).toBe(false)
  wall.mockReturnValue(1_020_000)
  const retry = new RemoteAttemptDiagnostics(disk)
  expect(await retry.resume(peer, stream)).toBeUndefined()
  const sender = vi.fn(acknowledge)
  expect(await retry.flush(peer, sender, current)).toBe(true)
  expect(sender.mock.calls[0][0]).toEqual(delivered.mock.calls.find(([body]) =>
    body.crossDeskAttemptDiagnostics.stream === stream)![0])
})

it('hints when offline entries exist, not during an open attempt or after an ACK; quota failure cannot fake handoff', async () => {
  const disk = storage(), book = new RemoteAttemptDiagnostics(disk)
  expect(book.hasQueued()).toBe(false)
  const h = book.begin(peer)
  book.note(h, 'device-open-start')
  await book.flush(peer, acknowledge, current)
  expect(book.hasQueued()).toBe(false)
  disk.setItem = () => { throw Error('quota') }
  expect(await book.handoff(h)).toBeUndefined()
  book.note(h, 'device-link-unavailable')
  book.finish(h)
  expect(book.hasQueued()).toBe(true)
  expect(await book.flush(peer, acknowledge, () => false)).toBe(false)
  expect(book.hasQueued()).toBe(true)
  expect(await book.flush(peer, acknowledge, current)).toBe(true)
  expect(book.hasQueued()).toBe(false)
})

it('isolates storage and crypto errors from the remote-control flow and never falls back to plaintext device IDs', async () => {
  const disk = storage()
  disk.setItem = () => { throw Error('quota') }
  const book = new RemoteAttemptDiagnostics(disk)
  const sender = vi.fn(acknowledge)
  failed(book)
  expect(await book.flush(peer, sender, current)).toBe(true)
  expect(sender).toHaveBeenCalledTimes(1)
  expect(disk.value).toBeNull()
  vi.stubGlobal('crypto', undefined)
  expect(failed(book)).toBeUndefined()
  expect(await book.flush(peer, sender, current)).toBe(false)
  expect(sender).toHaveBeenCalledTimes(1)
})
