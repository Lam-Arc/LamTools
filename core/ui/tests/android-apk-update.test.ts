import { readFileSync } from 'node:fs'
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CoreSettings from '../src/components/CoreSettings.vue'
import { DEFAULT_THEME } from '../src/helpers/theme'
import { readUpdateAutoCheck, setUpdateAutoCheck, useCoreUpdateState } from '../src/composables/useCoreUpdateState.ts'
import { createAndroidUpdate } from '../src/core-app/androidUpdate.ts'

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')

describe('Sunday M package updates in the existing About & Updates surface', () => {
  it('wires the native mobile adapter for both Workbench modes, not through remote RPC', () => {
    const entry = read('../src/core-app/main-android.ts')
    // Android Vite loads this complete overlay, not the otherwise-correct
    // shared app. Asserting only the shared declaration missed three releases.
    const vite = read('../vite.config.android-app.ts')
    expect(vite).toContain("const override = resolve(__dirname, 'android', rel)")
    const app = read('../android/app/LamToolsApp.vue')
    const phone = read('../src/core-app/AndroidApp.vue')
    expect(entry).toContain('localAppUpdate: createAndroidUpdate(invoke)')
    expect(entry).toMatch(/capabilities = peer === null \? localCapabilities : \{\s*\.\.\.localCapabilities/)
    expect(phone).toContain('<LamToolsApp :runtime="runtime"')
    const route = app.slice(app.indexOf('const updateState = useCoreUpdateState('), app.indexOf('status: updateStatus,'))
    expect(route).toContain('const update = props.runtime.capabilities.localAppUpdate')
    expect(route).toContain('return update(method, params)')
    expect(route).not.toContain('requestConfigOperation')
    expect(app).toContain('if (props.runtime.capabilities.localAppUpdate && readUpdateAutoCheck())')
    expect(app).not.toContain('updateAutoInstall')
  })

  it('runs auto/manual check, downloads through native only and waits for Android confirmation', async () => {
    const native = vi.fn(async (command: string, { operation }: { operation: string }) => {
      expect(command).toBe('android_update')
      switch (operation) {
        case 'check': return { status: 'update_available', current_version: '0.1.7', latest_version: '0.1.7', install_supported: true, size: 123 }
        case 'download': return { ok: true, state: 'downloading', total: 123 }
        case 'status': return { ok: true, state: 'verified', received: 123, total: 123 }
        case 'install': return { ok: true, awaiting_user: true, message: 'Android' }
        default: throw new Error('unexpected checking/installing action')
      }
    })
    const state = useCoreUpdateState(createAndroidUpdate(native))
    const preference = readUpdateAutoCheck()
    setUpdateAutoCheck(true)
    try {
      if (readUpdateAutoCheck()) await state.check()
      expect(state.status.value).toBe('update_available')
      // Same versionName, updated versionCode: the native authority decides availability.
      expect(state.currentVersion.value).toBe(state.latestVersion.value)
      const remoteWindowsRpc = vi.fn(async (method: string) => {
        if (method.startsWith('update.')) throw new Error('Phone update must not call the paired Windows Core')
        return {}
      })
      const wrapper = mount(CoreSettings, {
        props: { models: [], providers: [], modelGroups: [], catalogView: 'provider',
          commandShellPlatform: 'other', density: 'standard', theme: structuredClone(DEFAULT_THEME),
          requestRpc: remoteWindowsRpc, updateState: state },
        global: { stubs: { Teleport: true } },
      })
      try {
        await flushPromises()
        await wrapper.get('[data-settings-section="about"]').trigger('click')
        await wrapper.get('[data-check-updates]').trigger('click')
        await flushPromises()
        expect(wrapper.get('[data-current-version]').text()).toContain('0.1.7')
        await wrapper.get('[data-download-installer]').trigger('click')
        await flushPromises()
        expect(state.installState.value).toBe('downloaded')
        expect(native.mock.calls.flatMap(([, { operation }]) => operation).filter(action => action !== 'status'))
          .toEqual(['check', 'check', 'download'])
        expect(remoteWindowsRpc.mock.calls.every(([method]) => !method.startsWith('update.'))).toBe(true)
        await wrapper.get('[data-run-installer]').trigger('click')
        await flushPromises()
        expect(native).toHaveBeenLastCalledWith('android_update', { operation: 'install' })
        expect(state.installState.value).toBe('downloaded') // Android cancel/retry must be possible.
        await wrapper.get('[data-run-installer]').trigger('click')
        await flushPromises()
        expect(native.mock.calls.filter(([, { operation }]) => operation === 'install')).toHaveLength(2)
        expect(state.installState.value).toBe('downloaded')
      } finally {
        wrapper.unmount()
      }
    } finally {
      setUpdateAutoCheck(preference)
    }
  })

  it('cannot give the native updater a URL or relay other Workbench methods', async () => {
    const native = vi.fn().mockResolvedValue({ ok: true })
    const request = createAndroidUpdate(native)
    await request('update.download', { download_url: 'https://example.invalid/desktop.exe' })
    expect(native).toHaveBeenCalledExactlyOnceWith('android_update', { operation: 'download' })
    await expect(request('fs.write')).rejects.toThrow('Unsupported Android update operation')
    expect(native).toHaveBeenCalledTimes(1)
  })
})
