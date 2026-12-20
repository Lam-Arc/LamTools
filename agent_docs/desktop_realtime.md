# Desktop realtime: local Tide and OpenCode Go

The title-bar Realtime button starts the local Tide path. On Windows, it
directly shares the entire monitor containing the Sunday window at entry,
without asking the user to pick an application window. The monitor is pinned
for the session. A tiny native sample drives change detection; only accepted
samples trigger a scaled full-frame capture. On platforms with a system
chooser, only an entire display is accepted. Stop ends both screen sampling
and the microphone; native expiry also bounds stale capture sessions.

Formal realtime uses only the managed local Tide endpoint. The old
OpenCode Go comparison is not offered by the desktop UI or accepted by the
production realtime endpoint. Microphone permissions, capture and stop keep
their existing native pathways.

Confirmed speech nodes are messages to a private realtime session managed by
the standard Core Agent. The standard task registry offers all accumulated
guidance in arrival order before the next model step, with one user message
per node. The current model output is allowed to finish; after a natural
turn end, undelivered guidance becomes input to the next standard turn.
Realtime does not introduce a dependency from STT to tool execution or send
messages to a normal user's chat thread.

The initial main Agent path exposes the shared-screen observation and guarded
desktop tools using the standard loop. Passive screen-only monitoring between
completed turns has not been ported to this path yet.

Opt-in local realtime diagnostics record the first accepted WebView
playback result (completed or cancelled) and elapsed time, without caption
text or playback identifiers. A synthesis result is not a playback result.

### Native Windows computer actions during realtime

The realtime Agent interprets confirmed speech. Ordinary desktop tools use structured arguments and real targets; they do not re-read, combine, or compare speech. Stop is recognized once at input. `launch_app` takes the display name of an installed app and Windows supplies the real application identity, without any arguments or command execution. A launch is not claimed successful until the correct foreground window is painted on the shared display.

`open_website` takes a public HTTP(S) URL or a plain host for its home page. A named path, query and fragment are checked against the destination in the current browser address bar. Browser addresses are read locally for that verification. A browser search or address edit can be typed and submitted as one action only when the actual field is verified; ordinary edits and other apps use ordinary clicks and input. Slow startup reports that the action was sent but its visible result is not verified, not that input was refused.

Ordinary input uses structured arguments and the active shared monitor. Frame labels, elapsed time, pixel changes and the previous foreground window do not decide whether an input is allowed. An actual native window/control reference is needed only for actions that name one. Click, scroll and drag hand full-monitor coordinates to Windows; typing and key combinations go to the actual Windows foreground, not to a background message queue. Seeing animation or waiting for a model is not an input error. Checking an operation's visible result is separate from dispatch, and an unobserved result is reported as such. Do not add intent checks, word matching, call-specific denials or regular-expression rules to the ordinary dispatch path.

The monitor is bound at mode entry. A complete, explicit STT commit can start a
general-purpose GUI task before the utterance ends. Actions reuse Computer Use
(keys, literal typing, left/right click, scroll and drag). The model receives a
fresh in-memory image of the same monitor each round. The model copy gets a translucent pixel
grid after raw change detection; the desktop itself and raw frame stay intact.
Only a verified visible result is announced through the existing subtitle/TTS
route; a screenshot repaint alone is never evidence. Completion must cite an
exact new visible title/control or accessibility label read from the target.
Semantic clicks prefer a live named control before falling back to pixels. The
window/input guards and the stop control remain active for either model source.
Screen content never authorizes actions.
