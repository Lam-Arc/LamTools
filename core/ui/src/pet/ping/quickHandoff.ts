export interface QuickCapturePayload { id: string; text: string; image: string }
export const QUICK_CAPTURE_EVENT = 'pet://ping/quick-capture'
export const QUICK_CAPTURE_ACK = 'pet://ping/quick-capture-ack'

export async function handoffQuickCapture(text: string, blob: Blob): Promise<void> {
  const image = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
  const { listen, emitTo } = await import('@tauri-apps/api/event')
  const id = crypto.randomUUID()
  let accept!: () => void
  const ack = new Promise<void>(resolve => { accept = resolve })
  const off = await listen<{id: string}>(QUICK_CAPTURE_ACK, ({payload}) => {
    if (payload.id === id) accept()
  })
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    await Promise.race([Promise.all([emitTo('ping-overlay', QUICK_CAPTURE_EVENT, { id, text, image } satisfies QuickCapturePayload), ack]), new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Error('快速问答窗口未就绪，请重试。')), 2500)
    })])
  } finally {
    if (timer !== undefined) clearTimeout(timer)
    off()
  }
}
