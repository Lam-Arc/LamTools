interface FileCrumb { label: string; path: string }

// user:“修，如有类似问题都修”+(面包屑和上一级识别盘符根目录及网络共享，不丢掉前导分隔符)。
export function fileLocationCrumbs(path: string): FileCrumb[] {
  if (!path) return []
  const unix = path.startsWith('/') && !path.startsWith('//')
  const windows = path.replace(/\//g, '\\')
  const separator = unix ? '/' : '\\'
  const root = unix ? '/' : windows.match(/^(?:\\\\\?\\UNC\\[^\\]+\\[^\\]+|\\\\(?!\?\\|\.\\)[^\\]+\\[^\\]+|(?:\\\\\?\\)?[a-z]:)(?=\\|$)/i)?.[0] || ''
  const remainder = (unix ? path : windows).slice(root.length)
  let current = root && root !== separator ? root + separator : root
  const result = root ? [{ label: root, path: current }] : []
  for (const part of remainder.split(separator).filter(Boolean)) {
    current += (current && !current.endsWith(separator) ? separator : '') + part
    result.push({ label: part, path: current })
  }
  return result
}

export function parentFileLocation(path: string): string {
  return fileLocationCrumbs(path).at(-2)?.path ?? ''
}

// user:“左栏可以有一个快捷入口直接导航到项目目录”+(路径格式不同也能识别同一个项目位置)。
export function fileLocationKey(path: string): string {
  const location = fileLocationCrumbs(path).at(-1)?.path.replace(/\\/g, '/') ?? ''
  return /^(?:[a-z]:\/|\/\/)/i.test(location) ? location.toLowerCase() : location
}
