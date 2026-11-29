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

Nothing private is inside: the portal's `config.js` only holds the school server's public address and public key.
