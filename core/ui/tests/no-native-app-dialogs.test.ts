// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from '@vue/compiler-sfc'
import ts from 'typescript'
import { expect, it } from 'vitest'

const root = fileURLToPath(new URL('../', import.meta.url))
function productionFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap(item => {
    const path = join(dir, item.name)
    // Standalone website demo (not Android production) intentionally simulates
    // opening a system program. All other app UI, including PreviewLightbox, is scanned.
    if (relative(root, path).replace(/\\/g, '/') === 'src/preview/easynet-preview.ts') return []
    return item.isDirectory() ? productionFiles(path) : /\.(vue|ts|tsx)$/.test(item.name) ? [path] : []
  })
}
const nativeNames = new Set(['alert', 'confirm', 'prompt'])
function nativeCalls(text: string): string[] {
  const source = ts.createSourceFile('source.ts', text, ts.ScriptTarget.Latest, true)
  const matches: string[] = []
  const visit = (node: ts.Node) => {
    if (ts.isCallExpression(node)) {
      const callee = node.expression
      if (ts.isPropertyAccessExpression(callee) && nativeNames.has(callee.name.text) &&
          ['window', 'globalThis', 'self', 'document.defaultView'].includes(callee.expression.getText(source))) matches.push(callee.getText(source))
      if (ts.isElementAccessExpression(callee) && callee.argumentExpression && ts.isStringLiteral(callee.argumentExpression) &&
          nativeNames.has(callee.argumentExpression.text) && ['window', 'globalThis', 'self', 'document.defaultView'].includes(callee.expression.getText(source))) matches.push(callee.getText(source))
    }
    ts.forEachChild(node, visit)
  }
  visit(source)
  return matches
}
it('keeps app-owned production confirmations, alerts and prompts out of browser-native JS dialogs', () => {
  const files = [...productionFiles(join(root, 'src')), ...productionFiles(join(root, 'android'))]
  expect(files.length).toBeGreaterThan(100)
  const failures = files.flatMap(file => {
    const raw = readFileSync(file, 'utf8')
    const descriptor = file.endsWith('.vue') ? parse(raw).descriptor : undefined
    const code = descriptor ? [descriptor.script?.content || '', descriptor.scriptSetup?.content || ''].join('\n') : raw
    return nativeCalls(code).map(call => relative(root, file) + ':' + call)
  })
  expect(failures).toEqual([])
})
it('recognizes direct and bracket browser API calls but not similarly named local functions', () => {
  expect(nativeCalls("window.confirm('one'); globalThis['prompt']('two'); function confirm(){}; confirm()")).toEqual(['window.confirm', "globalThis['prompt']"])
})
