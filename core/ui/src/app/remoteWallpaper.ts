import { invoke } from '@tauri-apps/api/core'

const MAX_BYTES = 32 * 1024
const MAX_LONG_EDGE = 320

// Read only the authenticated, ALREADY connected peer. This command has no
// ticket, arbitrary path, URL or dial parameter. Older hosts may lack the
// method and older APKs may lack the command: a thumbnail is never required.
export async function readWallpaperThumbnail(expectedPeer: string): Promise<string | null> {
  if (!expectedPeer) return null
  try {
    const reply = await invoke<unknown>('p2p_wallpaper_thumbnail', { expectedPeer })
    if (!reply || typeof reply !== 'object') return null
    const { contentType, dataBase64 } = reply as Record<string, unknown>
    if (contentType !== 'image/jpeg' || typeof dataBase64 !== 'string' ||
        dataBase64.length < 12 || dataBase64.length > Math.ceil(MAX_BYTES / 3) * 4 ||
        dataBase64.length % 4 || !/^[A-Za-z0-9+/]+={0,2}$/.test(dataBase64)) return null
    const bytes = atob(dataBase64)
    if (bytes.length > MAX_BYTES || !boundedJpeg(bytes)) return null
    return 'data:image/jpeg;base64,' + dataBase64
  } catch { return null }
}

// Validate the dimensions before handing even this small buffer to an image
// decoder. The host returns a single freshly encoded JPEG. Reject metadata
// segments containing unexpected frame types or dimensions before SOS.
function boundedJpeg(bytes: string): boolean {
  const u = (i: number) => bytes.charCodeAt(i)
  const u16 = (i: number) => (u(i) << 8) | u(i + 1)
  if (u16(0) !== 0xffd8 || u16(bytes.length - 2) !== 0xffd9) return false
  let sized = false
  for (let p = 2; p + 3 < bytes.length;) {
    if (u(p++) !== 0xff) return false
    while (u(p) === 0xff) ++p
    const marker = u(p++)
    const len = u16(p)
    if (len < 2 || p + len > bytes.length - 2) return false
    if (marker === 0xda) return sized
    if (marker === 0xc0 || marker === 0xc2) {
      if (sized || len < 11 || u(p + 2) !== 8) return false
      const h = u16(p + 3), w = u16(p + 5)
      if (h < 1 || w < 1 || h > MAX_LONG_EDGE || w > MAX_LONG_EDGE) return false
      sized = true
    } else if (!(marker >= 0xe0 && marker <= 0xef) && ![0xfe, 0xdb, 0xc4, 0xdd].includes(marker)) {
      return false
    }
    p += len
  }
  return false
}
