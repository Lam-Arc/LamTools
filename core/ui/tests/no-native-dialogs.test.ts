// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from '@vue/compiler-sfc'
import ts from 'typescript'
import { expect, it } from 'vitest'

const ui = fileURLToPath(new URL('../', import.meta.url))
const methods = new Set(['alert', 'confirm', 'prompt'])
const browserGlobals = new Set(['window', 'globalThis', 'self'])
function files(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const path = join(dir, entry.name)
    return entry.isDirectory() ? files(path) : entry.isFile() && /\.(vue|[jt]sx?)$/.test(entry.name) ? [path] : []
  })
}
function nativeCalls(source: string, name: string): string[] {
  const ast = ts.createSourceFile(name.endsWith('.vue') ? name + '.ts' : name, source, ts.ScriptTarget.Latest, true)
  const results: string[] = []
  function walk(node: ts.Node) {
    if (ts.isCallExpression(node)) {
      const expression = node.expression
      if (ts.isPropertyAccessExpression(expression) && ts.isIdentifier(expression.expression)
        && browserGlobals.has(expression.expression.text) && methods.has(expression.name.text))
        results.push(expression.getText(ast))
      if (ts.isElementAccessExpression(expression) && ts.isIdentifier(expression.expression)
        && browserGlobals.has(expression.expression.text) && ts.isStringLiteral(expression.argumentExpression)
        && methods.has(expression.argumentExpression.text)) results.push(expression.getText(ast))
    }
    ts.forEachChild(node, walk)
  }
  walk(ast)
  return results
}
it('forbids app-owned browser confirm, prompt and alert calls in desktop renderer and bundled UI scripts', () => {
  const sources = [...files(join(ui, 'src')), ...files(join(ui, '../src/lamtools_core/plugins/bundled'))]
  const violations = sources.flatMap(filename => {
    const source = readFileSync(filename, 'utf8')
    const scripts = filename.endsWith('.vue') ? (() => {
      const { descriptor } = parse(source, { filename })
      return [descriptor.script?.content || '', descriptor.scriptSetup?.content || '']
    })() : [source]
    return scripts.flatMap(script => nativeCalls(script, filename).map(call => relative(ui, filename) + ': ' + call))
  })
  expect(violations).toEqual([])
})
it('distinguishes a real browser call from comments, custom callbacks and native system integration', () => {
  expect(nativeCalls("window.confirm('x'); globalThis['prompt']('y'); self.alert('z'); confirm(); host.pickFile(); // window.alert('comment')", 'sample.ts'))
    .toEqual(['window.confirm', "globalThis['prompt']", 'self.alert'])
})
