// @vitest-environment node
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import ts from 'typescript'
import { expect, it, onTestFinished } from 'vitest'
import { prepareDeclarations } from '../scripts/prepare-declarations.mjs'

function fixture() {
  const cwd = mkdtempSync(join(tmpdir(), 'ui-declarations-'))
  onTestFinished(() => rmSync(cwd, { recursive: true, force: true }))
  const root = join(cwd, 'node_modules/@lamtools/ui')
  function put(path: string, text: string) {
    const file = join(root, path)
    mkdirSync(dirname(file), { recursive: true })
    writeFileSync(file, text)
    return file
  }
  put('package.json', readFileSync(new URL('../package.json', import.meta.url), 'utf8'))
  return { cwd, root, put }
}

it('resolves both public entry points without source aliases in an external TypeScript project', () => {
  const { cwd, root, put } = fixture()
  put('src/theme.css', '.sample {}')
  put('dist/lamtools-ui.css', '.sample {}')
  put('dist/lamtools-ui.js', 'export const label = "ok"')
  put('dist/index.d.ts', "import '@/theme.css'; export type { Label } from '@/components/Label.vue';")
  put('dist/components/Label.vue.d.ts', "import type { Text } from '@/types.ts'; export type Label = Text;")
  put('dist/types.d.ts', "export type Text = 'ok';")
  const helpers = put('dist/helpers/index.d.ts', [
    "// @/comment",
    "export type Demo = '@/not-a-module';",
    "export declare const label: import('..').Label;",
  ].join('\n'))
  const consumer = join(cwd, 'app.mts')
  writeFileSync(consumer, [
    "import type { Label } from '@lamtools/ui';",
    "import { label, type Demo } from '@lamtools/ui/helpers';",
    "const check: Label = label;",
    "const exact: 0 extends (1 & typeof label) ? false : true = true;",
    "const literal: Demo = '@/not-a-module';",
  ].join('\n'))
  prepareDeclarations(root)
  const first = readFileSync(helpers, 'utf8')
  expect(first).toContain('// @/comment')
  prepareDeclarations(root)
  expect(readFileSync(helpers, 'utf8')).toBe(first)
  for (const module of [ts.ModuleKind.ESNext, ts.ModuleKind.NodeNext]) {
    const program = ts.createProgram([consumer], {
      module, moduleResolution: module === ts.ModuleKind.ESNext
        ? ts.ModuleResolutionKind.Bundler : ts.ModuleResolutionKind.NodeNext,
      target: ts.ScriptTarget.ES2022, noEmit: true, strict: true, types: [], lib: ['lib.es2022.d.ts'],
    })
    expect(ts.getPreEmitDiagnostics(program).map(error => error.messageText)).toEqual([])
  }
})

it('fails the build for missing source types or missing stylesheet sources', () => {
  const { root, put } = fixture()
  put('dist/index.d.ts', "export * from '@/missing';")
  expect(() => prepareDeclarations(root)).toThrow('@/missing')
  put('dist/index.d.ts', "import './missing.css';")
  put('dist/lamtools-ui.css', '.sample {}')
  expect(() => prepareDeclarations(root)).toThrow('./missing.css')
})
