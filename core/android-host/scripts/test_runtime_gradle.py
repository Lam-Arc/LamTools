"""Verify the generated Kotlin DSL contract without a local Android SDK."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "android_project", Path(__file__).with_name("android_project.py")
)
android_project = importlib.util.module_from_spec(spec)
spec.loader.exec_module(android_project)


class RuntimeGradleTest(unittest.TestCase):
    def test_checksum_import_is_top_level_and_sync_is_idempotent(self):
        # user:“针对性处理一下”+(校验 AAR 时不能让 Gradle 的 java 扩展遮住安全库包名)
        prefix = '@file:Suppress("UnstableApiUsage")\nimport java.util.Properties\n'
        for header in ("", prefix):
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp)
                script = project / "app/build.gradle.kts"
                script.parent.mkdir()
                initial = header + 'plugins { id("com.android.application") }\nandroid { }\n'
                script.write_text(initial, encoding="utf-8")
                with patch.object(android_project, "PROJECT", project):
                    self.assertEqual(android_project.sync_runtime_gradle(), 0)
                    once = script.read_text(encoding="utf-8")
                    self.assertEqual(android_project.sync_runtime_gradle(), 0)
                    self.assertEqual(script.read_text(encoding="utf-8"), once)
                alias = "import java.security.MessageDigest as SundayRemoteMessageDigest"
                self.assertEqual(once.count(alias), 1)
                self.assertLess(once.index(alias), once.index("plugins {"))
                if header:
                    self.assertGreater(once.index(alias), once.index("@file:Suppress"))
                self.assertIn('SundayRemoteMessageDigest.getInstance("SHA-256")', once)
                self.assertNotIn("= java.security.MessageDigest.", once)
                self.assertIn("checksum.update(buffer, 0, size)", once)
                self.assertIn("checksum.digest()", once)
                self.assertIn("} == pin)", once)


if __name__ == "__main__":
    unittest.main()
