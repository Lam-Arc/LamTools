export interface RemoteSafetySettings {
  autoUnlock: boolean
  lockOnExit: boolean
  mute: boolean
  restoreSound: boolean
  privacy: string
  syncClipboard: boolean
}

export function initialRemoteSafetySettings(): RemoteSafetySettings {
  return {
    autoUnlock: false,
    lockOnExit: false,
    mute: false,
    restoreSound: true,
    privacy: 'off',
    syncClipboard: false,
  }
}
