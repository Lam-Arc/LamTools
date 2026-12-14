/** Fixed diagnostic vocabulary, never input/SDP/addresses/credentials or image bytes. */
const maxMs = 86_400_000
const phases = new Set([
  'request-start','request-response','request-failed','native-open-start','native-open-return','native-open-failed',
  'native-first-submit','native-ended','stop-wait-start','stop-wait-replied','stop-wait-deadline','stop-wait-failed',
  'replacement-rejected-context','replacement-rejected-native-close','replacement-rejected-receipt',
  'first-frame-timeout','state-rpc-failed','state-rpc-recovered','android-link','android-signer','android-enroll',
  'android-trust','android-bind','android-signal-tunnel','android-view-owner','android-open','viewport-deferred','viewer-closed',
  'native-java-trust-preparing','native-java-certificate-ready','native-java-device-trust-ready',
  'native-java-wss-dial','native-java-wss-verified','native-java-join-submitted',
  'native-java-sdk-connected','native-java-host-ready-requested','native-java-first-video-traffic-sample',
  'native-java-first-decoder-sample','native-java-surface-submit-returned','native-java-session-ended',
  'native-java-owner-closed','native-java-timeout','native-java-sdk-create-failed',
  'native-java-wss-prepare-failed','native-java-setup-failed','native-java-admission-failed',
  'native-java-connect-failed','native-java-wss-tls-failed','native-java-wss-login-failed',
  'native-java-password-rejected','native-java-remote-unresponsive','native-java-peer-disconnected',
  'native-java-peer-failed','native-java-remote-closed','native-java-peer-not-found',
  'native-java-peer-unavailable','native-java-peer-ended','native-java-identity-write-failed',
  'native-java-host-key-changed','native-java-surface-attach-failed','native-java-sdk-connecting',
  'native-java-ice-gathering','native-java-wss-closed','native-java-wss-reconnecting',
  'native-java-wss-server-closed','native-java-input-admitted','native-java-input-revoked',
])
const mediaFields = {
  fps: [0,1000], width: [1,32768], height: [1,32768], videoBps: [0,Number.MAX_SAFE_INTEGER],
  totalBps: [0,Number.MAX_SAFE_INTEGER], lossPpm: [0,1_000_000], rttMs: [0,maxMs], frameMs: [0,maxMs],
  reportRttMs: [0,maxMs], videoTxBps:[0,Number.MAX_SAFE_INTEGER], audioRxBps:[0,Number.MAX_SAFE_INTEGER],
  audioTxBps:[0,Number.MAX_SAFE_INTEGER], dataRxBps:[0,Number.MAX_SAFE_INTEGER], dataTxBps:[0,Number.MAX_SAFE_INTEGER],
  totalTxBps:[0,Number.MAX_SAFE_INTEGER], audioLossPpm:[0,1_000_000], dataLossPpm:[0,1_000_000], totalLossPpm:[0,1_000_000],
} as const
type MediaRow = { kind: 'media'; ms: number; route: 'unknown'|'direct'|'relay'|'mixed'; srtp: boolean|null; sampleKind?:'sdk-report'|'periodic' } & Record<keyof typeof mediaFields, number|null>
export type OriginalDiagnosticRow = { kind:'phase'; ms:number; stage:string } | MediaRow | { kind:'gap'; ms:number; count:number }
type Dict = Record<string, unknown>
function obj(x: unknown): Dict { return x !== null && typeof x === 'object' ? x as Dict : {} }
function natural(x: unknown, min: number, max: number): x is number { return typeof x === 'number' && Number.isSafeInteger(x) && x >= min && x <= max }
export function selectDiagnosticRow(raw: unknown): OriginalDiagnosticRow | undefined {
  const { kind,ms } = obj(raw)
  if (!natural(ms,0,maxMs)) return
  const x = obj(raw)
  if (kind === 'phase' && typeof x.stage === 'string' && phases.has(x.stage)) return { kind, ms, stage:x.stage }
  if (kind === 'gap' && natural(x.count,1,2147483647)) return { kind, ms, count:x.count }
  if (kind !== 'media') return
  const route = x.route === 'direct' || x.route === 'relay' || x.route === 'mixed' ? x.route : 'unknown'
  const row = { kind, ms, route, srtp:typeof x.srtp === 'boolean' ? x.srtp : null } as MediaRow
  if (x.sampleKind==='sdk-report' || x.sampleKind==='periodic') row.sampleKind=x.sampleKind
  for (const k of Object.keys(mediaFields) as (keyof typeof mediaFields)[]) {
    const n = x[k], [lo,hi] = mediaFields[k]
    row[k] = typeof n === 'number' && Number.isFinite(n) && n >= lo && n <= hi &&
      (k.endsWith('Ms') || Number.isSafeInteger(n)) ? n : null
  }
  return row
}

type TaggedRow = OriginalDiagnosticRow & { leaseTag: string }
export type OriginalDiagnosticBody = {crossDeskDiagnostics:{version:1; stream:string; firstSeq:number; rows:TaggedRow[]}}
export function diagnosticLeaseTag(value:unknown):string|undefined {
  return typeof value==='string' && value.length===24 && /^[0-9a-f]{24}$/.test(value) ? value : undefined
}
export type OriginalDiagnosticSender = (payload:OriginalDiagnosticBody)=>Promise<unknown>
type Grant = { owner:object; send:OriginalDiagnosticSender; expiresAt?:number }
const diagnosticTailMs = 120_000
/** The peer explicitly refused this session. Preserve its queue for a new grant. */
export const diagnosticSenderRefused = Symbol('diagnostic-sender-refused')
function streamId() { return Array.from(crypto.getRandomValues(new Uint8Array(12)), n => n.toString(16).padStart(2,'0')).join('') }

/** One bounded queue per paired peer in the same UI runtime. Active exact-session
 * sender is replaced on recovery, never borrowed from a different scope. No general log ingestion. */
export class OriginalDiagnosticBook {
  private readonly stream = streamId()
  private seq = 1
  private rows: TaggedRow[] = []
  private retryBatch?: TaggedRow[]
  private readonly omitted = new Map<string,{count:number;ms:number}>()
  private overflowMarkerLimitReported = false
  private grant?: Grant
  private busy?: { done:Promise<boolean> }
  private timer?: ReturnType<typeof setTimeout>
  private expiry?: ReturnType<typeof setTimeout>
  constructor(private readonly capacity = 8192) {}
  get pending() { return this.rows.length + this.omitted.size }
  private promoteGaps() {
    for (const [leaseTag, gap] of this.omitted) {
      while (gap.count && this.rows.length < this.capacity) {
        const count = Math.min(2147483647, gap.count)
        this.rows.push({kind:'gap', ms:gap.ms, count, leaseTag})
        gap.count -= count
      }
      if (gap.count) return
      this.omitted.delete(leaseTag)
    }
  }
  note(raw:unknown, leaseTag:unknown) {
    const checkedTag = diagnosticLeaseTag(leaseTag)
    const row = selectDiagnosticRow(raw)
    if (!checkedTag || !row) return
    this.promoteGaps()
    if (this.rows.length < this.capacity) this.rows.push({...row, leaseTag:checkedTag})
    else {
      const prior = this.omitted.get(checkedTag)
      const count = row.kind==='gap' ? row.count : 1
      if (prior) { prior.count += count; prior.ms=row.ms }
      else if (this.omitted.size < this.capacity) this.omitted.set(checkedTag,{count, ms:row.ms})
      else if (!this.overflowMarkerLimitReported) {
        // Extreme churn exceeded both bounded queues. Never claim another lease
        // lost these rows, and do not print its tag, payload or identifiers.
        this.overflowMarkerLimitReported = true
        console.warn('Sunday remote diagnostic overflow could not be attributed')
      }
    }
    this.schedule(200)
  }
  /** An exact /request must negotiate both fields again for every new lease. */
  bind(owner:object, version:unknown, leaseTag:unknown, send:OriginalDiagnosticSender) {
    this.clearTimers()
    this.grant = version === 1 && diagnosticLeaseTag(leaseTag) ? {owner,send} : undefined
    this.schedule(0)
  }
  /** Retain only the authorized diagnostics path. The UI and input lease end now. */
  detach(owner:object, send?:OriginalDiagnosticSender) {
    if (this.grant?.owner !== owner || this.grant.expiresAt !== undefined) return
    this.clearTimers()
    const detached:Grant={owner, send:send ?? this.grant.send, expiresAt:Date.now()+diagnosticTailMs}
    this.grant=detached
    this.expiry=setTimeout(()=>{ if (this.grant===detached) this.unbind(owner) }, diagnosticTailMs)
    this.schedule(0)
  }
  unbind(owner:object) {
    if (this.grant?.owner !== owner) return
    this.grant=undefined
    this.clearTimers()
  }
  private clearTimers() {
    clearTimeout(this.timer); this.timer=undefined
    clearTimeout(this.expiry); this.expiry=undefined
  }
  private schedule(ms:number) {
    const grant=this.grant
    if (!grant || this.timer !== undefined || !this.pending || this.busy) return
    if (grant.expiresAt !== undefined) {
      const left=grant.expiresAt-Date.now()
      if (left<=0) { this.unbind(grant.owner); return }
      if (left<=ms) return
    }
    this.timer=setTimeout(()=>{this.timer=undefined; if(this.grant===grant) void this.flush(grant.owner)},ms)
  }
  async flush(owner:object):Promise<boolean> {
    const g=this.grant
    if (!g || g.owner!==owner || (g.expiresAt !== undefined && Date.now()>=g.expiresAt)) return false
    // One in-flight batch even while the sender lease is being replaced.
    if (this.busy) return this.busy.done
    if (!this.pending) return true
    clearTimeout(this.timer); this.timer=undefined
    this.promoteGaps()
    const batch=this.retryBatch ??= this.rows.slice(0,32), first=this.seq
    const item={done:Promise.resolve(false)}
    this.busy=item
    item.done = Promise.resolve().then(async()=>{
      if (this.grant!==g || (g.expiresAt !== undefined && Date.now()>=g.expiresAt)) return false
      const reply = await g.send({crossDeskDiagnostics:{version:1,stream:this.stream,firstSeq:first,rows:batch}})
      if (reply===diagnosticSenderRefused) {
        if (this.grant===g) this.unbind(owner)
        return false
      }
      const result = obj(reply)
      // The old sender was authenticated when it dispatched this exact immutable
      // batch. A valid late ACK still commits its head after detach/rebind.
      if (this.retryBatch!==batch || this.seq!==first || result.crossDeskDiagnosticsVersion!==1 ||
          result.ackedThrough!==first+batch.length-1) return false
      this.rows.splice(0,batch.length); this.retryBatch=undefined; this.seq+=batch.length; this.promoteGaps(); return true
    }).catch(()=>false)
    const ok=await item.done
    if (this.busy===item) this.busy=undefined
    this.schedule(ok || this.grant!==g ? 0 : 1500)
    return ok
  }
  async drain(owner:object) {
    while (this.pending && this.grant?.owner===owner) if (!await this.flush(owner)) return false
    return !this.pending
  }
}
const books = new WeakMap<object,Map<string,OriginalDiagnosticBook>>()
export function diagnosticBook(context:object, peer:string) {
  let peers=books.get(context)
  if (!peers) { peers=new Map(); books.set(context,peers) }
  let book=peers.get(peer)
  if (!book) { book=new OriginalDiagnosticBook(); peers.set(peer,book) }
  return book
}
export async function withinDiagnosticGrace(work:Promise<unknown>, ms=250):Promise<void> {
  let timer:ReturnType<typeof setTimeout>|undefined
  try { await Promise.race([work.catch(()=>{}),new Promise<void>(r=>{timer=setTimeout(r,ms)})]) }
  finally { clearTimeout(timer) }
}

/** Incoming native push and close-tail rows may overlap, or a later push may arrive first.
 * Do not advance over holes until fenced by the actual close reply or a hard backlog limit. */
export class NativeDiagnosticCollector {
  private next=1
  private pending=new Map<number,OriginalDiagnosticRow|undefined>()
  private lastMs=0
  constructor(private readonly sink:(row:OriginalDiagnosticRow)=>void) {}
  receive(raw:unknown, handle:number) {
    const x=obj(raw)
    if (!natural(handle,1,Number.MAX_SAFE_INTEGER) || x.handle!==handle || x.kind!=='original-diagnostics' ||
        !Array.isArray(x.rows) || !x.rows.length || x.rows.length>64 ||
        !natural(x.firstNativeSeq,1,Number.MAX_SAFE_INTEGER-x.rows.length)) return
    for(let i=0;i<x.rows.length;i++) {
      const seq=x.firstNativeSeq+i
      if(seq>=this.next && !this.pending.has(seq)) this.pending.set(seq,selectDiagnosticRow(x.rows[i]))
    }
    this.flush(false)
    if(this.pending.size>512) this.flush(true)
  }
  finish() { this.flush(true) }
  private flush(seal:boolean) {
    while(this.pending.size) {
      if(!this.pending.has(this.next)) {
        if(!seal) break
        const first=Math.min(...this.pending.keys())
        this.sink({kind:'gap',ms:this.lastMs,count:Math.min(2147483647,first-this.next)})
        this.next=first
      }
      const row=this.pending.get(this.next)
      if(row){ this.lastMs=row.ms; this.sink(row) }
      else this.sink({kind:'gap',ms:this.lastMs,count:1})
      this.pending.delete(this.next++)
    }
  }
}