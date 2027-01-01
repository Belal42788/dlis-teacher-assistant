# DLIS Teacher Assistant — developer guide

Version 1.0.0. A local web app shown in a desktop window (pywebview). Python backend, plain JavaScript front end, no build step.

## Run it
```
pip install -r requirements.txt
python run.py                # window; add --no-window to print the URL and use any browser
python -m unittest discover -s tests
bash scripts/check_i18n.sh   # every t("key") exists in English and Arabic
python scripts/e2e.py        # drives the real app with Playwright and a fake AI server; pictures go to /tmp/shots
TOUR=/tmp/tour python scripts/e2e.py   # also saves a picture of every page and tab
```
Windows installer: `build_windows.bat` (needs Python and Inno Setup) or the GitHub workflow in `.github/workflows/build.yml` (Actions → Build apps → Run workflow; downloads a Windows Setup.exe and a Mac dmg).

## Layout
| Folder | What is in it |
|---|---|
| `app/core` | No web code. `paths` (folders, prefs, log), `store` (reads/writes the data folder, backups), `documents` (the one door to the Word templates and files; behind it `docs_plans`, `docs_handouts`, `quiz_text`, `docx_helpers`; `tests/test_docs_golden.py` keeps a saved copy of every file, run it with `UPDATE_GOLDEN=1` only for a change you MEANT), `pptx_builder`, `ai_client` (OpenAI-compatible and Anthropic adapters, urllib only), `image_client`, `models` (pydantic), `academic` (calendar, weeks), `timetable`, `translit`. |
| `app/server` | `Service` is built from one mixin per feature (list below). `http.py` is the plumbing (token, files, errors); `routes.py` is the table of addresses: `(method, regex, who, handler)`. |
| `app/web` | Vanilla ES modules. `js/pages/*` one file per page, `js/components/*` shared pieces, `js/i18n.js` (lookup) with the words in `js/i18n_en.js` and `js/i18n_ar.js` (only the language in use is loaded), `js/help_content.json` (the in-app guide), `css/style.css`. |
| `app/launcher.py` | Starts the server and the window; the computer-specific parts (Windows calls, tray library, native sound, single instance) and the wiring of the pieces below to the real window. |
| `app/window_shell.py` | What the window does, testable without a screen: `Ringer` (reminder sound), `Tray`, `Shell` (hide / show / quit / full screen), `WindowControls` (the only methods the page may call). |
| `resources` | Word templates, logo, bell schedule, official calendar, built-in roster, school map seed, AI provider list and prompts. |
| `tests`, `scripts` | Unit tests; e2e, i18n check, guide builder. |

## Data (the teacher's folder, default `My DLIS`)
`config.json`, `structure.json` (grades, classes), `schedule.json` (timetable and one-day changes), `calendar.json`, `tasks.json`, `reminders.json`, `lesson_log.json`, `plans.json` (lesson and trimester topics, slide counts), `weekly.json`, `map.json` (a copy of `resources/school_map.json` once edited), `sources.json`, `chats.json`, `ai_prompts.json`, `rooms/<class>/students.csv`, `Documents/<grade>/…docx|xlsx|csv`, `Documents/Cover_Sheets`, `Slides/…pptx`, `Exports/…zip`, `_backup/` (older copies of changed json files).

Per computer, outside the folder (`paths.app_support_dir`): `ai.json` (AI settings; the keys themselves live in the computer's keychain - Windows Credential Manager / macOS Keychain / Linux `secret-tool` - and ai.json only holds the marker `@keychain`; `core/secret_store.py`, falls back to the file when there is no keychain), `source_pages/` (slide pictures), `slide_images/`, `error.log`. Keys never go in the data folder, so syncing it through Drive does not share them.

All JSON writes go through `Store.write_json` (atomic, with a backup of the old file). Readers pass a `check=` function; a damaged file is replaced by its last good copy.

## AI
* Providers are described in `resources/ai_providers.json` (base URL, key help, default models, `vision_models`/`vision_any`). A "custom" provider takes any OpenAI-compatible URL.
* Every prompt leaves through `AiMixin._ask`, which removes student names (`redact`). The parent-message helper uses a `[student]` placeholder that the browser fills in.
* The wording of each helper (`lesson`, `quiz`, `trimester`, `slides`, `revision`, `chat`) can be edited by the teacher (`ai_prompts.json`); the JSON output format stays in code.
* Pictures in slides are read by `SourceMixin._vision_chat`, which tries the configured model and then the provider's vision models.

## What is where (generated: `python scripts/make_dev_docs.py`)
Feature files (each is a mixin of `Service`):

<!-- AUTO:features -->
| Mixin | File | Lines |
|---|---|---|
| `AdminPanelMixin` | `app/server/admin_panel_service.py` | 351 |
| `GradeSettingsMixin` | `app/server/grade_settings_service.py` | 213 |
| `TeacherAccountsMixin` | `app/server/teacher_accounts_service.py` | 123 |
| `ClassTimetableMixin` | `app/server/class_timetable_service.py` | 402 |
| `CoverMixin` | `app/server/cover_service.py` | 221 |
| `LeaveMixin` | `app/server/leave_service.py` | 106 |
| `ApplyMixin` | `app/server/apply_service.py` | 63 |
| `SchoolSyncMixin` | `app/server/school_sync_service.py` | 158 |
| `LessonChangesMixin` | `app/server/lesson_changes_service.py` | 93 |
| `AnnouncementsMixin` | `app/server/announcements_service.py` | 214 |
| `PublicationsMixin` | `app/server/publications_service.py` | 148 |
| `CodesMixin` | `app/server/codes_service.py` | 201 |
| `BellMixin` | `app/server/bell_service.py` | 104 |
| `SoundsMixin` | `app/server/sounds_service.py` | 99 |
| `BankMixin` | `app/server/bank_service.py` | 228 |
| `HealthMixin` | `app/server/health_service.py` | 61 |
| `SeatingMixin` | `app/server/seating_service.py` | 56 |
| `BehaviorMixin` | `app/server/behavior_service.py` | 89 |
| `UpdateMixin` | `app/server/update_service.py` | 230 |
| `InsightsMixin` | `app/server/grades_service.py` | 279 |
| `GradesMixin` | `app/server/grades_service.py` | 279 |
| `ResultsMixin` | `app/server/results_service.py` | 205 |
| `ResultsAdminMixin` | `app/server/results_admin_service.py` | 157 |
| `LinksMixin` | `app/server/links_service.py` | 81 |
| `ToolsMixin` | `app/server/tools_service.py` | 65 |
| `SchemeMixin` | `app/server/scheme_service.py` | 153 |
| `LibraryMixin` | `app/server/library_service.py` | 590 |
| `ParentWeekMixin` | `app/server/parent_week_service.py` | 83 |
| `CoverageMixin` | `app/server/coverage_service.py` | 193 |
| `CloudMixin` | `app/server/cloud_service.py` | 409 |
| `MessagesMixin` | `app/server/messages_service.py` | 226 |
| `YearEndMixin` | `app/server/yearend_service.py` | 132 |
| `SchoolClassesMixin` | `app/server/school_classes_service.py` | 93 |
| `SchoolStudentsMixin` | `app/server/school_students_service.py` | 75 |
| `DocsMixin` | `app/server/docs_service.py` | 419 |
| `AiMixin` | `app/server/ai_service.py` | 439 |
| `AiChatMixin` | `app/server/ai_chat_service.py` | 101 |
| `ChatsMixin` | `app/server/chats_service.py` | 62 |
| `AlarmsMixin` | `app/server/alarms_service.py` | 88 |
| `ChangesMixin` | `app/server/changes_service.py` | 39 |
| `LogMixin` | `app/server/log_service.py` | 99 |
| `SlidesMixin` | `app/server/slides_service.py` | 373 |
| `RevisionMixin` | `app/server/revision_service.py` | 104 |
| `MapMixin` | `app/server/map_service.py` | 136 |
| `SourceMixin` | `app/server/source_service.py` | 531 |
| `WeekMixin` | `app/server/week_service.py` | 62 |
| `WeeklyMixin` | `app/server/weekly_service.py` | 142 |
<!-- /AUTO:features -->

Pages:

<!-- AUTO:pages -->
Menu pages: `today`, `timetable`, `calendar`, `tasks`, `scheme`, `docs`, `library`, `chat`, `classes`, `messages`, `announcements`, `admin`, `classtt`, `cover`, `applications`, `map`, `department`, `followup`, `settings`, `help`.

Tabs inside a menu page: `reminders` (tab of `tasks`), `tools` (tab of `docs`), `bank` (tab of `library`), `log` (tab of `classes`), `progress` (tab of `classes`), `grades` (tab of `classes`), `resultsadmin` (tab of `classes`), `results` (tab of `classes`), `behavior` (tab of `classes`), `seating` (tab of `classes`), `insights` (tab of `classes`).
<!-- /AUTO:pages -->

Files in the teacher's data folder: <!-- AUTO:datafiles -->
`ai_prompts.json`, `behavior.json`, `bell_schedule.json`, `calendar.json`, `chats.json`, `cloud.json`, `cloud_students.json`, `config.json`, `data_version.json`, `exam_basket.json`, `grade_parts.json`, `grades.json`, `lesson_changes_pending.json`, `lesson_log.json`, `library.json`, `map.json`, `parent_week.json`, `plans.json`, `question_bank.json`, `reminders.json`, `results.json`, `schedule.json`, `school_changes_seen.json`, `school_covers.json`, `school_numbers.json`, `seating.json`, `sources.json`, `structure.json`, `tasks.json`, `weekly.json`, `yearend.json` (plus `data_version.json`, written by the store).
<!-- /AUTO:datafiles -->

## Keeping the code healthy
Run all of this before every delivery (GitHub "Check" runs the same):
```
ruff check app scripts tests          # unused or missing names, errors hidden by "raise", "any error" in tests
python -m unittest discover -s tests  # includes tests/test_hygiene.py (layers, import circles, dead functions, JS parses, dead CSS)
bash scripts/check_i18n.sh            # every text exists in English and Arabic
python scripts/css_dedupe.py --fix    # removes CSS declarations that a later identical rule always overrides
python scripts/make_dev_docs.py       # refreshes the generated parts of this file
python scripts/stress.py              # a school year of data, many requests at once
python scripts/e2e.py                 # the whole app in a browser
python scripts/ui_snapshot.py a.json  # before/after a big change: proves nothing moved on screen (then: --compare a.json b.json)
```
Rules the tests enforce: `app/core` never imports `app/server` or the launcher; no two modules import each other at the top of the file (an import inside a function is the way out of a circle); every function in `app/` is called somewhere (names called from outside Python go in `ALLOWED` in `tests/test_hygiene.py`); every JavaScript file parses; no CSS rule is written twice for the same property.

Habits that keep it simple: one feature = one `*_service.py` + one page + its keys in both languages + a test; a new data file goes through `Store.read_json/write_json`; when the shape of a data file changes, raise `DATA_VERSION` in `core/store.py` and add the step to `MIGRATIONS`; when you replace something, delete the old one in the same change.

## Adding things
* **A page:** `js/pages/x.js` with `export async function renderX(root)`, an entry in `PAGES` in `js/main.js`, keys in `i18n_en.js` and `i18n_ar.js` (both languages), a row in `routes.py` (with who may use it), a Service method, a test.
* **A provider:** one entry in `ai_providers.json`.
* **A language:** add a dictionary file `js/i18n_xx.js` (same keys as `i18n_en.js`), allow its code in `loadLang`, and set `dir` in `setLang`.
* **Version:** `app/core/paths.py`, `installer/dlis.iss` and a new entry in `resources/whats_new.json` (`{"1.0.1": {"ar": [...], "en": [...]}}`, the "What is new" window teachers see once after updating). `python scripts/check_release.py v1.0.1` says what is still missing; tests enforce the same.

## Changing how the data is stored
Raise `DATA_VERSION` in `core/store.py` and add `MIGRATIONS[old] = step`. BEFORE you change the shape, run `python scripts/make_golden_fixture.py` so the old shape is frozen in `tests/fixtures/data_vN`; the tests then upgrade that folder, check the copy made before the upgrade, and fail if a field the old data had is no longer known. Restore of a backup lives in `core/restore.py` (and "App health" in Settings).

## Building for a school
Edit `resources/school_server.json` (and `portal/config.js`) for the school, then `python scripts/school_check.py`. It refuses a secret Supabase key (service_role / sb_secret_) anywhere that ships, a url/key mismatch, and bad addresses. The Build and Release workflows run it first, so a wrong file never becomes an installer.

## Making a release (one click)
1. Change the three things above, upload to GitHub, wait for the green Check.
2. GitHub, "Releases", "Draft a new release", new tag `v1.0.1` (same number), write a few plain lines in the description, "Publish release".
3. The **Release** workflow checks the numbers (`scripts/check_release.py`), builds Windows and Mac (`build.yml`, called as a reusable workflow), attaches both installers to the release, writes `portal/latest.json` (`scripts/write_latest.py`) and starts the Pages deploy, so every installed app shows "a newer version is ready" within a day.
4. If the robot cannot push (a protected main branch), allow "GitHub Actions" to bypass it, or edit `portal/latest.json` by hand.

Other robots: **Dependabot** (`.github/dependabot.yml`) opens a weekly pull request for newer libraries and workflow tools; **Security check** (`security.yml`, every Monday) runs `pip-audit` on `requirements.txt`; **Check** also runs `actionlint` so a mistake in a workflow file is caught before it is ever used.

## Rules we keep
* Simple for teachers who are not technical; Arabic (right to left) and English; 12-hour times.
* Student names are never sent to an AI service.
* Fixed DLIS Word templates; the app only fills them.

## Known limits of the school notices
The notice «the administration changed X» (`school_changes`, `school_notice.js`) and the hold on `cloud_sync_classes` are best-effort. Two cases get NO notice and NO hold, on purpose, and nothing is shown to the teacher:
* The school server is down, or `schema.sql` has not been run there (no `school_changes` table): `school_changes()` answers "no notice" instead of an error, so the old local classes can still be pushed. A down server refuses the push anyway; a server without the table does not, but the server still refuses any class the school's class timetable does not give that teacher by name.
* The mode is not "online" (the teacher works alone, not connected to a school): no notice is asked for, because such a teacher edits his own timetable and nothing comes from a school.
A computer that never looked before (no saved mark) is offered the school's data once. The server stays the authority: a push can only link a teacher to a class the school's class timetable names under his name.

## Classes and students of a connected teacher
A teacher connected to a school (`school_managed()`) cannot add classes, delete one, rename one, change its subject, change the grade settings or type students: `build_structure`, `put_structure` and `put_students` all call `need_free_hand()`, and the Classes page draws only the (read-only) student list. The way in is `school_classes_pull` (`POST /api/structure/from-school`, button «Get my classes and students from the school», also in the setup wizard): the classes come from the class timetable by his name (`timetable_from_school`), the lists from the RPC `school_class_lists` (non-archived students; a teacher gets only classes of his timetable or linked to him). Without `apply` it only previews (adds / removes per class); a class the school has no students for is left as it is here. Needs `schema.sql` run on the server (the RPC).

## The teacher's name and the week follow-up columns
**Name.** A teacher connected to a school has the name of his school account (`profiles.full_name`, written by the administration; it is also what `my_timetable_classes` matches on). `_sync_identity` copies it into the settings at sign-in and once per run, clears the Mr/Ms title and records `cfg["identity"]`; `identity_locked()` is then true and `put_settings` ignores `teacher_name` and `title` (the Settings page and the wizard show the name read-only). The subject stays the teacher's own.

**Follow-up columns.** The columns of the weekly checklist are data, not code. Connected teacher: the administration's list from the server table `followup_columns` (read live, last good copy kept in `weekly.json` as `school_columns`, standard eight if never seen); he cannot change it (`set_weekly_columns` needs the free hand). Teacher alone: his own list in `weekly.json` (`columns`), edited from the Week follow-up panel. The administration edits the school's list on the Follow-up page (`followup_columns_save`: the list given becomes THE list). Marks are matched on the stable `key`. Auto-ticking from files only exists for the keys `lesson_plan_made`, `quiz_made`, `presentation_made`. A connected teacher's app pushes his week to `teacher_status` a few seconds after each change (and once a day at start); the administration sees every teacher's ticks per column. Needs `schema.sql` run (new table).

## Known limits of the published results
A published result is stamped `released_class` with the class the child sits in WHEN the administration publishes that class. A child who moved class and whose old class is published after the move gets nothing stamped until the class he sits in now is published.

## How a batch is checked
`DLIS_REQUIRE_DB=1` makes the server-rule tests (`tests/test_rls.py`) fail instead of skip when PostgreSQL is missing; CI sets it on Linux. A plain local run on a machine without PostgreSQL skips them, so a green local run alone proves nothing about the security rules. Test-only libraries are in `requirements-test.txt`.

## HTTP routes
The server listens on 127.0.0.1 only and every request carries the secret token (`X-DLIS-Token`, set when the page is served). The table of addresses is `app/server/routes.py`; every row says who may use it: `local` (this computer's own data), `school` (needs the school server, a signed-in account) or `admin` (administration only: the service refuses everybody else, and `tests/test_routes.py` checks it by calling every address as a teacher). A row without that word fails the test. Errors come back with the status of the `AppError` (see `core/errors.py`); the front end shows a translated message when `err_<code>` exists.

<!-- AUTO:routes -->
| Method | Route | Who | Service method |
|---|---|---|---|
| GET | `/api/ping` | local |  |
| GET | `/api/bootstrap` | local | `bootstrap` |
| PUT | `/api/prefs` | local | `set_language` |
| POST | `/api/data-folder` | local | `set_data_folder` |
| GET | `/api/reminders/sounds` | local | `sounds_list` |
| POST | `/api/reminders/sounds` | local | `sound_add` |
| POST | `/api/reminders/sounds/remove` | local | `sound_remove` |
| GET | `/api/reminders/sound-data` | local | `sound_data` |
| GET | `/api/reminders` | local | `get_reminders` |
| GET | `/api/sources` | local | `list_sources` |
| GET | `/api/sources/pick` | local | `list_pickable_sources` |
| POST | `/api/sources/use` | local | `use_source` |
| POST | `/api/sources/import` | local | `import_source` |
| POST | `/api/sources/url` | local | `import_url` |
| GET | `/api/sources/([0-9a-f]{10})` | local | `get_source` |
| POST | `/api/sources/([0-9a-f]{10})/read` | local | `read_source` |
| POST | `/api/sources/([0-9a-f]{10})/digest` | local | `digest_source` |
| POST | `/api/sources/([0-9a-f]{10})/delete` | local | `delete_source` |
| GET | `/api/weekly` | local | `get_weekly` |
| PUT | `/api/weekly` | local | `set_weekly` |
| PUT | `/api/weekly/columns` | local | `set_weekly_columns` |
| GET | `/api/followup/columns` | admin | `followup_columns_get` |
| PUT | `/api/followup/columns` | admin | `followup_columns_save` |
| POST | `/api/usage` | local | `record_usage` |
| POST | `/api/feedback` | local | `add_feedback` |
| POST | `/api/feedback/export` | local | `export_feedback` |
| GET | `/api/parent-week` | local | `get_parent_week` |
| PUT | `/api/parent-week` | local | `save_parent_week` |
| POST | `/api/parent-week/publish` | school | `save_parent_week` |
| POST | `/api/parent-week/unpublish` | school | `save_parent_week` |
| GET | `/api/docs/revision-cover` | local | `revision_cover_suggest` |
| POST | `/api/docs/revision-cover` | local | `make_revision_cover` |
| GET | `/api/tomorrow` | local | `tomorrow_prep` |
| GET | `/api/insights` | local | `insights_get` |
| GET | `/api/grades` | local | `grades_get` |
| PUT | `/api/grades` | local | `grades_put` |
| POST | `/api/grades/import` | local | `grades_import` |
| POST | `/api/grades/upload` | school | `grades_upload` |
| GET | `/api/grades/parts` | local | `_parts` |
| PUT | `/api/grades/parts` | local | `grade_parts_put` |
| GET | `/api/results` | local | `results_get` |
| PUT | `/api/results` | local | `results_put` |
| POST | `/api/results/upload` | school | `results_upload` |
| POST | `/api/results/remove` | school | `results_remove` |
| GET | `/api/links` | admin | `links_get` |
| POST | `/api/links/add` | admin | `link_add` |
| POST | `/api/links/remove` | admin | `link_remove` |
| GET | `/api/results/admin/classes` | admin | `results_admin_classes` |
| GET | `/api/results/admin` | admin | `results_admin_overview` |
| POST | `/api/results/release` | admin | `results_release` |
| PUT | `/api/results/scale` | admin | `results_scale_put` |
| POST | `/api/results/certificates` | admin | `results_certificates` |
| GET | `/api/week-prep` | local | `week_prep_status` |
| GET | `/api/tools` | local | `tools_catalog` |
| POST | `/api/tools/run` | local | `tools_run` |
| POST | `/api/tools/word` | local | `tools_word` |
| GET | `/api/scheme` | local | `scheme_get` |
| PUT | `/api/scheme` | local | `scheme_put` |
| GET | `/api/library` | local | `library_list` |
| POST | `/api/library/share` | school | `library_share` |
| POST | `/api/library/visible` | school | `library_visible` |
| POST | `/api/library/upload` | local | `library_upload` |
| POST | `/api/library/message` | local | `library_message_add` |
| POST | `/api/library/message/set` | school | `library_message_set` |
| POST | `/api/library/message/delete` | school | `library_message_delete` |
| POST | `/api/library/link` | local | `library_link_add` |
| POST | `/api/library/link/delete` | school | `library_link_delete` |
| POST | `/api/library/place` | school | `library_place` |
| POST | `/api/library/place/add` | local | `library_place_add` |
| POST | `/api/library/place/delete` | school | `library_place_delete` |
| POST | `/api/library/source` | local | `library_source` |
| POST | `/api/library/public` | school | `library_set_public` |
| POST | `/api/library/unshare` | school | `library_unshare` |
| GET | `/api/coverage` | local | `coverage` |
| POST | `/api/inspection-pack` | local | `inspection_pack` |
| POST | `/api/status/push` | school | `push_status` |
| GET | `/api/status/staff` | admin | `staff_status` |
| GET | `/api/department` | school | `department_status` |
| GET | `/api/cloud` | local | `get_cloud` |
| PUT | `/api/cloud` | local | `put_cloud` |
| POST | `/api/cloud/code` | admin | `cloud_code_make` |
| POST | `/api/cloud/classes` | school | `cloud_sync_classes` |
| POST | `/api/cloud/join` | local | `cloud_join` |
| POST | `/api/cloud/forget` | local | `cloud_forget_school` |
| POST | `/api/cloud/login` | local | `cloud_login` |
| POST | `/api/cloud/logout` | local | `cloud_logout` |
| GET | `/api/announcements` | school | `list_announcements` |
| POST | `/api/announcements` | admin | `post_announcement` |
| POST | `/api/announcements/([0-9a-f-]{36})/update` | admin | `update_announcement` |
| POST | `/api/announcements/([0-9a-f-]{36})/delete` | admin | `delete_announcement` |
| GET | `/api/messages` | school | `msg_threads` |
| GET | `/api/messages/unread` | school | `msg_unread` |
| GET | `/api/messages/notices` | school | `msg_notices` |
| POST | `/api/messages/refresh` | school | `msg_threads` |
| GET | `/api/messages/students` | school | `msg_students` |
| GET | `/api/messages/reports` | admin | `msg_reports` |
| POST | `/api/messages/start` | school | `msg_start` |
| POST | `/api/messages/send` | school | `msg_send` |
| POST | `/api/messages/read` | school | `msg_read` |
| GET | `/api/messages/([0-9a-f-]{36})` | school | `msg_thread` |
| POST | `/api/messages/([0-9a-f-]{36})/hide` | admin | `msg_hide` |
| POST | `/api/reports/([0-9a-f-]{36})/done` | admin | `msg_report_done` |
| GET | `/api/publications` | school | `list_publications` |
| POST | `/api/publications` | school | `add_publication` |
| POST | `/api/publications/([0-9a-f-]{36})` | school | `set_publication` |
| POST | `/api/publications/([0-9a-f-]{36})/delete` | school | `delete_publication` |
| GET | `/api/codes` | school | `codes_status` |
| POST | `/api/codes/prepare` | admin | `prepare_codes` |
| POST | `/api/codes/reissue` | admin | `reissue_parent_code` |
| POST | `/api/cloud/backup` | admin | `cloud_backup` |
| POST | `/api/cloud/backup/check` | local | `cloud_backup_check` |
| POST | `/api/cloud/test` | local | `cloud_test` |
| POST | `/api/cloud/check` | local | `cloud_check` |
| GET | `/api/map` | local | `get_map` |
| PUT | `/api/map` | local | `put_map` |
| PUT | `/api/reminders` | local | `put_reminders` |
| GET | `/api/background` | local | `get_background` |
| PUT | `/api/background` | local | `put_background` |
| GET | `/api/alarms` | local | `list_alarms` |
| POST | `/api/alarms` | local | `add_alarm` |
| POST | `/api/alarms/clear-done` | local | `clear_done_alarms` |
| POST | `/api/alarms/([a-z0-9_-]+)/update` | local | `update_alarm` |
| POST | `/api/alarms/([a-z0-9_-]+)/delete` | local | `delete_alarm` |
| GET | `/api/school-calendar` | local | `school_calendar` |
| POST | `/api/school-calendar/publish` | admin | `calendar_publish` |
| POST | `/api/school-calendar/pull` | school | `calendar_from_school` |
| GET | `/api/school-changes` | school | `school_changes` |
| POST | `/api/school-changes/seen` | school | `school_changes_seen` |
| POST | `/api/school-changes/apply` | school | `school_changes_apply` |
| POST | `/api/fs/native` | local | `pick_folder_native` |
| GET | `/api/fs/list` | local | `fs_list` |
| POST | `/api/fs/mkdir` | local | `fs_mkdir` |
| GET | `/api/settings` | local | `get_settings` |
| PUT | `/api/settings` | local | `put_settings` |
| POST | `/api/setup/finish` | local | `finish_setup` |
| GET | `/api/structure` | local | `get_structure` |
| PUT | `/api/structure` | local | `put_structure` |
| POST | `/api/structure/build` | local | `build_structure` |
| POST | `/api/structure/from-school` | school | `school_classes_pull` |
| GET | `/api/rooms/([a-z0-9_-]+)/students` | local | `get_students` |
| PUT | `/api/rooms/([a-z0-9_-]+)/students` | local | `put_students` |
| GET | `/api/yearend` | local | `yearend_preview` |
| POST | `/api/yearend` | local | `yearend_run` |
| POST | `/api/yearend/server` | admin | `yearend_server_run` |
| GET | `/api/admin/people` | admin | `admin_people` |
| POST | `/api/admin/people/disable` | admin | `admin_person_disable` |
| POST | `/api/admin/people/reset-password` | admin | `admin_person_reset_password` |
| GET | `/api/admin/grade-setup` | admin | `admin_grade_setup` |
| POST | `/api/admin/grade-setup` | admin | `admin_grade_setup_save` |
| GET | `/api/admin/unseen` | admin | `admin_unseen` |
| POST | `/api/admin/seen` | admin | `admin_seen` |
| POST | `/api/admin/people` | admin | `admin_person_save` |
| GET | `/api/admin/classes` | admin | `admin_classes` |
| POST | `/api/admin/classes` | admin | `admin_class_save` |
| POST | `/api/admin/classes/add` | admin | `admin_class_add` |
| GET | `/api/admin/subjects` | admin | `admin_subjects` |
| POST | `/api/admin/subjects` | admin | `admin_subject_save` |
| GET | `/api/admin/audit` | admin | `admin_audit` |
| GET | `/api/admin/grade-settings` | admin | `admin_grade_settings` |
| POST | `/api/admin/grade-settings` | admin | `admin_grade_setting_save` |
| GET | `/api/teacher-accounts` | admin | `teacher_accounts_overview` |
| POST | `/api/teacher-accounts` | admin | `teacher_accounts_create` |
| GET | `/api/cover` | admin | `cover_overview` |
| POST | `/api/cover` | admin | `cover_save` |
| GET | `/api/cover/timetable` | admin | `cover_timetable` |
| GET | `/api/leave/mine` | school | `leave_mine` |
| POST | `/api/leave` | school | `leave_ask` |
| POST | `/api/leave/cancel` | school | `leave_cancel` |
| GET | `/api/leave/all` | admin | `leave_overview` |
| GET | `/api/leave/pending` | admin | `leave_pending` |
| POST | `/api/leave/decide` | admin | `leave_decide` |
| GET | `/api/apply/all` | admin | `apply_overview` |
| GET | `/api/apply/pending` | admin | `apply_pending` |
| POST | `/api/apply/mark` | admin | `apply_mark` |
| POST | `/api/apply/delete` | admin | `apply_delete` |
| GET | `/api/class-timetables` | admin | `class_timetables_overview` |
| GET | `/api/class-timetables/generator` | admin | `class_timetables_generator_info` |
| POST | `/api/class-timetables/generate` | admin | `class_timetables_generate` |
| POST | `/api/class-timetables/import` | admin | `class_timetables_import` |
| POST | `/api/class-timetables/fix-times` | admin | `class_timetables_fix_times` |
| GET | `/api/class-timetables/([a-z0-9_-]{1,64})` | admin | `class_timetable_get` |
| PUT | `/api/class-timetables/([a-z0-9_-]{1,64})` | admin | `class_timetable_save` |
| POST | `/api/students/import-all/preview` | local | `students_all_preview` |
| POST | `/api/students/import-all` | local | `students_all_import` |
| POST | `/api/students/export` | local | `export_students` |
| GET | `/api/students/all` | local | `all_students` |
| POST | `/api/students/parse` | local | `parse_students` |
| GET | `/api/timetable` | local | `get_timetable` |
| GET | `/api/timetable/from-school` | school | `timetable_from_school` |
| POST | `/api/timetable/from-school-preview` | school | `timetable_from_school` |
| POST | `/api/timetable/from-school` | school | `timetable_from_school` |
| PUT | `/api/timetable` | local | `put_timetable` |
| GET | `/api/bell` | local | `get_bell` |
| PUT | `/api/bell` | local | `put_bell` |
| POST | `/api/bell/reset` | local | `reset_bell` |
| GET | `/api/calendar` | local | `get_calendar` |
| PUT | `/api/calendar` | local | `put_calendar` |
| POST | `/api/today/change` | local | `change_today` |
| GET | `/api/log/last` | local | `log_last` |
| GET | `/api/log` | local | `log_list` |
| POST | `/api/log` | local | `log_save` |
| POST | `/api/log/([a-z0-9_-]+)/delete` | local | `log_delete` |
| GET | `/api/overview` | local | `overview` |
| GET | `/api/today` | local | `today` |
| POST | `/api/import/legacy` | local | `import_old` |
| POST | `/api/backup` | local | `backup` |
| GET | `/api/docs/context` | local | `docs_context` |
| POST | `/api/docs/lesson-plan` | local | `make_lesson_plan` |
| POST | `/api/docs/trimester-plan` | local | `make_trimester_plan` |
| POST | `/api/docs/quiz` | local | `make_quiz` |
| POST | `/api/docs/quiz-export` | local | `export_quiz` |
| POST | `/api/docs/revision` | local | `make_revision` |
| POST | `/api/docs/cover-sheet` | local | `make_cover_sheet` |
| POST | `/api/docs/certificates` | local | `make_certificates` |
| POST | `/api/docs/grading-sheet` | local | `make_grading_sheet` |
| POST | `/api/open` | local | `open_file` |
| GET | `/api/ai` | local | `ai_state` |
| POST | `/api/ai/save` | local | `ai_save` |
| POST | `/api/ai/off` | local | `ai_off` |
| POST | `/api/ai/test` | local | `ai_test` |
| POST | `/api/ai/models` | local | `ai_models` |
| GET | `/api/ai/prompts` | local | `ai_prompts_get` |
| PUT | `/api/ai/prompts` | local | `ai_prompts_put` |
| POST | `/api/ai/chat` | local | `ai_chat` |
| GET | `/api/chats` | local | `chats_list` |
| POST | `/api/chats` | local | `chat_save` |
| GET | `/api/chats/([a-z0-9]+)` | local | `chat_get` |
| PUT | `/api/chats/([a-z0-9]+)` | local | `chat_save` |
| POST | `/api/chats/([a-z0-9]+)/delete` | local | `chat_delete` |
| GET | `/api/slides/topics` | local | `slide_topics` |
| POST | `/api/slides/notebooklm` | local | `notebooklm_prompt` |
| GET | `/api/slides/image-config` | local | `image_state` |
| PUT | `/api/slides/image-config` | local | `image_save` |
| POST | `/api/slides/image-test` | local | `image_test` |
| POST | `/api/slides/image` | local | `slide_image` |
| POST | `/api/slides/plan` | local | `slide_plan` |
| POST | `/api/slides/build` | local | `slide_build` |
| POST | `/api/slides/source` | local | `notebooklm_source` |
| POST | `/api/ai/lesson` | local | `ai_generate_lesson` |
| POST | `/api/ai/quiz` | local | `ai_generate_quiz` |
| POST | `/api/ai/revision` | local | `ai_generate_revision` |
| POST | `/api/ai/trimester` | local | `ai_generate_trimester` |
| GET | `/api/behavior` | local | `behavior_list` |
| POST | `/api/behavior` | local | `behavior_save` |
| POST | `/api/behavior/([a-z0-9_-]+)/done` | local | `behavior_done` |
| POST | `/api/behavior/([a-z0-9_-]+)/delete` | local | `behavior_delete` |
| GET | `/api/seating` | local | `seating_get` |
| PUT | `/api/seating` | local | `seating_save` |
| GET | `/api/update` | local | `check_update` |
| POST | `/api/update/dismiss` | local | `dismiss_update` |
| POST | `/api/update/install` | local | `update_install` |
| GET | `/api/update/progress` | local | `update_progress` |
| POST | `/api/update/launch` | local | `update_launch` |
| GET | `/api/bank` | local | `bank_list` |
| POST | `/api/bank` | local | `bank_add` |
| POST | `/api/bank/pick` | local | `bank_pick` |
| GET | `/api/bank/topics` | local | `bank_topics` |
| GET | `/api/bank/basket` | local | `bank_basket` |
| PUT | `/api/bank/basket` | local | `bank_basket_set` |
| POST | `/api/bank/exam` | local | `bank_exam` |
| PUT | `/api/bank/([a-z0-9]+)` | local | `bank_update` |
| POST | `/api/bank/([a-z0-9]+)/delete` | local | `bank_delete` |
| GET | `/api/health` | local | `health` |
| POST | `/api/health/restore` | local | `backup_restore` |
| GET | `/api/whats-new` | local | `whats_new` |
| POST | `/api/whats-new/seen` | local | `mark_whats_new_seen` |
| POST | `/api/update/setting` | local | `set_update_check` |
| POST | `/api/open-url` | local | `open_url` |
| GET | `/api/tasks` | local | `list_tasks` |
| POST | `/api/tasks` | local | `add_task` |
| POST | `/api/tasks/([a-z0-9_:-]+)/update` | local | `update_task` |
| POST | `/api/tasks/([a-z0-9_:-]+)/delete` | local | `delete_task` |
| POST | `/api/tasks/dismiss` | local | `dismiss_task` |
<!-- /AUTO:routes -->

## Next
Phase 12: a server or Drive link; then the Android app (everything the desktop app has; online storage on a free service such as Firebase or Supabase).
