import type { InjectionKey } from 'vue'

export type RealtimeModePhase = 'idle' | 'starting' | 'active' | 'stopping' | 'error'
export type RealtimeSpeechControl = "skip" | "stop" | "resume"
export type RealtimeModeSource = 'local' | 'opencode-go'
export interface RealtimeModelSelection { id: string; label: string; external: boolean }
export interface RealtimeModeEvent {
  id: string
  at: number
  kind: 'listen' | 'screen' | 'understood' | 'respond' | 'system'
  label: string
}
export interface RealtimeModeState {
  phase: RealtimeModePhase
  enabled: boolean
  disabledReason?: string
  modelLabel?: string
  error?: string
  status?: string
  source?: RealtimeModeSource
  timeline?: readonly RealtimeModeEvent[]
  micMuted?: boolean
  speechStopped?: boolean
}
export interface RealtimeModeController {
  modelOptions?(ids: readonly string[]): Promise<RealtimeModelSelection[]>
  getState(): RealtimeModeState
  subscribe(listener: (state: RealtimeModeState) => void): () => void
  start(selection: RealtimeModelSelection): Promise<void>
  stop(): Promise<void>
  setMicMuted(muted: boolean): void
  controlSpeech?(command: RealtimeSpeechControl): Promise<void>
}
export const realtimeModeControllerKey: InjectionKey<RealtimeModeController> = Symbol('Sunday realtime mode')
