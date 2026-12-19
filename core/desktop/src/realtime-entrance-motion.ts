export type RealtimeEntranceState = { session: string; locale: string; ready_at?: number }
const labels: Record<string, string> = {
  'zh-CN': '我准备好了', 'zh-TW': '我準備好了', en: "I'm ready", ja: '準備できました',
}
const clamp = (x: number) => Math.min(1, Math.max(0, x))
const ease = (x: number) => 1 - (1 - clamp(x)) ** 3
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const leafStarts = [0, .60, 1.20, 1.80]
const leafTilt = [-30, 30, -30, 30]
// Leaves are drawn at the cardinal directions in the SVG. The offsets make
// the visible group regular at every settled count without replacing leaves.
const leafLayouts = [[0,0,0,0], [0,90,0,0], [0,30,60,0], [0,0,0,0]]
const loadingAfter = 3.05

export function realtimeEntranceFrame(age: number, readyAge: number | null, reduced: boolean) {
  const settling = readyAge !== null
  const ready = readyAge ?? 0
  // A fast start accelerates the leaf sequence. Microphone readiness is never gated by it.
  const ageAtReady = Math.max(0, age - ready)
  const seedAge = age + (settling ? Math.max(0, 2.44 - ageAtReady) * ease(ready / .23) : 0)
  const seed = reduced ? 2.5 : seedAge
  const wasWaiting = ease(((settling ? ageAtReady : age) - loadingAfter) / .23)
  const waiting = wasWaiting * (settling ? 1 - ease(ready / .24) : 1)
  const normalize = settling ? (reduced ? 1 : ease(ready / .34)) : 0
  const lines = settling ? (reduced ? 1 : ease((ready - .22) / .34)) : 0
  const petals = leafStarts.map(start => ease((seed - start) / .36))
  const petalAngles = petals.map((open, i) => {
    let angle = leafLayouts[i][i] + leafTilt[i] * (1 - open)
    for (let stage = i + 1; stage < leafStarts.length; stage++) {
      angle += petals[stage] * (leafLayouts[stage][i] - leafLayouts[stage - 1][i])
    }
    return angle || 0
  })
  return {
    petals,
    petalAngles,
    lift: reduced ? 1 : ease(age / .35),
    frame: ease((seed - 2.19) / .23),
    loading: waiting,
    normalize, lines,
    glyphs: !settling ? 0 : reduced ? Infinity : Math.max(0, Math.ceil((ready - .47) * 34)),
    opacity: settling ? 1 - ease((ready - 1.9) / .44) : 1,
    stage: !settling ? (age >= loadingAfter ? 'loading' : 'seeding') : lines >= 1 ? 'ready' : 'settling',
  }
}

export function paintRealtimeEntrance(host: HTMLElement) {
  const icon = host.querySelector<SVGElement>('[data-role=entrance-clover]')!
  const ring = host.querySelector<SVGPathElement>('[data-role=entrance-ring]')!
  const petals = [...icon.querySelectorAll<SVGPathElement>('[data-leaf]')]
  const loader = host.querySelector<SVGElement>('[data-role=entrance-loading]')!
  const faces = [...loader.querySelectorAll<SVGPathElement>('path')]
  const words = host.querySelector<HTMLElement>('#realtime-intro-words')!
  let session = '', done = '', started = 0, settlingAt: number | undefined
  return (data: RealtimeEntranceState | undefined, now: number, reduced: boolean, hasLiveContent: boolean): boolean => {
    if (!data || done === data.session) { host.hidden = true; return false }
    if (session !== data.session) {
      session = data.session
      started = now
      settlingAt = undefined
      words.lang = data.locale
    }
    if (data.ready_at !== undefined && settlingAt === undefined) settlingAt = now
    const readyAge = settlingAt === undefined ? null : Math.max(0, now - settlingAt)
    if (readyAge !== null && (readyAge >= 2.35 || (readyAge >= .86 && hasLiveContent))) {
      done = session
      host.hidden = true
      return false
    }
    const animation = realtimeEntranceFrame(Math.max(0, now - started), readyAge, reduced)
    host.hidden = false
    host.dataset.stage = animation.stage
    host.style.opacity = String(animation.opacity)
    host.style.setProperty('--entrance-lines', String(animation.lines))
    const dy = (1 - animation.lift) * 18 - (1 - animation.normalize) * 7
    const size = mix(2.12, 1, animation.normalize)
    const toScreen = `translateY(${dy.toFixed(2)}px) scale(${size.toFixed(3)})`
    icon.style.transform = toScreen
    loader.style.transform = toScreen
    const cloverOpacity = 1 - animation.loading
    ring.style.opacity = String(animation.frame * cloverOpacity)
    petals.forEach((petal, i) => {
      const open = animation.petals[i]
      petal.style.opacity = String(open * cloverOpacity)
      const drop = (1 - open) * 2.8
      petal.style.transform = `translateY(${drop.toFixed(2)}px) rotate(${animation.petalAngles[i].toFixed(2)}deg) scale(${mix(.58, 1, open).toFixed(3)})`
    })
    loader.style.opacity = String(animation.loading)
    faces.forEach((face, i) => {
      const pulse = reduced ? .72 : .26 + .74 * Math.max(0, Math.cos(Math.PI * 2 * (now / 1.08 - i / 3))) ** 2
      face.style.opacity = String(pulse)
    })
    const text = Array.from(labels[data.locale] ?? labels['zh-CN']).slice(0, animation.glyphs).join('')
    if (text !== words.textContent) words.textContent = text
    return true
  }
}
