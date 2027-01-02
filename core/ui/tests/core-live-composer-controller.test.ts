// user:“测试，提交打包发布”+(补齐测试替身的暂停和终止接口，保持正式控制契约)。
import { nextTick, ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { useCoreLiveComposerController } from '../src/composables'
import type { CoreInputItem } from '../src'

const commands = [
  { name: 'compact', title: 'Compact', description: '', icon: '/', source: 'core', action: 'run_action' },
  { name: 'reviewer', title: 'Reviewer', description: '', icon: '/', source: 'member', action: 'insert_token' },
] as const

describe('useCoreLiveComposerController', () => {
  it('resumes only an empty composer with an interrupted turn and uses no start message', async () => {
    const text = ref('')
    const resumable = ref('turn-1')
    const attachments = ref<CoreInputItem[]>([])
    const calls: string[] = []
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref('thread-1'), connectedThreadId: ref('thread-1'),
      connectionState: ref('open'), text, cursor: ref(0), status: ref('idle'), attachments,
      resumableTurnId: resumable,
      connect: async () => undefined,
      resumeTurn: async (threadId, turnId) => { calls.push(`resume:${threadId}:${turnId}`) },
      startTurn: async () => { calls.push('start') },
      interruptTurn: async () => undefined, forceResetTurn: async () => undefined,
      queueInput: async () => undefined, listCommands: async () => [],
      getWorkRoot: () => '', executeCommand: async () => true,
    })
    expect(controller.actionMode.value).toBe('resume')
    await controller.submit()
    expect(calls).toEqual(['resume:thread-1:turn-1'])
    expect(text.value).toBe('')
    text.value = 'new request'
    expect(controller.actionMode.value).toBe('send')
    text.value = ''
    attachments.value = [{ type: 'text', text: 'attachment' }]
    expect(controller.actionMode.value).toBe('send')
    attachments.value = []
    resumable.value = ''
    expect(controller.actionMode.value).toBe('send')
  })

  it('refreshes the command catalog when a new slash candidate starts', async () => {
    const text = ref('')
    const cursor = ref(0)
    let requests = 0
    useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor,
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => {
        requests += 1
        return []
      },
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async () => true,
    })

    text.value = '/'
    cursor.value = 1
    await nextTick()
    await Promise.resolve()

    expect(requests).toBe(1)
  })

  it('starts the captured thread with its captured work root and turn options after a session switch', async () => {
    const activeThreadId = ref<string | null>('thread-a')
    const connectedThreadId = ref('')
    const connectionState = ref<'connecting' | 'open' | 'closed' | 'error'>('closed')
    const text = ref('write from A')
    const started: Array<{ threadId: string; workRoot?: string; options?: Record<string, unknown> }> = []
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId,
      connectedThreadId,
      connectionState,
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async (threadId) => {
        connectedThreadId.value = threadId
        connectionState.value = 'open'
        activeThreadId.value = 'thread-b'
      },
      startTurn: async (threadId, _input, workRoot, options) => {
        started.push({ threadId, workRoot, options })
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => activeThreadId.value === 'thread-a' ? 'E:\\A' : 'E:\\B',
      turnOptions: () => ({ model_id: activeThreadId.value === 'thread-a' ? 'model-a' : 'model-b' }),
      executeCommand: async () => true,
    })

    await controller.submit({ clearComposer: true })

    expect(started).toEqual([{
      threadId: 'thread-a',
      workRoot: 'E:\\A',
      options: { model_id: 'model-a' },
    }])
  })

  it('reports an async turn-options failure and releases the submit guard', async () => {
    const errors: string[] = []
    const statuses: string[] = []
    let attempts = 0
    let starts = 0
    const text = ref('study this')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('study:main'),
      connectedThreadId: ref('study:main'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => { starts += 1 },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => '',
      turnOptions: async () => {
        attempts += 1
        if (attempts === 1) throw new Error('Study context unavailable')
        return { active_mode: 'study:study' }
      },
      executeCommand: async () => true,
      onError: (message) => errors.push(message),
      setStatusText: (message) => statuses.push(message),
    })

    expect(await controller.submit()).toBeNull()
    expect(errors).toEqual(['Study context unavailable'])
    expect(statuses).toEqual([''])
    await controller.submit()
    expect(attempts).toBe(2)
    expect(starts).toBe(1)
  })

  it('reports a rejected turn start only through the error channel', async () => {
    const errors: string[] = []
    const statuses: string[] = []
    const text = ref('run this task')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => { throw new Error('turn rejected') },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async () => true,
      onError: (message) => errors.push(message),
      setStatusText: (message) => statuses.push(message),
    })

    await expect(controller.submit()).resolves.toMatchObject({ status: 'started', ok: false })
    expect(errors).toEqual(['turn rejected'])
    expect(statuses).toEqual([''])
    expect(statuses).not.toContain('turn rejected')
  })

  it('keeps a successful turn successful when the post-start callback fails', async () => {
    const text = ref('write a test')
    const attachments = ref<CoreInputItem[]>([{ type: 'attachment', attachment_id: 'a-1' }])
    const errors: string[] = []
    let clearedText = ''
    let clearedAttachments = 0
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments,
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async () => true,
      clearComposer: (value) => {
        clearedText = value
        text.value = ''
      },
      clearAttachments: () => {
        clearedAttachments += 1
        attachments.value = []
      },
      onTurnStarted: async () => {
        throw new Error('refresh failed')
      },
      onTurnStartedError: (error) => errors.push(error instanceof Error ? error.message : String(error)),
    })

    await expect(controller.submit({ clearComposer: true })).resolves.toMatchObject({ status: 'started', ok: true })
    await Promise.resolve()

    expect(clearedText).toBe('write a test')
    expect(clearedAttachments).toBe(1)
    expect(errors).toEqual(['refresh failed'])
  })

  it('ignores stale command catalog success and failure after a thread change', async () => {
    const activeThreadId = ref<string | null>('thread-a')
    const connectedThreadId = ref('thread-a')
    const connectionState = ref<'connecting' | 'open' | 'closed' | 'error'>('open')
    let resolveA: (value: unknown[]) => void = () => undefined
    let resolveB: (value: unknown[]) => void = () => undefined
    let rejectLate: (reason?: unknown) => void = () => undefined
    const catalogA = new Promise<unknown[]>((resolve) => {
      resolveA = resolve
    })
    const catalogB = new Promise<unknown[]>((resolve) => {
      resolveB = resolve
    })
    const lateFailure = new Promise<unknown[]>((_resolve, reject) => {
      rejectLate = reject
    })
    let catalogRequestCount = 0
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId,
      connectedThreadId,
      connectionState,
      text: ref(''),
      cursor: ref(0),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async (threadId) => {
        connectedThreadId.value = threadId
      },
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => {
        catalogRequestCount += 1
        if (catalogRequestCount === 1) return await catalogA
        if (catalogRequestCount === 2) return await catalogB
        return await lateFailure
      },
      getWorkRoot: () => activeThreadId.value === 'thread-a' ? 'E:\\A' : 'E:\\B',
      executeCommand: async () => true,
    })

    const loadingA = controller.loadCommandCatalog()
    await Promise.resolve()
    activeThreadId.value = 'thread-b'
    controller.resetForThreadChange()
    const loadingB = controller.loadCommandCatalog()
    await Promise.resolve()
    resolveB([{ name: 'b-command' }])
    await loadingB

    resolveA([{ name: 'a-command' }])
    await loadingA
    expect(controller.commandCatalog.value.map(command => command.name)).toEqual(['b-command'])
    expect(controller.commandError.value).toBe('')

    activeThreadId.value = 'thread-a'
    const staleFailure = controller.loadCommandCatalog('thread-a')
    await Promise.resolve()
    activeThreadId.value = 'thread-b'
    controller.resetForThreadChange()
    rejectLate(new Error('A failed late'))
    await staleFailure
    expect(controller.commandCatalog.value).toEqual([])
    expect(controller.commandError.value).toBe('')
  })

  it('ignores an old catalog load invoked after the active thread moved to B', async () => {
    const calls: string[] = []
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-b'),
      connectedThreadId: ref('thread-b'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text: ref(''),
      cursor: ref(0),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async (threadId) => {
        calls.push(`connect:${threadId}`)
      },
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => {
        calls.push('list')
        return []
      },
      getWorkRoot: () => 'E:\\B',
      executeCommand: async () => true,
      setStatusText: (text) => calls.push(`status:${text}`),
    })
    controller.commandCatalog.value = [{
      name: 'b-command', title: 'B command', description: '', icon: '/', source: 'core', action: 'run_action',
    }]

    await expect(controller.loadCommandCatalog('thread-a')).resolves.toBe(false)

    expect(calls).toEqual([])
    expect(controller.commandCatalog.value.map(command => command.name)).toEqual(['b-command'])
    expect(controller.commandError.value).toBe('')
  })

  it('runs a command against the thread and work root captured before connection', async () => {
    const activeThreadId = ref<string | null>('thread-a')
    const connectedThreadId = ref('')
    const connectionState = ref<'connecting' | 'open' | 'closed' | 'error'>('closed')
    const calls: string[] = []
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId,
      connectedThreadId,
      connectionState,
      text: ref(''),
      cursor: ref(0),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async (threadId) => {
        calls.push(`connect:${threadId}`)
        connectedThreadId.value = threadId
        connectionState.value = 'open'
        activeThreadId.value = 'thread-b'
      },
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => activeThreadId.value === 'thread-a' ? 'E:\\A' : 'E:\\B',
      executeCommand: async (threadId, command, workRoot, argumentsText) => {
        calls.push(`command:${threadId}:${command}:${workRoot}:${argumentsText || ''}`)
        return true
      },
    })

    await expect(controller.runCommand('compact')).resolves.toBe(true)

    expect(calls).toEqual(['connect:thread-a', 'command:thread-a:compact:E:\\A:'])
  })

  it('clears a running action command immediately and exposes stop until it settles', async () => {
    const text = ref('/compact')
    const status = ref('running')
    const clearedTexts: string[] = []
    let resolveCommand: (value: boolean) => void = () => undefined
    const commandResult = new Promise<boolean>((resolve) => {
      resolveCommand = resolve
    })
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('thread-1:command:compact:running'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status,
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [...commands],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async () => commandResult,
      clearComposer: (submittedText) => {
        clearedTexts.push(submittedText)
        if (text.value.trim() === submittedText) text.value = ''
      },
    })
    controller.commandCatalog.value = [...commands]

    const submission = controller.submit({ clearComposer: true })
    await Promise.resolve()

    expect(text.value).toBe('')
    expect(clearedTexts).toEqual(['/compact'])
    expect(controller.actionMode.value).toBe('stop')

    status.value = 'completed'
    resolveCommand(true)
    await submission
    expect(controller.actionMode.value).toBe('send')
  })

  it('settles every submission outcome so the host can retire its placeholder', async () => {
    const settled: string[] = []
    const text = ref('')
    const status = ref('running')
    let queueFails = false
    // user:“设置中可调消息发送后直接引导或排队，默认直接引导，默认为enter，特殊发送为ctrl enter”
    // +(本用例用「排队」模式验证两条落点都会结算：普通键排队，Ctrl/Cmd+Enter 特殊发送成引导)。
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('turn-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status,
      sendMode: ref<'guide' | 'queue'>('queue'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      steerTurn: async () => {
        settled.push('guided')
        return { ok: true }
      },
      queueInput: async () => {
        if (queueFails) throw new Error('queue unavailable')
        settled.push('queued')
      },
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
      clearComposer: () => {
        text.value = ''
      },
      setStatusText: () => undefined,
      onError: () => undefined,
      onSubmitSettled: () => {
        settled.push('settled')
      },
    })

    // 引导（特殊发送）：不产生用户消息，也必须结算，否则宿主的“待发送”占位永远挂着
    text.value = '改成蓝色'
    await controller.submit({ clearComposer: true, specialSend: true })

    // 排队：同样不产生用户消息
    text.value = '顺便把页脚也换掉'
    await controller.submit({ clearComposer: true })

    // 提交失败也要结算（错误提示走 onError，占位不能留）
    queueFails = true
    text.value = '这次会失败'
    await controller.submit({ clearComposer: true })

    // 正常发送：新用户消息随后出现，占位同样在结算时收掉
    status.value = 'idle'
    text.value = '写一个文档'
    await controller.submit({ clearComposer: true })

    expect(settled).toEqual([
      'guided', 'settled',
      'queued', 'settled',
      'settled',
      'settled',
    ])
  })

  it('settles a steer that became a new turn as accepted, never as guidance or queue', async () => {
    const calls: string[] = []
    const statusTexts: string[] = []
    const text = ref('')
    const status = ref('running')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('turn-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status,
      sendMode: ref<'guide' | 'queue'>('guide'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      steerTurn: async () => {
        calls.push('steer')
        return { ok: false, submitted: true }
      },
      queueInput: async () => {
        calls.push('queued')
      },
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
      clearComposer: () => {
        text.value = ''
      },
      setStatusText: (value) => statusTexts.push(value),
      onError: () => undefined,
      onTurnStarted: () => {
        calls.push('turn-started')
      },
    })

    // user:“引导在结束边界之后被接收：原回合结束，创建一条真实用户消息并开启新回合”
    // +(这条发送的落点已经是新回合里的一条用户消息：不排队、不显示引导成功、按
    //   一次正常发送收尾)。
    text.value = '换一种做法'
    const result = await controller.submit({ clearComposer: true })
    await Promise.resolve()

    expect(result?.status).toBe('submitted')
    expect(calls).toEqual(['steer', 'turn-started'])
    expect(statusTexts).toEqual([])
    expect(text.value).toBe('')
  })

  it('never stops the running turn from the keyboard', async () => {
    const calls: string[] = []
    const text = ref('')
    const status = ref('running')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('turn-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status,
      sendMode: ref<'guide' | 'queue'>('queue'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => {
        calls.push('start')
      },
      interruptTurn: async () => {
        calls.push('stop')
      },
      forceResetTurn: async () => undefined,
      queueInput: async () => {
        calls.push('queue')
      },
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
      clearComposer: () => {
        text.value = ''
      },
      setStatusText: () => undefined,
    })

    // 空 composer + 运行中：按钮是停止形态，但回车只发送——无内容可发就什么都不做
    expect(controller.actionMode.value).toBe('stop')
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(calls).toEqual([])
    await controller.handleKeyup(new KeyboardEvent('keyup', { key: 'Enter' }), 0)
    expect(calls).toEqual([])

    // 第一次回车发送并清空 composer，按钮随即翻成停止形态；
    // 第二次回车（习惯性重复发送 / IME 确认）同样不能停掉整轮
    text.value = '改成蓝色'
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(calls).toEqual(['queue'])
    expect(text.value).toBe('')
    expect(controller.actionMode.value).toBe('stop')
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter' }))
    await controller.handleKeyup(new KeyboardEvent('keyup', { key: 'Enter' }), 0)
    expect(calls).toEqual(['queue'])
  })

  it('special send flips the configured mode while running and never touches the queue on empty input', async () => {
    const calls: string[] = []
    const text = ref('')
    const status = ref('running')
    // user:“应该为输入框有东西的时候enter排队，ctrl+enter把当前的直接发出去（跳过正在排队），
    // ctrl enter和enter均不对已经排队的项进行操作，输入框为空的时候ctrl enter和enter均不应该发送任何东西”
    // +(默认「直接引导」模式：Enter 引导，Ctrl+Enter 排队；空输入两个键都不发)。
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('turn-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status,
      sendMode: ref<'guide' | 'queue'>('guide'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => {
        calls.push('start')
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      steerTurn: async () => {
        calls.push('steer')
        return { ok: true }
      },
      queueInput: async () => {
        calls.push('queue')
      },
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
      clearComposer: () => {
        text.value = ''
      },
      setStatusText: () => undefined,
    })

    // 空输入：Enter 与 Ctrl+Enter 都不发送、不排队、不引导
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true }))
    expect(calls).toEqual([])

    // Enter：直接引导进当前回合
    text.value = '补充一句'
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(calls).toEqual(['steer'])
    expect(text.value).toBe('')

    // Ctrl+Enter：特殊发送——跳过引导，进队列
    text.value = '晚点再做'
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true }))
    expect(calls).toEqual(['steer', 'queue'])
    expect(text.value).toBe('')
  })

  it('keeps the special-send side on the fallback keyup and ignores IME-confirm Enter', async () => {
    const calls: string[] = []
    const text = ref('')
    // user:“直接enter是引导还是排队的切换在设置通用页面中加上”+
    // (排队模式下不按 Ctrl 的回车进队列，按住 Ctrl 的回车跳过队列直接引导；
    //  输入法确认键（keyCode 229）不是发送指令，空输入也不发。)
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      activeTurnId: ref('turn-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status: ref('running'),
      sendMode: ref<'guide' | 'queue'>('queue'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => {
        calls.push('start')
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      steerTurn: async () => {
        calls.push('steer')
        return { ok: true }
      },
      queueInput: async () => {
        calls.push('queue')
      },
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
      clearComposer: () => {
        text.value = ''
      },
      setStatusText: () => undefined,
    })

    // 输入法确认键不能触发发送
    const imeEvent = new KeyboardEvent('keydown', { key: 'Enter' })
    Object.defineProperty(imeEvent, 'keyCode', { value: 229 })
    await controller.handleKeydown(imeEvent)
    expect(calls).toEqual([])

    // keydown 被吞掉、只剩 keyup 补发时，Ctrl 仍执行另一种落点
    text.value = '晚点再做'
    const ctrlKeyup = new KeyboardEvent('keyup', { key: 'Enter', ctrlKey: true })
    await controller.handleKeyup(ctrlKeyup, 0)
    expect(calls).toEqual(['steer'])
    expect(text.value).toBe('')

    // 不按修饰键的补发沿用设置本身：排队
    text.value = '轮到再做'
    await controller.handleKeyup(new KeyboardEvent('keyup', { key: 'Enter' }), 0)
    expect(calls).toEqual(['steer', 'queue'])
    expect(text.value).toBe('')
  })

  it('owns command loading, palette selection, and live submission effects', async () => {
    const calls: string[] = []
    const activeThreadId = ref<string | null>('thread-1')
    const activeTurnId = ref('turn-1')
    const connectedThreadId = ref('')
    const connectionState = ref<'connecting' | 'open' | 'closed' | 'error'>('closed')
    const text = ref('/')
    const cursor = ref(1)
    const status = ref('idle')
    const attachments = ref<CoreInputItem[]>([])
    const statusText = ref('')
    const clearedTexts: string[] = []
    let clearedAttachments = 0

    const controller = useCoreLiveComposerController({
      pauseTurn: async (threadId) => {
        calls.push(`pause:${threadId}`)
      },
      activeThreadId,
      activeTurnId,
      connectedThreadId,
      connectionState,
      text,
      cursor,
      status,
      attachments,
      connect: async (threadId) => {
        calls.push(`connect:${threadId}`)
        connectedThreadId.value = threadId
        connectionState.value = 'open'
      },
      startTurn: async (threadId, input) => {
        calls.push(`start:${threadId}:${JSON.stringify(input)}`)
      },
      interruptTurn: async (threadId) => {
        calls.push(`stop:${threadId}`)
      },
      forceResetTurn: async () => undefined,
      steerTurn: async (threadId, turnId, input) => {
        calls.push(`steer:${threadId}:${turnId}:${JSON.stringify(input)}`)
        return { ok: true }
      },
      queueInput: async (threadId, input) => {
        calls.push(`queue:${threadId}:${JSON.stringify(input)}`)
      },
      listCommands: async () => [...commands],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async (threadId, command, workRoot, argumentsText) => {
        calls.push(`command:${threadId}:${command}:${workRoot}:${argumentsText || ''}`)
        return true
      },
      clearComposer: (submittedText) => {
        clearedTexts.push(submittedText)
        if (text.value.trim() === submittedText) text.value = ''
      },
      clearAttachments: (files) => {
        // 只统计“真的带走了附件”的清空：引导等无附件提交也会走清空回调（清的是空列表）。
        if (files?.length) clearedAttachments += 1
        attachments.value = []
      },
      setStatusText: (value) => {
        statusText.value = value
      },
      messages: {
        queued: 'Queued by member',
        guided: 'Guided by member',
        stopping: 'Stopping by member',
      },
    })

    await controller.loadCommandCatalog()
    expect(controller.commandCatalog.value.map(command => command.name)).toEqual(['compact', 'reviewer'])
    expect(controller.commandError.value).toBe('')
    expect(calls).toEqual(['connect:thread-1'])

    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'ArrowDown' }))
    await controller.handleKeydown(new KeyboardEvent('keydown', { key: 'Enter' }))
    expect(text.value).toBe('/reviewer')
    expect(controller.paletteVisible.value).toBe(false)
    expect(calls).not.toContain('command:thread-1:reviewer:E:\\LamTools:')

    text.value = '/compact'
    cursor.value = text.value.length
    await controller.selectCommand(commands[0])
    expect(calls).not.toContain('command:thread-1:compact:E:\\LamTools:')
    expect(text.value).toBe('/compact')
    await controller.submit({ clearComposer: true })
    expect(calls).toContain('command:thread-1:compact:E:\\LamTools:')
    expect(text.value).toBe('')

    text.value = 'stop now'
    status.value = 'running'
    // 默认「直接引导」模式下，运行中的普通发送键就是引导（不再需要旧的 forceGuide 标记）。
    await controller.submit({ clearComposer: true })
    expect(calls).toContain('steer:thread-1:turn-1:[{"type":"text","text":"stop now"}]')
    expect(statusText.value).toBe('Guided by member')
    expect(clearedTexts).toContain('stop now')

    text.value = ''
    await controller.submit({ clearComposer: true })
    // 单击/提交的停止动作是“暂停”契约：走 pauseTurn，不直接 interrupt。
    expect(calls).toContain('pause:thread-1')
    expect(statusText.value).toBe('Stopping by member')
    status.value = 'cancelled'
    await nextTick()
    expect(statusText.value).toBe('')

    status.value = 'idle'
    text.value = 'write a test'
    attachments.value = [{ type: 'attachment', attachment_id: 'a-1' }]
    await controller.submit({ clearComposer: true })
    expect(calls).toContain('start:thread-1:[{"type":"text","text":"write a test"},{"type":"attachment","attachment_id":"a-1"}]')
    expect(statusText.value).toBe('')
    expect(clearedAttachments).toBe(1)
  })

  it('does not start the ordinary submit lifecycle for a standalone action', async () => {
    const calls: string[] = []
    const text = ref('/compact')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => {
        calls.push('start-turn')
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => {
        calls.push('queue-input')
      },
      listCommands: async () => [],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async (_threadId, command, workRoot, argumentsText) => {
        calls.push(`command:${command}:${workRoot}:${argumentsText || ''}`)
        return true
      },
      onSubmitStart: () => {
        calls.push('submit-start')
      },
      clearComposer: (submittedText) => {
        if (text.value.trim() === submittedText) text.value = ''
      },
    })
    controller.commandCatalog.value = [...commands]

    await expect(controller.submit({ clearComposer: true })).resolves.toMatchObject({
      status: 'command',
      command: 'compact',
      ok: true,
    })

    expect(calls).toEqual(['command:compact:E:\\LamTools:'])
    expect(text.value).toBe('')
  })

  it('keeps submit lifecycle for skills and unknown slash text', async () => {
    const calls: string[] = []
    const text = ref('')
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(0),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async (_threadId, input) => {
        calls.push(`start:${JSON.stringify(input)}`)
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => {
        calls.push('queue-input')
      },
      listCommands: async () => [],
      getWorkRoot: () => 'E:\\LamTools',
      executeCommand: async () => {
        calls.push('command')
        return true
      },
      onSubmitStart: () => {
        calls.push('submit-start')
      },
      clearComposer: () => {
        text.value = ''
      },
    })
    controller.commandCatalog.value = [...commands]

    text.value = '/reviewer inspect these changes'
    await expect(controller.submit({ clearComposer: true })).resolves.toMatchObject({ status: 'started' })
    text.value = '/unknown keep this as text'
    await expect(controller.submit({ clearComposer: true })).resolves.toMatchObject({ status: 'started' })

    expect(calls).toEqual([
      'submit-start',
      'start:[{"type":"skill","name":"reviewer","source_text":"/reviewer"},{"type":"text","text":" inspect these changes"}]',
      'submit-start',
      'start:[{"type":"text","text":"/unknown keep this as text"}]',
    ])
  })

  it('exposes command catalog failures without hiding the underlying error', async () => {
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text: ref(''),
      cursor: ref(0),
      status: ref('idle'),
      attachments: ref<CoreInputItem[]>([]),
      connect: async () => undefined,
      startTurn: async () => undefined,
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => {
        throw new Error('catalog unavailable')
      },
      getWorkRoot: () => '',
      executeCommand: async () => true,
      setStatusText: () => undefined,
    })

    await controller.loadCommandCatalog()
    expect(controller.commandCatalog.value).toEqual([])
    expect(controller.commandError.value).toBe('catalog unavailable')
  })
})

describe('external submissions (question card answers)', () => {
  // user:“在我输入框已有内容的时候，我提交一个回复，会把原有的输入框内容给吞掉，且没有恢复”+
  // (提问卡答案自带正文：答案照发，输入栏里正在写的草稿与待发附件一个都不动。)
  it('sends answered text without touching the composer draft or pending attachments', async () => {
    const text = ref('我还在写的东西')
    const attachments = ref<CoreInputItem[]>([{ type: 'text', text: '待发附件' }])
    const started: Array<{ text?: string; attachments?: unknown[] }> = []
    const controller = useCoreLiveComposerController({
      pauseTurn: async () => undefined,
      activeThreadId: ref<string | null>('thread-1'),
      connectedThreadId: ref('thread-1'),
      connectionState: ref<'connecting' | 'open' | 'closed' | 'error'>('open'),
      text,
      cursor: ref(text.value.length),
      status: ref('idle'),
      attachments,
      connect: async () => undefined,
      startTurn: async (_threadId, input) => {
        started.push({ text: input.map(item => ('text' in item ? item.text : '')).join(''), attachments: input })
      },
      interruptTurn: async () => undefined,
      forceResetTurn: async () => undefined,
      queueInput: async () => undefined,
      listCommands: async () => [],
      getWorkRoot: () => '',
      executeCommand: async () => true,
    })

    await controller.submit({ text: 'Q1 要不要继续？：继续', attachments: [] })

    expect(started).toHaveLength(1)
    expect(started[0].text).toBe('Q1 要不要继续？：继续')
    expect(text.value).toBe('我还在写的东西')
    expect(attachments.value).toHaveLength(1)
  })
})

describe('Sunday personal input', () => {
  it.each(['running', 'paused'] as const)('starts a new turn while %s; project queue preference does not apply', async (status) => {
    const thread = 'sunday:protagonist:test'
    const calls: string[] = []
    const controller = useCoreLiveComposerController({
      activeThreadId: ref(thread), connectedThreadId: ref(thread), connectionState: ref('open'),
      activeTurnId: ref(status === 'running' ? 'old' : ''), resumableTurnId: ref(status === 'paused' ? 'old' : ''),
      text: ref('new request'), cursor: ref(11), status: ref(status), sendMode: ref('queue'),
      attachments: ref<CoreInputItem[]>([]), connect: async () => undefined,
      startTurn: async () => { calls.push('start') },
      pauseTurn: async () => { calls.push('pause') },
      resumeTurn: async () => { calls.push('resume') },
      steerTurn: async () => { calls.push('guide'); return {ok:true} },
      queueInput: async () => { calls.push('queue') },
      interruptTurn: async () => undefined, forceResetTurn: async () => undefined,
      listCommands: async () => [], getWorkRoot: () => '', executeCommand: async () => true,
    })
    await controller.submit({clearComposer:true, specialSend:true})
    expect(calls).toEqual(['start'])
  })
})


describe('external answer with only child continuation available', () => {
  it('sends the answer to the active conversation without treating it as an empty child resume', async () => {
    const calls: string[] = []
    const controller = useCoreLiveComposerController({
      activeThreadId: ref('parent'), connectedThreadId: ref('parent'), connectionState: ref('open'),
      activeTurnId: ref(''), resumableTurnId: ref(''), text: ref(''), cursor: ref(0), status: ref('completed'),
      attachments: ref<CoreInputItem[]>([]), subAgentControl: ref(true), resumableSubAgents: ref(['worker']),
      resumeSubAgents: async () => { calls.push('child-resume') },
      connect: async () => undefined,
      startTurn: async (_id, input) => { calls.push(`start:${JSON.stringify(input)}`) },
      pauseTurn: async () => undefined, interruptTurn: async () => undefined, forceResetTurn: async () => undefined,
      queueInput: async () => undefined, listCommands: async () => [], getWorkRoot: () => '', executeCommand: async () => true,
    })
    expect(controller.actionMode.value).toBe('resume')
    await expect(controller.submit()).resolves.toMatchObject({ status: 'resumed', ok: true })
    expect(calls.splice(0)).toEqual(['child-resume'])
    await expect(controller.submit({ text: 'Q1 继续吗？：继续' })).resolves.toMatchObject({ status: 'started', ok: true })
    expect(calls).toEqual(['start:' + JSON.stringify([{ type: 'text', text: 'Q1 继续吗？：继续' }])])
  })
})

it('skip retries reuse the same question identity and never submit composer input', async () => {
  const text=ref('keep draft'), attachments=ref<CoreInputItem[]>([{type:'text',text:'keep attachment'}])
  const turn=ref('turn-1')
  const calls:unknown[][]=[]
  const controller=useCoreLiveComposerController({
    pauseTurn:async()=>undefined, activeThreadId:ref('thread-1'), connectedThreadId:ref('thread-1'),
    connectionState:ref('open'), text, cursor:ref(0), status:ref('paused'), attachments,
    resumableTurnId:turn, connect:async()=>undefined,
    resumeTurn:async(...args)=>{calls.push(args); if(calls.length===1) throw Error('uncertain')},
    startTurn:async()=>{throw Error('must not start')},
    interruptTurn:async()=>undefined, forceResetTurn:async()=>undefined,
    queueInput:async()=>{throw Error('must not queue')}, listCommands:async()=>[],
    getWorkRoot:()=>'',executeCommand:async()=>true,
  })
  const payload={partId:'p1',groupId:'g1'}
  await expect(controller.skipQuestions(payload)).rejects.toThrow('uncertain')
  await controller.skipQuestions({...payload,partId:'rendered-again'})
  await controller.skipQuestions({partId:'p2',groupId:'g2'})
  expect(calls).toEqual([
    ['thread-1','turn-1',undefined,'question-skip:g1',{skipQuestions:true,skipQuestionGroupId:'g1'}],
    ['thread-1','turn-1',undefined,'question-skip:g1',{skipQuestions:true,skipQuestionGroupId:'g1'}],
    ['thread-1','turn-1',undefined,'question-skip:g2',{skipQuestions:true,skipQuestionGroupId:'g2'}],
  ])
  turn.value=''
  await expect(controller.skipQuestions(payload)).rejects.toThrow('当前任务没有可跳过的提问')
  expect(calls).toHaveLength(3)
  expect(text.value).toBe('keep draft')
  expect(attachments.value).toEqual([{type:'text',text:'keep attachment'}])
})
