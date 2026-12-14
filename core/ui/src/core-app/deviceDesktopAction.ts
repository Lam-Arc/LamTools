import type { InjectionKey } from 'vue'
import type { PairedDevice } from '@/app/remoteSession'

/** The actual AndroidApp hands Settings off to the single existing remote desktop entry. */
export const pairedDeviceDesktopAction: InjectionKey<(device: PairedDevice) => void> = Symbol('pairedDeviceDesktopAction')
