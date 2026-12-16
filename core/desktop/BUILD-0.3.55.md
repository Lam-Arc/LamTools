# Windows x64 · Sunday 0.3.55

The exact source for the desktop, agent, local model adapter, broker and
package installer is tagged v0.3.55. The native source, build registrations,
pinned dependency sources, notices and Slint registry crates are provided
in three companion archives at the same release. Start with the README in
Sunday-0.3.54-CrossDesk-source.zip. The Android 1134 source is separate.
Do not use development launchers or copy any machine profile into the stage.

## Release assembly

Build on x64 Windows from a short, clean checkout with Python 3.14, Node
24, Rust/MSVC, Tauri and Inno Setup 6. Use the committed lock files. As
in scripts/package.ps1, build the frontend with npm ci in core/ui and
core/desktop, then npm run build in core/desktop. Build sunday_core_db.dll
from core/sunday-core and stage it at the path read by the PyInstaller spec.
The standard network-plugin preparation remains available. For this release
the already published 0.3.53 network-exploration runtime was kept pinned.
To match that build, put the published plugin resource tree at
<build-input>/pinned-published-plugin/network-exploration and copy
core/desktop/installer/network-plugin-official-receipt.json to <build-input>.
Set SUNDAY_OFFLINE_VERIFIED_PLUGIN_ROOT to <build-input>, then in core run:

    python -B -m PyInstaller lamtools-core-backend-formal-offline.spec --clean --noconfirm

Use core/desktop/installer/stage-tide-compact.ps1 to copy the optional,
separately licensed MIT Strata-derived preview component, its notices and
the checked-in tide_worker.py into the backend. The release payload and
component notices live in sunday-backend/tide-compact. They do not include
model weights or the optional CUDA libraries.

Compile the native media sources as described in the companion archive.
Use the runtime byte-size and SHA-256 manifest in its specified order as
SUNDAY_CROSSDESK_RUNTIME_MANIFEST for cargo build --locked --release
--bin sunday-p2p from core/p2p. Use the real deployment JSON from the
installer directory and set SUNDAY_PACKAGED_CROSSDESK_POLICY_SHA256 to
its SHA-256 before cargo build --release --locked --features tauri/custom-protocol
--bin Sunday in core/desktop/src-tauri. This JSON selects the stock service
for this build; it does not authorize any individual device.

Assemble Sunday.exe, sunday-p2p.exe, crossdesk-official-deployment.json,
wgc_plugin.dll and crossdesk-runtime/ with sunday_crossdesk_host.dll and
slint_cpp.dll. Copy the backend distribution as sunday-backend/ and include
notices.zip from the native source release as sunday-backend/crossdesk-notices.zip.
Call core/desktop/installer/build-installer.ps1 with -Version 0.3.55,
-SourceRoot, -OutputDir and -ExpectedBackendSha256 for the staged SundayCore.exe.
The installer renames that file to sunday-core.exe. Use
scripts/build-desktop-update.py to construct the final manifest.

The frozen output fingerprints in scripts/desktop-payload-055.json are
for verifying the release build, not for identifying user-modified builds.
Rebuild your component pins and assembly for local changes. No service
login or third-party-issued key is needed to compile. Start the application
normally; remote control still requires device pairing and local consent.

The 0.3.55 tag's hosted Windows acceptance checks the already assembled
installer rather than substituting a generic build without native files.
It checks the five application versions, manifest, setup digest, installed
component digests, base plugins, startup, upgrades, shutdown and uninstall.
It is not a live CrossDesk service, screen-sharing or cross-network test.

The three matching CrossDesk source archives retain their 0.3.54 filenames,
because the native CrossDesk, Slint, capture plugin and broker are byte-identical.
