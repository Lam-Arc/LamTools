import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import MaterialsView from '../src/components/MaterialsView.vue'

/**
 * user:“点产物，出现分屏是直接把 agent 区给占了”+
 * (资料库把“打开文件”交给宿主收口：整版页面下先收起自己，再让分屏出现在右边)。
 */
describe('MaterialsView open binding', () => {
  it('hands the resolved disk path to the host instead of opening in the main area', async () => {
    const openProjectFile = vi.fn(async () => {})
    const requestRpc = vi.fn(async (method: string) => (
      method === 'artifact.list'
        ? {
            artifacts: [{
              artifact_id: 'a1',
              name: 'report.pdf',
              kind: 'pdf',
              mime_type: 'application/pdf',
              path: 'workspace://out/report.pdf',
              work_root: 'E:/p',
              role: 'deliverable',
              source: 'agent_generated',
              availability: 'available',
            }],
          }
        : {}
    ))
    const wrapper = mount(MaterialsView, {
      props: { projectId: 'p', requestRpc, transport: {}, openProjectFile } as never,
    })
    for (let i = 0; i < 15; i += 1) await Promise.resolve()

    await wrapper.get('[data-material="a1"]').trigger('click')
    for (let i = 0; i < 15; i += 1) await Promise.resolve()

    expect(openProjectFile).toHaveBeenCalledTimes(1)
    const [path, scope] = openProjectFile.mock.calls[0] as unknown as [string, { workRoot: string; projectId?: string }]
    expect(path).toBe('E:/p\\out\\report.pdf')
    expect(scope.workRoot).toBe('E:/p')
    expect(scope.projectId).toBe('p')

    wrapper.unmount()
  })
})
