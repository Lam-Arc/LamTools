import { hasSplitNative } from '@/split/native'

// Local playback is only supported in the Windows desktop host.
export function canReadReplyLocally(): boolean {
  return hasSplitNative() && typeof AudioContext !== 'undefined' && typeof navigator !== 'undefined'
    && (!navigator.platform || navigator.platform === 'Win32') && !/Android/i.test(navigator.userAgent)
}
