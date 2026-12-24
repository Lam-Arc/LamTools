// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from '@vue/compiler-sfc'
import { NodeTypes, type TemplateChildNode } from '@vue/compiler-dom'
import { expect, it } from 'vitest'

const ui = fileURLToPath(new URL('../', import.meta.url))
function vueFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    return entry.isDirectory() ? vueFiles(path) : entry.isFile() && entry.name.endsWith('.vue') ? [path] : []
  })
}

function nativeSelects(nodes: TemplateChildNode[]): number[] {
  return nodes.flatMap(node => node.type === NodeTypes.ELEMENT
    ? [...(node.tag.toLowerCase() === 'select' ? [node.loc.start.line] : []), ...nativeSelects(node.children)]
    : [])
}

it('uses Sunday UiSelect rather than native OS dropdowns in desktop and Android Vue templates', () => {
  const files = [...vueFiles(join(ui, 'src')), ...vueFiles(join(ui, 'android')), ...vueFiles(join(ui, '../src/lamtools_core/plugins/bundled'))]
  expect(files.length).toBeGreaterThan(100)
  const failures = files.flatMap(filename => {
    const parsed = parse(readFileSync(filename, 'utf8'), { filename })
    return nativeSelects(parsed.descriptor.template?.ast?.children ?? []).map(line => relative(ui, filename) + ':' + line)
  })
  expect(failures).toEqual([])
})

it('recognizes real template elements but ignores documentation and script strings', () => {
  const source = '<template><div><!-- <select> --><select><option /></select></div></template><script>const text = "<select>"</script>'
  const ast = parse(source).descriptor.template?.ast
  expect(nativeSelects(ast?.children ?? [])).toHaveLength(1)
})
