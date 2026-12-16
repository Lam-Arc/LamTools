# Sunday M Android APK updates

The shared **Settings → About & Updates** owns auto-check and manual check. The actual Android app entry binds that UI to the local Android bridge, even when projects/agent work are using a paired Windows Core. There is no new Settings section or second updater. Auto-check only checks; download and system installation are separate user actions. Closing the card leaves a download in the same Android process.

The updater does not install silently or change Android's permission. The first Install attempt may open Android's per-app "Install unknown apps" settings; after returning, tap Install again. If the confirmation is cancelled, reuse the verified APK. The installer can read only the verified APK through a nonexported, read-only-grant provider. The Android package name, newer versionCode, minimum SDK, native ABIs, active signing certificates and APK SHA-256/length must all match.

## Android-only release artifact

Use the existing `scripts/build-1134.ps1` rebuild recipe (name is historical) and official Android release-signing workflow. Set a strictly newer Android versionCode, use the same approved package and signing identity, and pin the actual preceding published APK and its release digest. No signing data belongs in this repository. Example from `core/android-host`:

```powershell
python -B scripts/build-android-update-manifest.py --apk <new-signed-release.apk> --previous <previous-public.apk> --aapt2 <SDK-aapt2> --apksigner <SDK-apksigner> --staging-dir <new-empty-directory>
```

The command verifies both signed APKs and stages the new APK, then creates `mobile-update.json`. By default the manifest names the immutable Android GitHub release asset `android-v<version>-<versionCode>/Sunday-mobile-arm64.apk`. An authorized release operator publishes the versioned APK and verifies it over normal HTTPS before moving either manifest pointer. The public Android release can also attach a copy of `mobile-update.json`; it is not a Windows `Latest` asset.

1. Website: the existing publisher's `mobile-update.json` (same mobile file consumed by `scripts/sync-public-site.sh`) should be served at `https://ainarit.com/downloads/mobile-update.json`. Stage and atomically replace only the Android manifest. Do not touch the desktop channel.
2. Fallback: expose the identical bytes at `https://raw.githubusercontent.com/Lam-Arc/LamTools/android-updates/mobile-update.json` using the dedicated `android-updates` data branch. No release history enumeration or Windows latest lookup. If the website's legacy manifest is missing the Android schema or fails ordinary TLS, the client checks this separate mirror. Never bypass TLS. Before release, verify both endpoints serve the new same digest. The branch/pointer is a publication prerequisite, not created by this build.
3. A website-hosted APK is supported by generator option `--apk-origin website` and the immutable `/downloads/SundayM-android-<versionCode>.apk` filename. The operator must serve those bytes directly with 200 on the pinned origin; the tested default is the GitHub APK asset with only GitHub's release-assets HTTPS redirect.

Existing 1134 (and other builds without this bridge) need one ordinary manual installation of a signed build containing it to bootstrap future in-app updates. Do not publish an old legacy manifest as an app update. Test the final exact build pair by starting from the new updater-enabled build, confirming that both local and PC-linked Workbenches show the Android version, then updating to the next same-signer signed build while preserving sample app data.

## Verification

- `npm run test:contract -- --pool=threads --maxWorkers=1 tests/android-apk-update.test.ts tests/update-state.test.ts tests/core-update-card.test.ts` from `core/ui`. The fixture uses the existing Vue card and mocks only the native Tauri call.
- `SUNDAY_UPDATE_FIXTURE_SDK=<SDK> python -B -m unittest discover -s scripts -p test_android_update_manifest.py` from `core/android-host`. Uses real installed SDK tools with disposable signed APKs; no emulator, device, or production signing key.
- `contract/AndroidUpdatePayloadCheck.java`: optional Java 17 smoke test against `app/build/tmp/kotlin-classes/universalRelease`, SDK `android.jar`, and the cached Kotlin stdlib, exercising the compiled compatibility, hash/size and cancellation code.
- System permission prompt, live TLS endpoints on Android, same-signer installation and file retention still need device acceptance; a Vue or Java test does not prove those.
