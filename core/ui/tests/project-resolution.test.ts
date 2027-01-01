import { resolve } from 'node:path'
import ts from 'typescript'
import { expect, it } from 'vitest'

// user:“优化现有的，但是不加新功能”+(打包保留公开类型路径，应用和测试仍覆盖跨目录源码。)
const root = resolve(import.meta.dirname, '..')
function project(file: string) {
  const config = ts.readConfigFile(resolve(root, file), ts.sys.readFile)
  expect(config.error).toBeUndefined()
  return ts.parseJsonConfigFileContent(config.config, ts.sys, root, undefined, resolve(root, file))
}

it('keeps the library type output local while checking the gallery and workflow under their shared root', () => {
  const lib = project('tsconfig.json')
  const app = project('tsconfig.workflow-plugin.json')
  expect(resolve(lib.options.rootDir!)).toBe(resolve(root, 'src'))
  expect(lib.fileNames.map(p=>resolve(p))).toEqual(expect.arrayContaining([
    resolve(root, 'src/index.ts'), resolve(root, 'src/helpers/index.ts'),
  ]))
  expect(app.fileNames.map(p=>resolve(p))).toEqual(expect.arrayContaining([
    resolve(root, 'src/design-system/main.ts'),
    resolve(root, '../src/lamtools_core/plugins/bundled/workflow/ui/index.ts'),
  ]))
  expect(lib.fileNames.map(p=>resolve(p))).not.toContain(resolve(root, 'src/design-system/main.ts'))
  expect(app.options.strict).toBe(true)
})

it('resolves packages for plugins and checks desktop tests without emitting declarations', () => {
  const suite = project('tsconfig.test.json')
  const source = resolve(root, '../src/lamtools_core/plugins/bundled/workflow/ui/index.ts')
  expect(suite.options.noEmit).toBe(true)
  expect(suite.options.strict).toBe(true)
  expect(resolve(suite.options.rootDir!)).toBe(resolve(root, '../..'))
  for (const dep of ['vue','lucide-vue-next','@vue-flow/minimap']) {
    expect(ts.resolveModuleName(dep, source, suite.options, ts.sys).resolvedModule,dep).toBeDefined()
  }
})
