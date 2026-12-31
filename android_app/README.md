# DLIS family app for Android

The parents' and students' portal (`portal/`) packed as an Android app, so families get an app icon and a full-screen app
instead of a web page. There is no second copy of the portal: the build copies `portal/` into `www/` and wraps it.

Build it: GitHub -> Actions -> **Build Android app** -> Run workflow. When it is green, open the run and download the
artifact **DLIS-Android-APK** (a zip with `app-debug.apk`). Copy the APK to a phone and open it (Android asks once to allow
installing from this source). To update the app, build again and install the new APK over the old one.

**One-time setup so updates work (otherwise the phone refuses the update and the app must be deleted first):** make the school's
signing key once and keep it for good (losing it means everyone must delete and reinstall once more):

    keytool -genkeypair -keystore dlis.jks -alias dlis -keyalg RSA -keysize 2048 -validity 36500 -storepass <PASSWORD> -keypass <PASSWORD> -dname "CN=DLIS"
    base64 -w0 dlis.jks

In GitHub -> Settings -> Secrets and variables -> Actions add `ANDROID_KEYSTORE_B64` (the base64 text) and `ANDROID_KEYSTORE_PASSWORD`
(the password). Keep `dlis.jks` and the password somewhere safe (not in the repo). Every build is then signed with the same key and
numbered by the run number, so phones update in place. The first build with the new key needs one last delete-and-reinstall.

The phone's back button steps back through the portal's screens (an open conversation, the page before, the sign-in, the school's page) and closes the app only from the first screen; it needs the `@capacitor/app` plugin (in `package.json`) and the handler in `portal/js/main.js`.

A teacher (or an administrator who teaches) signs in to the same app and the same school site: he has his own week and cover (`portal/js/teacher.js`, the server answers with one function, `my_week()`; the day is a ladder of lessons like the teacher program's Today page, drawn for a narrow screen in `portal/js/teacher_day.js`) and his classes, where he adds, shows/hides and deletes what he shares with the families: files, links and notes (`portal/js/teacher_classes.js`). and his messages: the talks he has with the parents and students of his classes, and a new one (`portal/js/teacher_talk.js`, the same server rules as the family chat). and his weekly marks for a class (`portal/js/teacher_marks.js`: the school's parts and maximums, only the boxes he changed are sent, so a mark typed on the computer is never touched). and his plan of the week for a class (`portal/js/teacher_plan.js`: homework, alerts with dates and links; a draft stays his, publishing shows it to the families). and his announcements (`portal/js/teacher_news.js`: for the families or the whole school; his name at the end; never the public website; the server rule is part 33 of `schema.sql`). A short post for one class is the "short note" in his class's Files. Making content (AI, quizzes, exams) stays in the teacher program on the computer. There is no separate teacher app.

Nothing private is inside: the portal's `config.js` only holds the school server's public address and public key.
