import type { FileOwner, FileProject, ProjectRename } from './client'

export type ProjectVisit = { path: string; name: string; folder: boolean }
export type RecentFileTarget =
  | { kind: 'project'; project: FileProject; visit: ProjectVisit }
  | { kind: 'filesystem'; path: string; name: string; folder: boolean; size: number }

const recentLimit = 12
export const ownerHistoryKey = (owner: FileOwner) =>
  'sunday.file-library.recent.v1:' + (owner.kind === 'local' ? 'local' : 'paired:' + owner.peer)

export const recentTargetKey = (target: RecentFileTarget) => target.kind === 'project'
  ? JSON.stringify([target.kind, target.project.id, target.visit.path])
  : JSON.stringify([target.kind, target.path])

export const recentTargetTitle = (target: RecentFileTarget) =>
  target.kind === 'project' ? target.visit.name : target.name
export const recentTargetFolder = (target: RecentFileTarget) =>
  target.kind === 'project' ? target.visit.folder : target.folder

function fromStorage(raw: unknown): RecentFileTarget | undefined {
  if (!raw || typeof raw !== 'object') return
  const value = raw as Partial<RecentFileTarget>
  if (value.kind === 'project' && value.project?.id && typeof value.project.id === 'string'
      && typeof value.project.name === 'string' && value.visit && typeof value.visit.name === 'string'
      && typeof value.visit.path === 'string' && typeof value.visit.folder === 'boolean') {
    return { kind: 'project', project: { id: value.project.id, name: value.project.name },
      visit: { path: value.visit.path, name: value.visit.name, folder: value.visit.folder } }
  }
  if (value.kind === 'filesystem' && typeof value.path === 'string' && value.path
      && typeof value.name === 'string' && typeof value.folder === 'boolean'
      && typeof value.size === 'number' && Number.isFinite(value.size)) {
    return { kind: 'filesystem', path: value.path, name: value.name, folder: value.folder, size: value.size }
  }
}

export function loadRecentlyViewed(owner: FileOwner): RecentFileTarget[] {
  try {
    const values: unknown = JSON.parse(localStorage.getItem(ownerHistoryKey(owner)) || '[]')
    if (!Array.isArray(values)) return []
    return values.slice(0, recentLimit).map(fromStorage).filter((target): target is RecentFileTarget => !!target)
  } catch { return [] }
}

export function rememberRecentlyViewed(owner: FileOwner, existing: RecentFileTarget[], target: RecentFileTarget) {
  const key = recentTargetKey(target)
  const next = [target, ...existing.filter(row => recentTargetKey(row) !== key)].slice(0, recentLimit)
  // Only reopenable references and labels, never contents or remote credentials.
  try { localStorage.setItem(ownerHistoryKey(owner), JSON.stringify(next)) } catch { /* usable in memory */ }
  return next
}


export function retargetRecentlyViewed(owner: FileOwner, entries: RecentFileTarget[], project: FileProject, rename: ProjectRename) {
  const slashPath = (value: string) => value.replaceAll(String.fromCharCode(92), '/')
  let root = typeof project.work_root === 'string' ? slashPath(project.work_root) : ''
  while (root.endsWith('/')) root = root.slice(0, -1)
  const samePath = (left: string, right: string) => {
    const value = slashPath(left)
    return right.slice(1, 3) === ':/' ? value.toLowerCase() === right.toLowerCase() : value === right
  }
  let changed = false
  const renamed = entries.map((entry): RecentFileTarget => {
    if (entry.kind === 'project' && entry.project.id === project.id && entry.visit.path === rename.from) {
      changed = true
      return { ...entry, visit: { ...entry.visit, path: rename.path, name: rename.name } }
    }
    if (entry.kind === 'filesystem' && root && samePath(entry.path, root + '/' + rename.from)) {
      changed = true
      return { ...entry, path: root + '/' + rename.path, name: rename.name }
    }
    return entry
  })
  if (!changed) return entries
  const keys = new Set<string>()
  const next = renamed.filter(item => {
    const key = recentTargetKey(item)
    if (keys.has(key)) return false
    keys.add(key)
    return true
  })
  // Rename updates a recent reference, but does not count as a browse.
  try { localStorage.setItem(ownerHistoryKey(owner), JSON.stringify(next)) } catch { /* usable in memory */ }
  return next
}
