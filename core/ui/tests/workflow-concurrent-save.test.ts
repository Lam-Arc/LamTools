import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowView from '../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowView.vue'
import type { WorkflowDef } from '../../src/lamtools_core/plugins/bundled/workflow/ui/types'
import {
  workflowDefinitionToDocument, workflowDocumentToDefinition, type WorkflowDocumentSnapshot,
} from '../../src/lamtools_core/plugins/bundled/workflow/ui/document'

const api = vi.hoisted(() => ({
  getQueue: vi.fn(), getHumanTask: vi.fn(), cancel: vi.fn(),
  listGrouped: vi.fn(), getDocumentById: vi.fn(), saveDocument: vi.fn(), rename: vi.fn(), setExposed: vi.fn(),
  listTools: vi.fn(), objectInfo: vi.fn(), listQueue: vi.fn(), historyQueue: vi.fn(), listHumanTasks: vi.fn(),
  listActivations: vi.fn(), run: vi.fn(), enqueue: vi.fn(), exportComfyUi: vi.fn(), activate: vi.fn(),
}))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/api', async (original) => ({
  ...await original<typeof import('../../src/lamtools_core/plugins/bundled/workflow/ui/api')>(),
  createWorkflowApi: () => api,
}))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/resources', () => ({
  WORKFLOW_TEMPLATES: [], downloadJson: () => true, downloadWorkflowJson: () => true,
}))
vi.mock('../src/components/ChatThread.vue', () => ({ default: { template: '<div />' } }))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowCanvas.vue', () => ({ default: { template: '<div />' } }))
vi.mock('../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowInspector.vue', () => ({ default: { template: '<div />' } }))
vi.mock('../src/plugins/context', async () => {
  const { ref } = await import('vue')
  return {
    useCorePluginModeContext: () => ({
      requestRpc: vi.fn(), projects: ref([]), selectedProjectId: ref(null), selectedProject: ref(null),
      activeProjectId: ref(null), activeProject: ref(null), availableModels: ref([]), selectedModelId: ref(''),
      permissionPreset: ref(''), composerText: ref(''), lastEvent: ref(null),
      chat: { messages: ref([]), activeTurnRunning: ref(false), activeTurnId: ref(''), processExpandedIds: ref([]), lockedMessageIds: ref([]) },
      selectSession: vi.fn(), refreshSessions: vi.fn(), setRuntimeStatus: vi.fn(),
    }),
    usePluginModeRuntime: () => ({ register: () => () => {} }),
  }
})

function definition(id='A', description='', revision=1): WorkflowDef {
  return { id, name:id, description, nodes:[], edges:[], input_params:[], output_port:'', exposed:false,
    tool_name:'', work_root:'', map:'', created_at:'0', updated_at:String(revision), revision }
}
function deferred<T>() {
  let resolve!: (value:T)=>void, reject!: (reason:Error)=>void
  const promise = new Promise<T>((ok,fail)=>{resolve=ok;reject=fail})
  return {promise,resolve,reject}
}
type Editor = {
  selectedQueueItem: unknown
  selectedHumanTask: unknown
  inspectQueuedRun: (item: { queue_id: string, run_id: string }) => Promise<void>
  selectHumanTask: (taskId: string) => Promise<void>
  cancelWorkflowRun: () => Promise<void>
  workflows: WorkflowDef[]
  openWorkflowIds: string[]
  queueItems: { queue_id: string }[]
  humanTasks: { task_id: string }[]
  activations: { id: string }[]
  refreshQueue: () => Promise<void>
  refreshWorkflowActivations: () => Promise<void>
  refreshHumanTasks: () => Promise<void>
  workflowSwitchGuard: unknown
  workflowRun: unknown
  closeWorkflowTab: (id:string)=>Promise<void>
  workflowDefinition: WorkflowDef
  workflowDocumentState: WorkflowDocumentSnapshot
  workflowStatusText: string
  onWorkflowUpdate: (workflow:WorkflowDef)=>void
  saveWorkflow: (silent?:boolean)=>Promise<void>
  undoWorkflow: ()=>void
  redoWorkflow: ()=>void
  renameWorkflow: (name:string)=>Promise<void>
  toggleExpose: ()=>Promise<void>
  selectWorkflow: (id:string)=>Promise<void>
  resolveWorkflowSwitch: (choice:'discard'|'save')=>void
  runWorkflow: ()=>Promise<void>
  enqueueWorkflow: ()=>Promise<void>
  activateWorkflowTrigger: (id:string)=>Promise<void>
  exportWorkflowDefinition: (format:string)=>Promise<boolean>
  keepLocalAndRetryWorkflow: ()=>void
}

let close: ()=>void
let editor: Editor
beforeEach(async () => {
  vi.resetAllMocks()
  vi.useFakeTimers({toFake:['setTimeout','clearTimeout','setInterval','clearInterval']})
  api.listGrouped.mockResolvedValue({global:[definition(),definition('B')]})
  api.getDocumentById.mockImplementation(async (id:string)=>definition(id))
  for(const f of [api.listTools,api.listQueue,api.historyQueue,api.listHumanTasks,api.listActivations]) f.mockResolvedValue([])
  api.objectInfo.mockResolvedValue({})
  api.enqueue.mockResolvedValue({queue_id:'queued'})
  api.run.mockResolvedValue({run:{status:'completed',node_states:{}}})
  api.exportComfyUi.mockResolvedValue({})
  const wrapper = mount(WorkflowView, {shallow:true, global:{stubs:{Teleport:true}}})
  close = () => wrapper.unmount()
  await flushPromises()
  editor = wrapper.vm as unknown as Editor
  expect(editor.workflowDefinition?.id).toBe('A')
})
afterEach(()=>{close();vi.useRealTimers();vi.restoreAllMocks()})
const edit = (description:string)=>editor.onWorkflowUpdate({...editor.workflowDefinition,description})

function annotatedDocument() {
  const document = workflowDefinitionToDocument(definition('B'))
  document.canvas.annotations = [
    { id: 'n1', kind: 'note', text: 'one' },
    { id: 'n2', kind: 'comment', text: 'two', vendor: { flag: true } },
  ]
  return document
}

// user:“优化现有的，但是不加新功能”+(区分未投影画布与主动清空，未识别的扩展继续原样保留。)
it('retains the original V2 canvas when a caller omits the projection', () => {
  const original = annotatedDocument()
  const draft = workflowDocumentToDefinition(original)
  delete draft.canvas_elements
  expect(workflowDefinitionToDocument(draft).canvas).toEqual(original.canvas)
})

it('saves an explicitly cleared V2 canvas without deleting opaque records or metadata', () => {
  const original = annotatedDocument()
  const opaque = { kind: 'custom-sticker', id: 'vendor-only', metadata: { v: 2 } }
  original.canvas.annotations.push(opaque)
  original.canvas.groups = [{ id: 'g' }]
  original.canvas.reroutes = [{ id: 'r' }]
  Object.assign(original.canvas, { vendor_layout: { v: 3 } })
  const draft = workflowDocumentToDefinition(original)
  draft.canvas_elements = []
  const result = workflowDefinitionToDocument(draft)
  expect(result.canvas).toMatchObject({ groups: [], reroutes: [], annotations: [opaque], vendor_layout: { v: 3 } })
  expect(workflowDocumentToDefinition(result).canvas_elements).toEqual([])
  expect(original.canvas.annotations).toHaveLength(3)
})

it('keeps only surviving V2 records and their extensions even with positional ids', () => {
  const original = annotatedDocument()
  original.canvas.groups = [{ title: 'gone' }, { title: 'keep', vendor_group: true }]
  original.canvas.reroutes = [{ pos: [1, 1] }, { pos: [2, 2], linkIds: [5] }]
  const draft = workflowDocumentToDefinition(original)
  draft.canvas_elements = draft.canvas_elements?.filter(item => ['group-2', 'reroute-2', 'n2'].includes(item.id))
  const roundTrip = workflowDocumentToDefinition(workflowDefinitionToDocument(draft))
  expect(workflowDefinitionToDocument(roundTrip).canvas).toMatchObject({
    groups: [{ id: 'group-2', title: 'keep', vendor_group: true }],
    reroutes: [{ id: 'reroute-2', linkIds: [5] }],
    annotations: [{ id: 'n2', vendor: { flag: true } }],
  })
})

function acknowledge(draft: WorkflowDef) {
  const saved = workflowDefinitionToDocument(draft)
  saved.resource.revision += 1
  return workflowDocumentToDefinition(saved)
}

const parentKeys = ['parent_id', 'parentId', 'group_id', 'groupId', 'parent']

// user:“优化现有的，但是不加新功能”+(删除分组并保留便签后，重新打开时不能再从旧字段读回父级。)
it.each(parentKeys)('clears V2 %s when deleting a group, including after undo and redo', async key => {
  const original = annotatedDocument()
  original.canvas.groups = [{ id: 'P', vendor_group: true }]
  original.canvas.annotations = [{ id: 'C', kind: 'note', [key]: 'P', vendor: { parent: 'opaque' } }]
  const loaded = workflowDocumentToDefinition(original)
  expect(loaded.canvas_elements?.find(item => item.id === 'C')?.parent_id).toBe('P')
  expect(workflowDefinitionToDocument(loaded).canvas.annotations[0]).toMatchObject({ parent_id: 'P' })
  api.getDocumentById.mockResolvedValueOnce(loaded)
  api.saveDocument.mockImplementation(async (draft: WorkflowDef) => acknowledge(draft))
  await editor.selectWorkflow('B')
  editor.onWorkflowUpdate({
    ...editor.workflowDefinition,
    canvas_elements: editor.workflowDefinition.canvas_elements?.filter(item => item.id !== 'P')
      .map(item => ({ ...item, parent_id: undefined })),
  })
  await vi.advanceTimersByTimeAsync(800)
  const saved = workflowDefinitionToDocument(api.saveDocument.mock.calls[0][0])
  expect(saved.canvas.groups).toEqual([])
  expect(saved.canvas.annotations).toMatchObject([{ id: 'C', vendor: { parent: 'opaque' } }])
  for (const alias of parentKeys) expect(saved.canvas.annotations[0]).not.toHaveProperty(alias)
  expect(editor.workflowDefinition.canvas_elements?.[0].parent_id).toBeUndefined()
  editor.undoWorkflow()
  expect(workflowDefinitionToDocument(editor.workflowDefinition).canvas).toMatchObject({
    groups: [{ id: 'P', vendor_group: true }], annotations: [{ id: 'C', parent_id: 'P' }],
  })
  editor.redoWorkflow()
  expect(editor.workflowDocumentState.dirty).toBe(false)
  expect(workflowDefinitionToDocument(editor.workflowDefinition).canvas).toEqual(saved.canvas)
})

it('clears V2 visual overrides without losing zero, false or nested vendor data', () => {
  const original = annotatedDocument()
  original.canvas.annotations = [
    { id: 'a', color: 'red', zIndex: 3, collapsed: true, data: { zIndex: 9 } },
    { id: 'b', color: 'blue', z_index: 2, collapsed: true },
  ]
  const draft = workflowDocumentToDefinition(original)
  draft.canvas_elements = draft.canvas_elements?.map(item => item.id === 'a'
    ? { ...item, color: '', z_index: undefined, collapsed: undefined }
    : { ...item, z_index: 0, collapsed: false })
  const saved = workflowDefinitionToDocument(draft)
  const [a, b] = saved.canvas.annotations
  for (const field of ['color', 'zIndex', 'z_index', 'collapsed']) expect(a).not.toHaveProperty(field)
  expect(a.data).toEqual({ zIndex: 9 })
  expect(b).toMatchObject({ color: 'blue', z_index: 0, collapsed: false })
})

it('persists deletion during a pending V2 save and supports undo and redo across acknowledgements', async () => {
  api.getDocumentById.mockResolvedValueOnce(workflowDocumentToDefinition(annotatedDocument()))
  await editor.selectWorkflow('B')
  const first = deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise).mockImplementation(async (draft: WorkflowDef) => acknowledge(draft))
  edit('v1')
  await vi.advanceTimersByTimeAsync(800)
  editor.onWorkflowUpdate({ ...editor.workflowDefinition, canvas_elements: [] })
  first.resolve(acknowledge(api.saveDocument.mock.calls[0][0]))
  await flushPromises()
  expect(editor.workflowDocumentState).toMatchObject({ dirty: true, definition: { revision: 2, canvas_elements: [] } })
  editor.undoWorkflow()
  expect(editor.workflowDocumentState.dirty).toBe(false)
  expect(editor.workflowDefinition.canvas_elements?.map(item => item.id)).toEqual(['n1', 'n2'])
  editor.redoWorkflow()
  await vi.advanceTimersByTimeAsync(800)
  expect(workflowDefinitionToDocument(api.saveDocument.mock.calls[1][0]).canvas.annotations).toEqual([])
  expect(editor.workflowDocumentState).toMatchObject({ dirty: false, definition: { revision: 3, canvas_elements: [] } })
  editor.undoWorkflow()
  expect(workflowDefinitionToDocument(editor.workflowDefinition).canvas.annotations)
    .toMatchObject([{ id: 'n1' }, { id: 'n2', vendor: { flag: true } }])
  editor.redoWorkflow()
  expect(editor.workflowDocumentState).toMatchObject({ dirty: false, definition: { revision: 3, canvas_elements: [] } })
})

// user:“优化现有的，但是不加新功能”+(在真实编辑器上错开发送、修改与回执，防止较旧内容覆盖较新编辑。)
it('preserves later edits, revision and undo history across an autosave', async()=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise).mockResolvedValueOnce(definition('A','v2',3))
  edit('v1')
  await vi.advanceTimersByTimeAsync(800)
  edit('v2')
  first.resolve(definition('A','v1',2))
  await flushPromises()
  expect(editor.workflowDocumentState).toMatchObject({definition:{description:'v2',revision:2},dirty:true})
  editor.undoWorkflow()
  expect(editor.workflowDocumentState).toMatchObject({definition:{description:'v1',revision:2},dirty:false})
  editor.redoWorkflow()
  await vi.advanceTimersByTimeAsync(800)
  expect(api.saveDocument.mock.calls[1][0]).toMatchObject({description:'v2',revision:2})
  expect(editor.workflowDocumentState).toMatchObject({definition:{description:'v2',revision:3},dirty:false})
})

it('serializes long-running autosaves and uses the first acknowledgement for the second request', async()=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise).mockResolvedValueOnce(definition('A','v2',3))
  edit('v1')
  await vi.advanceTimersByTimeAsync(800)
  edit('v2')
  await vi.advanceTimersByTimeAsync(800)
  expect(api.saveDocument).toHaveBeenCalledTimes(1)
  first.resolve(definition('A','v1',2))
  await flushPromises()
  expect(api.saveDocument.mock.calls[1][0]).toMatchObject({description:'v2',revision:2})
  expect(editor.workflowDocumentState.dirty).toBe(false)
})

it.each(['success','failure','conflict'])('does not apply an old save %s to another tab', async(result)=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise)
  edit('v1')
  await vi.advanceTimersByTimeAsync(800)
  const pending=editor.selectWorkflow('B')
  editor.resolveWorkflowSwitch('discard')
  await pending
  if (result==='success') first.resolve(definition('A','v1',2))
  else first.reject(new Error(result==='conflict'?'workflow revision conflict':'offline'))
  await flushPromises()
  expect(editor.workflowDocumentState).toMatchObject({definition:{id:'B'},dirty:false,conflict:null,saveError:null})
})

it.each(['run','enqueue','exportComfyUi','activate'] as const)('saves changes before %s uses the server version',async(kind)=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise)
  edit('v1')
  const action = kind==='run'?editor.runWorkflow():kind==='enqueue'?editor.enqueueWorkflow():
    kind==='activate'?editor.activateWorkflowTrigger('trigger'):editor.exportWorkflowDefinition('comfyui-v0.4')
  await flushPromises()
  expect(api[kind]).not.toHaveBeenCalled()
  expect(api.saveDocument).toHaveBeenCalledTimes(1)
  first.resolve(definition('A','v1',2))
  await action
  expect(api[kind]).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(850)
  expect(api.saveDocument).toHaveBeenCalledTimes(1)
})

it.each(['rename','setExposed'] as const)('does not abandon the draft while %s is pending',async(kind)=>{
  const action=deferred<WorkflowDef>()
  api[kind].mockReturnValueOnce(action.promise)
  const pending=kind==='rename'?editor.renameWorkflow('renamed'):editor.toggleExpose()
  await flushPromises()
  edit('v1')
  const response={...definition('A','',2),...(kind==='rename'?{name:'renamed'}:{exposed:true})}
  api.listGrouped.mockResolvedValue({global:[response,definition('B')]})
  action.resolve(response)
  await pending
  expect(editor.workflowDocumentState).toMatchObject({dirty:true,definition:{
    description:'v1',revision:2,name:response.name,exposed:response.exposed,
  }})
  editor.undoWorkflow()
  expect(editor.workflowDocumentState).toMatchObject({dirty:false,definition:{name:response.name,exposed:response.exposed}})
})

it('does not apply a stale conflict lookup to another tab',async()=>{
  const lookup=deferred<WorkflowDef>()
  api.getDocumentById.mockReturnValueOnce(lookup.promise)
  api.saveDocument.mockRejectedValueOnce(new Error('workflow revision conflict'))
  edit('v1')
  await vi.advanceTimersByTimeAsync(800)
  const pending=editor.selectWorkflow('B')
  editor.resolveWorkflowSwitch('discard')
  await pending
  lookup.resolve(definition('A','remote',3))
  await flushPromises()
  expect(editor.workflowDocumentState).toMatchObject({definition:{id:'B'},dirty:false,conflict:null,saveError:null})
})

it('does not dispatch a run after discarding its pending draft',async()=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise)
  edit('v1')
  const run = editor.runWorkflow()
  await flushPromises()
  const pending=editor.selectWorkflow('B')
  editor.resolveWorkflowSwitch('discard')
  await pending
  first.resolve(definition('A','v1',2))
  await run
  expect(api.run).not.toHaveBeenCalled()
  expect(editor.workflowDefinition.id).toBe('B')
})

it('does not mark a newer draft clean or dispatch it when save fails',async()=>{
  api.saveDocument.mockRejectedValueOnce(new Error('offline'))
  edit('v1')
  await editor.enqueueWorkflow()
  expect(api.enqueue).not.toHaveBeenCalled()
  expect(editor.workflowDocumentState).toMatchObject({dirty:true,saveError:{message:'offline'}})
})

it('releases a queued draft after the rename fails',async()=>{
  const rename=deferred<WorkflowDef>()
  api.rename.mockReturnValueOnce(rename.promise)
  api.saveDocument.mockResolvedValueOnce(definition('A','pending',2))
  const pending=editor.renameWorkflow('renamed')
  await flushPromises()
  edit('pending')
  await vi.advanceTimersByTimeAsync(800)
  expect(api.saveDocument).not.toHaveBeenCalled()
  rename.reject(new Error('duplicate title'))
  await expect(pending).rejects.toThrow('duplicate title')
  await flushPromises()
  expect(api.saveDocument.mock.calls[0]?.[0]).toMatchObject({name:'A', description:'pending'})
})

it('asks only once on discarding the active tab',async()=>{
  await editor.selectWorkflow('B')
  edit('discard')
  const closing=editor.closeWorkflowTab('B')
  editor.resolveWorkflowSwitch('discard')
  await flushPromises()
  expect(editor.workflowSwitchGuard).toBeNull()
  expect(editor.workflowDefinition.id).toBe('A')
  await closing
})

it('ignores a completed run after switching documents',async()=>{
  const run=deferred<object>()
  api.run.mockReturnValueOnce(run.promise)
  const pending=editor.runWorkflow()
  await flushPromises()
  await editor.selectWorkflow('B')
  run.resolve({run:{status:'completed',node_states:{}}})
  await pending
  expect(editor.workflowRun).toBeNull()
  expect(editor.workflowDefinition.id).toBe('B')
})

it('does not revert an acknowledged document on a delayed older list snapshot',async()=>{
  edit('saved')
  api.saveDocument.mockResolvedValueOnce(definition('A','saved',2))
  await editor.saveWorkflow()
  expect(editor.workflowDocumentState).toMatchObject({dirty:false,definition:{description:'saved',revision:2}})
})

it('keeps an explicit change made mid-save pending until the next autosave',async()=>{
  const first=deferred<WorkflowDef>()
  api.saveDocument.mockReturnValueOnce(first.promise).mockResolvedValueOnce(definition('A','v2',3))
  edit('v1')
  const run=editor.runWorkflow()
  await flushPromises()
  edit('v2')
  first.resolve(definition('A','v1',2))
  await run
  expect(editor.workflowDocumentState).toMatchObject({dirty:true,definition:{description:'v2'}})
  expect(api.run).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(800)
  expect(editor.workflowDocumentState).toMatchObject({dirty:false,definition:{description:'v2',revision:3}})
})

it('keeps native export local and stops run when a conflict must be resolved',async()=>{
  edit('v1')
  await expect(editor.exportWorkflowDefinition('native-v2')).resolves.toBe(true)
  expect(api.saveDocument).not.toHaveBeenCalled()
  api.saveDocument.mockRejectedValueOnce(new Error('workflow revision conflict'))
  api.getDocumentById.mockResolvedValueOnce(definition('A','remote',2))
  await editor.runWorkflow()
  expect(api.run).not.toHaveBeenCalled()
  expect(editor.workflowDocumentState.conflict?.remote.description).toBe('remote')
  api.saveDocument.mockResolvedValueOnce(definition('A','v1',3))
  editor.keepLocalAndRetryWorkflow()
  await flushPromises()
  expect(api.saveDocument.mock.calls[1][0]).toMatchObject({description:'v1',revision:2})
  expect(editor.workflowDocumentState.dirty).toBe(false)
})

it.each(['B', 'C'])('keeps the most recent selection when %s finishes loading first', async first => {
  editor.workflows.push(definition('C'))
  const b = deferred<WorkflowDef>()
  const c = deferred<WorkflowDef>()
  api.getDocumentById.mockReturnValueOnce(b.promise).mockReturnValueOnce(c.promise)
  const older = editor.selectWorkflow('B')
  await flushPromises()
  const latest = editor.selectWorkflow('C')
  await flushPromises()
  if (first === 'B') {
    b.resolve(definition('B'))
    await older
    expect(editor.workflowDefinition.id).toBe('A')
  }
  c.resolve(definition('C'))
  await latest
  b.resolve(definition('B'))
  await older
  expect(editor.workflowDefinition.id).toBe('C')
})

it('cancels a pending switch by selecting the current workflow again', async () => {
  const load = deferred<WorkflowDef>()
  api.getDocumentById.mockReturnValueOnce(load.promise)
  const pending = editor.selectWorkflow('B')
  await flushPromises()
  await editor.selectWorkflow('A')
  load.resolve(definition('B'))
  await pending
  expect(editor.workflowDefinition.id).toBe('A')
})

it.each(['switch', 'close', 'discard'])('keeps a draft edited while waiting for a %s', async action => {
  const load = deferred<WorkflowDef>()
  api.getDocumentById.mockReturnValueOnce(load.promise)
  if (action === 'discard') edit('may discard')
  editor.openWorkflowIds = ['A','B']
  const pending = action === 'close' ? editor.closeWorkflowTab('A') : editor.selectWorkflow('B')
  if (action === 'discard') editor.resolveWorkflowSwitch('discard')
  await flushPromises()
  edit('must keep')
  load.resolve(definition('B'))
  await pending
  expect(editor.workflowDocumentState).toMatchObject({ dirty: true, definition: { id:'A', description:'must keep' } })
  expect(editor.openWorkflowIds).toContain('A')
  api.saveDocument.mockResolvedValueOnce(definition('A','must keep',2))
  await vi.advanceTimersByTimeAsync(800)
  expect(api.saveDocument.mock.calls.at(-1)?.[0]).toMatchObject({id:'A', description:'must keep'})
})

it('ignores delayed queue, activation and human task lists from the previous workflow', async () => {
  const load = deferred<unknown[]>()
  api.listQueue.mockReturnValueOnce(load.promise)
  api.listHumanTasks.mockReturnValueOnce(load.promise)
  api.listActivations.mockReturnValueOnce(load.promise)
  const stale = Promise.all([editor.refreshQueue(), editor.refreshHumanTasks(), editor.refreshWorkflowActivations()])
  await editor.selectWorkflow('B')
  load.resolve([{ queue_id:'old-job', task_id:'old-task', id:'old-trigger' }])
  await stale
  expect(editor.queueItems).toEqual([])
  expect(editor.activations).toEqual([])
  expect(editor.humanTasks).toEqual([])
})

it('does not cancel activation and task loading on a repeated click of an open tab', async () => {
  const queue = deferred<unknown[]>()
  api.listQueue.mockReturnValueOnce(queue.promise)
  api.listActivations.mockResolvedValueOnce([{id: 'B-trigger'}])
  api.listHumanTasks.mockResolvedValueOnce([{task_id: 'B-task'}])
  const opening = editor.selectWorkflow('B')
  await flushPromises()
  expect(editor.workflowDefinition.id).toBe('B')
  await editor.selectWorkflow('B')
  queue.resolve([])
  await opening
  expect(editor.activations).toEqual([{id: 'B-trigger'}])
  expect(editor.humanTasks).toEqual([{task_id: 'B-task'}])
})

it('ignores task and queue details after switching workflows', async () => {
  const details = deferred<object>()
  api.getQueue.mockReturnValueOnce(details.promise)
  api.getHumanTask.mockReturnValueOnce(details.promise)
  const selections = Promise.all([
    editor.inspectQueuedRun({queue_id:'q1', run_id:'r1'}),
    editor.selectHumanTask('t1'),
  ])
  await editor.selectWorkflow('B')
  details.resolve({queue_id:'q1', task_id:'t1'})
  await selections
  expect(editor.selectedQueueItem).toBeNull()
  expect(editor.selectedHumanTask).toBeNull()
})

it('keeps a delayed cancellation out of a different workflow', async () => {
  const run = deferred<object>()
  const stop = deferred<void>()
  api.run.mockReturnValueOnce(run.promise)
  api.cancel.mockReturnValueOnce(stop.promise)
  const running = editor.runWorkflow()
  await flushPromises()
  const stopping = editor.cancelWorkflowRun()
  await flushPromises()
  expect(api.cancel).toHaveBeenCalledTimes(1)
  await editor.selectWorkflow('B')
  stop.resolve()
  await stopping
  run.resolve({run:{status:'cancelled',node_states:{}}})
  await running
  expect(editor.workflowDefinition.id).toBe('B')
  expect(editor.workflowRun).toBeNull()
})
