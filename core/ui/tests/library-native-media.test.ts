// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import LocalFilesView from '@/components/LocalFilesView.vue'
import PreviewMediaPlayer from '@/preview/PreviewMediaPlayer.vue'
import { setPluginAssetBase } from '@/plugins/assets'
import desktopConfig from '../../desktop/src-tauri/tauri.conf.json'

const backend = 'http://127.0.0.1:54491'

function openLibrary(name: string, thumb: Record<string, unknown> = {}) {
  const path = `C:/图片；示例/${name}`
  const item = { path, name, size: 1_220_036 }
  const requestRpc = vi.fn(async (method: string) => {
    if (method === 'libraryfs.search') return { items: [item], total: 1 }
    if (method === 'libraryfs.preview') return item
    if (method === 'libraryfs.thumbs') return thumb
    return {}
  })
  setPluginAssetBase(backend)
  return { wrapper: mount(LocalFilesView, { props: { requestRpc } }), path, requestRpc }
}

afterEach(() => setPluginAssetBase(null))

it('loads the original PNG through CORS in the side panel and fullscreen', async () => {
  const { wrapper, path, requestRpc } = openLibrary('日历；五日报告；五日详情.png')
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    const image = wrapper.get('.lf-image-stage img')
    // user:“优化现有的，但是不加新功能”+(没有图片地址应单独报错，不能把空地址解析成页面地址。)
    const src = image.attributes('src')
    if (!src) throw new Error('Missing original image URL')
    const url = new URL(src)
    expect(url.origin).toBe(backend)
    expect(url.searchParams.get('path')).toBe(path)
    expect(image.attributes('crossorigin')).toBe('anonymous')
    expect(requestRpc).not.toHaveBeenCalledWith('libraryfs.thumbs', expect.objectContaining({ size: 1600 }))
    await image.trigger('dblclick')
    await vi.waitFor(() => expect(wrapper.find('.lf-fullscreen img').attributes('crossorigin')).toBe('anonymous'))
  } finally {
    wrapper.unmount()
  }
})

it.each([true, false])('handles an image load failure with thumbnail fallback available: %s', async available => {
  const thumb = available ? { items: [{ mime: 'image/jpeg', data: 'AA==' }] } : {}
  const { wrapper, path, requestRpc } = openLibrary('损坏.png', thumb)
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    await wrapper.get('.lf-image-stage img').trigger('error')
    await flushPromises()
    expect(requestRpc).toHaveBeenCalledWith('libraryfs.thumbs', { paths: [path], size: 1600 })
    if (available) {
      const fallback = wrapper.get('.lf-image-stage img')
      expect(fallback.attributes('src')).toBe('data:image/jpeg;base64,AA==')
      await fallback.trigger('error')
    }
    expect(wrapper.find('.lf-image-stage img').exists()).toBe(false)
    expect(wrapper.get('.lf-preview [role="alert"]').text()).toContain('无法预览这张图片')
  } finally {
    wrapper.unmount()
  }
})

it.each([['录音.wav', 'audio'], ['视频.mp4', 'video']])('allows the native %s player to read from the desktop backend', async (name, tag) => {
  const { wrapper } = openLibrary(name)
  const load = vi.spyOn(HTMLMediaElement.prototype, 'load').mockImplementation(() => {})
  try {
    await flushPromises()
    await wrapper.get('[data-path]').trigger('click')
    await flushPromises()
    const player = wrapper.getComponent(PreviewMediaPlayer).get(tag)
    expect(player.attributes('crossorigin')).toBe('anonymous')
    expect(player.attributes('src')).toContain(backend)
    expect(desktopConfig.app.security.csp.match(/(?:^|; )media-src [^;]+/)?.[0]).toContain('http://127.0.0.1:*')
  } finally {
    wrapper.unmount()
    load.mockRestore()
  }
})
