import type { CoreProjectClient } from '@/projects/client'

// user:“交互测试”+(展厅文件和目录仅存于独立内存，所有操作均不触及真实项目)。
export function createLibraryPreviewData({ bundledSearch = false, officeSample, nativeIconSample = false }: {
  bundledSearch?: boolean
  officeSample?: { id: string; size: number }
  nativeIconSample?: boolean
} = {}) {
  let searchReady = !bundledSearch
  let memories = [
    { path: '示例记忆.md', is_dir: false, size: 220, modified: '', summary: '调研先明确问题和验收条件，再记录试验结果。', content: '# 示例记忆\n\n调研先明确问题和验收条件，再记录试验结果。\n\n## 方法\n\n先用最小范围验证核心假设。给每次试验保留一份可复查的记录，注明试验的环境、输入、输出和限制。回看时，把可重复的结果与临时观察分开。\n\n## 复用\n\n下次遇到相似问题时，从原有记录里找可重复的步骤。确认环境差异后，从最小的输入重新验证，并把新证据附回原记录。原始证据见 [[示例目录/调研记录|调研记录]]。' },
    { path: '示例目录', is_dir: true, size: 0, modified: '', summary: '', content: '' },
    { path: '示例目录/调研记录.md', is_dir: false, size: 36, modified: '', summary: '最小范围试验记录。', content: '# 调研记录\n\n记录环境、结果和限制。' },
  ]
  // user:“优化现有的，但是不加新功能”+(示例方案也要带版本，编辑器才能安全保存到当前预览。)
  let version = 0
  const nextRevision = () => 'preview-' + (++version)
  let entries = [{ name: '示例方案.md', path: '方案/示例方案.md', folder: '', title: '示例方案', status: 'draft', design_status: 'draft', impl_status: 'none', type: '', type_label: '未分类', topic: '', related: [] as string[], summary: '本地预览内容', favorite: false, size: 12, updated_at: 0, revision: nextRevision() }]
  let folders = [{ name: '示例目录', path: '方案/示例目录', dir: '示例目录', parent: '', count: 0 }]
  const contents = new Map([['方案/示例方案.md', '# 示例方案\n\n## 目标\n\n把资料库的预览入口收拢到同一个工作区。\n\n## 实施步骤\n\n先验证文件浏览，再验证阅读和编辑流程。\n\n## 验收\n\n检查目录导航、元数据与保存结果。']])
  entries.push({ ...entries[0], name: '实施联调.md', path: '方案/实施联调.md', title: '实施联调', summary: '验证工作区的阅读与编辑流程。', status: 'executing', design_status: 'active', impl_status: 'doing', revision: nextRevision() })
  contents.set('方案/实施联调.md', '# 实施联调\n\n## 验证\n\n- [x] 验证读取\n- [ ] 验证保存\n\n```md\n- [x] 示例语法\n```')
  let memoryCore = '优先保存可反复使用的偏好和决定。当前项目的实现细节保存在项目记忆中。'
  const clone = <T>(value: T): T => structuredClone(value)
  // user:“检查一遍是否均实现到位，并找出最大的问题修复”+(展厅可复现离线资产，文件操作只作用于模拟数据)。
  let localAssets = [{
    asset_id: 'gallery-offline', path: 'C:/示例/海报.png', name: '海报.png',
    rating: 5, favorite: true, tags: ['海报'], missing: true, identity_kind: 'fileid',
  }]
  // user:“包括 UI 什么的，你想改就改”+(展厅用两篇内存笔记验证阅读、编辑、链接和反链，不写磁盘)。
  const sampleNotes = new Map([
    ['索引.md', '# 索引\n\n这里链接到 [[项目记录|项目记录]]。'],
    ['项目记录.md', '# 项目记录\n\n支持编辑并保存这一份示例。'],
    ['项目/调研/调研摘记.md', '# 调研摘记\n\n## 观察\n\n先从已有资料中确认问题和范围。\n\n## 验证\n\n每篇笔记保留原文链接、做法和结果。'],
  ])
  const ideaNotes = new Map([
    ['读书清单.md', '# 读书清单\n\n## 最近阅读\n\n按主题整理摘记和待查出处。'],
  ])
  async function notesRpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    const path = String(params.path || '')
    const isIdeas = params.root === 'C:/灵感笔记'
    const groupNotes = isIdeas ? ideaNotes : sampleNotes
    if (method === 'libraryfs.notes.list') {
      const query = String(params.query || '')
      const notes = [...groupNotes].filter(([key, value]) => key.includes(query) || value.includes(query))
        .map(([key]) => ({ path: key, name: key.split('/').at(-1)!.replace(/\.md$/, '') }))
      return { root: isIdeas ? 'C:/灵感笔记' : 'C:/示例笔记', notes, folders: isIdeas ? [] : ['项目/调研'] }
    }
    if (method === 'libraryfs.notes.save') {
      if (!params.revision && groupNotes.has(path)) return { error: '示例笔记已存在' }
      groupNotes.set(path, String(params.content || ''))
      return { path, revision: 'sample' }
    }
    const content = groupNotes.get(path)
    if (content === undefined) return { error: '找不到示例笔记' }
    const linked = !isIdeas && sampleNotes.get('索引.md')?.includes('[[项目记录')
    return {
      path, content, revision: 'sample',
      links: linked && path === '索引.md' ? [{ target: '项目记录', label: '项目记录', kind: 'note', path: '项目记录.md' }] : [],
      backlinks: linked && path === '项目记录.md' ? [{ path: '索引.md', name: '索引' }] : [],
      graph: {
        revision: 1,
        nodes: ['索引', '项目记录'].map(name => ({ id: name + '.md', title: name, kind: 'note' })),
        edges: linked ? [{ id: 'index-project', source: '索引.md', target: '项目记录.md', type: 'wikilink' }] : [],
      },
    }
  }
  // user:“各类文件均能易用且美观的预览或编辑了吗”+(展厅以示例展示表格和压缩包，不读取真实文件)。
  const exampleFiles = [
    { path: 'C:/示例/预算.csv', name: '预算.csv', extension: 'csv', size: 42, kind: 'document' },
    { path: 'C:/示例/文档.zip', name: '文档.zip', extension: 'zip', size: 512, kind: 'archive' },
    // user:“有些无法正常预览”+(可在展厅验证原图和缩略图均不可读时的提示)。
    { path: 'C:/示例/无法读取的图片.png', name: '无法读取的图片.png', extension: 'png', size: 2048, kind: 'image' },
  ]
  const officeFile = { path: 'C:/示例/预算表.xls', name: '预算表.xls', extension: 'xls', size: 20480, kind: 'document' }
  if (officeSample) exampleFiles.push(officeFile)
  const nativeIconFile = { path: 'C:/示例/Sunday.exe', name: 'Sunday.exe', extension: 'exe', size: 32768, kind: 'other' }
  if (nativeIconSample) exampleFiles.push(nativeIconFile)
  // user:“修，如有类似问题都修”+(展厅能从示例磁盘返回本机，并沿面包屑查看共享目录)。
  const exampleRoots = [
    { path: 'C:\\', name: 'C:', kind: 'drive' },
    { path: 'E:\\', name: 'E:', kind: 'drive' },
    { path: '\\\\示例电脑\\共享\\资料', name: '示例共享', kind: 'place' },
  ]
  const exampleFolder = (path: string, name: string, directory: string) => ({
    path, name, directory, kind: 'folder', is_dir: true, size: 0, extension: '', modified_at: '',
  })
  // user:“就用这个吧”+(展厅覆盖程序、动态库和常见文档的 Fluent 实心图标)。
  const iconFolder = 'E:\\图标示例'
  const iconFiles = [
    ['应用程序.EXE', 'other'], ['动态库.dll', 'other'], ['扩展模块.pyd', 'other'],
    ['阅读.pdf', 'document'], ['文稿.docx', 'document'], ['数据.xlsx', 'document'],
    ['归档.zip', 'archive'], ['笔记.md', 'document'], ['图片.png', 'image'],
  ].map(([name, kind]) => ({
    path: `${iconFolder}\\${name}`, directory: iconFolder, name, kind, size: 2048,
    extension: name.split('.').at(-1)!.toLowerCase(), modified_at: '', is_dir: false,
  }))
  async function localFilesRpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    switch (method) {
      // user:“随包分发”+(展厅模拟首次启用与就绪，不执行本机安装)。
      case 'libraryfs.status':
        return searchReady ? { state: 'ready', available: true } : {
          state: 'not_running', available: false, can_start: true, bundled_setup: true,
          message: '全盘搜索尚未启用', hint: 'Sunday 已随附 Everything。启用时需要一次 Windows 管理员授权。',
        }
      case 'libraryfs.start_engine':
        searchReady = true
        return { started: true }
      case 'libraryfs.office.preview':
        return officeSample && params.path === officeFile.path ? { id: officeSample.id, size: officeSample.size } : { code: 'unavailable' }
      case 'libraryfs.thumbs': {
        // user:“如果那个文件有自己的图标，就直接用它自己的图标”+(展厅用 Sunday 自己的图标演示，不读取本机文件)。
        if (!nativeIconSample || !Array.isArray(params.paths) || !params.paths.includes(nativeIconFile.path)) return { items: [] }
        const { default: dataUrl } = await import('@/assets/sunday-app-icon-dark.png?inline')
        return { items: [{ path: nativeIconFile.path, mime: 'image/png', data: dataUrl.split(',')[1] }] }
      }
      case 'libraryfs.roots': return { roots: exampleRoots }
      case 'libraryfs.browse': {
        const path = String(params.path || '')
        if (!path) return { path: '', entries: [], roots: exampleRoots }
        if (path === 'C:\\') return { path, parent: '', entries: [
          exampleFolder('C:\\示例', '示例', path), exampleFolder('C:\\示例笔记', '示例笔记', path),
        ] }
        if (path === 'C:\\示例') return { path, parent: 'C:\\', entries: exampleFiles }
        if (path === 'E:\\') return { path, parent: '', entries: [exampleFolder(iconFolder, '图标示例', path)] }
        if (path === iconFolder) return { path, parent: 'E:\\', entries: iconFiles }
        if (path === '\\\\示例电脑\\共享\\') return {
          path, parent: '', entries: [exampleFolder(exampleRoots[2].path, '资料', path)],
        }
        if (path === exampleRoots[2].path) return { path, parent: '\\\\示例电脑\\共享\\', entries: [] }
        return { path, parent: '', entries: [] }
      }
      case 'libraryfs.search': {
        const query = String(params.query || '').toLowerCase()
        const items = exampleFiles.filter(file => file.name.toLowerCase().includes(query))
        // user:“避免让用户觉得不稳定”+(展厅未启用索引时仍能搜，明确显示范围。)
        if (!searchReady) return {
          items, source: 'local', total: null, total_exact: false, has_more: false,
          search_notice: '内置搜索 · 仅搜索了部分本机位置，可在筛选中指定目录', index_error: 'not_running',
        }
        return { items, total: items.length, source: 'everything' }
      }
      case 'libraryfs.duplicates':
        return {
          groups: 2,
          total_groups: 2,
          items: exampleFiles.slice(0, 2).flatMap((file, index) => [
            { ...file, directory: 'C:/示例', duplicate_group: String(index + 1) },
            { ...file, path: `C:/示例/副本/${file.name}`, directory: 'C:/示例/副本', duplicate_group: String(index + 1) },
          ]),
        }
      case 'libraryfs.preview': {
        const path = String(params.path || '')
        const original = exampleFiles.find(item => item.path === path.replace('/示例/副本/', '/示例/'))
        const file = original && { ...original, path }
        if (!file) return { error: '找不到示例文件' }
        if (file.path === officeFile.path) return file
        if (file.kind === 'image') return file
        return file.extension === 'csv'
          ? { ...file, rows: [['项目', '金额'], ['素材', '120'], ['制作', '800']], text_encoding: 'UTF-8' }
          : { ...file, entries: [{ name: '文档/', size: 0, is_dir: true }, { name: '文档/说明.md', size: 120, is_dir: false }] }
      }
      case 'libraryfs.asset.list': return { assets: clone(localAssets), total: localAssets.length }
      case 'libraryfs.asset.forget': localAssets = []; return { deleted: 1 }
      default: return {}
    }
  }
  const getEntry = (path: string) => { const entry = entries.find(item => item.path === path); if (!entry) throw new Error('示例方案不存在'); return entry }
  const markdownName = (name: string) => name.toLowerCase().endsWith('.md') ? name : `${name}.md`
  const pathFor = (folder: string, name: string) => `方案/${folder ? `${folder}/` : ''}${name}`
  const changePath = (path: string, folder: string, name: string) => {
    const entry = getEntry(path); const next = pathFor(folder, name)
    if (next !== path && entries.some(item => item.path === next)) throw new Error('示例名称已存在')
    contents.set(next, contents.get(path) ?? ''); if (next !== path) contents.delete(path)
    Object.assign(entry, { path: next, folder, name, title: name.replace(/\.md$/i, '') })
    return { entry: clone(entry) }
  }
  async function memoryRpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    const path = String(params.path ?? '')
    if (method === 'memory.projects') return { projects: Array.isArray(params.projects) ? params.projects : [] }
    if (method === 'memory.core.get') return {
      content: memoryCore,
      versions: [{ id: 'sample-version', modified: '2026-11-30 10:00' }],
      dream: { enabled: true, last_dream_at: '2026-11-30T10:00:00' },
    }
    if (method === 'memory.core.set') { memoryCore = String(params.content ?? ''); return {} }
    if (method === 'memory.tree') return { entries: clone(memories.map(({ content, ...entry }) => entry)) }
    const item = memories.find(entry => entry.path === path)
    if (method === 'memory.read') {
      if (!item || item.is_dir) throw new Error('示例记忆不存在')
      const source = memories.find(entry => entry.path === '示例记忆.md')
      const target = memories.find(entry => entry.path === '示例目录/调研记录.md')
      const linked = Boolean(target && source?.content.includes('[[示例目录/调研记录|调研记录]]'))
      return {
        path, content: item.content,
        ...(params.include_links ? {
          links: linked && item === source ? [{ kind: 'note', path: target!.path, target: '示例目录/调研记录', label: '调研记录' }] : [],
          backlinks: linked && item === target ? [{ path: source!.path, name: '示例记忆' }] : [],
        } : {}),
      }
    }
    if (method === 'memory.write') {
      if (item?.is_dir) throw new Error('目录不能作为文件写入')
      const content = String(params.content ?? '')
      if (item) { item.content = content; item.size = content.length }
      else memories.push({ path, is_dir: false, size: content.length, modified: '', summary: '', content })
      return { path }
    }
    if (method === 'memory.mkdir') { if (item) throw new Error('示例名称已存在'); memories.push({ path, is_dir: true, size: 0, modified: '', summary: '', content: '' }); return { path } }
    if (method === 'memory.delete') { if (!item) throw new Error('示例不存在'); memories = memories.filter(entry => entry.path !== path && !entry.path.startsWith(`${path}/`)); return {} }
    if (method === 'memory.rename') {
      const next = String(params.new_path ?? '')
      if (!item || memories.some(entry => entry.path === next)) throw new Error('示例不存在或名称已占用')
      memories = memories.map(entry => entry.path === path || entry.path.startsWith(`${path}/`) ? { ...entry, path: next + entry.path.slice(path.length) } : entry)
      return { path: next }
    }
    throw new Error('展厅示例不支持此操作')
  }
  const client = {
    list: async () => [],
    listPlanLibrary: async () => ({ dir: '方案', entries: clone(entries), folders: clone(folders.map(folder => ({ ...folder, count: entries.filter(entry => entry.folder === folder.dir || entry.folder.startsWith(`${folder.dir}/`)).length }))) }),
    readFile: async (_project: string, path: string) => {
      const { revision } = getEntry(path)
      return { path, content: contents.get(path) ?? '', revision }
    },
    writeFile: async (_project: string, path: string, content: string, expectedRevision?: string) => {
      const entry = getEntry(path)
      if (expectedRevision !== undefined && expectedRevision !== entry.revision) throw new Error('示例方案版本已变化，请重新打开')
      contents.set(path, content)
      entry.size = new TextEncoder().encode(content).length
      entry.revision = nextRevision()
      return { path, content, revision: entry.revision }
    },
    createPlanLibraryFile: async (_project: string, title: string, folder = '', type = '', topic = '') => {
      const name = markdownName(title); const path = pathFor(folder, name)
      if (entries.some(entry => entry.path === path)) throw new Error('示例名称已存在')
      const entry = { name, path, folder, title: name.replace(/\.md$/i, ''), status: 'draft', design_status: 'draft', impl_status: 'none', type, type_label: type || '未分类', topic, related: [] as string[], summary: '', favorite: false, size: 0, updated_at: 0, revision: nextRevision() }
      entries.push(entry); contents.set(path, ''); return { entry: clone(entry) }
    },
    setPlanLibraryMeta: async (_project: string, path: string, patch: Record<string, unknown>) => {
      const entry = getEntry(path)
      Object.assign(entry, patch)
      if (typeof patch.type === 'string') {
        entry.type = patch.type
        entry.type_label = patch.type || '未分类'
      }
      if (typeof patch.design_status === 'string') {
        entry.design_status = patch.design_status
        entry.status = patch.design_status === 'active' ? (entry.impl_status === 'accepted' ? 'done' : entry.impl_status === 'doing' || entry.impl_status === 'review' ? 'executing' : 'ready') : patch.design_status
      }
      if (typeof patch.impl_status === 'string') {
        entry.impl_status = patch.impl_status
        entry.status = entry.design_status === 'active' ? (entry.impl_status === 'accepted' ? 'done' : entry.impl_status === 'doing' || entry.impl_status === 'review' ? 'executing' : 'ready') : entry.design_status
      }
      return { entry: clone(entry) }
    },
    importPlanLibraryFile: async (_project: string, source: string, folder = '') => {
      const base = source.split(/[\/]/).pop() || '导入的方案.md'
      const name = markdownName(base.replace(/\.md$/i, '')); const path = pathFor(folder, name)
      if (entries.some(entry => entry.path === path)) throw new Error('示例名称已存在')
      const entry = { name, path, folder, title: name.replace(/\.md$/i, ''), status: 'draft', design_status: 'draft', impl_status: 'none', type: '', type_label: '未分类', topic: '', related: [] as string[], summary: '', favorite: false, size: 0, updated_at: 0, revision: nextRevision() }
      entries.push(entry); contents.set(path, '# 导入的示例'); return { entry: clone(entry) }
    },
    createPlanLibraryFolder: async (_project: string, dir: string) => {
      if (folders.some(folder => folder.dir === dir)) throw new Error('示例名称已存在')
      const name = dir.split('/').pop()!; const parent = dir.includes('/') ? dir.slice(0, dir.lastIndexOf('/')) : ''
      const folder = { name, path: `方案/${dir}`, dir, parent, count: 0 }; folders.push(folder); return { folder: clone(folder) }
    },
    deletePlanLibraryFile: async (_project: string, path: string) => { getEntry(path); entries = entries.filter(entry => entry.path !== path); contents.delete(path); return { deleted: path } },
    deletePlanLibraryFolder: async (_project: string, path: string) => { const folder = folders.find(item => item.path === path); if (!folder) throw new Error('示例目录不存在'); if (entries.some(entry => entry.folder === folder.dir || entry.folder.startsWith(`${folder.dir}/`)) || folders.some(item => item.parent === folder.dir)) throw new Error('示例目录不为空'); folders = folders.filter(item => item !== folder); return { deleted: path } },
    favoritePlanLibraryFile: async (_project: string, path: string, favorite: boolean) => { const entry = getEntry(path); entry.favorite = favorite; return { entry: clone(entry) } },
    renamePlanLibraryFile: async (_project: string, path: string, name: string) => changePath(path, getEntry(path).folder, markdownName(name)),
    movePlanLibraryFile: async (_project: string, path: string, folder: string) => changePath(path, folder, getEntry(path).name),
  } as unknown as CoreProjectClient
  return { memoryRpc, localFilesRpc, notesRpc, client }
}
