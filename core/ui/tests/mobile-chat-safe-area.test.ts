import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const read = (path: string) => readFileSync(resolve(__dirname, '..', path), 'utf8')

describe('mobile chat list safe-area composition', () => {
  it.each(['src', 'android'])('%s paints the list canvas through the system top inset', tree => {
    const source = read(`${tree}/components/MobileChatList.vue`)
    const root = source.match(/\.mobile-chat-list\s*\{([^}]+)\}/)?.[1] ?? ''
    expect(root).toMatch(/position:\s*fixed/)
    expect(root).toMatch(/inset:\s*0\s+0\s+calc\(/)
    expect(root).toMatch(/box-sizing:\s*border-box/)
    expect(root).toMatch(/padding-top:\s*var\(--mobile-header-offset,\s*max\(var\(--native-safe-area-top,\s*0px\),\s*env\(safe-area-inset-top,\s*0px\)\)\)/)
    expect(root).toMatch(/background:\s*var\(--theme-main-background\)/)
    const scroll = source.match(/\.mobile-chat-list__scroll\s*\{([^}]+)\}/)?.[1] ?? ''
    expect(scroll).toMatch(/overflow-y:\s*auto/)
  })

  it.each(['src', 'android'])('%s keeps the inactive conversation mounted but non-interactive and unpainted', tree => {
    const app = read(`${tree}/app/LamToolsApp.vue`)
    const thread = app.match(/<section\s+ref="threadScrollEl"[\s\S]*?>/)?.[0] ?? ''
    expect(thread).toContain(':inert="mobileChatListOpen || undefined"')
    expect(thread).toContain("'thread--behind-mobile-list': mobileChatListOpen")
    // A persistent box retains its scroll geometry; native navigation must not tear it down.
    expect(thread).not.toMatch(/v-(if|show)=/)
    const hide = read('src/styles/layout.css').match(/\.thread--behind-mobile-list\s*\{([^}]+)\}/)?.[1] ?? ''
    expect(hide).toMatch(/visibility:\s*hidden/)
    expect(hide).toMatch(/opacity:\s*0/)
    expect(hide).not.toMatch(/display:\s*none/)
  })
})