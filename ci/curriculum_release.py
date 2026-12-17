"""Prepare one immutable catalog and deliver the verified Android/iOS pair."""
import argparse
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

INBOX = "1-oBvzK2Jj38aQ9DFCb3w5yCxCooINlFE"
BUILDS = "14JIW3fnMrR9-e4akDTgfgFYiS73r3Kvd"
REQUEST_SUFFIX = ".mindrecipe-release.json"
PLAN_PREFIX = "MindRecipe-curriculum-plan-"
PLAN = Path(".release/plan.json")
ASSET = "flutter_assets/assets/clarity/release-catalog.json"


def encoded(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def catalog_for(previous, files, download):
    from app.curriculum_models import Module, seeds, validate_module

    modules = {m["id"]: m for m in previous["modules"]} if previous else seeds().copy()
    applied = dict(previous["applied"]) if previous else {}
    latest = {}
    for item in sorted(files, key=lambda f: (f["modifiedTime"], f["id"])):
        latest[item["name"]] = item
    for item in latest.values():
        if not item["name"].endswith(REQUEST_SUFFIX):
            continue
        # The editor names the release file by permanent ID, even after renaming a module.
        module_id = item["name"][:-len(REQUEST_SUFFIX)]
        marker = [item["modifiedTime"], item["id"], item["md5Checksum"]]
        prior = applied.get(module_id, [])
        if marker == prior or marker[:2] < prior[:2]:
            continue
        if not 0 < int(item["size"]) <= 700000:
            raise ValueError("Release submission exceeds the module size limit.")
        raw = download(item["id"])
        if hashlib.md5(raw).hexdigest() != item["md5Checksum"]:
            raise ValueError("Submission changed during download. Retry the scan.")
        doc = json.loads(raw)
        if doc.get("format") != "mindrecipe-release-1" or doc["module"]["id"] != module_id:
            raise ValueError("Use the editor's release file with its original file name.")
        module = Module.model_validate(doc["module"])
        validate_module(module, modules.get(module_id), publish=True)
        modules[module_id] = module.model_dump(exclude_none=True)
        applied[module_id] = marker
    return list(modules.values()), applied


class Drive:
    def __init__(self, *, read_only=False):
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build

        scope = "https://www.googleapis.com/auth/drive" + (".readonly" if read_only else "")
        credentials = Credentials.from_service_account_file(
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"], scopes=[scope])
        self.files = build("drive", "v3", credentials=credentials, cache_discovery=False).files()

    def folder(self, parent):
        # Distinguish an inaccessible folder from an empty queue.
        self.files.get(fileId=parent, fields="id", supportsAllDrives=True).execute()
        page = None
        items = []
        while True:
            result = self.files.list(q=f"'{parent}' in parents and trashed=false", pageToken=page, pageSize=1000,
                                     fields="nextPageToken,files(id,name,modifiedTime,size,md5Checksum)",
                                     supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
            items.extend(result.get("files", []))
            page = result.get("nextPageToken")
            if not page:
                return items

    def read(self, file_id):
        return self.files.get_media(fileId=file_id, supportsAllDrives=True).execute()

    def reserve_ids(self):
        return self.files.generateIds(count=2, space="drive").execute()["ids"]

    def upload(self, path, file_id, name, mime):
        from googleapiclient.http import MediaFileUpload

        response = self.files.create(body={"id": file_id, "name": name, "parents": [BUILDS]},
                                     media_body=MediaFileUpload(str(path), mimetype=mime, resumable=True),
                                     supportsAllDrives=True, fields="id,md5Checksum,size").execute(num_retries=3)
        if (response["md5Checksum"] != hashlib.md5(path.read_bytes()).hexdigest()
                or int(response["size"]) != path.stat().st_size):
            raise ValueError("Drive upload verification failed.")


def prepare(drive, source, manual, *, preview=False):
    PLAN.parent.mkdir(exist_ok=True)
    PLAN.unlink(missing_ok=True)
    requests = drive.folder(INBOX)
    if not any(f["name"].endswith(REQUEST_SUFFIX) for f in requests):
        return
    outputs = drive.folder(BUILDS)
    by_id = {f["id"]: f for f in outputs}
    records = sorted((int(match[1]), f["id"]) for f in outputs
                     if (match := re.fullmatch(PLAN_PREFIX + r"(\d+)\.json", f["name"])))
    previous, pending = None, []
    for number, file_id in reversed(records):
        saved = json.loads(drive.read(file_id))
        if saved["archiveId"] in by_id:
            previous = saved
            break
        pending.append(saved)
    modules, applied = catalog_for(previous, requests, drive.read)
    from app.curriculum_models import seeds
    baseline = previous["modules"] if previous else list(seeds().values())
    if modules == baseline:
        return
    for candidate in pending:
        if candidate["source"] == source and candidate["modules"] == modules:
            if preview:
                PLAN.write_bytes(encoded(preview_plan(source, candidate["number"], modules)))
            elif manual:
                PLAN.write_bytes(encoded(candidate))
            else:
                print(f"Build {candidate['number']} is awaiting a Jenkins retry. Use Build Now.")
            return
    pubspec = (ROOT / "flutter/pubspec.yaml").read_text()
    versions = [int(re.search(r"^version:\s*[^+]+\+(\d+)", pubspec, re.M)[1])]
    versions += [n for n, _ in records]
    for f in outputs:
        match = re.search(r"(?i)^MindRecipe(?:[- ]Candidate)?(?:[- ]\d+\.\d+\.\d+)?[- ](\d{4,})(?:[- .]|$)", f["name"])
        if match:
            versions.append(int(match[1]))
    number = max(versions) + 1
    if number > 2100000000:
        raise ValueError("Android build number limit exceeded.")
    if preview:
        PLAN.write_bytes(encoded(preview_plan(source, number, modules)))
        return
    plan_id, archive_id = drive.reserve_ids()
    plan = {"source": source, "number": number, "modules": modules, "applied": applied,
            "archiveId": archive_id, "catalogSHA256": hashlib.sha256(encoded(modules)).hexdigest()}
    PLAN.write_bytes(encoded(plan))
    drive.upload(PLAN, plan_id, f"{PLAN_PREFIX}{number}.json", "application/json")


def preview_plan(source, number, modules):
    """A local Android candidate never reserves IDs or completes a paired Drive release."""
    return {"source": source, "number": number, "modules": modules, "preview": True,
            "catalogSHA256": hashlib.sha256(encoded(modules)).hexdigest()}


def materialize(plan):
    if plan["source"] != subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip():
        raise ValueError("Worker source changed after the release was prepared.")
    raw = encoded(plan["modules"])
    if hashlib.sha256(raw).hexdigest() != plan["catalogSHA256"]:
        raise ValueError("Release catalog checksum mismatch.")
    (ROOT / "flutter/assets/clarity/release-catalog.json").write_bytes(raw)
    # Both Flutter builds and the simulator use the same build number.
    pubspec = ROOT / "flutter/pubspec.yaml"
    updated, count = re.subn(r"(?m)^(version: [^+\n]+\+)\d+$", lambda m: m[1] + str(int(plan["number"])), pubspec.read_text())
    if count != 1:
        raise ValueError("Could not set the Flutter build number.")
    pubspec.write_text(updated)


def verify_package(path, plan):
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if n.endswith("/" + ASSET)]
        if len(names) != 1 or hashlib.sha256(archive.read(names[0])).hexdigest() != plan["catalogSHA256"]:
            raise ValueError("Installer does not contain the approved lesson catalog.")
        if path.suffix == ".ipa":
            info = plistlib.loads(archive.read("Payload/Runner.app/Info.plist"))
            if str(info["CFBundleVersion"]) != str(plan["number"]):
                raise ValueError("iOS build number mismatch.")


def verify_android_number(apk, number):
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk:
        raise ValueError("Android SDK location is required to verify the APK.")
    tools = sorted((Path(sdk) / "build-tools").glob("*/aapt.exe" if os.name == "nt" else "*/aapt"))
    if not tools:
        raise ValueError("aapt is required to verify the APK.")
    badging = subprocess.check_output([str(tools[-1]), "dump", "badging", str(apk)], text=True)
    package = re.search(r"(?m)^package: name='com\.contextfield\.mindrecipe' versionCode='(\d+)'", badging)
    if not package or int(package[1]) != number:
        raise ValueError("Android package or build number mismatch.")


def package(plan, apk, ipa):
    files = [Path(apk), Path(ipa)]
    verify_android_number(files[0], plan["number"])
    receipt = {k: plan[k] for k in ("source", "number", "catalogSHA256")}
    receipt["installers"] = []
    output = PLAN.parent / f"MindRecipe-{plan['number']}-STAGING.zip"
    with zipfile.ZipFile(output, "w") as archive:
        for path in files:
            verify_package(path, plan)
            subprocess.run([sys.executable, str(ROOT / "ci/check_mobile_runtime.py"), str(path)], check=True)
            label = "Android.apk" if path.suffix == ".apk" else "iOS-unsigned.ipa"
            name = f"MindRecipe-{plan['number']}-STAGING-{label}"
            receipt["installers"].append({"name": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
            archive.write(path, name)
        archive.writestr("release.json", encoded(receipt))
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "materialize", "package", "deliver"])
    parser.add_argument("--manual", action="store_true")
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(Drive(), subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(), args.manual)
        return
    plan = json.loads(PLAN.read_bytes())
    if plan.get("preview") and args.action != "materialize":
        raise ValueError("Android previews cannot be packaged or delivered as paired releases.")
    if args.action == "materialize":
        materialize(plan)
    elif args.action == "package":
        package(plan, "flutter/build/app/outputs/flutter-apk/app-release.apk", "flutter/build/ios/ipa/mind-recipe-ios-unsigned.ipa")
    else:
        path = PLAN.parent / f"MindRecipe-{plan['number']}-STAGING.zip"
        Drive().upload(path, plan["archiveId"], path.name, "application/zip")


if __name__ == "__main__":
    main()
