import type { LibraryRecord } from '../DesktopLocalAcquisition.vue'

// A durable library row must be enough to retry after leaving the download page.
export function retryAdmissionRequest(record?: LibraryRecord) {
  if (!record?.source || !record.path) return
  const assets = record.assetFiles || []
  const primary = assets.find(f => f.path === record.path)?.repositoryPath
  const files = assets.map(f => f.repositoryPath).filter((f): f is string => !!f)
  if (!primary || !files.includes(primary) || files.length !== assets.length) return
  const {provider,repo,revision} = record.source
  return {source:{provider,repo,revision},primary,files}
}
