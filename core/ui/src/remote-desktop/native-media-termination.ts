// Local Viewer diagnostics only. The transport and UI decisions remain in the
// Viewer. Never send state, identity, or exceptions to a logger.
export function viewerRecoveryState(
  status: number | undefined,
  body?: { id?: unknown; state?: unknown; mediaMode?: unknown },
  expectedSession?: string,
): void {
  try {
    const reason = status === undefined ? 'state_request_failed'
      : status === 403 ? 'state_http_403'
      : status === 404 ? 'state_http_404'
      : status === 409 ? 'state_http_409'
      : status !== 200 ? 'state_unexpected_http'
      : body?.state === 'ended' ? 'state_200_ended'
      : body?.id !== expectedSession ? 'state_200_session_mismatch'
      : body?.state !== 'active' ? 'state_200_not_active'
      : body?.mediaMode !== 'h264-v2' ? 'state_200_media_mode_mismatch'
      : 'state_200_active'
    console.info('native_media_viewer_recovery_state', reason)
  } catch {
    // Diagnostics must never affect the established retry or control flow.
  }
}
