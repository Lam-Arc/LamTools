// @vitest-environment node
import { expect, it, vi } from 'vitest'
import { readPairedImage } from '../src/file-library/paired-image-preview'

const pixel = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const owner = { kind: 'paired' as const, peer: 'test-host' }
const file = { owner, path: 'Images/样本 #+.png', source: 'host' as const }
const signal = () => new AbortController().signal

it('reads an original image only from the selected paired host', async () => {
  const invoke = vi.fn(async (_method: string, _args?: Record<string, unknown>) => ({ status: 200, body_b64: pixel }))
  const blob = await readPairedImage(invoke, file, 68, signal())
  expect(invoke).toHaveBeenCalledExactlyOnceWith('p2p_call', {
    expectedPeer: owner.peer, method: 'core_http', timeoutMs: 15_000,
    params: { method: 'GET', path: '/library/raw?path=' + encodeURIComponent(file.path),
      headers: { Range: 'bytes=0-1048575' } },
  })
  expect(blob.type).toBe('image/png')
  expect(Buffer.from(await blob.arrayBuffer()).toString('base64')).toBe(pixel)
})

it('routes project files separately and does not browse a local path using the paired protocol', async () => {
  const invoke = vi.fn(async (_method: string, _args?: Record<string, unknown>) => ({ status: 200, body_b64: pixel }))
  const project = { owner, path: 'photo.jpg', projectId: 'a/b' }
  await readPairedImage(invoke, project, 68, signal())
  expect(invoke.mock.calls[0][1]).toMatchObject({ expectedPeer: owner.peer, params: {
    method: 'GET', path: '/projects/a%2Fb/files/raw?path=photo.jpg' } })
  await expect(readPairedImage(invoke, { ...project, owner: { kind: 'local' } }, 68, signal())).rejects.toThrow()
  expect(invoke).toHaveBeenCalledTimes(1)
})

it('assembles consecutive ranges and rejects a changed entity', async () => {
  const n = 1024 * 1024, total = n + 3
  const head = { status: 206, body_b64: Buffer.alloc(n, 33).toString('base64'),
    headers: { 'Content-Range': 'bytes 0-1048575/1048579', ETag: '"image-v1"' } }
  const tail = { status: 206, body_b64: 'YXBw',
    headers: { 'Content-Range': 'bytes 1048576-1048578/1048579', ETag: '"image-v1"' } }
  const invoke = vi.fn().mockResolvedValueOnce(head).mockResolvedValueOnce(tail)
  const blob = await readPairedImage(invoke, file, total, signal())
  expect(blob.size).toBe(total)
  expect(await blob.slice(n).text()).toBe('app')
  expect(invoke.mock.calls[1][1].params.headers.Range).toBe('bytes=1048576-1048578')
  invoke.mockResolvedValueOnce(head).mockResolvedValueOnce({ ...tail, headers: { ...tail.headers, ETag: '"image-v2"' } })
  await expect(readPairedImage(invoke, file, total, signal())).rejects.toThrow('图片已变化')
})

it('bounds paired reads, validates response offsets and ignores a late image after leaving', async () => {
  const gate = new AbortController()
  const bad = vi.fn(async () => ({ status: 206, body_b64: pixel, headers: { 'content-range': 'bytes 1-68/69' } }))
  await expect(readPairedImage(bad, file, 34 * 1024 ** 2, gate.signal)).rejects.toThrow('32 MiB')
  expect(bad).not.toHaveBeenCalled()
  await expect(readPairedImage(bad, file, 68, gate.signal)).rejects.toThrow('数据不完整')
  const late = async () => { gate.abort(); return { status: 200, body_b64: pixel } }
  await expect(readPairedImage(late, file, 68, gate.signal)).rejects.toMatchObject({ name: 'AbortError' })
})
