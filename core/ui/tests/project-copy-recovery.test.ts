// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ProjectFiles from '@/file-library/ProjectFiles.vue'
import { fileLibraryClient, projectCopyReceipts } from '@/file-library/client'

async function fixture(kind: 'partial' | 'lost' | 'residual') {
  const names = kind === 'residual' ? ['a.txt','b.txt','c.txt'] : ['a.txt','b.txt']
  const root = '/fixture/project'
  const outputs = new Set<string>(['a.txt']) // pre-existing file forces a conflict-renamed copy
  const requests: string[][] = []
  const invoke = vi.fn(async (_command: string, args?: Record<string, unknown>) => {
    const path = String(args?.path || '')
    const reply = (body: unknown) => ({ status: 200, body: JSON.stringify(body) })
    if (path.endsWith('/action')) {
      const body = JSON.parse(String(args?.body)) as { paths: string[]; directory: string }
      expect(body.directory).toBe('dest')
      requests.push(body.paths)
      if (requests.length === 1) {
        outputs.add('a (2).txt')
        if (kind === 'lost') throw new Error('fixture lost response after copy')
        if (kind === 'residual') outputs.add('b.txt')
        return reply({ ok: 1, failed: names.length - 1, skipped: 0, items: names.map((name, i) => ({
          path: `${root}/src/${name}`, target: `${root}/dest/${i === 0 ? 'a (2).txt' : name}`,
          status: i === 0 ? 'ok' : 'failed', ...(i ? { message: 'fixture write failure' } : {}),
        })) })
      }
      const items = body.paths.map(path => {
        const name = path.split('/').at(-1)!, target = outputs.has(name) ? `${name} duplicate` : name
        outputs.add(target)
        return { path: `${root}/${path}`, target: `${root}/dest/${target}`, status: 'ok' }
      })
      return reply({ ok: items.length, failed: 0, skipped: 0, items })
    }
    if (path.includes('/rename-capability')) return reply({ supported: false })
    const directory = decodeURIComponent(path.split('?path=')[1] || '')
    const entries = directory === 'src' ? names.map(name => ({ name, type: 'file', size: 10 }))
      : directory === 'dest' ? [...outputs].map(name => ({ name, type: 'file', size: 10 }))
        : ['src','dest'].map(name => ({ name, type: 'directory', size: 0 }))
    return reply({ path: directory, entries })
  })
  const w = mount(ProjectFiles, { props: { client: fileLibraryClient(invoke, 'mobile'), fixedOwner: { kind: 'local' },
    fixedProject: { id: 'p', name: 'Fixture', work_root: root }, initialVisit: { name: 'src', path: 'src', folder: true } } })
  await flushPromises()
  await w.get('button[aria-label="多选"]').trigger('click')
  for (const row of w.findAll('.file-library-project__row')) await row.trigger('click')
  await w.findAll('button').find(button => button.text() === '复制')!.trigger('click')
  await w.get('.file-library-project__back').trigger('click')
  await flushPromises()
  await w.findAll('.file-library-project__row').find(row => row.text() === 'dest')!.trigger('click')
  await flushPromises()
  const paste = () => w.findAll('button').find(button => button.text().startsWith('粘贴'))
  const click = async () => { await paste()!.trigger('click'); await flushPromises() }
  return { w, requests, outputs, paste, click }
}

it('retries only the failed item after a confirmed partial copy and preserves the conflict-renamed success', async () => {
  const f = await fixture('partial')
  try {
    await f.click()
    const status = f.w.text()
    await f.click()
    expect(f.requests).toEqual([['src/a.txt','src/b.txt'],['src/b.txt']])
    expect(status).toContain('已复制 1 项')
    expect([...f.outputs]).toEqual(['a.txt','a (2).txt','b.txt'])
    expect(f.paste()).toBeUndefined()
  } finally { f.w.unmount() }
})

it('does not blindly repeat a copy whose response was lost after creating a file', async () => {
  const f = await fixture('lost')
  try {
    await f.click()
    expect(f.outputs.has('a (2).txt')).toBe(true)
    expect(f.paste()).toBeUndefined()
    expect(f.w.text()).toContain('未确认')
    expect(f.w.text()).toContain('src/a.txt')
    expect(f.w.text()).toContain('核对目标目录')
    expect(f.requests).toHaveLength(1)
  } finally { f.w.unmount() }
})

it('leaves a failed target that exists untouched and continues only the proven absent target', async () => {
  const f = await fixture('residual')
  try {
    await f.click()
    expect(f.w.text()).toContain('src/b.txt')
    expect(f.w.text()).toContain('未确认')
    await f.click()
    expect(f.requests).toEqual([['src/a.txt','src/b.txt','src/c.txt'],['src/c.txt']])
    expect([...f.outputs]).toEqual(['a.txt','a (2).txt','b.txt','c.txt'])
    expect(f.paste()).toBeUndefined()
    expect(f.w.text()).toContain('src/b.txt')
  } finally { f.w.unmount() }
})

it('matches legacy Windows receipts by exact source and target, not order or basename', () => {
  const inputs = ['one/a.txt', 'two/a.txt', 'b.txt', 'c.txt']
  const result = { ok: 2, failed: 2, items: [
    { path: 'e:\\workspace\\two\\a.txt', target: 'E:/Workspace/dest/a (2).txt', status: 'ok' },
    { path: 'E:/Workspace/c.txt', target: 'E:/Workspace/dest/c.txt', status: 'failed' },
    { path: 'E:/Workspace/one/a.txt', target: 'E:/Elsewhere/a.txt', status: 'ok' },
    { path: 'E:/Workspace/b.txt', target: 'E:/Workspace/dest/b.txt', status: 'failed' },
  ] }
  const listing = [{ name: 'C.TXT', type: 'file' as const, size: 1 }]
  expect(projectCopyReceipts(inputs, 'E:/Workspace', 'dest', result, listing)).toEqual({
    confirmed: ['two/a.txt'], retry: ['b.txt'], uncertain: ['one/a.txt','c.txt'],
  })
  // A failed directory refresh cannot establish absence.
  expect(projectCopyReceipts(inputs, 'E:/Workspace', 'dest', result).retry).toEqual([])
  // Unidentified/ambiguous receipts cannot confirm an item or reissue a copy.
  expect(projectCopyReceipts(['one/a.txt'], undefined, 'dest', result)).toEqual({ confirmed: [], retry: [], uncertain: ['one/a.txt'] })
})
