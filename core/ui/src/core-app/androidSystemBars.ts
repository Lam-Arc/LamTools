import { relativeLuminance } from '@/helpers/theme.ts'

const SURFACES = '#boot-screen, .sunday-remote-desktop, .remote-files'

/** Android overlays transparent system bars on the actual content surface.
 * The viewer is deliberately dark even when the surrounding workbench is light;
 * its separately themed full-screen file browser restores the workbench contrast.
 */
export function lightAndroidBarSurface(document: Document): boolean {
  if (document.getElementById('boot-screen')) return false
  if (document.querySelector('.sunday-remote-desktop') && !document.querySelector('.remote-files')) return false
  const root = document.documentElement
  const surface = document.defaultView?.getComputedStyle(root).getPropertyValue('--theme-main-solid').trim()
  return relativeLuminance(surface || '#101217') > 0.179
}

/** Keep the native contrast synchronized with the currently painted surface without
 * touching desktop connection, decoder, or input ownership. Native focus/resume
 * re-applies the same last requested appearance.
 */
export function synchronizeAndroidSystemBars(
  setLightSurface: (light: boolean) => Promise<unknown>,
  doc: Document = document,
): () => void {
  let disposed = false
  let desired: boolean | undefined
  let applied: boolean | undefined
  let running = false

  async function flush(): Promise<void> {
    if (running || disposed) return
    running = true
    try {
      while (!disposed && desired !== undefined && desired !== applied) {
        const requested = desired
        try {
          await setLightSurface(requested)
          applied = requested
        } catch (error) {
          // A focus, theme, or next surface change will retry. Never block the UI
          // on appearance if the native host is unavailable.
          console.warn('[sunday] Android system bar appearance:', error)
          if (desired !== requested) continue
          break
        }
      }
    } finally {
      running = false
    }
  }
  function sync() {
    desired = lightAndroidBarSurface(doc)
    void flush()
  }

  const view = doc.defaultView
  const ElementType = view?.Element
  const affectsSurface = (node: Node) => Boolean(
    ElementType && node instanceof ElementType && (node.matches(SURFACES) || node.querySelector(SURFACES)),
  )
  const observer = new MutationObserver(records => {
    if (records.some(record => record.type === 'attributes' ||
      Array.from(record.addedNodes).some(affectsSurface) ||
      Array.from(record.removedNodes).some(affectsSurface))) sync()
  })
  observer.observe(doc.documentElement, { attributes: true, attributeFilter: ['style', 'class'] })
  observer.observe(doc.body, { childList: true, subtree: true })
  doc.addEventListener('visibilitychange', sync)
  view?.addEventListener('focus', sync)
  sync()
  return () => {
    disposed = true
    observer.disconnect()
    doc.removeEventListener('visibilitychange', sync)
    view?.removeEventListener('focus', sync)
  }
}