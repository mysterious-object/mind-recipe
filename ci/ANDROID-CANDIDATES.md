# MindRecipe curriculum candidates

Use `ci/CurriculumJenkinsfile` for an approved, manual Android staging candidate.
The Jenkins job must use Pipeline from SCM with the reviewed branch and this script path.
Remove the old Jenkins timer on the job itself before enabling manual runs. Changing
the source alone does not remove an existing job trigger. Keep the job paused until
SCM checkout, worker availability and credentials have been verified.

## Worker

Use a dedicated unprivileged Linux or Windows worker with one executor and the
`mindrecipe-android` label. Restrict it to trusted jobs, use a short workspace path
on Windows and keep credentials outside the workspace. Leave the Jenkins controller
at zero executors. Do not add this label to the retired Mac or the droplet.

Install Git, Python 3.11 or newer with Pydantic 2, Node.js with npm, JDK 17,
Flutter with the Dart constraint in `flutter/pubspec.yaml`, and the Android SDK
including build-tools, platform tools and the matching NDK. Configure
`ANDROID_HOME`, put the tools on the worker account's PATH, and use `python`
on Windows or `python3` on Linux. Run `flutter doctor -v` and
`python ci/android_candidate.py preflight` under that account before enrollment.
Use a new checkout for every build. The web build replaces generated assets and
the candidate preparation writes a local catalog and build number.

## Approval and evidence

The first stage rejects scheduled and non-user causes. The worker availability
stage waits at most 90 seconds. A second allocation and all build steps have a
45-minute deadline, with 50 minutes for the overall run. Jenkins archives the
APK and a receipt with the source revision, candidate number and hashes. The
Gradle configuration uses debug signing. These artifacts are for staging tests.

* `repository` uses checked-in lessons. It needs no Drive access.
* `approved-drive` requires the Google API Python client and the existing
  `mind-recipe-google-drive-service-account` file binding with read access to
  submissions and earlier outputs. The script requests read-only scope, does
  not reserve a version, and skips building if there is no pending change.
  The credential is unbound before npm and Flutter run.

Neither option publishes, signs for production, uploads to Drive or marks a
paired release complete. An Android preview number is provisional. iOS still
requires a separately approved macOS/Xcode workflow. Keep the older paired
packaging and delivery tools separate from these candidates.

Run the offline checks with `python -m unittest discover -s ci -p "test_*.py"`.
