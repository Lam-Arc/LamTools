// Compile the Android design token alongside existing radius sizes. CSS is the
// fallback contract: a WebView without corner-shape retains the original border,
// clip, outline, shadow and interaction without any JavaScript overlay.
const radius = /^border(?:-(top-left|top-right|bottom-left|bottom-right|start-start|start-end|end-start|end-end))?-radius$/
const shape = /^corner(?:-[a-z-]+)?-shape$/
const fullRadius = /^(?:999[0-9]*px|var\(--radius-(?:pill|full)(?:,.*)?\))$/i
const length = /^([0-9]+(?:\.[0-9]+)?)([a-z]+)$/i
const vendor = /(?:^|[\\/])node_modules(?:[\\/]|$)/i
// Scrollbars and overflow affordances are intentionally round end caps, like
// native controls. Circular indicators with an explicit 50% radius are below.
const scrollbar = /(?:^|[\s.#:-])(?:scrollbar-(?:thumb|track)|scroll-thumb)(?:\b|$)/i

function declaredSquare(rule, declaration) {
  const metrics = new Map(rule.nodes.filter(node => node.type === 'decl').map(node => [node.prop, node.value]))
  const width = metrics.get('inline-size') ?? metrics.get('width')
  const height = metrics.get('block-size') ?? metrics.get('height')
  if (metrics.get('aspect-ratio')?.replace(/\s+/g, '') === '1' && fullRadius.test(declaration)) return true
  // A literal square with a full radius is a circle, not a text capsule.
  if (!width || width !== height || /^(?:auto|100%|fit-content|max-content|min-content)$/.test(width)) return false
  if (fullRadius.test(declaration)) return true
  const span = width.match(length)
  const r = declaration.match(length)
  return !!(span && r && span[2] === r[2] && Number(r[1]) * 2 >= Number(span[1]))
}

function chosenShape(rule, value) {
  if (/^(?:inherit|initial|unset|revert|revert-layer)$/.test(value)) return value
  if (/^(?:50|100)%$/.test(value) || scrollbar.test(rule.selector) || declaredSquare(rule, value)) return 'round'
  return 'var(--sunday-g2-corner, superellipse(2))'
}

export function androidContinuousCorners() {
  return {
    postcssPlugin: 'sunday-android-continuous-corners',
    Once(root) {
      root.walkRules(rule => {
        if (rule.parent?.type === 'atrule' && /keyframes$/i.test(rule.parent.name)) return
        const existing = rule.nodes.filter(node => node.type === 'decl' && shape.test(node.prop))
        if (existing.some(node => node.prop === 'corner-shape')) return
        for (const node of [...rule.nodes]) {
          if (node.type !== 'decl' || vendor.test(node.source?.input.file ?? '')) continue
          const sides = node.prop.match(radius)
          if (!sides) continue
          const prop = sides[1] ? 'corner-' + sides[1] + '-shape' : 'corner-shape'
          if (existing.some(d => d.prop === prop)) continue
          const value = node.value.trim().toLowerCase()
          // A true square or a reset with zero radius needs no curved path.
          if (/^0(?:px)?(?:[\s/]+0(?:px)?)*$/.test(value)) continue
          node.cloneAfter({ prop, value: chosenShape(rule, value) })
        }
      })
    },
  }
}
