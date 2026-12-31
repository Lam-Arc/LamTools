import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, relative, resolve, sep } from 'node:path'
import ts from 'typescript'

function moduleName(node) {
  if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) return node.moduleSpecifier
  if (ts.isImportTypeNode(node) && ts.isLiteralTypeNode(node.argument)) return node.argument.literal
}

// user:“优化现有的，但是不加新功能”+(组件库声明只引用已打包的类型，使用者无需配置源码别名。)
export function prepareDeclarations(root) {
  const dist = resolve(root, 'dist')
  const pkg = JSON.parse(readFileSync(resolve(root, 'package.json'), 'utf8'))
  const options = { moduleResolution: ts.ModuleResolutionKind.Bundler, paths: { '@/*': [dist + '/*'] } }
  for (const name of readdirSync(dist, { recursive: true })) {
    if (!name.endsWith('.d.ts')) continue
    const file = resolve(dist, name)
    const text = readFileSync(file, 'utf8')
    const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest)
    const edits = []
    function visit(node) {
      const literal = moduleName(node)
      if (literal && ts.isStringLiteral(literal) && /^(?:@\/|\.{1,2}(?:\/|$))/.test(literal.text)) {
        const spec = literal.text
        const target = ts.resolveModuleName(spec, file, options, ts.sys).resolvedModule?.resolvedFileName
        if (!target && ts.isImportDeclaration(node) && !node.importClause && spec.endsWith('.css')) {
          // Vite combines side-effect styles into the exported CSS asset. The
          // original imports are not modules in the installed package.
          const src = resolve(root, 'src')
          const css = spec.startsWith('@/') ? resolve(src, spec.slice(2)) : resolve(src, dirname(name), spec)
          if (css.startsWith(src + sep) && existsSync(css) && existsSync(resolve(root, pkg.exports['./styles']))) {
            edits.push([node.getStart(source), node.end, ''])
            return
          }
        }
        const local = target && relative(dist, target)
        if (!local?.endsWith('.d.ts') || isAbsolute(local) || local.startsWith('..' + sep)) {
          throw new Error('Missing declaration for ' + spec + ' in ' + name)
        }
        // Explicit .js specifiers resolve to the companion .d.ts in both
        // bundler and NodeNext mode, including Vue and directory imports.
        const path = relative(dirname(file), target).split(sep).join('/').replace(/\.d\.ts$/, '.js')
        const replacement = path.startsWith('../') ? path : './' + path
        if (spec !== replacement) edits.push([literal.getStart(source), literal.end, JSON.stringify(replacement)])
      }
      ts.forEachChild(node, visit)
    }
    visit(source)
    if (!edits.length) continue
    let output = text
    for (const [start, end, replacement] of edits.reverse()) {
      output = output.slice(0, start) + replacement + output.slice(end)
    }
    writeFileSync(file, output)
  }
}

if (import.meta.main) prepareDeclarations(resolve(import.meta.dirname, '..'))
