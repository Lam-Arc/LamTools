import { invoke } from '@tauri-apps/api/core'

export interface AgentControl {
  state?: string
  cursor?: [number, number] | null
}
export interface ExternalControl {
  id: string
  peer: string
  deviceType?: 'phone' | 'computer' | null
}
export type ControlSource = 'phone' | 'computer' | 'sunday'

export async function readAgentControl(base: string): Promise<AgentControl | null> {
  const response = await fetch(`${base}/api/core/computer-use/status`, { signal: AbortSignal.timeout(3000) })
  if (!response.ok) throw Error('电脑操控状态不可用')
  const reply = await response.json() as { active?: boolean; session?: AgentControl | null }
  return reply.active ? reply.session ?? {} : null
}

export async function readExternalControl(): Promise<ExternalControl | null> {
  return (await invoke<{ active: ExternalControl | null }>('native_remote_desktop_host', {})).active || null
}

export async function externalControlIcon(peer: string): Promise<'phone' | 'computer'> {
  const trust = await invoke<{ devices?: { id: string; name: string }[] }>('p2p_devices')
  const name = trust.devices?.find(device => device.id === peer)?.name?.trim() ?? ''
  return /phone|android|ipad|tablet|手机|平板/i.test(name) ? 'phone' : 'computer'
}
