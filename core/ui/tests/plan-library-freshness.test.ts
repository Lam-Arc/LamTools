import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import PlanLibraryView from '../src/components/PlanLibraryView.vue'
import type { CorePlanLibraryEntry, CoreProjectClient } from '../src/projects/client'

const projects = [{ id: 'synthetic-a', name: 'Synthetic project A' }, { id: 'synthetic-b', name: 'Synthetic project B' }]
const entry = (tag: string): CorePlanLibraryEntry => ({
  name: 'Synthetic-' + tag + '.md', path: '方案/plan-' + tag + '.md', folder: '',
  title: 'Synthetic ' + tag + ' plan', status: 'ready', design_status: 'active', impl_status: 'none',
  type: 'SPEC', type_label: '技术规范', topic: '', related: [], summary: '',
  favorite: false, size: 1, updated_at: 1759200000,
})
const page = (tag: string) => ({ dir: '方案', entries: [entry(tag)], folders: [] })
function deferred<T>() {
  let finish!: (v: T) => void
  let reject!: (cause: Error) => void
  const promise = new Promise<T>((resolve, fail) => { finish = resolve; reject = fail })
  return { promise, finish, reject }
}
function fixture(client: Partial<CoreProjectClient>) {
  const view = mount(PlanLibraryView, { props: { projects, client: client as CoreProjectClient, rootLabel: 'Plans' } })
  async function enter(index: number) {
    const button = view.find(`[data-plan-project="${projects[index].id}"]`)
    expect(button.exists(), projects[index].name).toBe(true)
    await button.trigger('click')
    await flushPromises()
  }
  async function back() {
    expect((view.vm as unknown as { handleBack: () => boolean }).handleBack()).toBe(true)
    await flushPromises()
  }
  const titles = () => view.findAll('[data-library-entry]').map(row => row.text())
  const heading = () => (view.emitted('heading')?.at(-1)?.[0] as {title: string}).title
  return { view, enter, back, titles, heading }
}

it('keeps the actual current project list after an earlier list returns late', async () => {
  const A = deferred<ReturnType<typeof page>>()
  const s = fixture({ listPlanLibrary: project => project === projects[0].id ? A.promise : Promise.resolve(page('B')) })
  try {
    await s.enter(0)
    await s.back()
    await s.enter(1)
    expect(s.heading()).toContain(projects[1].name)
    expect(s.titles().join(' ')).toContain('Synthetic B plan')
    A.finish(page('A'))
    await flushPromises()
    expect(s.heading()).toContain(projects[1].name)
    expect(s.titles().join(' ')).toContain('Synthetic B plan')
    expect(s.titles().join(' ')).not.toContain('Synthetic A plan')
  } finally { s.view.unmount() }
})

it('keeps the current reader body after an earlier read returns late', async () => {
  const A = deferred<{ path: string; content: string }>()
  const s = fixture({
    listPlanLibrary: async project => page(project === projects[0].id ? 'A' : 'B'),
    readFile: (project, path) => project === projects[0].id ? A.promise
      : Promise.resolve({ path, content: '# Synthetic B plan\n\nCurrent synthetic body B' }),
  })
  try {
    await s.enter(0)
    await s.view.get('[data-library-entry]').trigger('click')
    await flushPromises()
    await s.back()
    await s.back()
    await s.enter(1)
    await s.view.get('[data-library-entry]').trigger('click')
    await flushPromises()
    expect(s.view.text()).toContain('Current synthetic body B')
    A.finish({ path: entry('A').path, content: '# Synthetic A plan\n\nPrevious synthetic body A' })
    await flushPromises()
    expect(s.heading()).toContain(projects[1].name)
    expect(s.view.text()).toContain('Current synthetic body B')
    expect(s.view.text()).not.toContain('Previous synthetic body A')
  } finally { s.view.unmount() }
})

it('returns to the project chooser without a stale busy state, even while the old list is unresolved', async () => {
  const A = deferred<ReturnType<typeof page>>()
  const s = fixture({ listPlanLibrary: () => A.promise })
  try {
    await s.enter(0)
    expect(s.view.get('.plan-library-view').attributes('aria-busy')).toBe('true')
    await s.back()
    expect(s.view.find('[data-plan-projects]').exists()).toBe(true)
    expect(s.view.get('.plan-library-view').attributes('aria-busy')).toBe('false')
    A.reject(new Error('An abandoned list error'))
    await flushPromises()
    expect(s.view.find('[data-plan-projects]').exists()).toBe(true)
  } finally { s.view.unmount() }
})

it('uses the newest visit to the same project and keeps its loading and recovery state', async () => {
  const oldA = deferred<ReturnType<typeof page>>()
  const newA = deferred<ReturnType<typeof page>>()
  let visits = 0
  const s = fixture({ listPlanLibrary: project => project === projects[1].id ? Promise.resolve(page('B'))
    : (++visits === 1 ? oldA.promise : visits === 2 ? newA.promise : Promise.resolve(page('A retry'))) })
  try {
    await s.enter(0)
    await s.back()
    await s.enter(1)
    await s.back()
    await s.enter(0)
    const busy = () => s.view.get('.plan-library-view').attributes('aria-busy')
    expect(busy()).toBe('true')
    oldA.reject(new Error('Old error while loading current visit'))
    await flushPromises()
    expect(busy()).toBe('true')
    expect(s.view.text()).not.toContain('Old error while loading current visit')
    newA.reject(new Error('Current list error'))
    await flushPromises()
    expect(busy()).toBe('false')
    expect(s.view.get('[role="alert"]').text()).toContain('Current list error')
    await s.view.get('[data-library-refresh]').trigger('click')
    await flushPromises()
    expect(s.view.find('[role="alert"]').exists()).toBe(false)
    expect(s.titles().join(' ')).toContain('Synthetic A retry plan')
  } finally { s.view.unmount() }
})

it('fences an earlier same-file read across A → B → A, but displays a current read error and can reopen', async () => {
  const oldA = deferred<{ path: string; content: string }>()
  const newA = deferred<{ path: string; content: string }>()
  let reads = 0
  const s = fixture({
    listPlanLibrary: async project => page(project === projects[0].id ? 'A' : 'B'),
    readFile: (project, path) => {
      expect(project).toBe(projects[0].id)
      expect(path).toBe(entry('A').path)
      return ++reads === 1 ? oldA.promise : reads === 2 ? newA.promise
        : Promise.resolve({ path, content: 'Recovered reader body' })
    },
  })
  const open = async () => { await s.view.get('[data-library-entry]').trigger('click'); await flushPromises() }
  try {
    await s.enter(0)
    await open()
    await s.back()
    await s.back()
    await s.enter(1)
    await s.back()
    await s.enter(0)
    await open()
    expect(s.view.find('[data-library-reader] [role="status"]').exists()).toBe(true)
    oldA.finish({ path: entry('A').path, content: 'Outdated same-path body' })
    await flushPromises()
    expect(s.view.find('[data-library-reader] [role="status"]').exists()).toBe(true)
    expect(s.view.text()).not.toContain('Outdated same-path body')
    newA.reject(new Error('Current reader error'))
    await flushPromises()
    expect(s.view.get('[data-library-reader] [role="alert"]').text()).toBe('Current reader error')
    await s.back()
    await open()
    expect(s.view.get('[data-library-reader]').text()).toContain('Recovered reader body')
    expect(s.view.find('[role="alert"]').exists()).toBe(false)
  } finally { s.view.unmount() }
})

it('does not open an old editor draft after reopening the same plan and preserves regular edit/save/read', async () => {
  const oldEditor = deferred<{ path: string; content: string }>()
  const currentEditor = deferred<{ path: string; content: string; revision: string }>()
  const path = entry('A').path
  let reads = 0
  let savedContent = ''
  const wrongDraft = 'Obsolete synthetic editor draft'
  const writeFile = vi.fn(async (_projectId: string, file: string, value: string) => {
    savedContent = value
    return { path: file, content: value }
  })
  const s = fixture({
    listPlanLibrary: async () => page('A'),
    readFile: async (_project, file) => {
      if (file !== path) throw new Error('Unexpected synthetic path')
      const index = ++reads
      if (index === 2) return oldEditor.promise
      if (index === editorRequest) return currentEditor.promise
      return { path, content: savedContent || 'Synthetic baseline reader content' }
    },
    writeFile,
  })
  let editorRequest = 0
  const beginEdit = async () => {
    const action = s.view.findAll('button').find(button => button.text() === '编辑')
    expect(action).toBeDefined()
    await action!.trigger('click')
    await flushPromises()
  }
  try {
    await s.enter(0)
    await s.view.get('[data-library-entry]').trigger('click')
    await flushPromises()
    await beginEdit()
    await s.back()
    // The abandoned editor request is still pending; defer only the next editor read too.
    editorRequest = reads + 1
    await beginEdit()
    expect(s.view.find('[data-library-editor] [role="status"]').exists()).toBe(true)
    oldEditor.finish({ path, content: wrongDraft })
    await flushPromises()
    expect(s.view.find('[data-library-editor] [role="status"]').exists()).toBe(true)
    expect(s.view.find('[data-library-editor-input]').exists()).toBe(false)
    currentEditor.finish({ path, content: 'Current synthetic raw content', revision: 'current-revision' })
    await flushPromises()
    const input = s.view.get('[data-library-editor-input]')
    expect((input.element as HTMLTextAreaElement).value).toBe('Current synthetic raw content')
    await input.setValue('Updated synthetic plan')
    await s.view.get('[data-library-editor-confirm]').trigger('click')
    await flushPromises()
    expect(writeFile).toHaveBeenCalledExactlyOnceWith(projects[0].id, path, 'Updated synthetic plan', 'current-revision')
    expect(s.view.get('[data-library-reader]').text()).toContain('Updated synthetic plan')
  } finally { s.view.unmount() }
})

it('refreshes with a new client even if the project ID stays the same', async () => {
  const before = deferred<ReturnType<typeof page>>()
  const s = fixture({ listPlanLibrary: () => before.promise })
  try {
    await s.enter(0)
    const current = { listPlanLibrary: vi.fn(async () => page('new client')) }
    await s.view.setProps({ client: current as unknown as CoreProjectClient })
    await flushPromises()
    expect(current.listPlanLibrary).toHaveBeenCalledExactlyOnceWith(projects[0].id)
    expect(s.titles().join(' ')).toContain('Synthetic new client plan')
    before.finish(page('old client'))
    await flushPromises()
    expect(s.titles().join(' ')).not.toContain('Synthetic old client plan')
  } finally { s.view.unmount() }
})

it('does not replace a successful refresh with an older same-document error', async () => {
  const old = deferred<{ path: string; content: string }>()
  let read = 0
  const s = fixture({
    listPlanLibrary: async () => page('A'),
    readFile: async (_project, path) => ++read === 1 ? old.promise : { path, content: 'Freshly refreshed body' },
  })
  try {
    await s.enter(0)
    await s.view.get('[data-library-entry]').trigger('click')
    await flushPromises()
    expect(s.view.find('[data-library-reader] [role="status"]').exists()).toBe(true)
    await s.view.setProps({ refreshSignal: 1 })
    await flushPromises()
    expect(s.view.get('[data-library-reader]').text()).toContain('Freshly refreshed body')
    old.reject(new Error('Stale same-document error'))
    await flushPromises()
    expect(s.view.get('[data-library-reader]').text()).toContain('Freshly refreshed body')
    expect(s.view.find('[data-library-reader] [role="alert"]').exists()).toBe(false)
    expect(s.view.find('[data-library-reader] [role="status"]').exists()).toBe(false)
  } finally { s.view.unmount() }
})
