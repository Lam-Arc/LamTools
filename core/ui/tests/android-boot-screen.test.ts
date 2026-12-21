import { expect, it, vi } from 'vitest'

it('reveals Android immediately when the workspace paints inside a display-contents wrapper', async () => {
  vi.useFakeTimers()
  document.body.innerHTML = '<div id="boot-screen"></div><div id="app"><div style="display:contents"><main></main></div></div>'
  const workspace = document.querySelector('main')!
  vi.spyOn(workspace, 'getBoundingClientRect').mockReturnValue({ width: 360, height: 640 } as DOMRect)
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => window.setTimeout(() => callback(0), 16))
  try {
    const { bootScreen } = await import('@/core-app/bootScreen')
    const shown = bootScreen().reveal()
    await vi.advanceTimersByTimeAsync(600)
    expect(document.getElementById('boot-screen')).toBeNull()
    await shown
  } finally {
    vi.restoreAllMocks()
    vi.useRealTimers()
    document.body.innerHTML = ''
  }
})
