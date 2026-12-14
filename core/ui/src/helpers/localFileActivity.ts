import { fileLocationKey, parentFileLocation } from '@/helpers/fileLocation'
import { baseName, fileExtension } from '@/preview/route'

// 设计说明：
// +(只记本机库中成功的操作；不读取系统最近记录，不保存内容、缩略图、备注或搜索词。)
const key = 'sunday.library.desktop.activity.v1'
const limit = 20
export const actions = {
  preview: '预览', open: '打开', reveal: '定位', asset: '整理', collect: '加入集合',
  copy: '复制', move: '移动', rename: '重命名', touch: '新建',
} as const
type Action = keyof typeof actions
type Source = { path: string; kind: string; is_dir: boolean; missing?: boolean; size: number }
type Entry = { path: string; kind: string; size: number; action: Action; at: number }
type Result = { path?: string; target?: string; status?: string }

export function isDesktopPath(path: unknown): path is string {
  return typeof path === 'string' && /^[a-z]:[\\/]/i.test(path) && !/[\u0000-\u001f:*?"<>|]/.test(path.slice(2))
    && !/(?:^|[\\/])\.{1,2}(?:[\\/]|$)/.test(path)
}

// Shorten the middle, never the destination. The tooltip and all operations retain the original.
export function compactLocation(path: string): string {
  if (!isDesktopPath(path) || path.length <= 30) return path
  const parts = path.split(/[\\/]+/).filter(Boolean)
  return parts.length > 3 ? [parts[0], '…', ...parts.slice(-2)].join('\\') : path
}

function validFile(path: unknown): path is string {
  return isDesktopPath(path) && !/[\\/]$/.test(path)
}

function toRow(record: Entry) {
  const { path, size, kind, at, action } = record
  return {
    path, size, kind, is_dir: false, directory: parentFileLocation(path), name: baseName(path),
    modified_at: '', extension: fileExtension(path), activity: actions[action], visited: new Date(at).toISOString(),
  }
}

export function createLibraryActivity(storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> | null) {
  let memory: Entry[] = []
  function read(): Entry[] {
    if (!storage) return memory
    try {
      const value: unknown = JSON.parse(storage.getItem(key) || '[]')
      if (!Array.isArray(value)) return []
      return value.filter(item => validFile(item?.path) && typeof item.kind === 'string'
        && Number.isFinite(item.size) && Number.isSafeInteger(item.at) && item.at > 0 && item.at <= 8640000000000000
        && typeof item.action === 'string' && Object.prototype.hasOwnProperty.call(actions, item.action)).slice(0, limit)
    } catch { return memory }
  }
  function save(rows: Entry[]) {
    const seen = new Set<string>()
    memory = rows.filter(item => {
      const id = fileLocationKey(item.path)
      if (seen.has(id)) return false
      seen.add(id)
      return true
    }).slice(0, limit)
    try {
      if (memory.length) storage?.setItem(key, JSON.stringify(memory))
      else storage?.removeItem(key)
    } catch { storage = null }
  }
  function add(file: Source | undefined | null, action: Action) {
    if (!file || file.is_dir || file.missing || !validFile(file.path)) return
    save([{ path: file.path, kind: file.kind || 'other', size: Number(file.size) || 0, action, at: Date.now() }, ...read()])
  }
  function apply(op: string, results: Result[], sources: Source[]) {
    const byPath = new Map(sources.map(file => [fileLocationKey(file.path), file]))
    let rows = read()
    for (const result of results) {
      const { path, target } = result
      if (result.status !== 'ok' || !validFile(path)) continue
      const id = fileLocationKey(path)
      const source = byPath.get(id)
      if (op === 'trash' || op === 'delete') {
        rows = rows.filter(row => {
          const current = fileLocationKey(row.path)
          return current !== id && !current.startsWith(id + '/')
        })
      } else if (op === 'touch') {
        rows.unshift({ path, size: 0, kind: 'other', action: 'touch', at: Date.now() })
      } else if ((op === 'copy' || op === 'move' || op === 'rename') && validFile(target)) {
        if (op !== 'copy') {
          rows = rows.map(row => {
            const old = fileLocationKey(row.path)
            if (old !== id && !old.startsWith(id + '/')) return row
            return { ...row, path: target + row.path.slice(path.length) }
          })
        }
        if (source && !source.is_dir && !source.missing) {
          rows.unshift({ path: target, size: source.size, kind: source.kind, action: op, at: Date.now() })
        }
      }
    }
    save(rows)
  }
  return { list: () => read().map(toRow), clear: () => save([]), add, apply }
}
