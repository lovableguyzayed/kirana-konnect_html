#!/usr/bin/env bash
# Used by .github/workflows/android-build.yml (job "smoke"). No internet on
# purpose: the test never touches a real shop.
set -euo pipefail
APK="$1"; RELEASE="$2"; APP=com.kiranakonnect.app; mkdir -p shots
shot() { adb exec-out screencap -p > "shots/$1.png"; }
top() { adb shell dumpsys activity activities | grep -m1 -E "topResumedActivity|mResumedActivity" || true; }

# Read everything first: with pipefail, "grep -m1" on a long text ends the script.
net() { local all; all="$(adb shell dumpsys connectivity || true)"; grep -m1 "Active default network" <<< "$all" || echo "network unknown"; }
# A fresh emulator connects some seconds late, and airplane mode needs a moment.
# Opened too early, the app would wait for the real server instead of showing its
# own page. So: first online, then offline for 3 looks in a row.
for n in $(seq 30); do [[ "$(net)" == *none* ]] || break; sleep 1; done; echo "Before, after $n s: $(net)"
adb shell cmd connectivity airplane-mode enable
gone=0; for n in $(seq 40); do if [[ "$(net)" == *none* ]]; then gone=$((gone + 1)); else gone=0; fi; [ $gone = 3 ] && break; sleep 1; done
echo "Offline after $n s: $(net)"; [ $gone = 3 ]
adb install -r "$APK"
adb shell pm grant "$APP" android.permission.BLUETOOTH_CONNECT
adb shell svc bluetooth enable || true  # airplane mode switches it off
adb logcat -c
adb shell am start -n "$APP/.MainActivity"; sleep 1.5; shot 0-logo  # the picture Android shows while the app starts
adb shell am start -W -n "$APP/.MainActivity"
sleep 10; shot 1-start
PID="$(adb shell pidof "$APP" | tr -d '\r')"
[ -n "$PID" ] || { echo "The app is not running"; adb logcat -d | grep -A25 "FATAL EXCEPTION" || true; exit 1; }
adb forward tcp:9222 "localabstract:webview_devtools_remote_$PID"

ask() { node mobile/smoke-eval.js "$1"; }
# The shop cannot be reached, so the app must come back to its own page.
until_says() { for _ in $(seq 15); do ask "$1" 2>/dev/null | grep -qE "$2" && return 0; sleep 2; done; echo "Never: $1 = $2, but $(ask "$1")"
    echo "Page: $(ask 'location.href + " | " + document.title + " | " + document.body.innerText.replace(/\s+/g, " ").slice(0, 300)')"; echo "$(net)"; shot failed; return 1; }
until_says '!document.getElementById("offline") || document.getElementById("offline").classList.contains("hidden") ? "hidden" : "shown"' shown
echo "Page: $(ask 'location.href + " " + document.body.innerText.replace(/\s+/g, " ")')"; shot 1-no-internet
ask 'typeof window.KKNative' | grep -q object
echo "Number of this app: $(ask 'KKNative.version()')"; ask 'KKNative.version()' | grep -qE '^2[0-9]{4}$'

ask 'KKNative.share(btoa("%PDF-1.4 test"), "Bill_test.pdf", "application/pdf", "Bill")' | grep -q true
sleep 4; shot 2-share; echo "After share: $(top)"
top | grep -qiE "chooser|resolver"
adb shell input keyevent KEYCODE_BACK; sleep 2

ask 'KKNative.print("Bill test")' > /dev/null
sleep 6; shot 3-print; echo "After print: $(top)"
top | grep -qi print
adb shell input keyevent KEYCODE_BACK; sleep 2

echo "Paired printers: $(ask 'KKNative.printers()')"
ask 'JSON.parse(KKNative.printers()).state' | grep -qE '^(ok|off)$'
ask 'window.KKPrinter = { answer: function (s) { window.kkState = s; } }; KKNative.printRaw("00:11:22:33:44:55", btoa("test")); 1' > /dev/null
until_says 'window.kkState' '^(connect|off)$'; echo "A printer that is not there: $(ask 'window.kkState')"

if adb logcat -d | grep -A20 "FATAL EXCEPTION" | grep -q "$APP"; then echo "The app crashed"; adb logcat -d | grep -A25 "FATAL EXCEPTION"; exit 1; fi
adb shell input keyevent KEYCODE_HOME; sleep 2; adb shell input swipe 160 560 160 80 300; sleep 3; shot 4-launcher
for f in 0-logo 4-launcher; do echo "Picture $f: $(base64 -w0 "shots/$f.png")"; done  # to look at the logo without downloading

# The app for shopkeepers has another key than the test app, so this one goes first.
adb uninstall "$APP"; adb install "$RELEASE"; adb logcat -c
adb shell am start -W -n "$APP/.MainActivity"; sleep 12; shot 5-release
adb install -r "$RELEASE"  # an update over the installed app
adb shell am start -W -n "$APP/.MainActivity"; sleep 8
[ -n "$(adb shell pidof "$APP" | tr -d '\r')" ] || { echo "The release app is not running"; adb logcat -d | grep -A25 "FATAL EXCEPTION" || true; exit 1; }
if adb logcat -d | grep -A20 "FATAL EXCEPTION" | grep -q "$APP"; then echo "The release app crashed"; adb logcat -d | grep -A25 "FATAL EXCEPTION"; exit 1; fi
echo "App opens; share, print and Bluetooth printer answer."
