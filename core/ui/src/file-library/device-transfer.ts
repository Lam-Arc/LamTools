import { fileLibraryClient, type FileHostInvoke, type FileOwner, type ProjectFileRef } from './client'

export type TransferDirection = 'send' | 'download'

/** Device card binds one peer. Source ownership stays explicit at every call. */
export function deviceFileTransfer(invoke: FileHostInvoke, peer: string) {
  if (!peer) throw new Error('请选择已配对的设备')
  const client = fileLibraryClient(invoke, 'mobile')
  const owner = (direction: TransferDirection): FileOwner =>
    direction === 'send' ? { kind: 'local' } : { kind: 'paired', peer }

  return {
    projects(direction: TransferDirection) {
      return client.projects(owner(direction))
    },
    list(direction: TransferDirection, projectId: string, path: string) {
      return client.list({ owner: owner(direction), projectId, path })
    },
    async sendPicked(): Promise<'sent' | 'cancelled'> {
      const id = newId()
      const answer = await invoke('p2p_send_selected_file', { id, expectedPeer: peer }) as {
        transferId?: string; completed?: boolean; cancelled?: boolean
      } | null
      if (answer?.transferId !== id) throw new Error('未确认本次发送结果，请查看传输记录')
      if (answer.completed === true) return 'sent'
      if (answer.cancelled === true) return 'cancelled'
      throw new Error('未确认文件是否送达，请查看传输记录')
    },
    newId,
    transfer(direction: TransferDirection, file: Omit<ProjectFileRef, 'owner'>, id: string, signal: AbortSignal) {
      return client.share({ owner: owner(direction), ...file }, peer, id, signal)
    },
    downloadHost(path: string, id: string, signal: AbortSignal) {
      return client.share({ owner: { kind: 'paired', peer }, source: 'host', path }, peer, id, signal)
    },
    async save(id: string): Promise<'saved' | 'cancelled'> {
      const answer = await invoke('p2p_save_received_file', { id, expectedPeer: peer }) as { id?: string; saved?: boolean } | null
      if (answer?.id !== id || typeof answer.saved !== 'boolean')
        throw new Error('未确认保存结果；收到的文件仍可从传输记录保存')
      return answer.saved ? 'saved' : 'cancelled'
    },
  }
}

function newId() {
  return globalThis.crypto.randomUUID().replaceAll('-', '')
}
