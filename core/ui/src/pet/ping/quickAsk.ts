/** A single streaming T episode; closing aborts the provider request, no persistent session. */
import { reactive } from 'vue'

export function createQuickAsk() {
  const state = reactive({ visible: false, busy: false, text: '', error: '' })
  let controller: AbortController | null = null
  function close() {
    controller?.abort()
    controller = null
    Object.assign(state, { visible: false, busy: false, text: '', error: '' })
  }
  async function ask(apiBase: string, text: string, image?: Blob) {
    close()
    const run = new AbortController()
    controller = run
    Object.assign(state, { visible: true, busy: true })
    try {
      const image_url = image ? await new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(String(reader.result))
        reader.onerror = () => reject(reader.error)
        reader.readAsDataURL(image)
      }) : undefined
      if (run.signal.aborted) return
      const response = await fetch(apiBase + '/api/core/quick/ask', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text.trim() || 'Explain the selected screenshot.', image_url }),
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
      } finally { await reader.cancel().catch(() => undefined) }
    } catch (error) {
      if (controller === run && !run.signal.aborted) state.error = error instanceof Error ? error.message : String(error)
    } finally {
      if (controller === run) state.busy = false
    }
  }
  return { state, ask, close }
}
