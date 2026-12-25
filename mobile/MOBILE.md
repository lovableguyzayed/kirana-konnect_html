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

## 4. The real app for shopkeepers, and its updates

**Most changes need no new APK.** The app opens the live site, so a change of the
website is in every installed app the next time it is opened. A new APK is only
needed when something in `mobile/` changes (icon, camera, printer, downloads).

The newest APK is always at this address:

    https://github.com/lovableguyzayed/kirana-konnect_html/releases/latest/download/kirana-konnect.apk

GitHub builds and publishes it by itself after a change in `mobile/` on `main`.
It installs over the old app; the data stays. Installed apps say on Home that a
newer one is ready (`KK.newApp` in `static/js/app-ui.js`).

For this, every APK must be signed with **the same key**. It is one line of text
(`password:keystore in base64`, alias `kirana`) in the repository secret
`ANDROID_SIGNING_KEY`: GitHub -> this repository -> Settings -> Secrets and
variables -> Actions -> *New repository secret*. Without it nothing is published.

> Keep the key file safe (Google Drive **and** a pen drive). If it is lost, the
> installed apps can never be updated again: everybody would have to remove the
> app and install it new. Never put it in git: this repository can be read by
> everybody.

To make a new key (only when no shop has the app yet):

```bash
P=$(openssl rand -hex 16)
keytool -genkeypair -keystore kirana.keystore -storepass $P -alias kirana -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Kirana Konnect"
echo "$P:$(base64 -w0 kirana.keystore)" > ANDROID_SIGNING_KEY.txt
```

The file for the **Play Store** (`kirana-konnect.aab`) is in the same build:
GitHub -> Actions -> *Build Android APK* -> the newest run -> *kirana-konnect-signed*.
A phone cannot update from the APK to the Play Store app, or back, unless the
same key is given to Google (Play Console -> App signing).

A phone that has the old test APK must remove it once before the real one installs.

## 5. What the native part does

`kk-native/` is our own small plugin, because a WebView alone cannot do these:

- **Downloads** (backup, Excel, PDF) go to the phone's *Downloads* folder.
- **Print** opens Android's print screen.
- **Bluetooth printer** sends a bill to a 58 mm or 80 mm receipt printer that is
  paired with the phone (`printers()`, `printRaw()`; the page side is
  `static/js/printer.js`). It never searches for devices, so it needs only the
  "Nearby devices" permission on Android 12+, and none before.
- **WhatsApp on a bill** opens "send with" and sends the PDF itself.
- **Messages in the notification bar** (`Alerts.java`), also while the app is
  closed. The app keeps a plan of the next days: goods, udhar and sales come from
  the server (`/api/phone-alerts`, words in `phone_alerts.py`), waiting entries, no
  internet and backup from the page (`static/js/phone-alerts.js`). An alarm shows
  each one at its hour; a job fetches a new plan about every six hours. No Firebase
  and no other service is needed. Android may show a message some minutes late, and
  up to an hour late when the phone sleeps deeply. Some makers (Xiaomi, Oppo, Vivo,
  Realme) stop closed apps: there the person allows "Autostart" for the app.
  `alerts-test.sh` tries it all on an emulator with a made-up shop.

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
