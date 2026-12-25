import { captionMarkdown } from '../../ui/src/speech/captionMarkdown'

/** C² width response: the target drives a three-stage low-pass rather than queuing tweens. */
export class SubtitleWidthMotion {
  private target = 0
  private a = 0
  private b = 0
  private c = 0

  reset(value: number): void { this.target = this.a = this.b = this.c = value }
  aim(value: number): void { this.target = value }
  get settled(): boolean {
    return Math.max(Math.abs(this.a - this.target), Math.abs(this.b - this.target), Math.abs(this.c - this.target)) < .08
  }
  advance(seconds: number): number {
    const t = 21 * Math.max(0, seconds)
    const u = this.target
    const a = this.a - u, b = this.b - u, c = this.c - u
    const e = Math.exp(-t)
    this.a = u + e*a
    this.b = u + e*(b+t*a)
    this.c = u + e*(c+t*b+t*t*a/2)
    if (this.settled) this.reset(u)
    return this.c
  }
}

/** CSS's actual text runs, not a character count or the width of the text container. */
function longestLine(element: HTMLElement): number {
  const content = element.firstChild
  if (!content) return 0
  const range = document.createRange()
  range.selectNodeContents(element)
  const clip = element.getBoundingClientRect()
  const rows: Array<{ top: number; left: number; right: number }> = []
  for (const rect of range.getClientRects()) {
    if (!rect.width || rect.bottom <= clip.top || rect.top >= clip.bottom) continue
    const row = rows.find(candidate => Math.abs(candidate.top - rect.top) < 1)
    if (row) { row.left = Math.min(row.left, rect.left); row.right = Math.max(row.right, rect.right) }
    else rows.push({top:rect.top,left:rect.left,right:rect.right})
  }
  return rows.reduce((longest,row) => Math.max(longest,row.right-row.left), 0)
}

export function createRealtimeSubtitleWidth(host: HTMLElement) {
  const replyProbe = document.createElement('div')
  replyProbe.className = 'subtitle-width-probe subtitle-reply-probe'
  replyProbe.setAttribute('aria-hidden', 'true')
  const voiceProbe = document.createElement('div')
  voiceProbe.className = 'subtitle-width-probe subtitle-voice-probe'
  voiceProbe.setAttribute('data-live-tail', '')
  voiceProbe.setAttribute('aria-hidden', 'true')
  const voiceDraft = document.createElement('span')
  voiceProbe.append(voiceDraft)

  const motion = new SubtitleWidthMotion()
  let enabled = false
  let layoutDirty = true
  let observer: ResizeObserver | undefined
  let font = 0, hostWidth = 0, width = 0
  let last = 0, voiceMeasuredAt = -Infinity
  let savedReply = '', savedVoice = '', savedMarkdown = false
  let replyWidth = 0, voiceWidth = 0, target = 0
  let wasReduced = false
  const invalidate = () => { layoutDirty = true }
  const updateWidth = (goal: number) => {
    const pixels = Math.round(goal * 64) / 64
    if (width === pixels) return
    width = pixels
    host.style.setProperty('--subtitle-line-width', `${pixels}px`)
  }

  return (active: boolean, reply: string, spoken: string, reduced: boolean, markdown = false): void => {
    if (!active) {
      if (!enabled) return
      enabled = false
      observer?.disconnect()
      observer = undefined
      window.removeEventListener('resize', invalidate)
      document.fonts.removeEventListener('loadingdone', invalidate)
      host.style.removeProperty('--subtitle-line-width')
      replyProbe.remove()
      voiceProbe.remove()
      width = 0
      return
    }
    const now = performance.now()
    const first = !enabled
    if (!first && !wasReduced && !motion.settled) updateWidth(motion.advance((now-last)/1000))
    last = now
    if (first) {
      enabled = true
      layoutDirty = true
      host.append(replyProbe, voiceProbe)
      observer = new ResizeObserver(entries => {
        if (entries[0]?.contentRect.width !== hostWidth) invalidate()
      })
      observer.observe(host)
      window.addEventListener('resize', invalidate)
      document.fonts.addEventListener('loadingdone', invalidate)
    }
    const readReply = layoutDirty || reply !== savedReply || markdown !== savedMarkdown
    // Live speech is often updated token-by-token; keep one latest sample, never a queue.
    const readVoice = layoutDirty || (spoken !== savedVoice && (!spoken || !savedVoice || now - voiceMeasuredAt > 115))
    if (layoutDirty) {
      hostWidth = host.getBoundingClientRect().width
      font = parseFloat(getComputedStyle(host).fontSize)
    }
    if (readReply) {
      savedReply = reply
      savedMarkdown = markdown
      if (markdown) replyProbe.replaceChildren(captionMarkdown(reply))
      else replyProbe.textContent = reply
      replyWidth = reply ? longestLine(replyProbe) : 0
    }
    if (readVoice) {
      voiceMeasuredAt = now
      savedVoice = spoken
      voiceDraft.textContent = spoken
      voiceWidth = spoken ? longestLine(voiceProbe) : 0
    }
    if (readReply || readVoice) {
      const idle = Math.min(hostWidth, 10*font)
      const cap = window.innerWidth * .86
      target = Math.max(idle, Math.min(cap, Math.max(replyWidth,voiceWidth) + font*2.8))
      if (first || reduced) motion.reset(target)
      else motion.aim(target)
      layoutDirty = false
      updateWidth(motion.advance(0))
    }
    if (reduced && !wasReduced) { motion.reset(target); updateWidth(target) }
    wasReduced = reduced
  }
}
