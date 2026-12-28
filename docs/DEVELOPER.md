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
| `app/core` | No web code. `paths` (folders, prefs, log), `store` (reads/writes the data folder, backups), `documents` (fills the Word templates, grade table), `pptx_builder`, `ai_client` (OpenAI-compatible and Anthropic adapters, urllib only), `image_client`, `models` (pydantic), `academic` (calendar, weeks), `timetable`, `translit`. |
| `app/server` | `Service` is built from one mixin per feature (list below). `http.py` is a small router: a list of `(method, regex, handler)`. |
| `app/web` | Vanilla ES modules. `js/pages/*` one file per page, `js/components/*` shared pieces, `js/i18n.js` (lookup) with the words in `js/i18n_en.js` and `js/i18n_ar.js` (only the language in use is loaded), `js/help_content.json` (the in-app guide), `css/style.css`. |
| `app/launcher.py` | The window, tray icon, single instance, title bar controls (`WindowControls`), native reminder sound. |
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
| `AdminPanelMixin` | `app/server/admin_panel_service.py` | 320 |
| `GradeSettingsMixin` | `app/server/grade_settings_service.py` | 210 |
| `TeacherAccountsMixin` | `app/server/teacher_accounts_service.py` | 123 |
| `ClassTimetableMixin` | `app/server/class_timetable_service.py` | 360 |
| `CoverMixin` | `app/server/cover_service.py` | 221 |
| `SchoolSyncMixin` | `app/server/school_sync_service.py` | 158 |
| `LessonChangesMixin` | `app/server/lesson_changes_service.py` | 93 |
| `AnnouncementsMixin` | `app/server/announcements_service.py` | 214 |
| `PublicationsMixin` | `app/server/publications_service.py` | 148 |
| `CodesMixin` | `app/server/codes_service.py` | 201 |
| `BellMixin` | `app/server/bell_service.py` | 104 |
| `SoundsMixin` | `app/server/sounds_service.py` | 99 |
| `BankMixin` | `app/server/bank_service.py` | 227 |
| `HealthMixin` | `app/server/health_service.py` | 61 |
| `SeatingMixin` | `app/server/seating_service.py` | 56 |
| `BehaviorMixin` | `app/server/behavior_service.py` | 89 |
| `UpdateMixin` | `app/server/update_service.py` | 230 |
| `InsightsMixin` | `app/server/grades_service.py` | 368 |
| `GradesMixin` | `app/server/grades_service.py` | 368 |
| `ResultsMixin` | `app/server/results_service.py` | 217 |
| `ResultsAdminMixin` | `app/server/results_admin_service.py` | 156 |
| `LinksMixin` | `app/server/links_service.py` | 81 |
| `ToolsMixin` | `app/server/tools_service.py` | 65 |
| `SchemeMixin` | `app/server/scheme_service.py` | 152 |
| `LibraryMixin` | `app/server/library_service.py` | 589 |
| `ParentWeekMixin` | `app/server/parent_week_service.py` | 83 |
| `CoverageMixin` | `app/server/coverage_service.py` | 140 |
| `CloudMixin` | `app/server/cloud_service.py` | 408 |
| `MessagesMixin` | `app/server/messages_service.py` | 225 |
| `YearEndMixin` | `app/server/yearend_service.py` | 195 |
| `SchoolClassesMixin` | `app/server/school_classes_service.py` | 93 |
| `SchoolStudentsMixin` | `app/server/school_students_service.py` | 75 |
| `DocsMixin` | `app/server/docs_service.py` | 418 |
| `AiMixin` | `app/server/ai_service.py` | 434 |
| `AiChatMixin` | `app/server/ai_chat_service.py` | 101 |
| `ChatsMixin` | `app/server/chats_service.py` | 62 |
| `AlarmsMixin` | `app/server/alarms_service.py` | 88 |
| `ChangesMixin` | `app/server/changes_service.py` | 114 |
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
Menu pages: `today`, `timetable`, `calendar`, `tasks`, `scheme`, `docs`, `library`, `chat`, `classes`, `messages`, `announcements`, `admin`, `classtt`, `cover`, `map`, `followup`, `settings`, `help`.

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
* **A page:** `js/pages/x.js` with `export async function renderX(root)`, an entry in `PAGES` in `js/main.js`, keys in `i18n_en.js` and `i18n_ar.js` (both languages), a route in `http.py`, a Service method, a test.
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
The server listens on 127.0.0.1 only and every request carries the secret token (`X-DLIS-Token`, set when the page is served). Errors come back with the status of the `AppError` (see `core/errors.py`); the front end shows a translated message when `err_<code>` exists.

<!-- AUTO:routes -->
| Method | Route | Service method |
|---|---|---|
| GET | `/api/ping` |  |
| GET | `/api/bootstrap` | `bootstrap` |
| PUT | `/api/prefs` | `set_language` |
| POST | `/api/data-folder` | `set_data_folder` |
| GET | `/api/reminders/sounds` | `sounds_list` |
| POST | `/api/reminders/sounds` | `sound_add` |
| POST | `/api/reminders/sounds/remove` | `sound_remove` |
| GET | `/api/reminders/sound-data` | `sound_data` |
| GET | `/api/reminders` | `get_reminders` |
| GET | `/api/sources` | `list_sources` |
| GET | `/api/sources/pick` | `list_pickable_sources` |
| POST | `/api/sources/use` | `use_source` |
| POST | `/api/sources/import` | `import_source` |
| POST | `/api/sources/url` | `import_url` |
| GET | `/api/sources/([0-9a-f]{10})` | `get_source` |
| POST | `/api/sources/([0-9a-f]{10})/read` | `read_source` |
| POST | `/api/sources/([0-9a-f]{10})/digest` | `digest_source` |
| POST | `/api/sources/([0-9a-f]{10})/delete` | `delete_source` |
| GET | `/api/weekly` | `get_weekly` |
| PUT | `/api/weekly` | `set_weekly` |
| PUT | `/api/weekly/columns` | `set_weekly_columns` |
| GET | `/api/followup/columns` | `followup_columns_get` |
| PUT | `/api/followup/columns` | `followup_columns_save` |
| POST | `/api/usage` | `record_usage` |
| POST | `/api/feedback` | `add_feedback` |
| POST | `/api/feedback/export` | `export_feedback` |
| GET | `/api/parent-week` | `get_parent_week` |
| PUT | `/api/parent-week` | `save_parent_week` |
| POST | `/api/parent-week/publish` | `save_parent_week` |
| POST | `/api/parent-week/unpublish` | `save_parent_week` |
| GET | `/api/docs/revision-cover` | `revision_cover_suggest` |
| POST | `/api/docs/revision-cover` | `make_revision_cover` |
| GET | `/api/tomorrow` | `tomorrow_prep` |
| GET | `/api/insights` | `insights_get` |
| GET | `/api/grades` | `grades_get` |
| PUT | `/api/grades` | `grades_put` |
| POST | `/api/grades/import` | `grades_import` |
| POST | `/api/grades/upload` | `grades_upload` |
| GET | `/api/grades/parts` | `_parts` |
| PUT | `/api/grades/parts` | `grade_parts_put` |
| GET | `/api/results` | `results_get` |
| PUT | `/api/results` | `results_put` |
| POST | `/api/results/upload` | `results_upload` |
| POST | `/api/results/remove` | `results_remove` |
| GET | `/api/links` | `links_get` |
| POST | `/api/links/add` | `link_add` |
| POST | `/api/links/remove` | `link_remove` |
| GET | `/api/results/admin/classes` | `results_admin_classes` |
| GET | `/api/results/admin` | `results_admin_overview` |
| POST | `/api/results/release` | `results_release` |
| PUT | `/api/results/scale` | `results_scale_put` |
| POST | `/api/results/certificates` | `results_certificates` |
| GET | `/api/week-prep` | `week_prep_status` |
| GET | `/api/tools` | `tools_catalog` |
| POST | `/api/tools/run` | `tools_run` |
| POST | `/api/tools/word` | `tools_word` |
| GET | `/api/scheme` | `scheme_get` |
| PUT | `/api/scheme` | `scheme_put` |
| GET | `/api/library` | `library_list` |
| POST | `/api/library/share` | `library_share` |
| POST | `/api/library/visible` | `library_visible` |
| POST | `/api/library/upload` | `library_upload` |
| POST | `/api/library/message` | `library_message_add` |
| POST | `/api/library/message/set` | `library_message_set` |
| POST | `/api/library/message/delete` | `library_message_delete` |
| POST | `/api/library/link` | `library_link_add` |
| POST | `/api/library/link/delete` | `library_link_delete` |
| POST | `/api/library/place` | `library_place` |
| POST | `/api/library/place/add` | `library_place_add` |
| POST | `/api/library/place/delete` | `library_place_delete` |
| POST | `/api/library/source` | `library_source` |
| POST | `/api/library/public` | `library_set_public` |
| POST | `/api/library/unshare` | `library_unshare` |
| GET | `/api/coverage` | `coverage` |
| POST | `/api/inspection-pack` | `inspection_pack` |
| POST | `/api/status/push` | `push_status` |
| GET | `/api/status/staff` | `staff_status` |
| GET | `/api/cloud` | `get_cloud` |
| PUT | `/api/cloud` | `put_cloud` |
| POST | `/api/cloud/code` | `cloud_code_make` |
| POST | `/api/cloud/classes` | `cloud_sync_classes` |
| POST | `/api/cloud/join` | `cloud_join` |
| POST | `/api/cloud/forget` | `cloud_forget_school` |
| POST | `/api/cloud/login` | `cloud_login` |
| POST | `/api/cloud/logout` | `cloud_logout` |
| GET | `/api/announcements` | `list_announcements` |
| POST | `/api/announcements` | `post_announcement` |
| POST | `/api/announcements/([0-9a-f-]{36})/update` | `update_announcement` |
| POST | `/api/announcements/([0-9a-f-]{36})/delete` | `delete_announcement` |
| GET | `/api/messages` | `msg_threads` |
| GET | `/api/messages/unread` | `msg_unread` |
| GET | `/api/messages/notices` | `msg_notices` |
| POST | `/api/messages/refresh` | `msg_threads` |
| GET | `/api/messages/students` | `msg_students` |
| GET | `/api/messages/reports` | `msg_reports` |
| POST | `/api/messages/start` | `msg_start` |
| POST | `/api/messages/send` | `msg_send` |
| POST | `/api/messages/read` | `msg_read` |
| GET | `/api/messages/([0-9a-f-]{36})` | `msg_thread` |
| POST | `/api/messages/([0-9a-f-]{36})/hide` | `msg_hide` |
| POST | `/api/reports/([0-9a-f-]{36})/done` | `msg_report_done` |
| GET | `/api/publications` | `list_publications` |
| POST | `/api/publications` | `add_publication` |
| POST | `/api/publications/([0-9a-f-]{36})` | `set_publication` |
| POST | `/api/publications/([0-9a-f-]{36})/delete` | `delete_publication` |
| GET | `/api/codes` | `codes_status` |
| POST | `/api/codes/prepare` | `prepare_codes` |
| POST | `/api/codes/reissue` | `reissue_parent_code` |
| POST | `/api/cloud/backup` | `cloud_backup` |
| POST | `/api/cloud/backup/check` | `cloud_backup_check` |
| POST | `/api/cloud/test` | `cloud_test` |
| POST | `/api/cloud/check` | `cloud_check` |
| GET | `/api/map` | `get_map` |
| PUT | `/api/map` | `put_map` |
| PUT | `/api/reminders` | `put_reminders` |
| GET | `/api/background` | `get_background` |
| PUT | `/api/background` | `put_background` |
| GET | `/api/alarms` | `list_alarms` |
| POST | `/api/alarms` | `add_alarm` |
| POST | `/api/alarms/clear-done` | `clear_done_alarms` |
| POST | `/api/alarms/([a-z0-9_-]+)/update` | `update_alarm` |
| POST | `/api/alarms/([a-z0-9_-]+)/delete` | `delete_alarm` |
| GET | `/api/school-calendar` | `school_calendar` |
| POST | `/api/school-calendar/publish` | `calendar_publish` |
| POST | `/api/school-calendar/pull` | `calendar_from_school` |
| GET | `/api/school-changes` | `school_changes` |
| POST | `/api/school-changes/seen` | `school_changes_seen` |
| POST | `/api/school-changes/apply` | `school_changes_apply` |
| POST | `/api/fs/native` | `pick_folder_native` |
| GET | `/api/fs/list` | `fs_list` |
| POST | `/api/fs/mkdir` | `fs_mkdir` |
| GET | `/api/settings` | `get_settings` |
| PUT | `/api/settings` | `put_settings` |
| POST | `/api/setup/finish` | `finish_setup` |
| GET | `/api/structure` | `get_structure` |
| PUT | `/api/structure` | `put_structure` |
| POST | `/api/structure/build` | `build_structure` |
| POST | `/api/structure/from-school` | `school_classes_pull` |
| GET | `/api/rooms/([a-z0-9_-]+)/students` | `get_students` |
| PUT | `/api/rooms/([a-z0-9_-]+)/students` | `put_students` |
| GET | `/api/yearend` | `yearend_preview` |
| POST | `/api/yearend` | `yearend_run` |
| POST | `/api/yearend/server` | `yearend_server_run` |
| GET | `/api/admin/people` | `admin_people` |
| POST | `/api/admin/people/disable` | `admin_person_disable` |
| POST | `/api/admin/people/reset-password` | `admin_person_reset_password` |
| GET | `/api/admin/grade-setup` | `admin_grade_setup` |
| POST | `/api/admin/grade-setup` | `admin_grade_setup_save` |
| GET | `/api/admin/unseen` | `admin_unseen` |
| POST | `/api/admin/seen` | `admin_seen` |
| POST | `/api/admin/people` | `admin_person_save` |
| GET | `/api/admin/classes` | `admin_classes` |
| POST | `/api/admin/classes` | `admin_class_save` |
| POST | `/api/admin/classes/add` | `admin_class_add` |
| GET | `/api/admin/subjects` | `admin_subjects` |
| POST | `/api/admin/subjects` | `admin_subject_save` |
| GET | `/api/admin/audit` | `admin_audit` |
| GET | `/api/admin/grade-settings` | `admin_grade_settings` |
| POST | `/api/admin/grade-settings` | `admin_grade_setting_save` |
| GET | `/api/teacher-accounts` | `teacher_accounts_overview` |
| POST | `/api/teacher-accounts` | `teacher_accounts_create` |
| GET | `/api/cover` | `cover_overview` |
| POST | `/api/cover` | `cover_save` |
| GET | `/api/cover/timetable` | `cover_timetable` |
| GET | `/api/class-timetables` | `class_timetables_overview` |
| POST | `/api/class-timetables/import` | `class_timetables_import` |
| POST | `/api/class-timetables/fix-times` | `class_timetables_fix_times` |
| GET | `/api/class-timetables/([a-z0-9_-]{1,64})` | `class_timetable_get` |
| PUT | `/api/class-timetables/([a-z0-9_-]{1,64})` | `class_timetable_save` |
| POST | `/api/students/import-all/preview` | `students_all_preview` |
| POST | `/api/students/import-all` | `students_all_import` |
| POST | `/api/students/export` | `export_students` |
| GET | `/api/students/all` | `all_students` |
| POST | `/api/students/parse` | `parse_students` |
| GET | `/api/timetable` | `get_timetable` |
| GET | `/api/timetable/from-school` | `timetable_from_school` |
| POST | `/api/timetable/from-school-preview` | `timetable_from_school` |
| POST | `/api/timetable/from-school` | `timetable_from_school` |
| PUT | `/api/timetable` | `put_timetable` |
| GET | `/api/bell` | `get_bell` |
| PUT | `/api/bell` | `put_bell` |
| POST | `/api/bell/reset` | `reset_bell` |
| GET | `/api/calendar` | `get_calendar` |
| PUT | `/api/calendar` | `put_calendar` |
| POST | `/api/today/change` | `change_today` |
| GET | `/api/log/last` | `log_last` |
| GET | `/api/log` | `log_list` |
| POST | `/api/log` | `log_save` |
| POST | `/api/log/([a-z0-9_-]+)/delete` | `log_delete` |
| GET | `/api/overview` | `overview` |
| GET | `/api/today` | `today` |
| POST | `/api/import/legacy` | `import_old` |
| POST | `/api/backup` | `backup` |
| GET | `/api/docs/context` | `docs_context` |
| POST | `/api/docs/lesson-plan` | `make_lesson_plan` |
| POST | `/api/docs/trimester-plan` | `make_trimester_plan` |
| POST | `/api/docs/quiz` | `make_quiz` |
| POST | `/api/docs/quiz-export` | `export_quiz` |
| POST | `/api/docs/revision` | `make_revision` |
| POST | `/api/docs/cover-sheet` | `make_cover_sheet` |
| POST | `/api/docs/certificates` | `make_certificates` |
| POST | `/api/docs/grading-sheet` | `make_grading_sheet` |
| POST | `/api/open` | `open_file` |
| GET | `/api/ai` | `ai_state` |
| POST | `/api/ai/save` | `ai_save` |
| POST | `/api/ai/off` | `ai_off` |
| POST | `/api/ai/test` | `ai_test` |
| POST | `/api/ai/models` | `ai_models` |
| GET | `/api/ai/prompts` | `ai_prompts_get` |
| PUT | `/api/ai/prompts` | `ai_prompts_put` |
| POST | `/api/ai/chat` | `ai_chat` |
| GET | `/api/chats` | `chats_list` |
| POST | `/api/chats` | `chat_save` |
| GET | `/api/chats/([a-z0-9]+)` | `chat_get` |
| PUT | `/api/chats/([a-z0-9]+)` | `chat_save` |
| POST | `/api/chats/([a-z0-9]+)/delete` | `chat_delete` |
| GET | `/api/slides/topics` | `slide_topics` |
| POST | `/api/slides/notebooklm` | `notebooklm_prompt` |
| GET | `/api/slides/image-config` | `image_state` |
| PUT | `/api/slides/image-config` | `image_save` |
| POST | `/api/slides/image-test` | `image_test` |
| POST | `/api/slides/image` | `slide_image` |
| POST | `/api/slides/plan` | `slide_plan` |
| POST | `/api/slides/build` | `slide_build` |
| POST | `/api/slides/source` | `notebooklm_source` |
| POST | `/api/ai/lesson` | `ai_generate_lesson` |
| POST | `/api/ai/quiz` | `ai_generate_quiz` |
| POST | `/api/ai/revision` | `ai_generate_revision` |
| POST | `/api/ai/trimester` | `ai_generate_trimester` |
| GET | `/api/behavior` | `behavior_list` |
| POST | `/api/behavior` | `behavior_save` |
| POST | `/api/behavior/([a-z0-9_-]+)/done` | `behavior_done` |
| POST | `/api/behavior/([a-z0-9_-]+)/delete` | `behavior_delete` |
| GET | `/api/seating` | `seating_get` |
| PUT | `/api/seating` | `seating_save` |
| GET | `/api/update` | `check_update` |
| POST | `/api/update/dismiss` | `dismiss_update` |
| POST | `/api/update/install` | `update_install` |
| GET | `/api/update/progress` | `update_progress` |
| POST | `/api/update/launch` | `update_launch` |
| GET | `/api/bank` | `bank_list` |
| POST | `/api/bank` | `bank_add` |
| POST | `/api/bank/pick` | `bank_pick` |
| GET | `/api/bank/topics` | `bank_topics` |
| GET | `/api/bank/basket` | `bank_basket` |
| PUT | `/api/bank/basket` | `bank_basket_set` |
| POST | `/api/bank/exam` | `bank_exam` |
| PUT | `/api/bank/([a-z0-9]+)` | `bank_update` |
| POST | `/api/bank/([a-z0-9]+)/delete` | `bank_delete` |
| GET | `/api/health` | `health` |
| POST | `/api/health/restore` | `backup_restore` |
| GET | `/api/whats-new` | `whats_new` |
| POST | `/api/whats-new/seen` | `mark_whats_new_seen` |
| POST | `/api/update/setting` | `set_update_check` |
| POST | `/api/open-url` | `open_url` |
| GET | `/api/tasks` | `list_tasks` |
| POST | `/api/tasks` | `add_task` |
| POST | `/api/tasks/([a-z0-9_:-]+)/update` | `update_task` |
| POST | `/api/tasks/([a-z0-9_:-]+)/delete` | `delete_task` |
| POST | `/api/tasks/dismiss` | `dismiss_task` |
<!-- /AUTO:routes -->

## Next
Phase 12: a server or Drive link; then the Android app (everything the desktop app has; online storage on a free service such as Firebase or Supabase).
