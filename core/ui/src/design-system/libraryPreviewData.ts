import type { CoreProjectClient } from '@/projects/client'

export type NativeCatalogPreviewState = 'ready' | 'indexing' | 'partial' | 'offline'

// user:“交互测试”+(展厅文件和目录仅存于独立内存，所有操作均不触及真实项目)。
export function createLibraryPreviewData({ bundledSearch = false, officeSample, nativeIconSample = false }: {
  bundledSearch?: boolean
  officeSample?: { id: string; size: number }
  nativeIconSample?: boolean
} = {}) {
  let searchReady = !bundledSearch
  let nativeState: NativeCatalogPreviewState = 'ready'
  const setNativeCatalogState = (state: NativeCatalogPreviewState) => { nativeState = state }
  const nativeMessages = {
    ready: '本机索引已就绪',
    indexing: '正在建立或更新本机索引，可先搜索已建立部分',
    partial: '部分索引已停止，可重试；已建立的结果仍可查看',
    offline: 'Offline fixture',
  }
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
  type PreviewAsset = {
    asset_id: string; path: string; name: string; display_name?: string; rating: number;
    favorite: boolean; tags: string[]; missing: boolean; identity_kind: string;
    note?: string; extension?: string; size?: number;
  }
  let localAssets: PreviewAsset[] = [{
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
  let nextFileId = 0
  let nextCollectionId = 0
  const collections = new Map<string, { collection_id: string; name: string; kind: string; query: Record<string, unknown>; members: Set<string> }>()
  // All operations below are virtual. The preview never calls a native filesystem API.
  type SampleFile = {path:string; name:string; extension:string; size:number; kind:string; is_dir?:boolean; directory?:string; modified_at?:string}
  type SampleNode = {file:SampleFile; identity:string; indexed:boolean; contentId:string}
  const normalizeSamplePath = (path: string) => path.replaceAll('\\', '/').replace(/\/+$/, '').toLowerCase()
  const samePath = (left: string, right: string) => normalizeSamplePath(left) === normalizeSamplePath(right)
  const portable = (path:string) => path.replaceAll('\\','/').replace(/\/+$/, '')
  const parentOf = (path:string) => portable(path).replace(/\/[^/]+$/, '')
  const basename = (path:string) => portable(path).split('/').at(-1) || ''
  const childOf = (path:string, parent:string) => normalizeSamplePath(path).startsWith(normalizeSamplePath(parent)+'/')
  const validName = (name:string) => Boolean(name.trim()) && name!=='.' && name!=='..' && !/[\\/:*?"<>|]/.test(name)
  const nodes = new Map<string,SampleNode>()
  const roots = [...exampleRoots.map(root=>root.path), '\\\\示例电脑\\共享\\']
  let nextIdentity = 0
  const put = (file:SampleFile,indexed:boolean,identity='sample-file-'+(++nextIdentity),contentId=identity) =>
    nodes.set(normalizeSamplePath(file.path),{file,identity,indexed,contentId})
  const addFolder = (path:string,indexed=false) => put(exampleFolder(path,basename(path),parentOf(path)),indexed)
  addFolder('C:\\示例')
  addFolder('C:\\示例笔记')
  addFolder(iconFolder)
  addFolder('E:/恢复位置')
  addFolder('C:/示例/备份')
  for(const file of exampleFiles) put(file,true)
  for(const file of iconFiles) put(file,false)
  // The offline sample has a known original identity at a new, discoverable path.
  put({path:'E:/恢复位置/海报.png',name:'海报.png',extension:'png',size:2048,kind:'image'},false,'gallery-offline')
  for(const file of exampleFiles.slice(0,2)){
    const path='C:/示例/备份/'+file.name
    put({...file,path,directory:'C:/示例/备份'},false,undefined,nodes.get(normalizeSamplePath(file.path))!.contentId)
  }
  const assetIdentities=new Map<string,string>([['gallery-offline','gallery-offline']])
  const findNode = (path:string) => nodes.get(normalizeSamplePath(path))
  const findFile = (path: string) => findNode(path)?.file
  const findAsset = (path: string) => localAssets.find(asset => !asset.missing && samePath(asset.path,path) && assetIdentities.get(asset.asset_id)===findNode(path)?.identity)
  const withAsset = <T extends {path: string}>(file: T) => ({...file, asset: findAsset(file.path) ?? null})
  const requireAsset = (path: string): PreviewAsset => {
    const existing = findAsset(path)
    if (existing) return existing
    const node=findNode(path)
    if (!node) throw new Error('示例文件不存在')
    // The recovered original is already registered, but still requires explicit relinking.
    if (localAssets.some(asset=>asset.missing && assetIdentities.get(asset.asset_id)===node.identity)) throw new Error('请先重新关联原资产')
    const file = node.file
    const asset = { asset_id: 'sample-asset-' + (++nextFileId), path: file.path, name: file.name,
      display_name: file.name, extension: file.extension, size: file.size, favorite:false, rating:0,
      tags:[], note:'', missing:false, identity_kind:'fileid' }
    localAssets.push(asset)
    assetIdentities.set(asset.asset_id,node.identity)
    return asset
  }
  const indexedFiles = () => [...nodes.values()].filter(node=>node.indexed).map(node=>node.file)
  const isDirectory = (path:string) => roots.some(root=>samePath(root,path)) || Boolean(findFile(path)?.is_dir)
  const descendants = (path:string) => [...nodes.values()].filter(node=>samePath(node.file.path,path)||childOf(node.file.path,path))
  const removeNode = (node:SampleNode) => {
    nodes.delete(normalizeSamplePath(node.file.path))
    for(const asset of localAssets) if(assetIdentities.get(asset.asset_id)===node.identity) asset.missing=true
  }
  const classify = (extension:string) => ['png','jpg','jpeg','gif','webp','svg'].includes(extension)?'image'
    : ['zip','rar','7z','tar'].includes(extension)?'archive'
    : ['wav','mp3','flac','ogg'].includes(extension)?'audio'
    : ['mp4','mkv','mov','webm'].includes(extension)?'video'
    : ['csv','txt','md','pdf','docx','xlsx','xls','json'].includes(extension)?'document':'other'
  function operateFiles(params:Record<string,unknown>) {
    const op=String(params.op)
    if(!['mkdir','touch','rename','copy','move','trash','delete'].includes(op)) throw new Error('体验站暂未模拟此操作: '+op)
    type Result={path:string;status:'ok'|'skipped'|'failed';target?:string;decision?:string;message?:string}
    const paths=Array.isArray(params.paths)?params.paths.map(String):[]
    const result:Result[]=[]
    const fail=(path:string,message:string)=>result.push({path,status:'failed',message})
    const skip=(path:string,message:string)=>result.push({path,status:'skipped',message})
    if(!paths.length) fail('','没有选中文件')
    else if(op==='rename' && paths.length!==1) fail('','重命名一次只能处理一个文件')
    else if(op==='delete' && params.confirm!==true) fail('','永久删除需要明确确认')
    else for(const rawPath of paths){
      const path=portable(rawPath)
      const node=findNode(path)
      if(op==='mkdir'||op==='touch'){
        if(!isDirectory(parentOf(path))||!validName(basename(path))) {fail(path,'目标目录不存在或名称无效');continue}
        if(node){ if(op==='mkdir'&&node.file.is_dir) result.push({path,status:'ok'});else if(op==='touch') skip(path,'文件已存在');else fail(path,'同名文件已存在');continue }
        if(op==='mkdir') addFolder(path,true)
        else {const name=basename(path);const extension=name.includes('.')?name.split('.').at(-1)!.toLowerCase():''
          put({path,name,extension,size:0,kind:classify(extension),directory:parentOf(path)},true)}
        result.push({path,status:'ok'});continue
      }
      if(!node){fail(path,'示例文件不存在');continue}
      if(op==='trash'||op==='delete'){
        descendants(path).forEach(removeNode);result.push({path,status:'ok'});continue
      }
      const dir=op==='rename'?parentOf(path):portable(String(params.target_dir||''))
      const name=op==='rename'?String(params.new_name||'').trim():node.file.name
      if(!validName(name)||!isDirectory(dir)){fail(path,'目标目录不存在或名称无效');continue}
      if(op==='move'&&samePath(parentOf(path),dir)){skip(path,'已在目标目录');continue}
      if(node.file.is_dir&&(samePath(path,dir)||childOf(dir,path))){fail(path,'目标目录位于源文件夹内');continue}
      let target=dir+'/'+name,decision='ok'
      if(op==='rename'&&samePath(path,target)){result.push({path,target:path,status:'ok'});continue}
      if(findNode(target)){
        if(params.conflict==='skip'){skip(path,'目标已存在，已跳过');continue}
        if(params.conflict==='overwrite'){
          const existing=findNode(target)!
          if(existing.identity===node.identity){skip(path,'源和目标是同一个文件');continue}
          if(existing.file.is_dir||node.file.is_dir){fail(path,'只能覆盖普通文件');continue}
          removeNode(existing);decision='overwrite'
        }else{
          const dot=node.file.is_dir?-1:name.lastIndexOf('.')
          const stem=dot>0?name.slice(0,dot):name,suffix=dot>0?name.slice(dot):''
          let n=1
          do {target=dir+'/'+stem+' ('+(n++)+')'+suffix} while(findNode(target))
          decision='renamed'
        }
      }
      const children=descendants(path)
      if(op!=='copy') for(const entry of children) nodes.delete(normalizeSamplePath(entry.file.path))
      for(const entry of children){
        const next=target+portable(entry.file.path).slice(path.length)
        const newName=basename(next)
        const extension=entry.file.is_dir?'':newName.includes('.')?newName.split('.').at(-1)!.toLowerCase():''
        const file={...entry.file,path:next,name:newName,directory:parentOf(next),extension,kind:entry.file.is_dir?'folder':classify(extension)}
        put(file,true,op==='copy'?undefined:entry.identity,entry.contentId)
        if(op!=='copy') for(const asset of localAssets) if(assetIdentities.get(asset.asset_id)===entry.identity){
          Object.assign(asset,{path:next,name:newName,extension,missing:false})
        }
      }
      result.push({path,target,status:'ok',decision})
    }
    return {items:result,ok:result.filter(item=>item.status==='ok').length,
      skipped:result.filter(item=>item.status==='skipped').length,failed:result.filter(item=>item.status==='failed').length}
  }
  const collectionPublic = (record: NonNullable<ReturnType<typeof collections.get>>) => ({
    collection_id: record.collection_id, name: record.name, kind: record.kind,
    query: clone(record.query), count: record.members.size,
  })
  const requireCollection = (id: unknown) => {
    const record = collections.get(String(id))
    if (!record) throw new Error('示例集合不存在')
    return record
  }
  const page = <T>(items: T[], params: Record<string, unknown>) => {
    const offset = Math.max(0, Number(params.offset || 0))
    const limit = Math.max(1, Number(params.limit || 100))
    return {items: clone(items.slice(offset, offset + limit)), total:items.length, has_more:offset+limit<items.length}
  }
  const assetMatches = (asset: PreviewAsset, params: Record<string, unknown>) =>
    (!params.favorite_only || asset.favorite) && asset.rating >= Number(params.rating_min || 0)
    && (!Array.isArray(params.tags) || params.tags.every(tag => asset.tags.includes(String(tag))))
    && (!params.query || [asset.name, asset.display_name, asset.note, ...asset.tags].join(' ').toLowerCase().includes(String(params.query).toLowerCase()))
    && (!Array.isArray(params.kinds) || !params.kinds.length || params.kinds.includes(findFile(asset.path)?.kind ?? 'image'))
  const assetItem = (asset: PreviewAsset) => ({...(asset.missing?{}:findFile(asset.path)), path:asset.path, name:asset.name,
    directory:parentOf(asset.path), kind:asset.missing?classify(asset.extension||basename(asset.path).split('.').at(-1)||''):findFile(asset.path)?.kind ?? 'image', missing:asset.missing, asset})
  async function localFilesRpc(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    if (!bundledSearch && nativeState === 'offline') throw new Error('Preview connection unavailable')
    switch (method) {
      // user:“随包分发”+(展厅模拟首次启用与就绪，不执行本机安装)。
      case 'libraryfs.status':
        if (!bundledSearch) return {
          engine: 'native', state: nativeState, available: true, can_start: true,
          search_available: true, message: nativeMessages[nativeState],
          indexed_items: nativeState === 'ready' ? indexedFiles().length : Math.min(2, indexedFiles().length),
        }
        return searchReady ? { state: 'ready', available: true } : {
          state: 'not_running', available: false, can_start: true, bundled_setup: true,
          message: '全盘搜索尚未启用', hint: 'Sunday 已随附 Everything。启用时需要一次 Windows 管理员授权。',
        }
      case 'libraryfs.start_engine':
        if (!bundledSearch) { nativeState = 'indexing'; return { started: true } }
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
        if (!isDirectory(path)) return { path, parent:'', entries:[], error:'示例目录不存在' }
        const entries=[...nodes.values()].map(node=>node.file).filter(file=>samePath(parentOf(file.path),path)).map(withAsset)
        if(samePath(path,'\\\\示例电脑\\共享\\')) entries.push(withAsset(exampleFolder(exampleRoots[2].path,'资料',path)))
        const parent=samePath(path,exampleRoots[2].path)?'\\\\示例电脑\\共享\\':roots.some(root=>samePath(root,path))?'':parentOf(path)
        const result=page(entries,params)
        return {path,parent,entries:result.items,total:result.total,has_more:result.has_more}
      }
      case 'libraryfs.search': {
        const query = String(params.query || '').toLowerCase()
        const kinds = Array.isArray(params.kinds) ? params.kinds : []
        const scope = String(params.scope || '').replaceAll('\\', '/').toLowerCase()
        const indexed = indexedFiles()
        const available = !bundledSearch && nativeState !== 'ready' ? indexed.slice(0, 2) : indexed
        const items = available.filter(file => file.name.toLowerCase().includes(query)
          && (!kinds.length || kinds.includes(file.kind))
          && (!scope || samePath(file.path,scope) || childOf(file.path,scope))
          && (!params.only_assets || !!findAsset(file.path))
          && (!(params.favorite_only || params.rating_min || (Array.isArray(params.tags) && params.tags.length))
            || (!!findAsset(file.path) && assetMatches(findAsset(file.path)!, params)))).map(withAsset)
        if (!bundledSearch) {
          const offset = Math.max(0, Number(params.offset || 0))
          const limit = Math.max(1, Number(params.limit || 60))
          const exact = nativeState === 'ready'
          return { items: clone(items.slice(offset, offset + limit)), engine: 'native', source: 'local',
            total: exact ? items.length : null, total_exact: exact, has_more: offset + limit < items.length,
            search_notice: exact ? '' : nativeMessages[nativeState] }
        }
        // user:“避免让用户觉得不稳定”+(展厅未启用索引时仍能搜，明确显示范围。)
        if (!searchReady) return {
          items, source: 'local', total: null, total_exact: false, has_more: false,
          search_notice: '内置搜索 · 仅搜索了部分本机位置，可在筛选中指定目录', index_error: 'not_running',
        }
        return { items, total: items.length, source: 'everything' }
      }
      case 'libraryfs.duplicates': {
        const groupsByContent=new Map<string,SampleFile[]>()
        const scope=String(params.path||'')
        for(const node of nodes.values()) if(!node.file.is_dir&&(!scope||childOf(node.file.path,scope))){
          const key=node.contentId
          groupsByContent.set(key,[...(groupsByContent.get(key)||[]),node.file])
        }
        const items=[...groupsByContent.values()].flatMap((records,index)=>records.length>1?records.map(file=>({...withAsset(file),directory:parentOf(file.path),duplicate_group:String(index+1)})):[])
        const groups=new Set(items.map(item=>item.duplicate_group)).size
        return {groups,total_groups:groups,items}
      }
      case 'libraryfs.preview': {
        const path=String(params.path||'')
        const original=findFile(path)
        if(!original) return {error:'找不到示例文件'}
        const file=withAsset(original)
        if(file.is_dir||file.extension==='xls'||file.kind==='image') return file
        if(!file.size) return {...file,text:'',rows:[]}
        return file.extension==='csv'
          ? {...file, rows:[['项目','金额'],['教材','120'],['设备','800']],text_encoding:'UTF-8'}
          : file.kind==='archive'
            ? {...file,entries:[{name:'文档/',size:0,is_dir:true},{name:'文档/说明.md',size:120,is_dir:false}]}
            : file
      }
      case 'libraryfs.file.operate': return operateFiles(params)
      case 'libraryfs.asset.relink': {
        const asset=localAssets.find(record=>record.asset_id===String(params.asset_id))
        const node=findNode(String(params.path))
        if(!asset||!node||assetIdentities.get(asset.asset_id)!==node.identity) throw new Error('这个文件与原来的资产不是同一份文件，不能直接关联')
        Object.assign(asset,{path:node.file.path,name:node.file.name,extension:node.file.extension,size:node.file.size,missing:false})
        node.indexed=true
        return {asset:clone(asset)}
      }
      case 'libraryfs.asset.get': return {path: String(params.path), asset: clone(findAsset(String(params.path)) ?? null)}
      case 'libraryfs.asset.update': {
        const asset = requireAsset(String(params.path))
        if (typeof params.favorite === 'boolean') asset.favorite = params.favorite
        if (typeof params.rating === 'number') asset.rating = Math.max(0, Math.min(5, Math.round(params.rating)))
        if (typeof params.display_name === 'string') asset.display_name = params.display_name
        if (typeof params.note === 'string') asset.note = params.note
        if (Array.isArray(params.tags)) asset.tags = params.tags.map(String)
        if (Array.isArray(params.add_tags)) asset.tags = [...new Set([...asset.tags, ...params.add_tags.map(String)])]
        if (Array.isArray(params.remove_tags)) asset.tags = asset.tags.filter(tag => !(params.remove_tags as unknown[]).includes(tag))
        return {asset:clone(asset)}
      }
      case 'libraryfs.asset.link': return {asset_id: requireAsset(String(params.path)).asset_id}
      case 'libraryfs.asset.list': {
        const result = page(localAssets.filter(asset => assetMatches(asset, params)), params)
        return {assets:result.items,total:result.total,has_more:result.has_more}
      }
      case 'libraryfs.asset.forget': {
        const ids = new Set(Array.isArray(params.asset_ids) ? params.asset_ids.map(String) : [])
        const before = localAssets.length
        localAssets = localAssets.filter(asset => !ids.has(asset.asset_id))
        for(const id of ids) assetIdentities.delete(id)
        for (const collection of collections.values()) for (const id of ids) collection.members.delete(id)
        return {deleted:before-localAssets.length}
      }
      case 'libraryfs.collection.list': return {collections:[...collections.values()].map(collectionPublic)}
      case 'libraryfs.collection.create': {
        const name = String(params.name || '').trim()
        if (!name) throw new Error('请输入集合名称')
        const collection_id = 'sample-collection-' + (++nextCollectionId)
        const record = {collection_id,name,kind:params.kind==='smart'?'smart':'manual',
          query:clone((params.query && typeof params.query==='object' ? params.query : {}) as Record<string,unknown>),members:new Set<string>()}
        collections.set(collection_id,record)
        return {collection:collectionPublic(record)}
      }
      case 'libraryfs.collection.items': {
        const record = requireCollection(params.collection_id)
        if (record.kind === 'smart') return {...collectionPublic(record), ...await localFilesRpc('libraryfs.search', {...record.query, offset:params.offset, limit:params.limit})}
        return {...collectionPublic(record), ...page(localAssets.filter(asset => record.members.has(asset.asset_id)).map(assetItem),params)}
      }
      case 'libraryfs.collection.add': {
        const record = requireCollection(params.collection_id)
        if (record.kind !== 'manual') throw new Error('智能集合不支持手动添加')
        const before = record.members.size
        const paths = Array.isArray(params.paths) ? params.paths.map(String).filter(path => !!findFile(path)) : []
        for (const path of paths) record.members.add(requireAsset(path).asset_id)
        return {added:record.members.size-before,assets:paths.length}
      }
      case 'libraryfs.collection.remove': {
        const record = requireCollection(params.collection_id)
        const before = record.members.size
        for (const id of Array.isArray(params.asset_ids)?params.asset_ids:[]) record.members.delete(String(id))
        return {removed:before-record.members.size}
      }
      case 'libraryfs.collection.delete': return {deleted:collections.delete(String(params.collection_id))}
      case 'libraryfs.search.cancel': return {cancelled:true}
      case 'libraryfs.stat': {
        const file = findFile(String(params.path))
        if (!file) throw new Error('示例文件不存在')
        return {item:withAsset({...file, directory:file.path.replace(/[\\/][^\\/]+$/, '')})}
      }
      default: throw new Error('体验站暂未模拟此操作: ' + method)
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
  return { memoryRpc, localFilesRpc, notesRpc, client, setNativeCatalogState }
}
