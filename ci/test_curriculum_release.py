import copy
import hashlib
import json
import os
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import curriculum_release as release
from app.curriculum_models import seeds


class DriveFixture:
    def __init__(self):
        self.folders = {release.INBOX: [], release.BUILDS: []}
        self.content = {}
        self.n = 0

    def folder(self, parent):
        return self.folders[parent]

    def reserve_ids(self):
        self.n += 1
        return f"plan-{self.n}", f"archive-{self.n}"

    def read(self, key):
        return self.content[key]

    def put(self, parent, key, name, content, timestamp="2026-12-12T13:00:00.000Z"):
        self.content[key] = content
        self.folders[parent] = [f for f in self.folder(parent) if f["id"] != key]
        self.folders[parent].append(dict(id=key, name=name, modifiedTime=timestamp,
                                         size=len(content), md5Checksum=hashlib.md5(content).hexdigest()))

    def upload(self, path, key, name, mime):
        self.put(release.BUILDS, key, name, path.read_bytes())


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        plan = patch.object(release, "PLAN", Path(temp.name) / "release" / "plan.json")
        plan.start()
        self.addCleanup(plan.stop)
        self.drive = DriveFixture()
        self.module = copy.deepcopy(seeds()["recognize"])
        self.module["lessons"][0]["title"] = "An updated first lesson"

    def submit(self, module, key="input", when="2026-12-12T13:00:00.000Z"):
        self.drive.put(release.INBOX, key, module["id"] + release.REQUEST_SUFFIX,
                       release.encoded(dict(format="mindrecipe-release-1", module=module)), when)

    def prepare(self, manual=False):
        release.prepare(self.drive, "sample-source", manual)
        if release.PLAN.exists():
            return json.loads(release.PLAN.read_bytes())

    def test_empty_draft_duplicate_and_retry(self):
        self.assertIsNone(self.prepare())
        self.drive.put(release.INBOX, "draft", "my draft.json", b"{}")
        self.assertIsNone(self.prepare())
        self.submit(self.module)
        first = self.prepare()
        self.assertEqual(first["modules"][0], self.module)
        self.assertEqual(len(first["modules"]), 6)
        self.assertIsNone(self.prepare())
        self.assertEqual(self.prepare(manual=True), first)
        self.drive.put(release.BUILDS, first["archiveId"], "MindRecipe-release.zip", b"verified-pair")
        self.assertIsNone(self.prepare())
        self.submit(self.module, key="duplicate", when="2026-12-12T14:00:00.000Z")
        self.assertIsNone(self.prepare())
        appended = dict(id="module-000000000000000001", name="Seven", aim="", lessons=[
            dict(self.module["lessons"][0], id="module-000000000000000001-000000000000000002")])
        self.submit(appended, key="new")
        second = self.prepare()
        self.assertEqual(second["number"], first["number"] + 1)
        self.assertEqual(len(second["modules"]), 7)
        self.assertEqual(second["modules"][0], first["modules"][0])

    def test_cannot_lose_published_lesson(self):
        self.module["lessons"].pop(0)
        self.submit(self.module)
        with self.assertRaisesRegex(ValueError, "Published lessons"):
            self.prepare()

    def test_android_preview_never_reserves_or_publishes(self):
        self.submit(self.module)
        for existing in (False, True):
            if existing:
                self.prepare()
            with patch.object(self.drive, "reserve_ids", side_effect=AssertionError), \
                    patch.object(self.drive, "upload", side_effect=AssertionError):
                release.prepare(self.drive, "sample-source", manual=True, preview=True)
            plan = json.loads(release.PLAN.read_bytes())
            self.assertTrue(plan["preview"])
            self.assertNotIn("archiveId", plan)
            self.assertEqual(plan["modules"][0], self.module)
            for action in ("package", "deliver"):
                with patch("sys.argv", ["test", action]), self.assertRaisesRegex(ValueError, "previews"):
                    release.main()

    def test_catalog_verified_inside_both_installers(self):
        self.submit(self.module)
        plan = self.prepare()
        for ext in ("apk", "ipa"):
            path = release.PLAN.with_suffix("." + ext)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("assets/" + release.ASSET, release.encoded(plan["modules"]))
                if ext == "ipa":
                    z.writestr("Payload/Runner.app/Info.plist", plistlib.dumps({"CFBundleVersion": str(plan["number"])}))
            release.verify_package(path, plan)
            with self.assertRaisesRegex(ValueError, "approved lesson catalog"):
                release.verify_package(path, {**plan, "catalogSHA256": "old"})
