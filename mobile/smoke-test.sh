#!/usr/bin/env bash
# Used by .github/workflows/android-build.yml (job "smoke"). No internet on
# purpose: the test never touches a real shop.
set -euo pipefail
APK="$1"; APP=com.kiranakonnect.app; mkdir -p shots
shot() { adb exec-out screencap -p > "shots/$1.png"; }
top() { adb shell dumpsys activity activities | grep -m1 -E "topResumedActivity|mResumedActivity" || true; }

adb shell cmd connectivity airplane-mode enable
adb install -r "$APK"
adb logcat -c
adb shell am start -W -n "$APP/.MainActivity"
sleep 10; shot 1-start
PID="$(adb shell pidof "$APP" | tr -d '\r')"
[ -n "$PID" ] || { echo "The app is not running"; adb logcat -d | grep -A25 "FATAL EXCEPTION" || true; exit 1; }
adb forward tcp:9222 "localabstract:webview_devtools_remote_$PID"

ask() { node mobile/smoke-eval.js "$1"; }
echo "Page text: $(ask 'document.body.innerText.replace(/\s+/g, " ")')"
ask 'document.getElementById("offline").classList.contains("hidden") ? "hidden" : "shown"' | grep -q shown
ask 'typeof window.KKNative' | grep -q object

ask 'KKNative.share(btoa("%PDF-1.4 test"), "Bill_test.pdf", "application/pdf", "Bill")' | grep -q true
sleep 4; shot 2-share; echo "After share: $(top)"
top | grep -qiE "chooser|resolver"
adb shell input keyevent KEYCODE_BACK; sleep 2

ask 'KKNative.print("Bill test")' > /dev/null
sleep 6; shot 3-print; echo "After print: $(top)"
top | grep -qi print
adb shell input keyevent KEYCODE_BACK; sleep 2

if adb logcat -d | grep -A20 "FATAL EXCEPTION" | grep -q "$APP"; then echo "The app crashed"; adb logcat -d | grep -A25 "FATAL EXCEPTION"; exit 1; fi
echo "App opens, share and print answer."
