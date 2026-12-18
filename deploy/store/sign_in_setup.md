# Google and Apple sign-in in the iOS app (to do after the first build)

User decision (2026-12-13): the iOS app should offer both Google and Apple sign-in / sign-up.

## Where it stands
- Server code is ready (server/oauth.py): it checks Google and Apple tokens once these are set in
  server/data/production.env on the VPS: GOOGLE_CLIENT_IDS, APPLE_CLIENT_IDS, APPLE_REDIRECT_URI.
- None of them is set on the VPS yet, so the site and the app show e-mail sign-in only today.
  That is fine for App Review: Apple's "Sign in with Apple" rule (4.8) only applies once Google sign-in is shown.
- The web buttons use Google's and Apple's JavaScript popups. Inside the iOS app (a web view) these do not work:
  Google blocks sign-in in embedded web views, and the Apple popup cannot open. The iOS app needs a native
  sign-in plugin (e.g. a Capacitor social-login plugin) that returns the same ID tokens to /api/auth/... .

## Steps
1. Apple (developer.apple.com > Certificates, Identifiers & Profiles, done by the user):
   - App ID com.speakoffapp.app: turn on "Sign in with Apple".
   - Create a Services ID for the website (e.g. com.speakoffapp.signin), web domain speakoffapp.com,
     return URL https://speakoffapp.com/ .
2. Google (console.cloud.google.com > APIs & Services > Credentials, done by the user):
   - OAuth client "Web" (origin https://speakoffapp.com) and OAuth client "iOS" (bundle com.speakoffapp.app).
3. The user puts the IDs into production.env on the VPS (Claude does not enter them):
   GOOGLE_CLIENT_IDS=<web id>,<ios id>
   APPLE_CLIENT_IDS=com.speakoffapp.signin,com.speakoffapp.app
   APPLE_REDIRECT_URI=https://speakoffapp.com/
4. Claude adds the native plugin to mobile/, uses it in front_end/script.js when NATIVE is true,
   pushes, and Codemagic builds version 1.0 (build 2+).
5. Test on a real iPhone via TestFlight before sending for review.

# Google and Apple sign-in in the Android app (user, 2026-12-18)

Code is in place (front_end/script.js, server/oauth.py, server/app.py route /auth/apple/android,
mobile/android MainActivity + AndroidManifest). The Android buttons stay hidden until the steps below are done
and the server is updated.

## Google (console.cloud.google.com > project "speakoffapp" > APIs & Services > Credentials)
Create credentials > OAuth client ID > Application type **Android**, twice (one per signing key):
1. Name "Speakoff Android (upload key)": package `com.speakoffapp.com`,
   SHA-1 `70:01:8F:6E:48:4F:46:C2:C0:15:A4:70:E4:A8:D5:71:CF:B2:2E:6F` (our upload key, D:\SpeakoffKeys).
2. Name "Speakoff Android (Play signing)": package `com.speakoffapp.com`, SHA-1 from
   Play Console > Speakoff > Test and release > App integrity > App signing > "App signing key certificate" > SHA-1.
   (Installs from Google Play are signed with this key, so this one matters most.)
Nothing goes into production.env for Google: the app signs in with the existing web client ID.

## Apple (developer.apple.com > Certificates, Identifiers & Profiles)
1. Identifiers > Services IDs > com.speakoffapp.signin > Sign in with Apple > Configure:
   add return URL `https://speakoffapp.com/auth/apple/android` (keep https://speakoffapp.com/). Save.
2. Keys > + > name "Speakoff Sign in with Apple", tick Sign in with Apple > Configure > primary App ID
   com.speakoffapp.app > Save > Register > Download the .p8 file (only once!) and note the Key ID.
   Team ID: top right of the developer site (Membership details).
3. Copy the .p8 to the server (the user does this; never commit it):
   scp -i ~/.ssh/speakoff_vps AuthKey_XXXXXXXXXX.p8 root@204.57.35.205:/opt/speakoff/server/data/apple_signin_key.p8
4. Add to /opt/speakoff/server/data/production.env:
   APPLE_TEAM_ID=<Team ID>
   APPLE_KEY_ID=<Key ID>
   APPLE_KEY_FILE=/opt/speakoff/server/data/apple_signin_key.p8
   then `systemctl restart speakoff`.

## Then
Deploy the server code, build a new Android AAB in Codemagic, upload it to the closed test, and test both buttons
on a real Android phone (installed from the Play test link, so the Play signing key is used).
