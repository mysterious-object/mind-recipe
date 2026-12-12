# MindRecipe curriculum sources

The December 2026 edition of the Mind Recipe tab uses the two developer handoff briefs, the JSON master schema and the Excel workbook in the [MindRecipe source folder](https://drive.google.com/drive/folders/1GOR-21BOJu5h1zdLO4RnK-vYoR71vVA9).

The workbook's **30-Lesson Master Template** supplies the six module names, lesson numbers and titles in `recipe-lessons.json`. Each lesson has a short explanation, a kitchen metaphor, a practice, a safety note, reflection prompts and editorial wellness-dimension tags.

| Lessons | Basis for the teaching copy |
| --- | --- |
| 1.1 | Expanded JSON sample and workbook row. The practice offers external orientation alongside optional attention to body sensations. |
| 1.2–1.5 | Populated workbook rows and earlier MindRecipe lesson cards. |
| 2.1–4.5 | The workbook supplies titles and placeholder teaching fields. Explanations, examples, metaphors and prompts for these rows were written for the app, informed by the briefs and overlapping earlier lessons. |
| 5.1–6.5 | Expanded JSON records and workbook rows. The explanations and practice instructions adapt the supplied concepts, coaching hooks, prompts and guardrails for self-paced reading. |

The lessons are educational. Completing them records a member's choice. The curriculum does not interpret wearable values or use the briefs' proposed AI classifier. The source bibliography and proposed physiological effects have not been independently validated.

`curriculum.json` contains the earlier transcript-based lesson cards. Matching lessons keep their storage IDs and earlier practices. The earlier **Self-Talk & Beliefs** keeps `lesson-12` under Other resources. The workbook's **3.2 Character & Values** uses `recipe-3.2` so completions, favorites and private reflections remain attached to the lesson a member actually used.

### Module editor

Authors use the API host’s `/v1/curriculum/editor` in a browser. New Module and Add Lesson assign permanent IDs. Save draft is private to the editorial workspace. Preview module opens the reader preview and Publish module makes that module available on the next online library visit in an editor-compatible app. Devices retain their last successful catalog offline. Existing 2165 binaries require a one-time update.

The deployment operator configures `MIND_RECIPE_EDITOR_USER` and `MIND_RECIPE_EDITOR_PASSWORD_HASH` through the API environment and provides the editor login privately. Serve the editor over HTTPS. Generate the salted password hash from the installed backend directory using `python -c 'from getpass import getpass; from app.auth import _hash_password; print(_hash_password(getpass("Editor password: ")))'`. Configuring these variables enables only curriculum authoring. The member app uses its existing sign-in and reads only the published catalog. Drafts and publications use the existing application database.

For an offline workspace, run `python3 scripts/module-workspace.py module-editor.html` at the repository root and open the resulting file in a browser. Download draft saves a portable module file. Import draft in the live editor lets the author review and publish it. Browser storage is specific to the browser and file location.

### Building installers from an editor submission

In the module preview, **Prepare app build** exports only the displayed module. Save the suggested file directly in a Drive for desktop copy of **Ready for app build**, or upload it to that folder. Keep the suggested name when updating it. Saving a draft or publishing to the live web catalog alone does not request installers.

One-time CI setup: create a **Pipeline from SCM** Jenkins job pointing at the trusted, maintained mobile release branch that contains `ci/CurriculumJenkinsfile`, with that file as the script path. Run **Build Now** once to register the timer. The built-in agent needs Python 3.9+ with venv, pip, and the existing Jenkins file credential `mind-recipe-google-drive-service-account`. Give its service account read access to **Ready for app build** and upload access and quota in **Mind Recipe Builds**. The existing macOS agent labeled `flutter` needs Node/npm, Python 3.9+, Flutter, Android SDK/build-tools, and the configured Tart/Xcode VM. Curriculum publication uses one serialized job per output folder.

The job polls every ten minutes. It ignores ordinary drafts, validates stable IDs and reserves the next available build number. The most recently modified release submission for each module wins. Previously released modules persist even if a submission is removed from the inbox. The job captures the source commit and a catalog checksum in a private release plan. Only changed curriculum starts the mobile worker. Both staging installers use the same immutable catalog offline, including when the staging API still has older lessons. This build mode takes curriculum changes through a new installer.

A successful build uploads one `MindRecipe-<number>-STAGING.zip` to **Mind Recipe Builds** containing the standard Android APK, the unsigned iOS IPA, and a checksum receipt. The app and original phone install update through their normal installation process. A failed reserved build can be retried with **Build Now** after correcting the runner. Repeated timer scans do not repeatedly compile the same failed plan.
