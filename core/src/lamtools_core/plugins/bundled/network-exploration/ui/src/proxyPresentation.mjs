// UI-only data formatting; the controller remains the source of truth for routing.
const tags = {
  jp: ['asia', /🇯🇵|日本|東京|东京|大阪|Japan|\bTokyo\b|\bOsaka\b|(?:^|[\s._-])JP(?:[\s._-]|$)/iu],
  sg: ['asia', /🇸🇬|新加坡|狮城|獅城|Singapore|(?:^|[\s._-])SG(?:[\s._-]|$)/iu],
  hk: ['asia', /🇭🇰|香港|Hong[\s-]?Kong|(?:^|[\s._-])HK(?:[\s._-]|$)/iu],
  us: ['america', /🇺🇸|美国|美國|洛杉矶|洛杉磯|纽约|紐約|西雅图|西雅圖|United States|Los Angeles|New York|Seattle|(?:^|[\s._-])US(?:[\s._-]|$)/iu],
}
const regions = {
  asia: /🇨🇳|🇹🇼|🇰🇷|🇲🇾|🇹🇭|🇻🇳|🇮🇳|中国|中國|台灣|台湾|韩国|韓國|首尔|首爾|马来西亚|馬來西亞|泰国|泰國|越南|印度|Taiwan|Seoul|Korea|Malaysia|Thailand|Vietnam|India/iu,
  america: /🇨🇦|🇲🇽|🇧🇷|加拿大|多伦多|多倫多|温哥华|溫哥華|墨西哥|巴西|Canada|Toronto|Vancouver|Mexico|Brazil/iu,
}
export function namedRegion(name) {
  const text = String(name || '')
  for (const [flag, [region, re]] of Object.entries(tags)) if (re.test(text)) return { flag, region }
  for (const [region, re] of Object.entries(regions)) if (re.test(text)) return { flag: null, region }
  return { flag: null, region: null }
}
export function selectorGroups(proxies, mode) {
  return Object.entries(proxies || {})
    .filter(([, n]) => n?.type === 'Selector' && Array.isArray(n.all))
    .sort(([a], [b]) => (Number(b === 'GLOBAL') - Number(a === 'GLOBAL')) * (mode === 'global' ? 1 : -1))
}
export function traceNode(proxies, name) {
  let key = name
  const seen = new Set()
  while (typeof key === 'string' && key && !seen.has(key) && seen.size < 16) {
    seen.add(key)
    const child = proxies?.[key]?.now
    if (typeof child !== 'string' || !child) return key
    key = child
  }
  return null
}
export function nodeDelay(proxies, name, observed = {}) {
  let key = name
  const seen = new Set()
  while (typeof key === 'string' && key && !seen.has(key) && seen.size < 16) {
    seen.add(key)
    const n = proxies?.[key]
    const value = Number(Object.hasOwn(observed, key) ? observed[key] : n?.history?.at(-1)?.delay)
    if (Number.isFinite(value) && value > 0) return value
    key = n?.now
  }
  return null
}
export function latencyStrength(delay) {
  return delay == null ? 0 : delay <= 80 ? 4 : delay <= 150 ? 3 : delay <= 260 ? 2 : 1
}
function measured(value) {
  if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return null
  const n = Number(value)
  return Number.isFinite(n) && n >= 0 ? n : null
}
export function readProxyTraffic(proxy) {
  if (!proxy?.running || !proxy.traffic) return null
  const down = measured(proxy.traffic.down), up = measured(proxy.traffic.up)
  return down == null && up == null ? null : { down, up }
}
export function localAddress(interfaces) {
  const rows = Array.isArray(interfaces) ? interfaces : []
  const usable = v => typeof v === 'string' && !!v && !/^(?:127\.|169\.254\.|0\.0\.0\.0$|::(?:1)?(?:\/\d+)?$|fe80:)/i.test(v)
  const address = r => (r.ipv4 || []).find(usable) || (r.ipv6 || []).find(usable)
  return address(rows.find(r => address(r) && r.gateway?.length) || {}) || address(rows.find(address) || {}) || null
}
export function routeView({ running, mode, proxies, selectedGroup }) {
  if (!running) return { type: 'offline', name: null }
  if (mode === 'direct') return { type: 'direct', name: 'DIRECT' }
  if (mode !== 'global' && mode !== 'rule') return { type: 'pending', name: null }
  const group = mode === 'global' ? 'GLOBAL' : selectedGroup
  const name = traceNode(proxies, proxies?.[group]?.now)
  if (name === 'DIRECT') return { type: 'direct', name }
  if (name === 'REJECT' || name === 'REJECT-DROP') return { type: 'blocked', name }
  return name ? { type: 'node', name } : { type: 'pending', name: null }
}
export function buildWave(samples) {
  const seq = Array.isArray(samples) ? samples.slice(-30) : []
  if (!seq.some((n, i) => measured(n) !== null && measured(seq[i + 1]) !== null)) return null
  const max = Math.max(1, ...seq.map(n => measured(n) ?? 0))
  const paths = []; let run = []
  for (let i = 0; i <= seq.length; i++) {
    const n = measured(seq[i])
    if (n !== null) { run.push([640 * i / (seq.length - 1), 36 - 31 * n / max]); continue }
    if (run.length > 1) {
      const [x0,y0] = run[0]
      const d = run.slice(1).reduce((s, [x,y], j) => {
        const [px,py] = run[j], mx = ((px + x) / 2).toFixed(2)
        return s + ' C' + mx + ',' + py.toFixed(2) + ' ' + mx + ',' + y.toFixed(2) + ' ' + x.toFixed(2) + ',' + y.toFixed(2)
      }, 'M' + x0.toFixed(2) + ',' + y0.toFixed(2))
      paths.push({ d, area: d + ' L' + run.at(-1)[0].toFixed(2) + ',42 L' + x0.toFixed(2) + ',42 Z' })
    }
    run = []
  }
  return paths.length ? paths : null
}
