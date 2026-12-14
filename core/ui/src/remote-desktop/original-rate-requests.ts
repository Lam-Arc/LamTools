/** Private per-view acknowledgement tracker. An IPC enqueue is never a host acceptance. */
export class OriginalRateRequests {
  private serial = 0
  private inFlight?: { ticket: number; fps: number; finish: (accepted: boolean) => void }
  constructor(private readonly uncertain: () => void, private readonly waitMs = 4500) {}
  set(fps: number, send: (ticket: number) => Promise<boolean>): Promise<boolean> {
    if ((fps !== 30 && fps !== 60) || this.inFlight || this.serial >= 0x7fffffff) return Promise.resolve(false)
    const ticket = ++this.serial
    return new Promise<boolean>(resolve => {
      const finish = (accepted: boolean) => {
        if (this.inFlight?.ticket !== ticket) return
        clearTimeout(timer); this.inFlight = undefined; resolve(accepted)
      }
      const timer = setTimeout(() => { finish(false); this.uncertain() }, this.waitMs)
      this.inFlight = { ticket, fps, finish }
      try { void send(ticket).then(queued => { if (!queued) finish(false) }, () => { if (this.inFlight?.ticket === ticket) { finish(false); this.uncertain() } }) }
      catch { finish(false) }
    })
  }
  received(ticket: number, rate: number) {
    const p = this.inFlight
    if (!p || p.ticket !== ticket || (rate !== p.fps && rate !== 0)) return false
    p.finish(rate === p.fps)
    return true
  }
  stop() { this.inFlight?.finish(false) }
}
