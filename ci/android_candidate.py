"""Portable Android-only curriculum checks. No store, Drive or deployment writes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys

import curriculum_release as release

ROOT = release.ROOT
APK = ROOT / "flutter/build/app/outputs/flutter-apk/app-release.apk"
API = "https://staging-api.mindrecipe.142.93.201.156.sslip.io"


def run(*args, cwd=ROOT):
    subprocess.run(list(args), check=True, cwd=cwd)


def tool(name):
    path = shutil.which(name)
    if not path:
        raise SystemExit(f"Missing Android worker prerequisite: {name}")
    return path


def preflight():
    if socket.gethostname().split(".")[0].lower() == "mysterious-object":
        raise SystemExit("Mobile compilation is disabled on the production droplet.")
    if sys.platform.startswith("linux"):
        run("bash", "ci/check_mobile_build_host.sh")
    elif sys.platform != "win32":
        raise SystemExit("Select an isolated Linux or Windows Android worker.")
    for name in ("git", "java", "node", "npm", "flutter"):
        tool(name)
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    if not sdk or not any((Path(sdk) / "build-tools").glob("*/aapt.exe" if os.name == "nt" else "*/aapt")):
        raise SystemExit("Set ANDROID_HOME to an Android SDK containing build-tools and aapt.")


def prepare(source):
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if source == "approved-drive":
        release.prepare(release.Drive(read_only=True), commit, manual=True, preview=True)
    elif source == "repository":
        from app.curriculum_models import seeds
        spec = (ROOT / "flutter/pubspec.yaml").read_text()
        number = int(re.search(r"^version:\s*[^+]+\+(\d+)", spec, re.M)[1])
        release.PLAN.parent.mkdir(exist_ok=True)
        release.PLAN.write_bytes(release.encoded(release.preview_plan(commit, number, list(seeds().values()))))
    else:
        raise ValueError("Unknown curriculum source")


def verify(apk, plan):
    release.verify_android_number(apk, plan["number"])
    release.verify_package(apk, plan)
    run(sys.executable, "ci/check_mobile_runtime.py", str(apk))
    with apk.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"platform": "android", "candidate": True, "source": plan["source"],
            "catalogSHA256": plan["catalogSHA256"], "number": plan["number"], "apkSHA256": digest}


def build():
    preflight()
    if os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"):
        raise SystemExit("Unbind the Drive key before running build tools.")
    plan = json.loads(release.PLAN.read_bytes())
    if plan.get("preview") is not True or "archiveId" in plan:
        raise ValueError("Expected a local Android preview plan.")
    run(tool("npm"), "ci", "--prefix", "clarity", "--no-audit", "--no-fund")
    run(tool("npm"), "run", "build", "--prefix", "clarity")
    # Vite empties the assets directory, so write the catalog after the web build.
    release.materialize(plan)
    flutter = tool("flutter")
    def invoke(*args):
        run(flutter, *args, cwd=ROOT / "flutter")
    invoke("pub", "get")
    invoke("analyze", "--no-fatal-infos", "--no-fatal-warnings")
    invoke("test", "--no-pub")
    flag = "--dart-define=MIND_RECIPE_RELEASE_CATALOG=true"
    invoke("test", "--no-pub", flag, "--name", "release build loads its own catalog",
           "test/clarity_library_test.dart")
    APK.unlink(missing_ok=True)
    invoke("build", "apk", "--release", "--target-platform", "android-arm64", "--no-pub",
           flag, "--dart-define=MIND_RECIPE_API_BASE=" + API)
    receipt = verify(APK, plan)
    (release.PLAN.parent / "android-receipt.json").write_bytes(release.encoded(receipt))


if __name__ == "__main__":
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("preflight", "repository", "approved-drive", "build"))
    action = parser.parse_args().action
    if action == "preflight":
        preflight()
    elif action == "build":
        build()
    else:
        prepare(action)
