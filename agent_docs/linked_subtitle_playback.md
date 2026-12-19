# Linked subtitle, local speech recognition and spoken playback

The playback owner is the main Windows WebView. A caller that has an explicit
caption and reader correlation ID opens `ReplyPlayback.open(text, live, playbackId)`.
When its matching STT session starts or ends, call
`setLinkedReplyListening(playbackId, true | false)` in that WebView. It returns
false if the ID is missing, stale, or not an explicitly linked player. Ordinary
answer playback and Settings previews are not interrupted by unrelated dictation.

If a caller creates the linked reader while the microphone is already active,
call `player.setListening(true)` before `open()`. If a native PCM request is
already in flight when listening starts, its result is retained, never
scheduled over the microphone, and resumed without requesting that packet again.

For audio already playing, a WebAudio gain node ramps to zero over 500 ms. The
rewind point is taken when the microphone starts, not when the ramp finishes.
It uses the previous quiet PCM crossing of at least 140 ms in the last 10 s, with
a short audible lead-in; when there is no reliable pause it replays from the
latest retained start of the sentence. Subsequent packets are kept in order.
TTS does not claim completion until the resumed final packet has actually
played. A manual user pause remains paused. Caption lifetime and the STT
session key are managed by the caller, not by this player.
