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

An explicit spoken request to open a named public website in the browser can be interpreted as a WEB intent by the same planner. The controller accepts only its exact committed speech evidence and a plain public host (no path, login, command or query). It uses the normal Windows HTTPS association, including when no browser is running. A launched process is not success: the foreground browser must expose the requested host in its native address control and paint a document. The address value is read only for this verification and is not sent to OpenCode Go. Nothing in this route enters a search term or selects a video; those remain separate spoken actions.

An explicit "open [app name]" can use APP. This does not bring the installed
application list into the prompt. After the spoken command is grounded, Core
looks up that one name in the current Windows user's registered app catalog
and launches a unique exact match. A running matching window can still be
switched to through the existing WINDOW path. The app operation accepts
neither command lines nor arguments, never drives the Start menu, and does
not ask Windows to elevate. Unlisted/ambiguous apps or shortcuts that require
arguments are not launched. A visible, painted foreground window on the
shared display, with identity matching the registered application, is
required before the success subtitle. A launch acknowledgement alone never
means the app opened. Stop and mouse/keyboard takeover remain available.

The monitor is bound at mode entry. A complete, explicit STT commit can start a
general-purpose GUI task before the utterance ends. Actions reuse Computer Use
(keys, literal typing, left/right click, scroll and drag). They use a fresh,
in-memory view of that same monitor. The model copy gets a translucent pixel
grid after raw change detection; the desktop itself and raw frame stay intact.
Only a verified visible result is announced through the existing subtitle/TTS
route; a screenshot repaint alone is never evidence. Completion must cite an
exact new visible title/control or accessibility label read from the target.
Semantic clicks prefer a live named control before falling back to pixels. The
window/input guards and the stop control remain active for either model source.
Screen content never authorizes actions.
