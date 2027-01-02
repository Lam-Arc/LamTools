/** A single streaming T episode; closing aborts the provider request, no persistent session. */
import { reactive } from 'vue'
import { t } from '@/i18n/index.ts'

export type QuickTurn = { question: string; answer: string }

export function createQuickAsk() {
  const state = reactive({ visible: false, busy: false, text: '', error: '', turns: [] as QuickTurn[], question: '' })
  let base = '', screenshot: string | undefined
  let history: QuickTurn[] = []
  let controller: AbortController | null = null
  function close() {
    controller?.abort()
    controller = null
    history = []
    base = ''
    screenshot = undefined
    Object.assign(state, { visible: false, busy: false, text: '', error: '', turns: [], question: '' })
  }
  async function ask(apiBase: string, text: string, image?: Blob | string) {
    close()
    base = apiBase
    await request(text.trim() || t('请解释截图中的内容。'), image)
  }
  async function followup(text: string) {
    if (!state.visible || state.busy || !text.trim()) return
    if (history.length >= 20) {
      state.error = '快速问答已达本次对话上限，请关闭后重新开始。'
      return
    }
    await request(text.trim())
  }
  async function request(text: string, image?: Blob | string) {
    const previous = history.slice()
    if (previous.reduce((n, t) => n + t.question.length + t.answer.length, text.length) > 50000) {
      state.error = '快速问答上下文过长，请关闭后重新开始。'
      return
    }
    const run = new AbortController()
    controller = run
    Object.assign(state, { visible: true, busy: true, text: '', error: '', turns: previous, question: text })
    try {
      const image_url = typeof image === 'string' ? image : image ? await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = () => reject(reader.error)
        reader.readAsDataURL(image)
      }) : screenshot
      if (run.signal.aborted || controller !== run) return
      screenshot = image_url
      const response = await fetch(base + '/api/core/quick/ask', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, image_url, ...(previous.length ? { history: previous } : {}) }),
        signal: run.signal,
      })
      if (!response.ok) {
        const info = await response.json().catch(() => ({}))
        throw new Error(String(info.detail || response.statusText))
      }
      if (!response.body) throw new Error('Missing model response')
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let pending = '', done = false
      try {
        while (!done) {
          const chunk = await reader.read()
          if (chunk.done) break
          pending += decoder.decode(chunk.value, { stream: true })
          const lines = pending.split('\n')
          pending = lines.pop() || ''
          for (const line of lines) {
            if (!line.trim()) continue
            const event = JSON.parse(line)
            if (controller !== run) return
            if (event.error) throw new Error(event.error)
            if (event.delta) state.text += event.delta
            if (event.done) done = true
          }
        }
        if (!done) throw new Error('Model stream ended unexpectedly')
        if (!state.text) throw new Error('Model returned no answer')
        if (controller === run) history = [...previous, { question: text, answer: state.text }]
      } finally { await reader.cancel().catch(() => undefined) }
    } catch (error) {
      if (controller === run && !run.signal.aborted) state.error = error instanceof Error ? error.message : String(error)
    } finally {
      if (controller === run) state.busy = false
    }
  }
  return { state, ask, followup, close }
}
