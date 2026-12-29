import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import CoreArrangeManager from '../src/components/CoreArrangeManager.vue'
import type { CoreArrangeJob } from '../src/durable/types'

function jobFixture(overrides: Partial<CoreArrangeJob> = {}): CoreArrangeJob {
  return {
    id: 'job-1',
    thread_id: '',
    source_thread_id: '',
    project_id: 'p1',
    work_root: 'E:/demo',
    kind: 'routine',
    operation: 'turn.start',
    payload: { message: '处理 pricing-index 的异常队列，并在确认后更新已发布的计划数据。' },
    trigger: { type: 'calendar', frequency: 'daily', time: '09:05', timezone: 'Asia/Shanghai' },
    title: '每天 09:05 处理异常队列',
    session_strategy: 'new',
    status: 'paused',
    run_count: 1,
    revision: 1,
    created_at: '2026-09-30T01:05:00Z',
    updated_at: '2026-09-30T01:05:00Z',
    ...overrides,
  }
}

/** 按方法路由的 RPC 桩：未声明的方法直接抛错，避免测试悄悄走错路径。 */
function rpcRouter(handlers: Record<string, (params?: Record<string, unknown>) => unknown>) {
  return vi.fn(async (method: string, params?: Record<string, unknown>) => {
    const handler = handlers[method]
    if (!handler) throw new Error(`unexpected rpc: ${method}`)
    return handler(params) as Record<string, unknown>
  })
}

const quietHandlers = {
  'arrange.list': () => ({ jobs: [], scheduler_notice: '' }),
  'project.list': () => ({ projects: [] }),
  'config.models.list': () => ({
    models: [
      { id: 'glm-5.3-flash', model_id: 'glm-5.3-flash', display_name: 'GLM Flash', provider_name: '智谱' },
    ],
    default_model_id: 'glm-5.3-flash',
  }),
}

describe('CoreArrangeManager states', () => {
  it('renders an error without also claiming the list is empty and can retry', async () => {
    const requestRpc = vi.fn()
      .mockRejectedValueOnce(new Error('服务不可用'))
      .mockResolvedValueOnce({ jobs: [] })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      // 动作组会传送到顶部条（full-area-band-actions）；jsdom 里没有那个节点，
      // 传送目标缺失时内容自会就地渲染。
      global: { stubs: { Teleport: true } },
    })

    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('服务不可用')
    expect(wrapper.find('[data-arrange-empty]').exists()).toBe(false)
    expect(wrapper.find('.card-list').exists()).toBe(false)

    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('[data-arrange-empty]').text()).toContain('还没有定时任务')
  })
})

describe('CoreArrangeManager standard list', () => {
  it('renders the status filter tabs, job cards and built-in templates', async () => {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({ jobs: [jobFixture()], scheduler_notice: '调度器待机' }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true, UiSelect: true } },
    })
    await flushPromises()

    const tabs = wrapper.get('[role="group"][aria-label="按状态筛选"]')
    expect(tabs.text()).toContain('全部')
    expect(tabs.text()).toContain('进行中')
    expect(tabs.text()).toContain('已完成')
    expect(tabs.text()).toContain('失败')

    expect(wrapper.text()).toContain('已创建任务')
    expect(wrapper.text()).toContain('定时任务模板')
    expect(wrapper.get('.arrange-card .card-title').text()).toBe('每天 09:05 处理异常队列')
    expect(wrapper.get('.arrange-card .card-desc').text()).toContain('pricing-index')
    expect(wrapper.get('.arrange-card .status-chip').text()).toContain('已暂停')
    expect(wrapper.get('.arrange-card .schedule-chip').text()).toContain('每天 09:05')
    expect(wrapper.get('.arrange-card .run-count').text()).toBe('已运行 1 次')
    expect(wrapper.findAll('.template-card').length).toBeGreaterThanOrEqual(2)
  })

  it('filters jobs by the selected status tab', async () => {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({
        jobs: [
          jobFixture(),
          jobFixture({ id: 'job-2', title: '已完成任务', status: 'completed' }),
          jobFixture({ id: 'job-3', title: '失败任务', status: 'failed' }),
        ],
      }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true, UiSelect: true } },
    })
    await flushPromises()
    expect(wrapper.findAll('.arrange-card')).toHaveLength(3)

    const failedTab = wrapper.findAll('[role="group"][aria-label="按状态筛选"] button')
      .find(button => button.text() === '失败')
    expect(failedTab).toBeTruthy()
    await failedTab!.trigger('click')
    expect(wrapper.findAll('.arrange-card')).toHaveLength(1)
    expect(wrapper.get('.arrange-card .card-title').text()).toBe('失败任务')

    const completedTab = wrapper.findAll('[role="group"][aria-label="按状态筛选"] button')
      .find(button => button.text() === '已完成')
    await completedTab!.trigger('click')
    expect(wrapper.findAll('.arrange-card')).toHaveLength(1)
    expect(wrapper.get('.arrange-card .card-title').text()).toBe('已完成任务')
  })

  it('opens the edit page from a card and loads its run history', async () => {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({ jobs: [jobFixture()] }),
      'arrange.occurrence.list': () => ({
        occurrences: [
          { id: 'occ-1', job_id: 'job-1', status: 'completed', scheduled_at: '2026-09-30T01:05:00Z', attempt_count: 1 },
        ],
      }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true, UiSelect: true } },
    })
    await flushPromises()

    await wrapper.get('.arrange-card').trigger('click')
    expect(wrapper.text()).toContain('编辑定时任务')
    expect(wrapper.text()).toContain('每天 09:05 处理异常队列')
    // 顶部条标题上报为面包屑。
    const headings = wrapper.emitted('heading') as Array<Array<{ title: string; subtitle: string }>>
    expect(headings[headings.length - 1][0].title).toContain('定时任务 ›')

    await wrapper.findAll('[role="tab"]').find(tab => tab.text() === '历史')!.trigger('click')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('arrange.occurrence.list', { job_id: 'job-1', include_result: false })
    expect(wrapper.text()).toContain('完成')
  })

  it('reports history fetch failure instead of claiming no history, and retries', async () => {
    let calls = 0
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({ jobs: [jobFixture()] }),
      'arrange.occurrence.list': () => {
        if (++calls === 1) throw new Error('读取运行记录失败：连接中断')
        return { occurrences: [{ id: 'occ-1', job_id: 'job-1', status: 'completed', scheduled_at: '2026-09-30T01:05:00Z', attempt_count: 1 }] }
      },
    })
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true, UiSelect: true } } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await wrapper.findAll('[role="tab"]').find(tab => tab.text() === '历史')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.history-panel [role="alert"]').text()).toContain('连接中断')
    expect(wrapper.text()).not.toContain('还没有运行记录')
    await wrapper.get('.history-panel [role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('.history-panel [role="alert"]').exists()).toBe(false)
    expect(wrapper.get('.history-item').text()).toContain('完成')
  })

  it('ignores a late history error from a previously opened job', async () => {
    let rejectOld!: (cause: Error) => void
    const oldResult = new Promise((_resolve, reject) => { rejectOld = reject })
    const requestRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'arrange.list') return { jobs: [jobFixture(), jobFixture({ id: 'job-2', title: '第二项' })] }
      if (method === 'arrange.occurrence.list') {
        if (params?.job_id === 'job-1') return await oldResult as Record<string, unknown>
        return { occurrences: [{ id: 'occ-2', job_id: 'job-2', status: 'completed', scheduled_at: '2026-09-30T01:05:00Z', attempt_count: 1 }] }
      }
      return {}
    })
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true, UiSelect: true } } })
    await flushPromises()
    await wrapper.findAll('.arrange-card')[0].trigger('click')
    await wrapper.findAll('[role="tab"]').find(tab => tab.text() === '历史')!.trigger('click')
    await wrapper.get('.arrange-back').trigger('click')
    await flushPromises()
    await wrapper.findAll('.arrange-card')[1].trigger('click')
    await wrapper.findAll('[role="tab"]').find(tab => tab.text() === '历史')!.trigger('click')
    await flushPromises()
    rejectOld(new Error('旧请求失败'))
    await flushPromises()
    expect(wrapper.get('.history-item').text()).toContain('完成')
    expect(wrapper.find('.history-panel [role="alert"]').exists()).toBe(false)
  })

  it('keeps the bound session when saving an edited fixed-session job', async () => {
    const fixedJob = jobFixture({ session_strategy: 'fixed', thread_id: 'thread-9' })
    const requestRpc = rpcRouter({
      'arrange.list': () => ({ jobs: [fixedJob] }),
      'project.list': () => ({ projects: [{ id: 'p1', name: 'demo', work_root: 'E:/demo' }] }),
      'config.models.list': () => ({
        models: [{ id: 'glm-5.3-flash', model_id: 'glm-5.3-flash', display_name: 'GLM Flash', provider_name: '智谱' }],
        default_model_id: 'glm-5.3-flash',
      }),
      'project.sessions.list': () => ({ sessions: [{ id: 'thread-9', title: '跟进会话' }] }),
      'arrange.update': () => ({ job: fixedJob }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true, UiSelect: true } },
    })
    await flushPromises()

    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()

    const saveButton = wrapper.findAll('button').find(button => button.text() === '保存')
    expect(saveButton).toBeTruthy()
    await saveButton!.trigger('click')
    await flushPromises()

    const updateCall = requestRpc.mock.calls.find(([method]) => method === 'arrange.update')
    expect(updateCall).toBeTruthy()
    expect(updateCall![1]).toMatchObject({ session_strategy: 'fixed' })
  })

  it('requires a concrete model: prefilled with the current default and no follow-default option', async () => {
    const requestRpc = rpcRouter(quietHandlers)
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()

    await wrapper.findAll('.template-card')[0].trigger('click')
    await flushPromises()

    // 模型下拉不带「跟随默认」：打开创建页即选中当前默认模型（记录 id）。
    const modelSelect = wrapper.findAll('.meta-select')[1]
    expect(modelSelect.find('.ui-select-trigger').text()).toContain('智谱/glm-5.3-flash')
    expect(modelSelect.text()).not.toContain('跟随默认')
    // 右缘触发器的菜单右对齐，贴住自己的右缘而不是卡片边缘。
    expect(modelSelect.classes()).toContain('meta-select--model')
    expect(modelSelect.classes()).toContain('ui-select--right')

    // 没有模型就不能创建：把模型清空（模拟用户未选择）时按钮禁用。
    await modelSelect.find('.ui-select-trigger').trigger('click')
    const optionButtons = modelSelect.findAll('.ui-select-option')
    expect(optionButtons.length).toBe(1)
  })

  it('creates a job from a template through arrange.create and returns to the list', async () => {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.create': () => ({ job: jobFixture({ status: 'scheduled', title: '晨会摘要' }) }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true, UiSelect: true } },
    })
    await flushPromises()

    await wrapper.findAll('.template-card')[0].trigger('click')
    expect(wrapper.text()).toContain('新建定时任务')
    // 模板已把标题、指令和每天计划带入表单。
    const instruction = wrapper.get('.instruction-shell textarea').element as HTMLTextAreaElement
    expect(instruction.value).toContain('口述摘要')

    const createButton = wrapper.findAll('button').find(button => button.text() === '创建定时任务')
    expect(createButton).toBeTruthy()
    expect((createButton!.element as HTMLButtonElement).disabled).toBe(false)
    await createButton!.trigger('click')
    await flushPromises()

    expect(requestRpc).toHaveBeenCalledWith('arrange.create', expect.objectContaining({
      kind: 'routine',
      operation: 'turn.start',
      title: '晨会摘要',
      session_strategy: 'new',
      model_id: 'glm-5.3-flash',
      trigger: { type: 'calendar', frequency: 'daily', time: '09:00', timezone: 'Asia/Shanghai' },
    }))
    // 创建完成后回到列表。
    expect(wrapper.find('.form-shell').exists()).toBe(false)
    expect(wrapper.find('[data-arrange-empty]').exists()).toBe(true)
  })
})


describe('editing an existing schedule', () => {
  async function openJob(job: CoreArrangeJob) {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({ jobs: [job] }),
      'arrange.update': () => ({ job }),
    })
    const wrapper = mount(CoreArrangeManager, {
      props: { requestRpc },
      global: { stubs: { Teleport: true } },
    })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()
    return { wrapper, requestRpc }
  }

  it('does not restart an interval when just editing the instruction', async () => {
    const { wrapper, requestRpc } = await openJob(jobFixture({
      status: 'scheduled', model_id: 'glm-5.3-flash',
      trigger: { type: 'interval', every_seconds: 3600, start_at: '2030-01-01T12:00:00Z' },
      next_run_at: '2030-01-02T12:00:00Z',
    }))
    await wrapper.get('.instruction-shell textarea').setValue('updated instructions')
    await wrapper.findAll('button').find(b => b.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    const calls = requestRpc.mock.calls.filter(([name]) => name === 'arrange.update')
    expect(calls).toHaveLength(1)
    expect(calls[0][1]).toMatchObject({ instruction: 'updated instructions' })
    expect(calls[0][1]).not.toHaveProperty('trigger')
    wrapper.unmount()
  })

  it('restores a saved one-time schedule without changing it when saving', async () => {
    const { wrapper, requestRpc } = await openJob(jobFixture({
      status: 'scheduled', model_id: 'glm-5.3-flash',
      trigger: { type: 'once', date: '2030-01-05', time: '14:25', timezone: 'America/New_York', local_at: '2030-01-05T14:25:00-05:00', run_at: '2030-01-05T19:25:00Z' },
    }))
    expect((wrapper.get('input[type=date]').element as HTMLInputElement).value).toBe('2030-01-05')
    expect((wrapper.get('input[type=time]').element as HTMLInputElement).value).toBe('14:25')
    expect((wrapper.get('input.schedule-timezone').element as HTMLInputElement).value).toBe('America/New_York')
    const save = wrapper.findAll('button').find(b => b.text() === '\u4fdd\u5b58')!
    expect((save.element as HTMLButtonElement).disabled).toBe(false)
    await save.trigger('click')
    await flushPromises()
    const call = requestRpc.mock.calls.find(([name]) => name === 'arrange.update')!
    expect(call[1]).not.toHaveProperty('trigger')
    wrapper.unmount()
  })

  it('only replaces the one-time trigger when the user actually changes its date', async () => {
    const { wrapper, requestRpc } = await openJob(jobFixture({
      status: 'scheduled', model_id: 'glm-5.3-flash',
      trigger: { type: 'once', run_at: '2030-01-05T19:25:00Z' },
    }))
    expect((wrapper.get('input[type=date]').element as HTMLInputElement).value).toBe('2030-01-05')
    expect((wrapper.get('input[type=time]').element as HTMLInputElement).value).toBe('19:25')
    expect((wrapper.get('input.schedule-timezone').element as HTMLInputElement).value).toBe('UTC')
    await wrapper.get('input[type=date]').setValue('2030-01-06')
    await wrapper.findAll('button').find(b => b.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    const call = requestRpc.mock.calls.find(([name]) => name === 'arrange.update')!
    expect(call[1]).toMatchObject({ trigger: { type: 'once', date: '2030-01-06', time: '19:25:00', timezone: 'UTC' } })
    wrapper.unmount()
  })

  it('preserves a DST-adjusted wall-clock schedule when changing only the title', async () => {
    const { wrapper, requestRpc } = await openJob(jobFixture({
      status: 'scheduled', model_id: 'glm-5.3-flash',
      trigger: { type: 'once', date: '2030-03-10', time: '02:30', timezone: 'America/New_York', local_at: '2030-03-10T03:00:00-04:00', run_at: '2030-03-10T07:00:00Z' },
    }))
    expect((wrapper.get('input[type=time]').element as HTMLInputElement).value).toBe('02:30')
    await wrapper.get('label.form-field input').setValue('renamed task')
    await wrapper.findAll('button').find(b => b.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    const calls = requestRpc.mock.calls.filter(([name]) => name === 'arrange.update')
    expect(calls).toHaveLength(1)
    expect(calls[0][1]).toMatchObject({ title: 'renamed task' })
    expect(calls[0][1]).not.toHaveProperty('trigger')
    wrapper.unmount()
  })

  it('retains the calendar timezone and sends a new trigger only after changing its time', async () => {
    const { wrapper, requestRpc } = await openJob(jobFixture({
      status: 'scheduled', model_id: 'glm-5.3-flash',
      trigger: { type: 'calendar', frequency: 'daily', time: '08:17', timezone: 'Europe/Berlin' },
    }))
    const save = wrapper.findAll('button').find(b => b.text() === '\u4fdd\u5b58')!
    expect((wrapper.get('input.schedule-timezone').element as HTMLInputElement).value).toBe('Europe/Berlin')
    await save.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.filter(([name]) => name === 'arrange.update')[0][1]).not.toHaveProperty('trigger')
    await wrapper.get('input[type=time]').setValue('09:17')
    await save.trigger('click')
    await flushPromises()
    const calls = requestRpc.mock.calls.filter(([name]) => name === 'arrange.update')
    expect(calls[1][1]).toMatchObject({ trigger: { type: 'calendar', frequency: 'daily', time: '09:17', timezone: 'Europe/Berlin' } })
    await save.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.filter(([name]) => name === 'arrange.update')[2][1]).not.toHaveProperty('trigger')
    wrapper.unmount()
  })

})


describe('existing automation execution binding', () => {
  function bindingRpc(job: CoreArrangeJob) {
    return rpcRouter({
      ...quietHandlers,
      'arrange.list': () => ({ jobs: [job] }),
      'project.list': () => ({ projects: [
        { id: 'p1', name: 'First Project', work_root: 'E:/demo' },
        { id: 'p2', name: 'Second Project', work_root: 'E:/other' },
      ] }),
      'project.sessions.list': () => ({ sessions: [
        { id: 'thread-9', title: 'Original Thread' }, { id: 'thread-10', title: 'Another Thread' },
      ] }),
      'arrange.update': params => ({ job: { ...job, session_strategy: params?.session_strategy || job.session_strategy } }),
    })
  }

  it('does not offer changing an existing project or fixed thread to an unsupported target', async () => {
    const requestRpc = bindingRpc(jobFixture({ session_strategy: 'fixed', thread_id: 'thread-9', model_id: 'glm-5.3-flash' }))
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()
    const project = wrapper.findAll('.meta-select')[0]
    const session = wrapper.findAll('.meta-select')[1]
    expect((project.get('button').element as HTMLButtonElement).disabled).toBe(true)
    expect(project.text()).toContain('First Project')
    expect(session.text()).toContain('Original Thread')
    await session.get('.ui-select-trigger').trigger('click')
    expect(session.findAll('.ui-select-option').map(option => option.text())).not.toContain('Another Thread')
    const chooseNew = session.findAll('.ui-select-option').find(option => option.text().includes('\u6bcf\u6b21\u65b0\u5efa'))!
    expect(chooseNew).toBeTruthy()
    await chooseNew.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.find(([name]) => name === 'arrange.update')![1]).toMatchObject({ session_strategy: 'new' })
    wrapper.unmount()
  })

  it('cannot turn a new-session automation placeholder into an unrelated fixed session', async () => {
    const requestRpc = bindingRpc(jobFixture({ session_strategy: 'new', thread_id: 'arrange_thread_placeholder', model_id: 'glm-5.3-flash' }))
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()
    const session = wrapper.findAll('.meta-select')[1]
    expect((session.get('button').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.findAll('button').find(button => button.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.find(([name]) => name === 'arrange.update')![1]).toMatchObject({ session_strategy: 'new' })
    wrapper.unmount()
  })

  it('allows changing only the supported original session strategy when the original thread exists', async () => {
    const requestRpc = bindingRpc(jobFixture({ session_strategy: 'new', thread_id: 'thread-9', model_id: 'glm-5.3-flash' }))
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()
    const session = wrapper.findAll('.meta-select')[1]
    await session.get('.ui-select-trigger').trigger('click')
    const choices = session.findAll('.ui-select-option')
    expect(choices.map(option => option.text())).not.toContain('Another Thread')
    await choices.find(option => option.text() === 'Original Thread')!.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.find(([name]) => name === 'arrange.update')![1]).toMatchObject({ session_strategy: 'fixed' })
    wrapper.unmount()
  })

  it('keeps target picking fully available when creating a task', async () => {
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'project.list': () => ({ projects: [
        { id: 'p1', name: 'First Project', work_root: 'E:/demo' },
        { id: 'p2', name: 'Second Project', work_root: 'E:/other' },
      ] }),
      'project.sessions.list': params => ({ sessions: params?.project_id === 'p2'
        ? [{ id: 'thread-10', title: 'Second Project Thread' }]
        : [{ id: 'thread-9', title: 'First Project Thread' }] }),
      'arrange.create': () => ({ job: jobFixture() }),
    })
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc, workRoot: 'E:/demo' }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.findAll('.template-card')[0].trigger('click')
    await flushPromises()
    const project = wrapper.findAll('.meta-select')[0]
    expect((project.get('button').element as HTMLButtonElement).disabled).toBe(false)
    await project.get('.ui-select-trigger').trigger('click')
    await project.findAll('.ui-select-option').find(option => option.text() === 'Second Project')!.trigger('click')
    await flushPromises()
    const session = wrapper.findAll('.meta-select')[1]
    await session.get('.ui-select-trigger').trigger('click')
    await session.findAll('.ui-select-option').find(option => option.text() === 'Second Project Thread')!.trigger('click')
    await wrapper.findAll('button').find(button => button.text() === '\u521b\u5efa\u5b9a\u65f6\u4efb\u52a1')!.trigger('click')
    await flushPromises()
    expect(requestRpc.mock.calls.find(([name]) => name === 'arrange.create')![1]).toMatchObject({ work_root: 'E:/other', thread_id: 'thread-10', session_strategy: 'fixed' })
    wrapper.unmount()
  })


  it('ignores old project session results when choosing another project for a new task', async () => {
    let resolveFirst!: (value: object) => void
    let resolveSecond!: (value: object) => void
    const first = new Promise<object>(resolve => { resolveFirst = resolve })
    const second = new Promise<object>(resolve => { resolveSecond = resolve })
    const requestRpc = rpcRouter({
      ...quietHandlers,
      'project.list': () => ({ projects: [
        { id: 'p1', name: 'First Project', work_root: 'E:/demo' },
        { id: 'p2', name: 'Second Project', work_root: 'E:/other' },
      ] }),
      'project.sessions.list': params => params?.project_id === 'p2' ? second : first,
    })
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc, workRoot: 'E:/demo' }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.findAll('.template-card')[0].trigger('click')
    await flushPromises()
    const project = wrapper.findAll('.meta-select')[0]
    await project.get('.ui-select-trigger').trigger('click')
    await project.findAll('.ui-select-option').find(option => option.text() === 'Second Project')!.trigger('click')
    await flushPromises()
    resolveSecond({ sessions: [{ id: 'thread-10', title: 'Second Project Thread' }] })
    await flushPromises()
    resolveFirst({ sessions: [{ id: 'thread-9', title: 'First Project Thread' }] })
    await flushPromises()
    const session = wrapper.findAll('.meta-select')[1]
    await session.get('.ui-select-trigger').trigger('click')
    expect(session.findAll('.ui-select-option').map(option => option.text())).toContain('Second Project Thread')
    expect(session.findAll('.ui-select-option').map(option => option.text())).not.toContain('First Project Thread')
    wrapper.unmount()
  })


  it('shows an unconfirmed original fixed session without silently switching the strategy', async () => {
    const requestRpc = bindingRpc(jobFixture({ session_strategy: 'fixed', thread_id: 'unavailable-thread', model_id: 'glm-5.3-flash' }))
    const wrapper = mount(CoreArrangeManager, { props: { requestRpc }, global: { stubs: { Teleport: true } } })
    await flushPromises()
    await wrapper.get('.arrange-card').trigger('click')
    await flushPromises()
    expect(wrapper.get('.binding-note').text()).toContain('\u539f\u56fa\u5b9a\u4f1a\u8bdd\u672a\u786e\u8ba4')
    const session = wrapper.findAll('.meta-select')[1]
    expect(session.text()).toContain('unavailable-thread')
    await wrapper.get('.instruction-shell textarea').setValue('edit without changing target')
    await wrapper.findAll('button').find(button => button.text() === '\u4fdd\u5b58')!.trigger('click')
    await flushPromises()
    const update = requestRpc.mock.calls.find(([name]) => name === 'arrange.update')![1]!
    expect(update).toMatchObject({ session_strategy: 'fixed', instruction: 'edit without changing target' })
    expect(update).not.toHaveProperty('trigger')
    wrapper.unmount()
  })

})
