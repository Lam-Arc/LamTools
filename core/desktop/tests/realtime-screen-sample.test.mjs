import assert from 'node:assert/strict'
import fs from 'node:fs'
import test from 'node:test'
import ts from 'typescript'

const src = fs.readFileSync(new URL('../src/realtimeScreen.ts', import.meta.url), 'utf8')
const js = ts.transpileModule(src, {compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext}}).outputText
const { nextScreenSample } = await import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'))

test('an unchanged active share keeps a current frame without sending every sample', () => {
  const blank = new Uint8Array(48 * 27)
  assert.equal(nextScreenSample(undefined, blank, 0), true)
  for (const elapsed of [0, 260, 1000, 2499, 4999])
    assert.equal(nextScreenSample(blank, blank, elapsed), false, 'idle sample at ' + elapsed)
  assert.equal(nextScreenSample(blank, blank, 5000), true)
  const changed = new Uint8Array(blank.length).fill(64)
  assert.equal(nextScreenSample(blank, changed, 1000), true)
})
