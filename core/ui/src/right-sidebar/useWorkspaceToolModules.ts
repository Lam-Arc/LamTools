import { computed, toValue, type Component, type MaybeRefOrGetter } from 'vue'
import { t } from '@/i18n'
import { contributionsFor, contributionState, pluginEnabled } from '@/plugins/contributions'
import { reconcileCoreSubAgentRun, selectCoreSubAgentRuns } from '@/agents/subAgentProjection'
import { subAgentRunIdentity } from '@/agents/subAgentDisplay'
import { resolveChecklistGroups } from '@/runtime/checklist'
import type { CoreMessage, CoreSubAgentRun, CoreSubAgentDurableRecord } from '@/types'
import type { RightSidebarPluginContribution, RightSidebarRpc } from './types'
import { workspaceToolIcon } from './toolIcons'
import RightSidebarChecklist from '@/components/RightSidebarChecklist.vue'
import RightSidebarWebSearch from '@/components/RightSidebarWebSearch.vue'
import RightSidebarRag from '@/components/RightSidebarRag.vue'
import RightSidebarProcesses from '@/components/RightSidebarProcesses.vue'
import CoreResourceStats from '@/components/CoreResourceStats.vue'
import CoreSubAgentPanel from '@/components/CoreSubAgentPanel.vue'
import PluginRegionBlocks from '@/components/PluginRegionBlocks.vue'

export interface WorkspaceToolContext {
  projectId?: string | null
  workRoot?: string | null
  sessionId?: string | null
  requestRpc?: RightSidebarRpc
  messages?: CoreMessage[]
  taskPlan?: unknown
  memberStatuses?: Record<string, string>
  memberStatusRecords?: Record<string, CoreSubAgentDurableRecord>
  subAgentDurableRecords?: Record<string, CoreSubAgentDurableRecord>
  contextWindow?: number | null
  processSignal?: unknown
  pluginContributions?: RightSidebarPluginContribution[]
  hiddenSubAgentIdentities?: readonly string[]
}

export interface WorkspaceToolModule {
  id: string
  title: string
  icon: Component
  component: Component
  componentProps: Record<string, unknown>
  hasOwnHeading?: boolean
}

// user:“右侧栏上方所有项均收进broswer后就删掉右侧栏吧”+(标签接手原组件和运行数据，也收录插件的区域入口)。
export function useWorkspaceToolModules(
  context: MaybeRefOrGetter<WorkspaceToolContext>,
  actions: { openSubAgent: (run: CoreSubAgentRun) => void; deleteSubAgent: (run: CoreSubAgentRun) => void },
  browser = false,
) {
  const props = () => toValue(context)
  const checklist = computed(() => resolveChecklistGroups(props().messages ?? [], props().taskPlan))
  const subAgents = computed(() => {
    const { messages, memberStatusRecords, memberStatuses, subAgentDurableRecords, hiddenSubAgentIdentities } = props()
    const dismissed = new Set(hiddenSubAgentIdentities)
    return selectCoreSubAgentRuns(messages ?? []).map(run => {
      const name = run.name.trim().toLowerCase()
      return reconcileCoreSubAgentRun(run, memberStatusRecords?.[name] ?? memberStatuses?.[name], subAgentDurableRecords?.[name])
    }).filter(run => !dismissed.has(subAgentRunIdentity(run)))
  })
  return computed<WorkspaceToolModule[]>(() => {
    const options = props()
    const request = { requestRpc: options.requestRpc, projectId: options.projectId, workRoot: options.workRoot, widgetEntry: null }
    const modules: WorkspaceToolModule[] = [
      { id: 'checklist', title: t('任务清单'), icon: workspaceToolIcon('checklist'), component: RightSidebarChecklist,
        get componentProps() { return { stepGroups: checklist.value } } },
      { id: 'resources', title: t('资源用量'), icon: workspaceToolIcon('resources'), component: CoreResourceStats, hasOwnHeading: true,
        componentProps: { title: t('资源用量'), messages: options.messages, sessionId: options.sessionId, contextWindow: options.contextWindow } },
      { id: 'sub-agents', title: t('子代理'), icon: workspaceToolIcon('sub-agents'), component: CoreSubAgentPanel, hasOwnHeading: true,
        get componentProps() { return {
          title: t('子代理'),
          runs: subAgents.value, activeSubAgentId: '', loading: false, errorText: '',
          onOpen: (id: string) => {
            const run = subAgents.value.find(item => item.subSessionId === id)
            if (run) actions.openSubAgent(run)
          },
          onDelete: actions.deleteSubAgent,
        } } },
      { id: 'web-search', title: t('联网搜索'), icon: workspaceToolIcon('web-search'), component: RightSidebarWebSearch, componentProps: request },
      { id: 'processes', title: t('后台进程'), icon: workspaceToolIcon('processes'), component: RightSidebarProcesses, hasOwnHeading: true,
        componentProps: { title: t('后台进程'), requestRpc: options.requestRpc, sessionId: options.sessionId, processSignal: options.processSignal } },
      { id: 'rag', title: t('知识检索'), icon: workspaceToolIcon('rag'), component: RightSidebarRag, componentProps: request },
    ]
    const regions = browser ? ['right', 'appRail'] : ['right']
    const counts = new Map<string, number>()
    for (const region of regions) {
      for (const item of contributionsFor(region)) {
        if (item.replace && !browser) continue
        const key = `${region}-${item.plugin}`
        const index = (counts.get(key) ?? 0) + 1
        counts.set(key, index)
        const id = `plugin-${key}-${index}`
        modules.push({ id, title: item.plugin === 'easynet' ? t('EasyNet 快捷工具') : item.plugin,
          icon: workspaceToolIcon(id), component: PluginRegionBlocks, componentProps: { regions: [item], requestRpc: options.requestRpc } })
      }
    }
    for (const entry of options.pluginContributions ?? []) {
      if (!entry.component) continue
      modules.push({ id: `plugin-${entry.id}`, title: entry.title, icon: entry.icon ?? workspaceToolIcon(entry.id),
        component: entry.component, componentProps: entry.componentProps ?? {} })
    }
    return modules.filter(item => item.id !== 'web-search' || !contributionState().loaded || pluginEnabled('websearch'))
  })
}
