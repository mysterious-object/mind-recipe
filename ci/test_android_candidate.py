import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import android_candidate as candidate
import curriculum_release as release


class AndroidTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / ".release/plan.json"
        self.apk = self.root / "build/test.apk"
        self.apk.parent.mkdir()
        for module, key, value in ((release, "PLAN", self.plan), (candidate, "APK", self.apk)):
            p = patch.object(module, key, value)
            p.start()
            self.addCleanup(p.stop)

    def test_repository_catalog_no_drive(self):
        with patch.object(release, 'Drive', side_effect=AssertionError), patch.object(
                candidate.subprocess, "check_output", return_value="sha\n"):
            candidate.prepare("repository")
        plan = json.loads(self.plan.read_bytes())
        self.assertEqual(plan["source"], "sha")
        self.assertNotIn("archiveId", plan)
        self.assertTrue(plan["preview"])
        self.assertTrue(plan["modules"])
        self.assertEqual(plan["catalogSHA256"], hashlib.sha256(release.encoded(plan["modules"])).hexdigest())

    def test_droplet_preflight_stops_before_any_tool(self):
        with patch.object(candidate.socket, "gethostname", return_value="mysterious-object.example"), \
                patch.object(candidate, "run", side_effect=AssertionError):
            with self.assertRaisesRegex(SystemExit, "production droplet"):
                candidate.preflight()

    def test_builder_rejects_drive_key_and_paired_plan(self):
        with patch.object(candidate, "preflight"), patch.object(candidate, "run", side_effect=AssertionError):
            with patch.dict(os.environ, {"GOOGLE_APPLICATION_CREDENTIALS": "fixture"}):
                with self.assertRaises(SystemExit):
                    candidate.build()
            with patch.dict(os.environ, {}, clear=True):
                self.plan.parent.mkdir()
                self.plan.write_text('{"archiveId":"existing"}')
                with self.assertRaises(ValueError):
                    candidate.build()

    def test_verified_candidate_checks_real_zip_and_excludes_private_runtime(self):
        plan = release.preview_plan("sha", 43, [{"title": "example"}])
        with zipfile.ZipFile(self.apk, "w") as archive:
            archive.writestr("assets/" + release.ASSET, release.encoded(plan["modules"]))
        with patch.object(release, "verify_android_number") as number:
            receipt = candidate.verify(self.apk, plan)
            number.assert_called_once_with(self.apk, 43)
            self.assertEqual(receipt["apkSHA256"], hashlib.sha256(self.apk.read_bytes()).hexdigest())
            with zipfile.ZipFile(self.apk, "a") as archive:
                archive.writestr("assets/weights.gguf", b"x")
            with self.assertRaises(candidate.subprocess.CalledProcessError):
                candidate.verify(self.apk, plan)

    def test_build_order_and_receipt_in_disposable_workspace(self):
        plan = release.preview_plan("fixture", 43, [{"title": "example"}])
        self.plan.parent.mkdir()
        self.plan.write_bytes(release.encoded(plan))
        flutter = self.root / "flutter"
        flutter.mkdir()
        (flutter / "pubspec.yaml").write_text("version: 1.0.0+42\n")
        asset = flutter / "assets/clarity/release-catalog.json"
        calls = []

        def simulate(*args, **kwargs):
            calls.append(args)
            if args[:3] == ("npm", "run", "build"):
                asset.parent.mkdir(parents=True)
            if args[:3] == ("flutter", "build", "apk"):
                self.assertIn("--dart-define=MIND_RECIPE_RELEASE_CATALOG=true", args)
                self.assertIn("+43", (flutter / "pubspec.yaml").read_text())
                with zipfile.ZipFile(self.apk, "w") as archive:
                    archive.writestr("assets/" + release.ASSET, asset.read_bytes())

        with patch.dict(os.environ, {}, clear=True), patch.object(candidate, "preflight"), \
                patch.object(candidate, "run", side_effect=simulate), \
                patch.object(candidate, "tool", side_effect=lambda x: x), \
                patch.object(release, "ROOT", self.root), \
                patch.object(release.subprocess, "check_output", return_value="fixture"), \
                patch.object(release, "verify_android_number"):
            candidate.build()
        self.assertEqual(len([c for c in calls if c[:2] == ("flutter", "test")]), 2)
        receipt = json.loads((self.plan.parent / "android-receipt.json").read_bytes())
        self.assertEqual(receipt["source"], "fixture")
        self.assertEqual(receipt["catalogSHA256"], hashlib.sha256(asset.read_bytes()).hexdigest())

    def test_dedicated_label_and_timeouts(self):
        text = (candidate.ROOT / "ci/CurriculumJenkinsfile").read_text()
        self.assertEqual(text.count("agent { label 'mindrecipe-android' }"), 2)
        self.assertIn("timeout(time: 90, unit: 'SECONDS')", text)
        self.assertIn("timeout(time: 45, unit: 'MINUTES')", text)
        self.assertIn("UserIdCause", text)
        for word in ("cron(", "built-in", "mac-builder", "build_ios", " deliver", "agent any"):
            self.assertNotIn(word, text)
