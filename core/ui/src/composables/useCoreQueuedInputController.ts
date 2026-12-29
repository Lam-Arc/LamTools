import { computed, nextTick, ref, watch, type Ref } from 'vue'

export interface CoreQueuedInputControllerItem {
  id: string
  thread_id: string
  text: string
  status?: string
}

export interface UseCoreQueuedInputControllerOptions {
  activeTurnId: Readonly<Ref<string>>
  activeThreadId?: Readonly<Ref<string | null>>
  ensureConnected(threadId: string): Promise<void>
  updateQueueInput(threadId: string, queueItemId: string, text: string): Promise<void>
  deleteQueueInput(threadId: string, queueItemId: string): Promise<void>
  /** user:“排队项可拖拽上下移动重新排序”+(拖拽后的完整 id 顺序，交给 queue/reorder)。 */
  reorderQueueInputs(threadId: string, order: string[]): Promise<void>
  guideQueueInput(
    threadId: string,
    turnId: string,
    queueItemId: string,
    text?: string,
  ): Promise<{ applied: boolean; reason: string }>
  onError?(error: unknown): void
}

export function useCoreQueuedInputController(options: UseCoreQueuedInputControllerOptions) {
  const editingId = ref<string | null>(null)
  const draft = ref('')
  const lastError = ref('')
  function setError(threadId: string, message: string) {
    if (!options.activeThreadId || options.activeThreadId.value === threadId) lastError.value = message
  }
  if (options.activeThreadId) watch(options.activeThreadId, () => {
    lastError.value = ''
    cancelEdit()
  }, { flush: 'sync' })
  const submittingItemIds = ref(new Set<string>())
  const canGuide = computed(() => Boolean(options.activeTurnId.value))

  async function beginEdit(item: CoreQueuedInputControllerItem): Promise<boolean> {
    if (item.status !== 'queued' || submittingItemIds.value.has(item.id)) return false
    editingId.value = item.id
    draft.value = item.text
    await nextTick()
    const input = Array.from(document.querySelectorAll<HTMLInputElement>('[data-queued-input-edit]'))
      .find(element => element.dataset.queuedInputEdit === item.id)
    input?.focus()
    return true
  }

  function cancelEdit() {
    editingId.value = null
    draft.value = ''
  }

  // user:“全做”+(同一条排队消息的编辑、删除、引导共用锁，从连线前一直持有到请求结束)。
  async function mutateItem(item: CoreQueuedInputControllerItem, action: () => Promise<boolean>): Promise<boolean> {
    if (submittingItemIds.value.has(item.id)) return false
    submittingItemIds.value = new Set([...submittingItemIds.value, item.id])
    try {
      await options.ensureConnected(item.thread_id)
      const applied = await action()
      if (applied) setError(item.thread_id, '')
      return applied
    } catch (error) {
      reportError(item.thread_id, error)
      return false
    } finally {
      const next = new Set(submittingItemIds.value)
      next.delete(item.id)
      submittingItemIds.value = next
    }
  }

  async function save(item: CoreQueuedInputControllerItem): Promise<boolean> {
    if (editingId.value !== item.id || submittingItemIds.value.has(item.id)) return false
    const text = draft.value.trim()
    if (!text) {
      cancelEdit()
      return false
    }
    return await mutateItem(item, async () => {
      if (text !== item.text) {
        await options.updateQueueInput(item.thread_id, item.id, text)
      }
      if (editingId.value === item.id) cancelEdit()
      return true
    })
  }

  async function remove(item: CoreQueuedInputControllerItem): Promise<boolean> {
    return await mutateItem(item, async () => {
      await options.deleteQueueInput(item.thread_id, item.id)
      if (editingId.value === item.id) cancelEdit()
      return true
    })
  }

  // user:“排队项可拖拽上下移动重新排序”+(一次拖拽提交一份完整新顺序；写请求在途
  //   时忽略后续拖拽，避免两次重排交叉把顺序写乱。事件应用到快照后托盘自动重排)。
  const reordering = ref(false)
  async function reorder(items: CoreQueuedInputControllerItem[]): Promise<boolean> {
    if (reordering.value) return false
    const order = items.map(item => item.id).filter(Boolean)
    if (order.length < 1) return false
    reordering.value = true
    const threadId = items[0]?.thread_id || ''
    try {
      await options.ensureConnected(threadId)
      await options.reorderQueueInputs(threadId, order)
      setError(threadId, '')
      return true
    } catch (error) {
      reportError(threadId, error)
      return false
    } finally {
      reordering.value = false
    }
  }

  async function guide(item: CoreQueuedInputControllerItem): Promise<boolean> {
    if (item.status !== 'queued' || !canGuide.value) return false
    const turnId = options.activeTurnId.value
    // user:“及优化速度/逻辑”+(未修改的排队内容沿用服务端版本，保留技能展开和原始附件)。
    const edited = editingId.value === item.id ? draft.value.trim() : ''
    const text = edited && edited !== item.text.trim() ? edited : undefined
    return await mutateItem(item, async () => {
      const result = await options.guideQueueInput(item.thread_id, turnId, item.id, text)
      if (!result.applied) {
        // 本机（手机原生宿主）不支持运行中引导：这条已被降级成"本轮结束后发送"，
        // 内容留着，但这一轮看不到它——照实说，不要报成已生效。
        setError(item.thread_id, result.reason === 'native_turn_cannot_steer_live'
          ? '本机不支持运行中引导，已改为这一轮结束后发送'
          : (result.reason || 'Queue guidance was not applied'))
        return false
      }
      if (editingId.value === item.id) cancelEdit()
      return true
    })
  }

  function reportError(threadId: string, error: unknown) {
    setError(threadId, error instanceof Error ? error.message : String(error))
    options.onError?.(error)
  }

  return {
    beginEdit,
    canGuide,
    cancelEdit,
    draft,
    editingId,
    guide,
    lastError,
    reordering,
    remove,
    reorder,
    save,
    submittingItemIds,
  }
}
