import { invoke } from '@tauri-apps/api/core'
import { isUsable, explainStatus } from '@/app/remoteReconnect.ts'
import { remoteAttemptId } from '@/core-app/androidRemoteFlow'

/**
 * The one remembered pairing on this device.
 *
 * user:“自动发现与重连，网络切换后尽可能恢复连接及会话状态”+(票据记住一次，之后开机
 * 自动重连；连不上就老实回到本机 Core，不把界面卡在一个死掉的通道上)。
 */
const TICKET_KEY = 'sunday.p2p.ticket'

/**
 * 重连用的地址票（`sunday1:`）。
 *
 * user:“已授权设备后续能自动重连，不要求每次重新扫”+(配对票 `sunday2:` 只有 5 分钟
 * 有效期，拿它当长期凭据必然过期；配对成功后要把地址票单独记下来，自动重连只认它)。
 */
const RESUME_KEY = 'sunday.p2p.resume'

export function readTicket(): string {
  try {
    return localStorage.getItem(TICKET_KEY) || ''
  } catch {
    return ''
  }
}

export function readResumeTicket(): string {
  try {
    return localStorage.getItem(RESUME_KEY) || ''
  } catch {
    return ''
  }
}

export function saveResumeTicket(ticket: string): void {
  try {
    if (ticket) localStorage.setItem(RESUME_KEY, ticket)
    else localStorage.removeItem(RESUME_KEY)
  } catch {
    // 存储不可用只影响下次自动重连，这一次仍然能连。
  }
}

export function saveTicket(ticket: string): void {
  try {
    if (ticket) localStorage.setItem(TICKET_KEY, ticket)
    else localStorage.removeItem(TICKET_KEY)
  } catch {
    // Storage unavailable: this session still works, only the auto-reconnect is lost.
  }
}

interface Status {
  connected?: boolean
  /** 正在拨号：宿主的 inner 锁被这次拨号占着，此时还没有可用隧道。 */
  connecting?: boolean
  peer?: string | null
  /**
   * user:“只有业务真正可用才显示「已连接电脑」”+(宿主给的分层结论：
   * connected / connecting / degraded / waiting / offline，配一句原因)。
   */
  view?: string
  reason?: string
  layers?: {
    transport?: boolean
    device?: string
    core?: string
    session?: string
  }
}

export async function remoteStatus(onFailure?: (error: unknown) => void): Promise<Status | null> {
  try {
    return (await invoke('p2p_status')) as Status
  } catch (error) {
    onFailure?.(error)
    return null
  }
}

/**
 * Makes sure the tunnel is up, re-dialing the remembered ticket when it is not.
 *
 * Returns the peer id when connected. The host keeps the connection for the whole process,
 * so a reconnect here also restores what the interface was doing: the same Core, the same
 * threads, the same events.
 */
/**
 * 同一时刻只允许一次拨号。
 *
 * user:“点了切换电脑，它重启一遍核心之后进去还在手机”“第一次连上后面就连不上”+
 * (启动、后台重连循环、单条请求失败后的补救都会调到这里；每调一次 `p2p_connect` 都会
 *  先关掉上一条连接，于是 A 刚连上就被 B 顶掉，日志里全是 PEER / PEER-CLOSED)。
 *  这里让并发调用共享同一次拨号的结果。
 */
/** Link-only result, not desktop permission. Only the exact native recovery invoke may
 * provide the positive epoch. The ordinary workbench transport still asks for a peer. */
type DialProof = Readonly<{ peer: string; linkEpoch?: number }>
type DialFlight = {
  owner?: DesktopDialOwner
  previous?: number
  issued: boolean
  attemptId?: string
  promise: Promise<DialProof | null>
}
type DesktopDialOwner = {
  peer: string
  resumeTicket: string
  controller: AbortController
}
export interface DesktopLinkReservation {
  current(): boolean
  resume(previousLinkEpoch: number, signal: AbortSignal): Promise<number | null>
  release(): void
}

let inflightDial: DialFlight | undefined
let desktopDialOwner: DesktopDialOwner | undefined
let manualDeviceMutation = false
export function isRuntimeDeviceChanging(): boolean { return manualDeviceMutation }

function visible(): boolean {
  return typeof document === 'undefined' || !document.hidden
}
function exactEpoch(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0
}
function ownsDesktopDial(owner: DesktopDialOwner): boolean {
  return desktopDialOwner === owner && !owner.controller.signal.aborted && visible() &&
    readResumeTicket() === owner.resumeTicket
}

function observeUntilAbort<T>(task: Promise<T>, ...signals: AbortSignal[]): Promise<T | null> {
  return new Promise(resolve => {
    let done = false
    const finish = (result: T | null) => {
      if (done) return
      done = true
      for (const signal of signals) signal.removeEventListener('abort', abort)
      resolve(result)
    }
    const abort = () => finish(null)
    if (signals.some(signal => signal.aborted)) return abort()
    for (const signal of signals) signal.addEventListener('abort', abort, { once: true })
    void task.then(finish, () => finish(null))
  })
}

function singleDial(run: (flight: DialFlight) => Promise<DialProof | null>, owner?: DesktopDialOwner,
  previous?: number): DialFlight {
  const flight: DialFlight = { owner, previous, issued: false, promise: Promise.resolve(null) }
  inflightDial = flight
  flight.promise = Promise.resolve().then(() => run(flight)).finally(() => {
    if (inflightDial === flight) inflightDial = undefined
  })
  return flight
}

/** One Android view holds the SAME process-wide dial slot as startup/chat. Reserve
 * before mounting or waiting for IPC; an already-issued ambient native dial cannot
 * be renamed after the fact or competed with. No native call occurs here. */
export function desktopReservationBlockReason(peer: string): string | undefined {
  if (!peer) return 'selected_device_missing'
  if (!visible()) return 'application_backgrounded'
  if (manualDeviceMutation) return 'device_switch_in_progress'
  if (desktopDialOwner) return 'desktop_reservation_already_owned'
  if (inflightDial?.issued) return 'background_native_dial_in_progress'
}
export function reserveDesktopRemote(peer: string): DesktopLinkReservation | undefined {
  if (desktopReservationBlockReason(peer)) return undefined
  const owner: DesktopDialOwner = { peer, resumeTicket: readResumeTicket(), controller: new AbortController() }
  desktopDialOwner = owner
  return {
    current: () => ownsDesktopDial(owner),
    async resume(previousLinkEpoch, signal) {
      const current = () => ownsDesktopDial(owner) && !signal.aborted &&
        readResumeTicket() === owner.resumeTicket
      if (!exactEpoch(previousLinkEpoch) || !current() || !owner.resumeTicket.startsWith('sunday1:')) return null
      let flight = inflightDial
      if (flight && !flight.owner && !flight.issued) {
        // Retire an unissued status/read operation, not a dial. Its identity
        // check after every await prevents it from later entering native.
        inflightDial = undefined
        flight = undefined
      }
      if (flight && (flight.owner !== owner || flight.previous !== previousLinkEpoch)) return null
      flight ??= singleDial(async record => {
        if (!current()) return null
        record.issued = true
        const connectAttempt = remoteAttemptId()
        let canceled = false
        const abort = () => {
          if (canceled) return
          canceled = true
          void invoke('p2p_cancel_connect_attempt', { connectAttempt }).catch(() => {})
        }
        const localOwner = owner.controller.signal
        signal.addEventListener('abort', abort, { once: true })
        localOwner.addEventListener('abort', abort, { once: true })
        try {
          const result = invoke<{ peer?: unknown; linkEpoch?: unknown; resume?: unknown }>('p2p_connect', {
            ticket: owner.resumeTicket,
            name: 'Phone',
            timeoutMs: 20_000,
            expectedPeer: owner.peer,
            expectedPreviousLinkEpoch: previousLinkEpoch,
            connectAttempt,
          })
          const attempt = await observeUntilAbort(result, signal, localOwner)
          if (!current() || attempt?.peer !== owner.peer || !exactEpoch(attempt.linkEpoch) ||
              attempt.linkEpoch <= previousLinkEpoch) return null
          // A returned resume ticket is allowed to refresh only this exact durable
          // peer. Existing native authorization and normal ticket authority remain.
          if (typeof attempt.resume === 'string' && attempt.resume.startsWith('sunday1:') &&
              ticketDeviceId(attempt.resume) === owner.peer) {
            saveResumeTicket(attempt.resume)
            // Preserve the snapshot guard. If storage rejected the save, the
            // old saved value remains the one this view originally selected.
            if (readResumeTicket() === attempt.resume) owner.resumeTicket = attempt.resume
          }
          return { peer: owner.peer, linkEpoch: attempt.linkEpoch }
        } catch { return null }
        finally {
          signal.removeEventListener('abort', abort)
          localOwner.removeEventListener('abort', abort)
        }
      }, owner, previousLinkEpoch)
      const answer = await observeUntilAbort(flight.promise, signal, owner.controller.signal)
      return current() && answer?.peer === owner.peer && exactEpoch(answer.linkEpoch) ? answer.linkEpoch : null
    },
    release() {
      owner.controller.abort()
      if (desktopDialOwner === owner) desktopDialOwner = undefined
      // The owner's native cancellation has already been issued by the abort
      // listener. Free only its UI slot; Rust serializes real link publication.
      if (inflightDial?.owner === owner) inflightDial = undefined
    },
  }
}

export function ensureRemote(budgetMs = 5000, pinnedPeer?: string, signal?: AbortSignal): Promise<string | null> {
  if (manualDeviceMutation) return Promise.resolve(null)
  const reserved = desktopDialOwner
  const flight = inflightDial
  if (reserved) {
    if (!ownsDesktopDial(reserved) || signal?.aborted || (pinnedPeer && pinnedPeer !== reserved.peer)) return Promise.resolve(null)
    if (flight?.owner === reserved) return flight.promise.then(result =>
      ownsDesktopDial(reserved) && !signal?.aborted && result?.peer === reserved.peer ? result.peer : null)
    // Workbench observers can check an already-live tunnel, but do not start
    // ambient recovery while the viewer owns its fixed-peer slot.
    return remoteStatus().then(status =>
      ownsDesktopDial(reserved) && !signal?.aborted && status?.peer === reserved.peer &&
        status.connected === true && status.connecting !== true && status.reason !== 'device_rejected'
        ? reserved.peer : null)
  }
  if (flight?.owner) return Promise.resolve(null)
  const ordinary = flight ?? singleDial(f => dialRemote(f, budgetMs, pinnedPeer, signal))
  return ordinary.promise.then(result => !manualDeviceMutation && !desktopDialOwner && !signal?.aborted &&
    (!pinnedPeer || result?.peer === pinnedPeer) ? result?.peer ?? null : null)
}

async function dialRemote(flight: DialFlight, budgetMs: number, pinnedPeer?: string, signal?: AbortSignal): Promise<DialProof | null> {
  const allowed = () => inflightDial === flight && !manualDeviceMutation && !desktopDialOwner && !signal?.aborted
  if (!allowed()) return null
  const status = await remoteStatus()
  if (!allowed() || (pinnedPeer && (status?.reason === 'device_rejected' ||
      (status?.peer && status.peer !== pinnedPeer) || !visible()))) return null
  const selected = ticketDeviceId(readResumeTicket() || readTicket())
  if (status?.connected && !status.connecting) return status.peer && status.peer === (pinnedPeer || selected) ? { peer: status.peer } : null
  if (status?.connecting) {
    const peer = await waitForTunnel(budgetMs, pinnedPeer || selected || undefined, signal, allowed)
    return allowed() && peer !== null ? { peer } : null
  }
  const resume = readResumeTicket()
  const ticket = pinnedPeer ? (resume.startsWith('sunday1:') ? resume : '') : (resume || readTicket())
  if (!ticket || !allowed()) return null
  try {
    const expectedPeer = pinnedPeer || (ticket.startsWith('sunday1:') ? ticketDeviceId(ticket) : '')
    flight.attemptId = remoteAttemptId()
    const args: Record<string, unknown> = { ticket, name: 'Phone', timeoutMs: budgetMs, connectAttempt: flight.attemptId, ...(expectedPeer ? { expectedPeer } : {}) }
    flight.issued = true
    const result = await invoke<{ peer?: string; resume?: string }>('p2p_connect', args)
    if (!allowed() || (pinnedPeer && (result?.peer !== pinnedPeer || !visible() || readResumeTicket() !== ticket))) return null
    if (typeof result?.resume === 'string' && result.resume && (!expectedPeer || ticketDeviceId(result.resume) === expectedPeer)) saveResumeTicket(result.resume)
    return { peer: result?.peer ?? '' }
  } catch {
    return null
  }
}

/** Wait only for the existing ordinary dial. The reserved viewer uses its own
 * positively matched native invoke above, never this cached status. */
async function waitForTunnel(budgetMs: number, pinnedPeer?: string, signal?: AbortSignal,
  allowed: () => boolean = () => true): Promise<string | null> {
  const deadline = Date.now() + Math.max(0, budgetMs)
  while (Date.now() < deadline && !signal?.aborted && allowed()) {
    await new Promise((resolve) => setTimeout(resolve, 250))
    if (!allowed()) return null
    const status = await remoteStatus()
    if (!allowed() || (pinnedPeer && (status?.reason === 'device_rejected' || signal?.aborted ||
        !visible() || (status?.peer && status.peer !== pinnedPeer)))) return null
    if (status?.connected && !status.connecting) return status.peer ?? ''
    if (!status?.connecting) return null
  }
  return null
}

/** 配对过的电脑。
 *
 * user:“假如说我有多个设备，我该怎么切换呢？我怎么从控制电脑切回手机？”+(所以记住的不再
 * 只是一张票据，而是一份设备清单：本机永远是第一项，每配一台电脑就多一项，切换就是选一项)。
 */
export interface PairedDevice {
  id: string
  name: string
  ticket: string
}

const DEVICES_KEY = 'sunday.p2p.devices'

/** 票据里带着对端端点 id，用它当设备标识，同一台电脑重复扫码只留一条。 */
export function ticketDeviceId(ticket: string): string {
  try {
    const body = ticket.trim().replace(/^sunday1:/, '')
    const padded = body.replace(/-/g, '+').replace(/_/g, '/')
      + '='.repeat((4 - (body.length % 4)) % 4)
    const parsed = JSON.parse(atob(padded)) as { id?: unknown }
    return typeof parsed.id === 'string' ? parsed.id : ''
  } catch {
    return ''
  }
}

export function readDevices(): PairedDevice[] {
  try {
    const raw = localStorage.getItem(DEVICES_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is PairedDevice => (
      Boolean(item)
      && typeof (item as PairedDevice).id === 'string'
      && typeof (item as PairedDevice).ticket === 'string'
    ))
  } catch {
    return []
  }
}

function writeDevices(devices: PairedDevice[]): void {
  try {
    localStorage.setItem(DEVICES_KEY, JSON.stringify(devices))
    // user:“整个 Sunday 的配对体系是统一的”+(设备配对完成后同步已打开的远控页)。
    window.dispatchEvent(new Event('sunday:paired-devices-changed'))
  } catch {
    // Storage unavailable: the list is a convenience, not the source of truth.
  }
}

/** 记下一台电脑；同一台只留一条，名字随最近一次为准。 */
export function rememberDevice(ticket: string, name: string): void {
  const id = ticketDeviceId(ticket)
  if (!id) return
  const previous = readDevices().find(device => device.id === id)
  const rest = readDevices().filter((device) => device.id !== id)
  writeDevices([{ id, name: name || previous?.name || '电脑', ticket }, ...rest])
}

export function forgetDevice(id: string): void {
  writeDevices(readDevices().filter((device) => device.id !== id))
  if (ticketDeviceId(readTicket()) === id) saveTicket('')
  if (ticketDeviceId(readResumeTicket()) === id) saveResumeTicket('')
}

/** 切换当前使用的设备；空表示切回本机。 */
export function activateDevice(id: string | null): void {
  if (!id || id === 'local') {
    saveTicket('')
    saveResumeTicket('')
    return
  }
  const device = readDevices().find((item) => item.id === id)
  if (device) {
    saveTicket(device.ticket)
    // user:“已授权设备后续能自动重连，不要求每次重新扫”+(设备清单里存的是 sunday1 地址票；
    // 切设备时两份都要换，否则 `ensureRemote` 会先读到上一台的 resume 票，连回错误的电脑)。
    saveResumeTicket(device.ticket)
  }
}

/**
 * 连接成功后决定“以后用哪张票”。
 *
 * user:“配对成功后建立持久设备信任，下次自动连接”+(`sunday2:` 配对票只有 5 分钟，
 * 不能当长期凭据；宿主把 `sunday1:` 地址票带回来时，当前票、重连票和设备清单都换成它。
 * 老宿主不返回 resume 时退回用户刚输入的票，至少这一次仍能用)。
 */
export function saveConnectedDevice(ticket: string, resume: string, name: string): string {
  const durable = (resume || '').trim() || (ticket || '').trim()
  if (!durable) return ''
  saveTicket(durable)
  if ((resume || '').trim()) saveResumeTicket(resume.trim())
  rememberDevice(durable, name)
  return durable
}


/**
 * 后台保持连接：默认开，只有用户明确关掉才写 '0'。
 *
 * user:“简单可靠易用”+(开关只表达一件事：手机进后台时要不要用一条低优先级通知
 * 把连接留在前台服务里；连接协议与身份都不受影响)。
 */
const KEEP_ALIVE_KEY = 'sunday.p2p.keepAlive'

export function readKeepAlivePref(): boolean {
  try {
    return localStorage.getItem(KEEP_ALIVE_KEY) !== '0'
  } catch {
    return true
  }
}

export function saveKeepAlivePref(value: boolean): void {
  try {
    localStorage.setItem(KEEP_ALIVE_KEY, value ? '1' : '0')
  } catch {
    // 存储不可用只影响下一次启动的默认值，这一次仍然生效。
  }
}


const ALIASES_KEY = 'sunday.p2p.aliases'
export type DeviceName = { id: string; name: string }
export type RuntimeDevice = DeviceName & { hostname: string; alias?: string; saved?: PairedDevice; trusted?: boolean; identity?: string }

export function readDeviceAliases(): Record<string, string> {
  try { return JSON.parse(localStorage.getItem(ALIASES_KEY) || '{}') || {} } catch { return {} }
}
export function renameDeviceAlias(id: string, alias: string): void {
  const aliases = readDeviceAliases()
  if (alias.trim()) aliases[id] = alias.trim()
  else delete aliases[id]
  localStorage.setItem(ALIASES_KEY, JSON.stringify(aliases))
  window.dispatchEvent(new Event('sunday:paired-devices-changed'))
}
export function shortDeviceId(id: string): string {
  return id.length > 12 ? id.slice(0, 6) + '…' + id.slice(-4) : id
}
export function mergeRuntimeDevices(trusted: DeviceName[], revoked: DeviceName[], saved: PairedDevice[], aliases: Record<string, string>): RuntimeDevice[] {
  const denied = new Set(revoked.map(item => item.id))
  const known = new Map<string, RuntimeDevice>()
  for (const item of trusted) if (item.id && !denied.has(item.id)) {
    const hostname = item.name || shortDeviceId(item.id)
    known.set(item.id, { id: item.id, name: aliases[item.id] || hostname, hostname, alias: aliases[item.id], trusted: true })
  }
  for (const item of saved) if (item.id && !denied.has(item.id)) {
    const previous = known.get(item.id)
    const hostname = item.name || previous?.hostname || shortDeviceId(item.id)
    known.set(item.id, { ...previous, id: item.id, name: aliases[item.id] || hostname, hostname, alias: aliases[item.id], saved: item })
  }
  const rows = [...known.values()]
  return rows.map(row => ({ ...row, identity: rows.some(item => item.id !== row.id && item.name === row.name) ? shortDeviceId(row.id) : undefined }))
}
export async function listRuntimeDevices(): Promise<RuntimeDevice[]> {
  const result = await invoke<{ devices?: DeviceName[]; revoked?: DeviceName[] }>('p2p_devices')
  return mergeRuntimeDevices(result.devices || [], result.revoked || [], readDevices(), readDeviceAliases())
}
export function runtimeDeviceName(id: string): string {
  const row = mergeRuntimeDevices([], [], readDevices(), readDeviceAliases()).find(item => item.id === id)
  return row ? row.name + (row.identity ? ' · ' + row.identity : '') : readDeviceAliases()[id] || shortDeviceId(id)
}
function beginDeviceMutation(): void {
  if (manualDeviceMutation || desktopDialOwner) throw new Error('设备正在切换或使用远程桌面，请结束当前操作后重试。')
  manualDeviceMutation = true
}
async function stopAmbientDial(): Promise<void> {
  const flight = inflightDial
  if (!flight) return
  if (!flight.issued) { inflightDial = undefined; return }
  if (flight.attemptId) await invoke('p2p_cancel_connect_attempt', { connectAttempt: flight.attemptId })
  await flight.promise
}
async function dialDevice(device: PairedDevice): Promise<void> {
  const result = await invoke<{ peer?: string; resume?: string; name?: string }>('p2p_connect', {
    ticket: device.ticket, name: 'Phone', expectedPeer: device.id, timeoutMs: 45_000, connectAttempt: remoteAttemptId(),
  })
  if (result.peer !== device.id) throw new Error('连接身份与所选设备不一致。')
  const status = await remoteStatus()
  if (status?.peer !== device.id || !isUsable(status)) throw new Error(explainStatus(status) || '电脑上的 Sunday 尚未准备好。')
  const resume = result.resume?.startsWith('sunday1:') && ticketDeviceId(result.resume) === device.id ? result.resume : device.ticket
  saveConnectedDevice(device.ticket, resume, result.name || device.name)
}
function durableDevice(id: string): PairedDevice | undefined {
  return readDevices().find(item => item.id === id && item.ticket.startsWith('sunday1:') && ticketDeviceId(item.ticket) === id)
}
async function syncDeviceService(): Promise<void> {
  try { await invoke('connection_service_set', { enabled: Boolean(readTicket()) && readKeepAlivePref() }) } catch { /* optional service */ }
}
function clearAutomaticSwitch(): void {
  try { sessionStorage.removeItem('sunday.p2p.switched') } catch { /* optional */ }
}
export async function switchRuntimeDevice(id: string): Promise<void> {
  beginDeviceMutation()
  const oldTicket = readTicket(), oldResume = readResumeTicket()
  const oldId = ticketDeviceId(oldResume || oldTicket)
  const device = id === 'local' ? undefined : durableDevice(id)
  let disconnected = false
  try {
    if (id !== 'local' && !device) throw new Error('这台设备没有可用的连接记录，请重新配对。')
    await stopAmbientDial()
    await invoke('p2p_disconnect')
    disconnected = true
    if (device) await dialDevice(device)
    else activateDevice(null)
    clearAutomaticSwitch()
    await syncDeviceService()
  } catch (cause) {
    if (disconnected) {
      saveTicket(oldTicket); saveResumeTicket(oldResume)
      try {
        await invoke('p2p_disconnect')
        const old = durableDevice(oldId)
        if (old) await dialDevice(old)
        saveTicket(oldTicket); saveResumeTicket(oldResume)
      } catch (restore) {
        throw new Error('切换失败：' + String(cause) + '；原设备暂未恢复：' + String(restore))
      }
    }
    throw new Error('切换失败：' + String(cause))
  } finally { manualDeviceMutation = false }
}
/** Returns true when the workbench must reload locally; removing another ID leaves it alone. */
export async function removeRuntimeDevice(id: string, activeId: string): Promise<boolean> {
  beginDeviceMutation()
  try {
    const selected = ticketDeviceId(readResumeTicket() || readTicket())
    const affectsSelection = id === activeId || id === selected
    if (affectsSelection) await stopAmbientDial()
    await invoke('p2p_revoke', { id })
    if (affectsSelection) await invoke('p2p_disconnect')
    forgetDevice(id)
    renameDeviceAlias(id, '')
    if (affectsSelection) {
      activateDevice(null)
      clearAutomaticSwitch()
      await syncDeviceService()
    }
    return id === activeId
  } finally { manualDeviceMutation = false }
}
