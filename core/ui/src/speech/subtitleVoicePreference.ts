
const KEY = 'sunday.desktop-subtitles.speak'
export const SUBTITLE_VOICE_PREFERENCE = 'sunday:subtitle-voice-preference'
export function desktopSubtitlesSpeak(): boolean {
  try { return localStorage.getItem(KEY) === 'true' } catch { return false }
}
export function setDesktopSubtitlesSpeak(speaks: boolean): void {
  try { localStorage.setItem(KEY, String(speaks)) } catch { /* current window only */ }
  window.dispatchEvent(new CustomEvent(SUBTITLE_VOICE_PREFERENCE, { detail: speaks }))
}
