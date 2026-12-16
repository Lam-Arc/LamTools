"""Offline release-contract check with real aapt2/apksigner via SUNDAY_UPDATE_FIXTURE_SDK.

Only scratch APKs signed with fresh fixture keys, never a device or production signing key.
"""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from zipfile import ZipFile, ZIP_STORED

spec = spec_from_file_location("android_update_manifest", Path(__file__).with_name("build-android-update-manifest.py"))
release = module_from_spec(spec)
spec.loader.exec_module(release)


@unittest.skipUnless(os.environ.get("SUNDAY_UPDATE_FIXTURE_SDK"), "set SDK path for signed APK fixture")
class AndroidUpdateManifest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="sunday-update-test-")
        cls.root = Path(cls.temp.name)
        sdk = Path(os.environ["SUNDAY_UPDATE_FIXTURE_SDK"])
        suffix = ".exe" if os.name == "nt" else ""
        cls.tools = sdk / "build-tools" / "36.1.0"
        cls.aapt2 = cls.tools / ("aapt2" + suffix)
        cls.apksigner = cls.tools / ("apksigner.bat" if os.name == "nt" else "apksigner")
        cls.zipalign = cls.tools / ("zipalign" + suffix)
        cls.android = sdk / "platforms" / "android-36" / "android.jar"
        cls.password = "fixture-pass-not-production"
        for alias in ("same", "different"):
            subprocess.run(["keytool", "-genkeypair", "-keystore", str(cls.root / (alias + ".p12")),
                            "-alias", alias, "-storepass", cls.password, "-keypass", cls.password,
                            "-dname", "CN=Throwaway APK Test", "-keyalg", "RSA", "-keysize", "2048",
                            "-validity", "1"], check=True, capture_output=True)
        cls.old = cls.apk("old", 1134)
        cls.new = cls.apk("new", 1135)
        cls.mismatch = cls.apk("wrong-signer", 1135, signer="different")
        cls.debug = cls.apk("debug", 1135, debuggable=True)
        cls.other = cls.apk("other", 1135, package="test.not.sunday")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def apk(cls, prefix, code, *, signer="same", debuggable=False, package=release.PACKAGE):
        manifest = cls.root / (prefix + ".xml")
        manifest.write_text(f"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="{package}" android:versionCode="{code}" android:versionName="0.1.7">
    <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="36" />
    <application android:label="Synthetic QA" android:debuggable="{str(debuggable).lower()}" />
</manifest>""", "utf-8")
        raw = cls.root / (prefix + "-raw.apk")
        subprocess.run([str(cls.aapt2), "link", "-I", str(cls.android), "--manifest", str(manifest), "-o", str(raw)],
                       check=True, capture_output=True)
        # Opaque placeholder for architecture metadata only; never load or install this fixture.
        with ZipFile(raw, "a", ZIP_STORED) as archive:
            archive.writestr("lib/arm64-v8a/libsynthetic.so", b"not an executable")
        aligned = cls.root / (prefix + "-aligned.apk")
        subprocess.run([str(cls.zipalign), "4", str(raw), str(aligned)], check=True, capture_output=True)
        signed = cls.root / (prefix + ".apk")
        subprocess.run([str(cls.apksigner), "sign", "--ks", str(cls.root / (signer + ".p12")), "--ks-key-alias", signer,
                        "--ks-pass", "pass:" + cls.password, "--v4-signing-enabled", "false",
                        "--out", str(signed), str(aligned)], check=True, capture_output=True)
        return signed

    def generate(self, candidate, previous=None, *, origin="github"):
        return release.manifest(candidate, previous or self.old, self.aapt2, self.apksigner, apk_origin=origin)

    def test_version_code_drives_update_even_when_display_name_is_unchanged(self):
        doc = self.generate(self.new)
        self.assertEqual((doc["platform"], doc["package_name"]), ("android", release.PACKAGE))
        self.assertEqual((doc["version_code"], doc["version"], doc["min_sdk"], doc["abis"]), (1135, "0.1.7", 26, ["arm64-v8a"]))
        self.assertTrue(doc["download_url"].endswith("/android-v0.1.7-1135/Sunday-mobile-arm64.apk"))
        self.assertEqual(doc["sha256"], release.hashlib.sha256(self.new.read_bytes()).hexdigest())
        self.assertTrue(self.generate(self.new, origin="website")["download_url"].endswith("SundayM-android-1135.apk"))

    def test_same_or_older_versions_are_not_published(self):
        for candidate, baseline in ((self.old, self.old), (self.old, self.new)):
            with self.assertRaisesRegex(ValueError, "strictly greater"):
                self.generate(candidate, baseline)

    def test_actual_certificate_must_match(self):
        with self.assertRaisesRegex(ValueError, "signer"):
            self.generate(self.mismatch)

    def test_package_and_release_only(self):
        for candidate in (self.other, self.debug):
            with self.assertRaises(ValueError):
                self.generate(candidate)
