import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import WorkflowView from '../../src/lamtools_core/plugins/bundled/workflow/ui/WorkflowView.vue'
import type { WorkflowDef } from '../../src/lamtools_core/plugins/bundled/workflow/ui/types'
import {
  workflowDefinitionToDocument, workflowDocumentToDefinition, type WorkflowDocumentSnapshot,
} from '../../src/lamtools_core/plugins/bundled/workflow/ui/document'

const api = vi.hoisted(() => ({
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

it('persists deletion during a pending V2 save and supports undo and redo across acknowledgements', async () => {
  api.getDocumentById.mockResolvedValueOnce(workflowDocumentToDefinition(annotatedDocument()))
  await editor.selectWorkflow('B')
  const first = deferred<WorkflowDef>()
  const acknowledge = (draft: WorkflowDef) => {
    const saved = workflowDefinitionToDocument(draft)
    saved.resource.revision += 1
    return workflowDocumentToDefinition(saved)
  }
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
