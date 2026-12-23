# Kirana Konnect — Android app (Apache Cordova)

This folder wraps the Kirana Konnect web app in a **native Android app** using
Apache Cordova. The app is a thin native shell: it shows a branded splash
screen, then loads your **hosted backend** (the Render deployment) inside an
Android WebView. All pages, the database, the `/api/*` calls, and the barcode
scanner run against your live server.

> **Why a shell and not a fully offline app?**
> The app needs its server (e.g. on Render) for the first sign-in, reports and
> other phones. Home, bills, stock and udhar also open without internet from a
> copy on the phone (`static/js/sw.js`, `static/js/offline.js`); what is entered
> then waits on the phone and is sent by itself.

## 1. Point the app at your backend

Edit **`www/js/config.js`** and set your deployed URL:

```js
window.APP_CONFIG = {
    APP_URL: "https://kirana-konnect.onrender.com"   // <- your Render URL
};
```

Also change the `<allow-navigation>` host in `config.xml`: only that address may
open inside the app. (The GitHub build does both when you give it `app_url`.)

## 2. Prerequisites (on the machine that builds the APK)

The easy way is GitHub -> Actions -> *Build Android APK* (nothing to install).
To build on your own computer you need:

- **Node.js** 18+ and **Cordova CLI**: `npm install -g cordova`
- **Java JDK 17** (used by cordova-android 15, which targets Android 16 / API 36 as Google Play requires since 31 Aug 2026)
- **Android SDK** — easiest via **Android Studio**, or the command-line tools.
  Set the environment variables:
  ```bash
  export ANDROID_HOME=$HOME/Android/Sdk
  export PATH=$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/cmdline-tools/latest/bin
  ```
- Install the required SDK packages and accept licenses:
  ```bash
  sdkmanager "platform-tools" "platforms;android-36" "build-tools;36.0.0"
  sdkmanager --licenses
  ```

## 3. Build a debug APK (for testing)

```bash
cd mobile
cordova platform add android      # first time only
cordova build android
```

The APK is written to:
```
platforms/android/app/build/outputs/apk/debug/app-debug.apk
```

Install it on a phone (USB debugging enabled):
```bash
adb install -r platforms/android/app/build/outputs/apk/debug/app-debug.apk
```
…or copy the `.apk` to the phone and open it (enable "Install unknown apps").

## 4. Signed APK for shopkeepers / Play Store (asli app)

The test APK is only for trying. Shopkeepers need an APK signed with **your own
key**. You make the key once; GitHub then builds the signed files by itself.

> Keep `kirana.keystore` and its password safe (Google Drive **and** a pen
> drive). If you lose them you can never update the installed app again.
> Never put them in git: this repository can be read by everybody.

1. On a computer with Java, once:
   ```bash
   keytool -genkeypair -v -keystore kirana.keystore -alias kirana -keyalg RSA -keysize 2048 -validity 10000
   base64 -w0 kirana.keystore > key.txt        # Mac: base64 -i kirana.keystore -o key.txt
   ```
2. GitHub -> this repository -> Settings -> Secrets and variables -> Actions ->
   *New repository secret*, four times:

   | Name | Value |
   |---|---|
   | `ANDROID_KEYSTORE_BASE64` | everything inside `key.txt` |
   | `ANDROID_KEYSTORE_PASSWORD` | the keystore password |
   | `ANDROID_KEY_ALIAS` | `kirana` |
   | `ANDROID_KEY_PASSWORD` | the key password (same as above if you did not choose another) |

   Then delete `key.txt`.
3. GitHub -> Actions -> *Build Android APK* -> *Run workflow*. When it is green,
   download **kirana-konnect-signed**: `app-release.apk` to install directly,
   `app-release.aab` to upload to the Play Store.

A phone that has the test APK must remove it once before the signed one installs.

## 5. What the native part does

`kk-native/` is our own small plugin, because a WebView alone cannot do these:

- **Downloads** (backup, Excel, PDF) go to the phone's *Downloads* folder.
- **Print** opens Android's print screen.
- **Bluetooth printer** sends a bill to a 58 mm or 80 mm receipt printer that is
  paired with the phone (`printers()`, `printRaw()`; the page side is
  `static/js/printer.js`). It never searches for devices, so it needs only the
  "Nearby devices" permission on Android 12+, and none before.
- **WhatsApp on a bill** opens "send with" and sends the PDF itself.

Building by hand: run `cordova plugin add ./kk-native` once after
`cordova platform add android`.

## Notes

- **Camera / barcode scanner:** the app declares the `CAMERA` permission; Android
  will prompt the user the first time the scanner opens.
- **Version / app id:** change `version` and the `id` in `config.xml` for updates.
- **App icons:** in `res/android/` (white shop and "KC" on green, the same as `static/icons/`).
- **What's committed:** only the Cordova *source* (`config.xml`, `www/`,
  `package.json`, `res/`, this guide). The generated `platforms/` and `plugins/`
  folders are rebuilt by `cordova platform add android` and are gitignored.
