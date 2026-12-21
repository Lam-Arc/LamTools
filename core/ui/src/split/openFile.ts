import { baseName, splitContentFor } from './preview'
import { splitPreviewEnabled } from './previewPreference'
import type { SplitTab } from '@/workspace/types'
import type { LamToolsTransport, TransportHttpResponse } from '@/transport'

export interface SplitOpenScope {
  workRoot?: string
  projectId?: string
  sessionId?: string
  /** 从哪块屏旁边新开；只在没有同类标签可复用时使用。 */
  fromPane?: string
  /** 用户主动选的“在分屏中打开”：默认打开开关关闭时也照做。 */
  force?: boolean
}

/**
 * user:“默认打开也跟文本文件一样 用分屏预览打开”+
 * (文件打开只有一个入口：文本进编辑器，其余进预览器；已有同类标签就复用那块屏)。
 * user:“设置中把它标记为实验性功能”+(关掉实验性开关后预览类文件不在这里接管，交回调用方)。
 * user:“把附件预览给做好”+(会话附件的受管副本在项目目录之外，文本编辑器会拒绝读取；
 * 这类文本文件改走只读文本预览，项目内文件仍进编辑器)。
 */
// user:“V2-C1 过渡期：openFile 只需要 add/split，用结构类型同时接受新旧控制器”+
// (两条控制器在迁移期并存；等 C2 删掉旧内核后，这里改成 WorkspaceController 即可)。
export interface OpenFileController {
  split: (...args: any[]) => any
  add: (...args: any[]) => any
  tabs?: any
  activate?: (pane: string, tabId: string) => void
  fileScope?: () => { workRoot?: string; projectId?: string | null } | undefined
  /** 让分屏可见：收起状态（hidden）下点文件也必须看得到。 */
  show?: (pane?: string) => void
  state?: { panes?: Record<string, unknown>; hidden?: boolean; activePane?: string }
}

/** 主区之外的屏：用户已经开着分屏时，文档标签要落在这里，而不是顶掉主区里的会话。 */
function splitPaneIds(controller: OpenFileController): string[] {
  const panes = controller.state?.panes
  if (!panes || typeof panes !== 'object') return []
  return Object.keys(panes).filter(id => id !== 'main')
}

/**
 * user:“Office走分屏路径，自动打开分屏或为已有分屏增加标签页”+
 * (落点顺序：同类标签所在的屏 → 从指定屏向右新开 → 已经开着的分屏 → 主区。
 *  加完标签后一定要把分屏亮出来：收起状态下只加标签等于什么都没发生。)
 */
// A controller belongs to one mounted runtime. Do not reactivate tabs from
// a restored layout that may have been persisted while using another peer.
const runtimeFileTabs = new WeakMap<OpenFileController, Set<string>>()

function absoluteFileKey(path: string): string {
  const slashed = path.replace(/\\/g, '/')
  if (!/^[A-Za-z]:\//.test(slashed) && !slashed.startsWith('/')) return ''
  // The Core resolves the actual path. Only normalize the drive spelling and
  // separators here, not case-sensitive file or directory names.
  return slashed.replace(/^[a-z](?=:)/, drive => drive.toUpperCase()).replace(/\/+$/, '') || '/'
}

function revealSplit(controller: OpenFileController, pane: string): void {
  if (typeof controller.show === 'function') controller.show(pane)
  else if (controller.state) controller.state.hidden = false
}

export function openFileInSplit(controller: OpenFileController, path: string, scope: SplitOpenScope = {}) {
  let kind = splitContentFor(path)
  if (kind === 'editor' && isOutsideWorkRoot(path, scope.workRoot)) kind = 'preview'
  if (!scope.force && kind === 'preview' && !splitPreviewEnabled()) return null
  // user:“点产物出现分屏是直接把 agent 区给占了”+(主区是会话本体：同类标签只在辅助分屏里复用，
  // 任何文件标签都不该落进主区把它顶掉)。
  const entries = (controller.tabs?.value || []) as Array<{ tab: SplitTab; pane: string }>
  const auxiliary = entries.filter(entry => entry.pane !== 'main' && entry.pane !== 'float' && entry.pane !== 'parked')
  const key = absoluteFileKey(path)
  // Hosts that can change peers without remounting must keep their
  // existing fresh-tab behavior until they qualify opens by runtime identity.
  const current = controller.fileScope?.()
  let owned = current ? runtimeFileTabs.get(controller) : undefined
  if (key && controller.activate && current) {
    if (!owned) {
      owned = new Set()
      runtimeFileTabs.set(controller, owned)
    }
    const scopedTabs = owned
    const liveIds = new Set(entries.map(entry => entry.tab.id))
    for (const id of scopedTabs) if (!liveIds.has(id)) scopedTabs.delete(id)
    const projectId = scope.projectId || current.projectId || ''
    const root = absoluteFileKey(scope.workRoot || current.workRoot || '')
    const existing = auxiliary.find(({ tab }) => scopedTabs.has(tab.id)
      && tab.kind === kind && absoluteFileKey(tab.resource) === key
      && (tab.projectId || '') === projectId && absoluteFileKey(tab.root || '') === root)
    if (existing) {
      revealSplit(controller, existing.pane)
      controller.activate(existing.pane, existing.tab.id)
      return existing.tab
    }
  }
  const sameKind = auxiliary.find(entry => entry.tab.kind === kind)?.pane
  const open = splitPaneIds(controller)
  const active = controller.state?.activePane
  const preferred = active && active !== 'main' && open.includes(active) ? active : open[0]
  // user:“再调查一下什么情况自动右侧分屏”+(没有辅助分屏时，从当前屏向右新开一块再接标签；
  // 开不出分屏（窗口太小）就交回调用方，宁可用默认应用也不顶掉正在聊的会话)。
  const from = scope.fromPane || (active && (active === 'main' || open.includes(active)) ? active : 'main')
  const pane = sameKind || preferred || controller.split(from, 'right')
  if (!pane || pane === 'main') return null
  const tab = controller.add(
    kind,
    path,
    baseName(path),
    pane,
    scope.sessionId,
    scope.workRoot,
    scope.projectId,
  )
  if (!tab) return null
  if (key && tab.id) owned?.add(tab.id)
  revealSplit(controller, pane)
  return tab
}

function isOutsideWorkRoot(path: string, workRoot = ''): boolean {
  if (!path || !workRoot) return false
  const normalize = (value: string) => value.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase()
  const candidate = normalize(path)
  const root = normalize(workRoot)
  if (!/^[a-z]:\//.test(candidate) && !candidate.startsWith('/')) return false
  return candidate !== root && !candidate.startsWith(`${root}/`)
}

/** 预览开关关闭或分屏不可用时，文件回到稳定的“默认应用打开”通道。 */
export async function openFileWithDefaultApp(transport: LamToolsTransport | undefined, path: string, workRoot = ''): Promise<boolean> {
  if (!transport || !path) return false
  try {
    const response = await transport.request<TransportHttpResponse>({
      kind: 'http', method: 'POST', path: '/files/open-reference',
      headers: { 'Content-Type': 'application/json' },
      body: new TextEncoder().encode(JSON.stringify({ path, ...(workRoot ? { work_root: workRoot } : {}) })),
    })
    return response.status >= 200 && response.status < 300
  } catch { return false }
}
