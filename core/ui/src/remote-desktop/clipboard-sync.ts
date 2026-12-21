export type ClipboardSnapshot = { local: string; remote: string }

export function eligibleClipboardText(text: string): boolean {
  return Boolean(text && new TextEncoder().encode(text).length <= 1536
    && !Array.from(text).some(char => char.charCodeAt(0) < 32 && ![9, 10, 13].includes(char.charCodeAt(0))))
}

// user:“同步剪切板”+(建立基线后只传递发生变化的文本，同时变化时保留控制端的复制操作)。
export function clipboardChange(previous: ClipboardSnapshot | undefined, next: ClipboardSnapshot) {
  if (!previous || next.local === next.remote) return
  if (previous.local !== next.local && eligibleClipboardText(next.local)) {
    return { target: 'remote', text: next.local } as const
  }
  if (previous.remote !== next.remote && eligibleClipboardText(next.remote)) {
    return { target: 'local', text: next.remote } as const
  }
}
