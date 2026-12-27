"""Check cold Android builds without Gradle, a device, or a real APK."""

import importlib.util
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "android_project", Path(__file__).with_name("android_project.py")
)
project = importlib.util.module_from_spec(spec)
spec.loader.exec_module(project)


class GeneratedInputs(unittest.TestCase):
    # user:“针对性处理一下”+(首次产生的 Kotlin 必须进入下一次完整构建的输入校验)
    def exercise(self, reason):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            core = Path(td) / "core"
            app = core / "android-host"
            gen = app / "src-tauri/gen/android"
            java = gen / "app/src/main/java"
            output = java / "com/lamtools/sunday/core/generated"
            output.mkdir(parents=True)
            ui = core / "ui/dist-android-app/index.html"
            ui.parent.mkdir(parents=True)
            ui.write_text("html")
            files = {
                "APP_DIR": app,
                "PROJECT": gen,
                "JAVA_ROOT": java,
                "MANIFEST": gen / "app/src/main/AndroidManifest.xml",
                "SRC_ROOT": app / "android-src",
            }
            stack.enter_context(patch.multiple(project, **files))
            source = java / "MainActivity.kt"
            source.write_text("before")
            known = output / "RustWebView.kt"
            if reason == "existing":
                known.write_text("old")
            staged = []
            verified = []
            apk = gen / "temporary.apk"
            apk.touch()

            def build_once(*_):
                stamp = gen / "app/src/main" / project.APK_BUILD_ASSET
                staged.append(json.loads(stamp.read_text(encoding="utf-8")))
                if reason != "stable":
                    known.write_text("created")
                    (output / "proguard-wry.pro").write_text("keep")
                if reason == "extra":
                    (output / "Unknown.kt").write_text("unrelated")
                if reason == "changed":
                    source.write_text("after")
                if reason == "second" and len(staged) > 1:
                    ui.write_text("changed again")
                return project.EXIT_OK

            def verify(path, **kw):
                verified.append(kw["expected"])
                return project.EXIT_OK

            for name, value in {
                "tauri_cli": lambda: ["tauri"],
                "fix_generated_node_path": lambda: None,
                "check_runtime_matches_core": lambda *_: 0,
                "run": build_once,
                "apk_candidates": lambda _: [apk],
                "verify": verify,
                "read_apk_attestation": lambda _: (
                    staged[0] if reason == "stale" else staged[-1]
                ),
            }.items():
                stack.enter_context(patch.object(project, name, value))
            status = project.build({}, True, "aarch64", 60)
            if reason in ("cold", "stable"):
                self.assertEqual(status, project.EXIT_OK)
                self.assertEqual(verified, [staged[-1]])
                self.assertEqual(
                    staged[-1]["inputSha256"], project.android_input_sha256()
                )
            else:
                self.assertEqual(status, project.EXIT_BUILD)
                self.assertFalse(verified)
            self.assertEqual(
                len(staged), 2 if reason in ("cold", "second", "stale") else 1
            )
            if len(staged) == 2:
                self.assertNotEqual(staged[0]["buildId"], staged[1]["buildId"])
                self.assertNotEqual(staged[0]["inputSha256"], staged[1]["inputSha256"])

    def test_only_freshly_generated_bindings_can_trigger_one_rebuild(self):
        for reason in (
            "stable",
            "cold",
            "second",
            "stale",
            "existing",
            "changed",
            "extra",
        ):
            with self.subTest(reason=reason):
                self.exercise(reason)


if __name__ == "__main__":
    unittest.main()
