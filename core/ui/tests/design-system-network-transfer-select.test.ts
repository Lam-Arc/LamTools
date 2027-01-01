import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import TransferView from '../../src/lamtools_core/plugins/bundled/network-exploration/ui/src/TransferView.vue'
import UiSelect from '../src/components/UiSelect.vue'
describe('network transfer shared selects', () => {
  it('preserves numeric options, proxy availability and per-task limit action', async () => {
    const run = vi.fn(async (_method: string, _params: Record<string, unknown>, _message?: string): Promise<{ gid: string; status: string } | null> => null)
    const session = { state: { proxy: { running: false }, downloads: [] }, tasks: [{ gid: 'job', status: 'active', totalLength: 100, completedLength: 10, bytes_per_second: 0 }], busy: '', run, loadTasks: vi.fn() }
    const wrapper = mount(TransferView, { props: { session } })
    await wrapper.findAll('button').find(button => button.text().includes('更多选项'))!.trigger('click')
    wrapper.get('[data-transfer-connections]').getComponent(UiSelect).vm.$emit('update:modelValue', '4')
    wrapper.get('[data-transfer-speed]').getComponent(UiSelect).vm.$emit('update:modelValue', '1048576')
    await wrapper.get('input[aria-label="下载链接"]').setValue('https://example.com/file')
    const route = wrapper.get('[data-transfer-route]').getComponent(UiSelect)
    // user:“优化现有的，但是不加新功能”+(同时验证代理选项存在且禁用。)
    expect(route.props('options').find(item => item.value === 'proxy')).toMatchObject({ disabled: true })
    route.vm.$emit('update:modelValue', 'direct')
    await wrapper.find('form').trigger('submit')
    // user:“不要改别人要实现的功能”+(取得真正的任务回执才显示下载状态。)
    await flushPromises()
    const payload = { url: 'https://example.com/file', sha256: '', connections: 4, bytes_per_second: 1048576, route: 'direct' }
    expect(run).toHaveBeenCalledWith('transfer.add', payload)
    expect(wrapper.find('[data-download-join]').exists()).toBe(false)
    expect(session.loadTasks).not.toHaveBeenCalled()
    run.mockResolvedValueOnce({ gid: 'new-job', status: 'active' })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(run).toHaveBeenLastCalledWith('transfer.add', payload)
    expect(wrapper.get('[data-download-join][data-gid="new-job"] [role="status"]').text()).toBe('正在下载')
    expect(session.loadTasks).toHaveBeenCalledTimes(1)
    await wrapper.get('button[aria-label="展开下载详情"]').trigger('click')
    const taskLimit = wrapper.get('[data-transfer-task-limit]').getComponent(UiSelect)
    expect(taskLimit.props('modelValue')).toBe('0')
    taskLimit.vm.$emit('update:modelValue', '0')
    expect(run).not.toHaveBeenCalledWith('transfer.action', expect.anything(), expect.anything())
    expect(run).toHaveBeenCalledTimes(2)
    taskLimit.vm.$emit('update:modelValue', '5242880')
    await wrapper.vm.$nextTick()
    expect(run).toHaveBeenCalledWith('transfer.action', { gid: 'job', action: 'limit', bytes_per_second: 5242880 }, '下载限速已更新')
    wrapper.unmount()
  })

  it('distinguishes an unread task limit from an explicit unlimited setting', async () => {
    const run = vi.fn(async () => null)
    const session = { state: { proxy: { running: false }, downloads: [] }, tasks: [{ gid: 'job', status: 'active', totalLength: 100, completedLength: 10 }], busy: '', run, loadTasks: vi.fn() }
    const wrapper = mount(TransferView, { props: { session } })
    await wrapper.get('button[aria-label="展开下载详情"]').trigger('click')
    const taskLimit = wrapper.get('[data-transfer-task-limit]').getComponent(UiSelect)
    expect(taskLimit.props('modelValue')).toBe('')
    taskLimit.vm.$emit('update:modelValue', '0')
    await flushPromises()
    expect(run).toHaveBeenCalledExactlyOnceWith('transfer.action', { gid: 'job', action: 'limit', bytes_per_second: 0 }, '下载限速已更新')
    wrapper.unmount()
  })
})
