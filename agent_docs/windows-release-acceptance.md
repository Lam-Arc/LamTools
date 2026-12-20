# Windows release acceptance

The 0.4.2 draft verification runs two independent checks with the byte-pinned previous installer and staged candidate:

1. `verify-desktop-lifecycle.ps1` checks clean installation, startup/Core health, installer-driven upgrade, locked-file refusal and uninstall preservation.
2. `verify-in-app-update-target.ps1 -UiManifest <desktop-update.json>` exercises the previous installed app's own update UI, plus verifies where the new app restarted and how its window controls behave. Without `-UiManifest`, it is only an installer-target regression fixture. Do not count that mode as an app-driven update.

The second check uses a disposable GitHub-hosted Windows runner. It registers one copy, launches a different portable copy in a fixture directory, and isolates its settings and download cache. The previous Host starts the real Core and WebView; the test clicks the update affordance and action in the real WebView using hit-tested mouse events. An isolated loopback manifest serves the draft's pre-pinned bytes. The fixture profile's proxy deliberately rejects public requests, so the existing official-site fallback is used. It does not forward requests, intercept TLS, publish a test release, skip app verification, or prepopulate the cache.

The gate fails unless the app requests the manifest, the staged installer is transferred with the expected SHA-256, the old Host quits, the expected Host and Core restart at the portable location, the other registered Host/Core files are unchanged, both portable configuration and project markers remain, the reopened backend returns health and that same app window's More and sidebar controls behave independently. The proof JSON is uploaded only on success and records the tested versions, hashes, path and process identities.

**Coverage boundary:** The old app performs the first update transfer; this gate does not by itself test 0.4.2's new resume logic. A separate final-candidate run must produce its own pause/resume evidence to claim *packaged* 0.4.2 resume. The isolated fallback is not a test of the later public GitHub feed; check that feed and exact published assets after a successful promotion. Running the Python fixture tests or Node/PowerShell syntax checks does not qualify as installer acceptance.

Do not set fake runner environment markers to run this on a workstation with Sunday installed. Inno Setup edits registry entries; run the fixture on a disposable runner only.
