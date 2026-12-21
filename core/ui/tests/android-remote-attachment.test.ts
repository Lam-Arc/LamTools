import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { encodeMultipartFile } from '../src/composer/upload'
import type { LamToolsRuntime, RuntimeFileCapabilities } from '../src/app/runtime'
import type { LayeredStatus } from '../src/app/remoteReconnect'

const host = vi.hoisted(() => ({
  invoke: vi.fn(),
  status: vi.fn(),
  remoteTransport: vi.fn(),
  mount: vi.fn(),
}))
vi.mock('@tauri-apps/api/core', () => ({ invoke: host.invoke }))
vi.mock('@tauri-apps/api/event', () => ({ listen: async () => () => {} }))
vi.mock('@/app/remoteSession.ts', () => ({
  ensureRemote: async () => null, readTicket: () => null, readKeepAlivePref: () => false,
  remoteStatus: host.status,
}))
vi.mock('@/transport/ipcTransport.ts', () => ({
  createIpcTransport: () => ({ connect: async () => {} }),
}))
vi.mock('@/transport/remoteTransport.ts', () => ({ createRemoteTransport: host.remoteTransport }))
// Keep the real runtime capability resolution; stub only the workbench and first paint.
vi.mock('@/workbench/createWorkbench.ts', () => ({ createWorkbench: () => ({}) }))
vi.mock('@/index.ts', () => import('../src/app/runtime'))
vi.mock('../src/core-app/AndroidApp.vue', () => ({ default: {} }))
vi.mock('../src/core-app/bootScreen.ts', () => ({
  bootScreen: () => ({ phase: vi.fn(), reveal: vi.fn(), fail: vi.fn() }),
}))
vi.mock('vue', () => ({
  createApp: (_view: unknown, { runtime }: { runtime: LamToolsRuntime }) => ({
    config: {}, mount: () => host.mount(runtime),
  }),
}))

const localPath = '/root/.sunday/inbox/synthetic.png'
const connected: LayeredStatus = {
  peer: 'paired-fixture', connected: true, view: 'connected',
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.resetModules()
  host.invoke.mockImplementation(async (command: string) => command === 'pick_paths' ? [localPath] : {})
  host.remoteTransport.mockImplementation(() => ({ connect: async () => {} }))
})

afterEach(() => { document.body.replaceChildren() })

async function boot(knownRemote: LayeredStatus | null): Promise<LamToolsRuntime> {
  host.status.mockResolvedValue(knownRemote)
  await import('../src/core-app/main-android')
  await vi.waitFor(() => expect(host.mount).toHaveBeenCalledTimes(1))
  return host.mount.mock.calls[0][0]
}

function open(picker: RuntimeFileCapabilities, options: Parameters<NonNullable<RuntimeFileCapabilities['pick']>>[0]) {
  expect(picker.pickPaths).toBeUndefined()
  expect(picker.pick).toBeTypeOf('function')
  const selected = picker.pick!(options)
  return { selected, input: document.querySelector<HTMLInputElement>('input[type=file]')! }
}

it('routes handset-only attachments through the native guest path, not byte upload', async () => {
  const runtime = await boot(null)
  const picker = runtime.capabilities.files!
  expect(runtime.capabilities.remote).toBeUndefined()
  expect(host.remoteTransport).not.toHaveBeenCalled()
  expect(picker.pick).toBeUndefined()
  expect(await picker.pickPaths!({ source: 'photos', accept: 'image/*' })).toEqual([localPath])
  expect(host.invoke).toHaveBeenCalledWith('pick_paths', { source: 'photos', accept: 'image/*' })
})

it('uses the native picker when a tunnel exists but the workbench is still local', async () => {
  const runtime = await boot({ ...connected, view: 'degraded' })
  expect(runtime.capabilities.remote).toBeUndefined()
  expect(host.remoteTransport).not.toHaveBeenCalled()
  expect(runtime.capabilities.files?.pick).toBeUndefined()
  expect(await runtime.capabilities.files?.pickPaths?.()).toEqual([localPath])
})

it('uses the paired destination and passes exact Android-selected bytes to the existing multipart contract', async () => {
  const runtime = await boot(connected)
  expect(runtime.capabilities.remote?.peer).toBe('paired-fixture')
  expect(host.remoteTransport).toHaveBeenCalledWith('paired-fixture')
  const { selected, input } = open(runtime.capabilities.files!, { source: 'file', multiple: true })
  expect(input.multiple).toBe(true)
  const bytes = Uint8Array.of(0, 0x89, 0xff, 0x80, 0x0a)
  const file = new File([bytes], 'synthetic.png', { type: 'image/png' })
  Object.defineProperty(input, 'files', { value: [file] })
  input.dispatchEvent(new Event('change'))
  const picks = await selected
  expect(picks).toEqual([file])
  expect(picks?.[0]).not.toHaveProperty('path')
  expect(host.invoke).not.toHaveBeenCalledWith('pick_paths', expect.anything())

  const multipart = await encodeMultipartFile(picks![0], { remote: true })
  expect(multipart.contentType).toMatch(/^multipart\/form-data; boundary=/)
  const body = Buffer.from(multipart.body)
  expect(body.toString()).toContain('name="file"; filename="synthetic.png"')
  expect(body.includes(Buffer.from(bytes))).toBe(true)
  expect(body.toString()).not.toContain(localPath)
  expect(input.isConnected).toBe(false)
})

it('preserves images, camera and cancellation on the remote picker', async () => {
  const picker = (await boot(connected)).capabilities.files!
  const { selected, input } = open(picker, { source: 'camera', multiple: true })
  expect(input.accept).toBe('image/*')
  expect(input.multiple).toBe(false)
  expect(input.getAttribute('capture')).toBe('environment')
  input.dispatchEvent(new Event('cancel'))
  expect(await selected).toBeNull()
  const photos = open(picker, { source: 'photos', multiple: true })
  expect(photos.input.accept).toBe('image/*')
  expect(photos.input.multiple).toBe(true)
  expect(photos.input.hasAttribute('capture')).toBe(false)
  photos.input.dispatchEvent(new Event('cancel'))
  expect(await photos.selected).toBeNull()
})

it('rejects oversize remote files before reading bytes, without applying the remote budget locally', async () => {
  const read = vi.fn(async () => Uint8Array.of(1, 2).buffer)
  const file = new File(['tiny mock'], 'synthetic.bin')
  Object.defineProperties(file, { size: { value: 47 * 1024 * 1024 + 1 }, arrayBuffer: { value: read } })
  await expect(encodeMultipartFile(file, { remote: true })).rejects.toThrow('47 MB')
  expect(read).not.toHaveBeenCalled()
  await encodeMultipartFile(file)
  expect(read).toHaveBeenCalledTimes(1)
})
