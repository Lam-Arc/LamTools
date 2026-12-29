import { describe, expect, it } from 'vitest'
import { createLibraryPreviewData } from '../src/design-system/libraryPreviewData'

// user:“交互测试”+(示例中的增删改查只影响独立内存，重新创建时恢复初始状态)。
describe('isolated library preview data', () => {
  it('supports memory file and folder operations with descendants', async () => {
    const { memoryRpc } = createLibraryPreviewData()
    await memoryRpc('memory.mkdir', { path: '项目' })
    await memoryRpc('memory.write', { path: '项目/笔记.md', content: '内容' })
    await memoryRpc('memory.rename', { path: '项目', new_path: '归档' })
    expect((await memoryRpc('memory.read', { path: '归档/笔记.md' })).content).toBe('内容')
    await memoryRpc('memory.delete', { path: '归档' })
    expect((await memoryRpc('memory.tree')).entries).not.toContainEqual(expect.objectContaining({ path: '归档/笔记.md' }))
    expect((await createLibraryPreviewData().memoryRpc('memory.tree')).entries).toContainEqual(expect.objectContaining({ path: '示例记忆.md' }))
  })
  it('supports plan creation, editing, moving, favorites, renaming and deletion', async () => {
    const { client } = createLibraryPreviewData()
    await client.createPlanLibraryFolder('sample', '工作')
    const created = (await client.createPlanLibraryFile('sample', '测试', '')).entry
    await client.writeFile('sample', created.path, '正文')
    const moved = (await client.movePlanLibraryFile('sample', created.path, '工作')).entry
    const favorite = (await client.favoritePlanLibraryFile('sample', moved.path, true)).entry
    expect(favorite.favorite).toBe(true)
    const renamed = (await client.renamePlanLibraryFile('sample', moved.path, '新名称')).entry
    expect((await client.readFile('sample', renamed.path)).content).toBe('正文')
    await client.deletePlanLibraryFile('sample', renamed.path)
    await client.deletePlanLibraryFolder('sample', '方案/工作')
    const result = await client.listPlanLibrary('sample')
    expect(result.entries.some(item => item.path === renamed.path)).toBe(false)
    expect(result.folders.some(item => item.dir === '工作')).toBe(false)
  })
})

it('uses the current native index contract and transitions partial coverage without touching files', async () => {
  const { localFilesRpc, setNativeCatalogState } = createLibraryPreviewData()
  expect(await localFilesRpc('libraryfs.status')).toMatchObject({ engine: 'native', state: 'ready' })
  const full = await localFilesRpc('libraryfs.search', { query: '' })
  expect(full).toMatchObject({ engine: 'native', source: 'local', total_exact: true })
  setNativeCatalogState('indexing')
  expect(await localFilesRpc('libraryfs.status')).toMatchObject({ engine: 'native', state: 'indexing' })
  expect(await localFilesRpc('libraryfs.search', { query: '' })).toMatchObject({ total: null, total_exact: false })
  setNativeCatalogState('partial')
  expect(await localFilesRpc('libraryfs.status')).toMatchObject({ engine: 'native', state: 'partial', can_start: true })
  expect(await localFilesRpc('libraryfs.start_engine')).toMatchObject({ started: true })
  expect(await localFilesRpc('libraryfs.status')).toMatchObject({ engine: 'native', state: 'indexing' })
  setNativeCatalogState('ready')
  const docs = await localFilesRpc('libraryfs.search', { kinds: ['document'] })
  expect(docs.items).toHaveLength(1)
  expect(await localFilesRpc('libraryfs.search', { query: 'not-present-123' })).toMatchObject({ items: [], total: 0, total_exact: true })
  setNativeCatalogState('offline')
  await expect(localFilesRpc('libraryfs.status')).rejects.toThrow()
  setNativeCatalogState('ready')
  expect(await localFilesRpc('libraryfs.status')).toMatchObject({ state: 'ready' })
})
it('persists favorites, metadata and manual collections only within the preview', async () => {
  const { localFilesRpc: rpc } = createLibraryPreviewData()
  const files = (await rpc('libraryfs.search', { query: '' })).items as Array<{path:string}>
  const path = files[0].path
  const updated = await rpc('libraryfs.asset.update', {path, favorite:true, rating:4, add_tags:['fixture']})
  const asset = updated.asset as {asset_id:string}
  expect(asset).toMatchObject({path, favorite:true, rating:4, tags:['fixture']})
  expect((await rpc('libraryfs.preview', {path})).asset).toMatchObject({asset_id:asset.asset_id, favorite:true})
  expect((await rpc('libraryfs.asset.list', {favorite_only:true, rating_min:4, tags:['fixture']})).assets).toEqual([expect.objectContaining({asset_id:asset.asset_id})])
  const created = await rpc('libraryfs.collection.create', {name:'Fixture collection', kind:'manual'})
  const collection = created.collection as {collection_id:string}
  expect(await rpc('libraryfs.collection.add',{collection_id:collection.collection_id,paths:[path]})).toMatchObject({added:1,assets:1})
  expect(await rpc('libraryfs.collection.add',{collection_id:collection.collection_id,paths:[path]})).toMatchObject({added:0,assets:1})
  expect((await rpc('libraryfs.collection.list')).collections).toContainEqual(expect.objectContaining({collection_id:collection.collection_id,count:1}))
  expect((await rpc('libraryfs.collection.items',{collection_id:collection.collection_id})).items).toEqual([expect.objectContaining({path,asset:expect.objectContaining({asset_id:asset.asset_id})})])
  expect(await rpc('libraryfs.asset.forget',{asset_ids:[asset.asset_id]})).toMatchObject({deleted:1})
  expect((await rpc('libraryfs.collection.items',{collection_id:collection.collection_id})).items).toEqual([])
  expect((await rpc('libraryfs.search',{query:''})).items).toContainEqual(expect.objectContaining({path}))
  expect((await createLibraryPreviewData().localFilesRpc('libraryfs.collection.list')).collections).toEqual([])
})

it('does not silently report unsupported preview mutations as success', async () => {
  const {localFilesRpc:rpc} = createLibraryPreviewData()
  await expect(rpc('libraryfs.file.operate',{op:'unsupported',paths:['C:/fake.txt']})).rejects.toThrow()
})
it('filters smart collections and forgets one asset without dropping unrelated records', async () => {
  const {localFilesRpc:rpc} = createLibraryPreviewData()
  const rows = (await rpc('libraryfs.search')).items as Array<{path:string,kind:string}>
  const first = rows[0], second = rows[1]
  const a = (await rpc('libraryfs.asset.update',{path:first.path,favorite:true})).asset as {asset_id:string}
  const b = (await rpc('libraryfs.asset.update',{path:second.path,favorite:true})).asset as {asset_id:string}
  const collection = (await rpc('libraryfs.collection.create',{name:'Documents',kind:'smart',query:{kinds:[first.kind]}})).collection as {collection_id:string}
  expect((await rpc('libraryfs.collection.items',{collection_id:collection.collection_id})).items).toEqual([expect.objectContaining({path:first.path})])
  await expect(rpc('libraryfs.collection.add',{collection_id:collection.collection_id,paths:[second.path]})).rejects.toThrow()
  await rpc('libraryfs.asset.forget',{asset_ids:[a.asset_id]})
  expect((await rpc('libraryfs.asset.list',{favorite_only:true})).assets).toContainEqual(expect.objectContaining({asset_id:b.asset_id}))
})

it('executes file operations only on the in-memory catalog and preserves asset identity', async () => {
  const {localFilesRpc:rpc} = createLibraryPreviewData()
  const source = 'C:/示例/预算.csv'
  const dir = 'C:/示例/QA'
  const asset = (await rpc('libraryfs.asset.update',{path:source,favorite:true,rating:4})).asset as {asset_id:string}
  expect(await rpc('libraryfs.file.operate',{op:'mkdir',paths:[dir]})).toMatchObject({ok:1})
  expect(await rpc('libraryfs.file.operate',{op:'copy',paths:[source],target_dir:dir})).toMatchObject({ok:1})
  expect(await rpc('libraryfs.file.operate',{op:'copy',paths:[source],target_dir:dir,conflict:'rename'})).toMatchObject({ok:1,items:[{target:dir+'/预算 (1).csv',decision:'renamed'}]})
  expect((await rpc('libraryfs.browse',{path:dir})).entries).toEqual(expect.arrayContaining([expect.objectContaining({name:'预算.csv',asset:null}),expect.objectContaining({name:'预算 (1).csv',asset:null})]))
  expect(await rpc('libraryfs.file.operate',{op:'rename',paths:[source],new_name:'新预算.csv'})).toMatchObject({ok:1})
  const renamed = 'C:/示例/新预算.csv'
  expect((await rpc('libraryfs.preview',{path:renamed})).asset).toMatchObject({asset_id:asset.asset_id,rating:4})
  expect(await rpc('libraryfs.file.operate',{op:'move',paths:[renamed],target_dir:dir})).toMatchObject({ok:1})
  const moved = dir+'/新预算.csv'
  expect((await rpc('libraryfs.preview',{path:moved})).asset).toMatchObject({asset_id:asset.asset_id,favorite:true})
  expect(await rpc('libraryfs.file.operate',{op:'delete',paths:[moved]})).toMatchObject({failed:1})
  expect(await rpc('libraryfs.file.operate',{op:'trash',paths:[moved]})).toMatchObject({ok:1})
  expect((await rpc('libraryfs.asset.list')).assets).toContainEqual(expect.objectContaining({asset_id:asset.asset_id,missing:true,path:moved}))
  expect((await rpc('libraryfs.browse',{path:dir})).entries).not.toContainEqual(expect.objectContaining({path:moved}))
  expect(await rpc('libraryfs.file.operate',{op:'touch',paths:[dir+'/空文件.txt']})).toMatchObject({ok:1})
  expect(await rpc('libraryfs.file.operate',{op:'touch',paths:[dir+'/空文件.txt']})).toMatchObject({skipped:1})
  expect(await rpc('libraryfs.file.operate',{op:'rename',paths:[dir],new_name:'Archive'})).toMatchObject({ok:1})
  expect((await rpc('libraryfs.browse',{path:'C:/示例/Archive'})).entries).toContainEqual(expect.objectContaining({name:'空文件.txt'}))
  expect(await rpc('libraryfs.file.operate',{op:'copy',paths:['C:/示例/Archive'],target_dir:'C:/示例/Archive'})).toMatchObject({failed:1})
  expect(await rpc('libraryfs.file.operate',{op:'delete',paths:['C:/示例/Archive'],confirm:true})).toMatchObject({ok:1})
  expect((await rpc('libraryfs.search',{query:'空文件'})).items).toEqual([])
  expect((await createLibraryPreviewData().localFilesRpc('libraryfs.preview',{path:source})).name).toBe('预算.csv')
})

it('rejects a different file when relinking and preserves metadata on the matching simulated file', async () => {
  const {localFilesRpc:rpc}=createLibraryPreviewData()
  await expect(rpc('libraryfs.asset.relink',{asset_id:'gallery-offline',path:'C:/示例/无法读取的图片.png'})).rejects.toThrow()
  const recovered=await rpc('libraryfs.asset.relink',{asset_id:'gallery-offline',path:'E:/恢复位置/海报.png'})
  expect(recovered.asset).toMatchObject({asset_id:'gallery-offline',missing:false,favorite:true,rating:5,path:'E:/恢复位置/海报.png'})
  expect((await rpc('libraryfs.preview',{path:'E:/恢复位置/海报.png'})).asset).toMatchObject({asset_id:'gallery-offline'})
})