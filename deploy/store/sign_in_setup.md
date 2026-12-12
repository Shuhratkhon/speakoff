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
