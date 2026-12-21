import { describe, expect, it } from 'vitest'

import { artifactHttpPath } from '../src/artifacts/model'

/**
 * user:“桌面端出字卡卡的”+(卡片墙只取服务端压好的小封面，不再把原图/原视频整份搬进渲染进程)。
 */
describe('artifactHttpPath thumbnails', () => {
  const artifact = {
    artifact_id: 'a1',
    path: 'workspace://out/shot.png',
    role: 'deliverable',
  } as never

  it('asks the backend for a compressed thumbnail when thumb is set', () => {
    const url = artifactHttpPath('p1', artifact, { thumb: true })
    expect(url).toContain('/projects/p1/artifacts/a1/file')
    expect(url).toContain('thumb=1')
    expect(url).toContain('path=workspace%3A%2F%2Fout%2Fshot.png')
  })

  it('keeps the full-content address by default', () => {
    const url = artifactHttpPath('p1', artifact)
    expect(url).not.toContain('thumb=1')
  })

  it('declines thumbnails for fallback paths that have no thumb variant', () => {
    const fallback = { artifact_id: '', path: 'attachment://abc', role: 'input' } as never
    expect(artifactHttpPath('p1', fallback, { thumb: true })).toBe('')
    expect(artifactHttpPath('p1', fallback)).toBe('/attachments/abc/download')
  })
})
