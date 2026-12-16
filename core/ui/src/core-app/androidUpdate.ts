import type { CoreUpdateRequestRpc } from '@/composables/useCoreUpdateState.ts'

const androidOperations = new Map([
  ['update.check', 'check'],
  ['update.download', 'download'],
  ['update.status', 'status'],
  ['update.cancel', 'cancel'],
  ['update.install', 'install'],
])

/** The app package belongs to this device, independently of the selected Workbench. */
export function createAndroidUpdate(
  invoke: (command: string, params: { operation: string }) => Promise<unknown>,
): CoreUpdateRequestRpc {
  return (method) => {
    const operation = androidOperations.get(method)
    return operation
      ? invoke('android_update', { operation })
      : Promise.reject(new Error('Unsupported Android update operation'))
  }
}
