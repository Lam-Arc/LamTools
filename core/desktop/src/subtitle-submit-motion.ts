export const SUBMISSION_DURATION_MS = 400
export type SubmissionNotice = { id: number; text: string }

/** Desktop visual receipts are transient; repeated native polling cannot replay them. */
export function createSubmissionMotion(host: HTMLElement) {
  let session = '', last = 0
  const running = new Map<HTMLElement, Animation>()
  function reset(next = '') {
    session = next
    last = 0
    for (const [node, motion] of running) {
      motion.cancel()
      node.remove()
    }
    running.clear()
  }
  return {
    reset,
    paint(id: string, notices: readonly SubmissionNotice[], reduced: boolean) {
      if (session !== id) reset(id)
      const fresh = notices.filter(item => Number.isSafeInteger(item.id) && item.id > last && typeof item.text === 'string')
      if (!fresh.length) return false
      last = Math.max(last, ...fresh.map(item => item.id))
      if (reduced || typeof host.animate !== 'function') return false
      // A single frame may acknowledge adjacent pieces. Let that visible group lift
      // together; this does not merge, defer, or reorder the real submissions.
      const text = Array.from(fresh.map(item => item.text).join(' ')).slice(-120).join('')
      if (!text.trim()) return false
      if (running.size >= 2) {
        const entry = running.entries().next().value
        if (entry) {
          const [node, motion] = entry
          motion.cancel()
          node.remove()
          running.delete(node)
        }
      }
      const ghost = document.createElement('span')
      ghost.className = 'subtitle-listening-transcript subtitle-listening-submitted'
      ghost.dataset.liveTail = ''
      const content = document.createElement('span')
      content.textContent = text
      ghost.append(content)
      host.append(ghost)
      const animation = ghost.animate([
        { transform: 'translate(-50%, 0) scale(1)', opacity: .96, offset: 0 },
        { transform: 'translate(-50%, -.88em) scale(.998)', opacity: .83, offset: .29 },
        { transform: 'translate(-50%, -2.52em) scale(.974)', opacity: 0, offset: 1 },
      ], { duration: SUBMISSION_DURATION_MS, easing: 'cubic-bezier(.24,.65,.26,1)', fill: 'both' })
      running.set(ghost, animation)
      animation.onfinish = animation.oncancel = () => { ghost.remove(); running.delete(ghost) }
      return true
    },
  }
}
