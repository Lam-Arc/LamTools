import { afterEach, describe, expect, it, vi } from 'vitest'

describe('Sunday M desktop media entry', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  it.each([
    ['', '', false],
    ['unused', '0', false],
    ['minirtc', '', false],
    ['crossdesk-original', '', true],
    ['minirtc', '1', true],
  ] as const)('backend=%s candidate=%s desktop=%s', async (backend, candidate, enabled) => {
    vi.stubEnv('SUNDAY_REMOTE_BACKEND', backend)
    vi.stubEnv('SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE', candidate)
    const { default: config } = await import('../vite.config.android-app')
    expect(config.define?.['import.meta.env.VITE_SUNDAY_ANDROID_MEDIA']).toBe(JSON.stringify(enabled))
  })
})
