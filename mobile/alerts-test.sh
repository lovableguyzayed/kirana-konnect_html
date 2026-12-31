#!/usr/bin/env bash
# Used by .github/workflows/android-build.yml (job "alerts"): do the messages come
# to the notification bar while the app is closed? With a made-up shop
# (alerts_shop.py) on this computer; every picture is of the real screen.
set -euo pipefail
APK="$1"; APP=com.kiranakonnect.app; HERE="$(cd "$(dirname "$0")" && pwd)"; mkdir -p shots; T="$(mktemp -d)"
export DATABASE_URL="sqlite:///$T/shop.db" SESSION_SECRET=test
FAKE="$(ls /usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1)"

# ---------------------------------------------------------------- the shop, with a clock that can be moved
server() { exec env FAKETIME_TIMESTAMP_FILE="$T/clock" FAKETIME_NO_CACHE=1 FAKETIME_DONT_FAKE_MONOTONIC=1 LD_PRELOAD="$FAKE" python "$HERE/alerts_shop.py" "$@"; }
up() { curl -s --noproxy '*' -o /dev/null http://127.0.0.1:5000/healthz; }
start() { up && return; (server >> "$T/server.log" 2>&1) & echo $! > "$T/pid"; for _ in $(seq 40); do up && return; sleep .5; done; tail -20 "$T/server.log"; return 1; }
stop() { [ ! -f "$T/pid" ] || kill "$(cat "$T/pid")" 2>/dev/null || true; for _ in $(seq 20); do up || return 0; sleep .5; done; echo "FAILED: the server does not stop"; return 1; }
trap stop EXIT
clock() {  # "2027-01-03 14:00:00" in India, for the server and the phone
    local to; to="$(TZ=Asia/Kolkata date -d "$1" +%s)"; echo "+$((to - $(date +%s)))" > "$T/clock"
    adb shell cmd alarm set-time "${to}000" > /dev/null 2>&1 || true
    local is; is="$(adb shell date +%s | tr -d '\r')"; [ $((is - to)) -lt 30 ] && [ $((to - is)) -lt 30 ] || adb shell date "@$to" > /dev/null
    echo "=== Now it is $(adb shell date '+%a_%d_%b_%H:%M:%S_%Z' | tr -d '\r')"
}

# ---------------------------------------------------------------- the phone
ask() { node "$HERE/smoke-eval.js" "$1"; }
says() { local v; for _ in $(seq "${3:-20}"); do v="$(ask "$1" 2>/dev/null || true)"; grep -qE "$2" <<< "$v" && return 0; sleep 1; done; echo "FAILED: $1 should be $2, but is: $v"; look failed; return 1; }
shown() { adb shell dumpsys notification --noredact | tr -d '\r' | awk -v app="pkg=$APP " '/NotificationRecord\(/ { on = index($0, app); if (on && match($0, /tag=[a-z]+/)) tag = substr($0, RSTART + 4, RLENGTH - 4); else on = 0 }
    on && /android\.title=/ { sub(/.*android\.title=[A-Za-z]* ?\(/, ""); sub(/\)$/, ""); print tag ": " $0; on = 0 }' | sort -u; }
look() {  # NAME: a picture, and the same small one in the log
    adb exec-out screencap -p > "shots/$1.png"
    python - "$1" <<'P'
import base64, io, sys
from PIL import Image
p = Image.open(f'shots/{sys.argv[1]}.png').convert('RGB'); out = io.BytesIO(); p.resize((720, round(720 * p.height / p.width)), Image.LANCZOS).save(out, 'WEBP', quality=82)
print(f'Picture {sys.argv[1]}:', base64.b64encode(out.getvalue()).decode())
P
}
bar() {  # NAME: the notification bar as it comes, then with every message of ours opened
    adb shell cmd statusbar expand-notifications; sleep 3; look "$1"
    local at n=0; while [ $((n++)) -lt 4 ]; do at="$(spot 'content-desc="Expand"' 'text="Silent"')"; [ -n "$at" ] || break; adb shell input tap $at; sleep 1; done
    [ $n -lt 2 ] || look "$1-open"
    adb shell cmd statusbar collapse; sleep 1; }
comes() {  # KIND "part of the title" [seconds]
    for _ in $(seq "${3:-100}"); do grep -qE "^$1: .*$2" <<< "$(shown)" && { echo "ok   $(shown | grep "^$1:")"; return 0; }; sleep 1; done
    echo "FAILED: no message $1 with \"$2\". Shown:"; shown; adb logcat -d | grep -E "KKAlerts|KKNative" | tail -20 || true; adb shell dumpsys alarm | grep -A3 "$APP" | head -30 || true; tail -5 "$T/server.log"; look failed; return 1; }
open_app() {
    adb shell am start -W -n "$APP/.MainActivity" > /dev/null; web; says 'typeof window.KK + " " + (window.KK && KK.path ? KK.path() : location.pathname)' "${1:-object /}" 40; }
web() { local pid; for _ in $(seq 30); do pid="$(adb shell pidof "$APP" | tr -d '\r' || true)"; [ -n "$pid" ] && break; sleep 1; done; adb forward tcp:9222 "localabstract:webview_devtools_remote_$pid" > /dev/null; }
close_app() {  # like a phone that needs the memory: the app is gone, not only behind
    adb shell input keyevent KEYCODE_HOME; sleep 5; for _ in $(seq 15); do adb shell am kill "$APP"; [ -z "$(adb shell pidof "$APP" | tr -d '\r' || true)" ] && { echo "The app is closed"; return 0; }; sleep 1; done; echo "FAILED: the app still runs"; return 1; }
spot() {  # "what" ["only above this"]: where it is on the screen
    adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || true; adb shell cat /sdcard/ui.xml | python -c "
import re, sys
for n in re.findall(r'<node [^>]*>', sys.stdin.read()):
    if len(sys.argv) > 2 and re.search(sys.argv[2], n): break
    if re.search(sys.argv[1], n):
        a, b, c, d = map(int, re.search(r'bounds=\"\[(\d+),(\d+)\]\[(\d+),(\d+)\]', n).groups()); print((a + c) // 2, (b + d) // 2); break" "$@"; }
tap() { local at; for _ in $(seq 8); do at="$(spot "$1")"; [ -n "$at" ] && { adb shell input tap $at; return 0; }; sleep 1; done; echo "FAILED: nothing to tap: $1"; look failed; return 1; }
wipe() { adb shell service call notification 1 > /dev/null 2>&1 || true; adb shell cmd statusbar expand-notifications; sleep 2; local at; at="$(spot 'text=\"Clear all\"|content-desc=\"Clear all')"; [ -n "$at" ] && adb shell input tap $at; sleep 1; adb shell cmd statusbar collapse; sleep 1; }

# ---------------------------------------------------------------- the parts; one that fails does not hide the next ones
BAD=""
part() {  # FUNCTION "what it proves"
    echo "--- $2"; adb shell locksettings clear --old 1234 > /dev/null 2>&1 || true; adb shell cmd connectivity airplane-mode disable
    start; adb shell input keyevent KEYCODE_WAKEUP; adb shell wm dismiss-keyguard; wipe
    set +e; (set -e; "$1"); local r=$?; set -e; [ $r = 0 ] || { BAD="$BAD $1"; echo "FAILED part: $2"; }
}

sign_in() {
    adb shell am start -W -n "$APP/.MainActivity" > /dev/null; web; says 'location.pathname + typeof window.KK' '/object' 60
    ask 'KK.setLang("hinglish"); location.href = "/signin"; 1' > /dev/null; sleep 3; says '!!document.querySelector("input[name=identifier]")' true
    ask 'document.querySelector("input[name=identifier]").value = "9000000001"; document.querySelector("input[name=password]").value = "secret123"; document.querySelector("form").requestSubmit(); 1' > /dev/null
    says 'location.pathname + " " + !!document.querySelector("[data-a=alerts]")' '/dashboard true' 40
    ask 'KKNative.alertsState()' | grep -q ask; sleep 2; look 1-home-asks
    ask 'document.querySelector("[data-a=alerts]").click(); 1' > /dev/null; sleep 3; look 2-permission
    tap 'permission_allow_button"|text="Allow"'
    comes test "Phone par message chalu"; says '!document.querySelector("[data-a=alerts]")' true; bar 3-first-message
    # Nine days without a backup, as the phone remembers it
    ask 'Object.keys(localStorage).filter(k => k.indexOf("kk_backup_sent_") === 0).forEach(k => localStorage.setItem(k, Date.now() - 9 * 864e5)); KK.alerts.plan(true); 1' > /dev/null; sleep 4
    close_app; }

sunday_night() {
    clock "2027-01-03 20:59:40"; comes day "Aaj ki bikri ₹" 150; comes backup "din se backup nahi bheja"; [ -z "$(shown | grep -vE '^(day|backup):' || true)" ]
    bar 4-sunday-night; }

monday_9() {
    adb shell am kill "$APP"; clock "2027-01-04 08:59:40"; comes stock "4 saaman mangwane hain" 150; comes expiry "3 saaman ki date paas hai"; comes week "Pichhle hafte ki bikri ₹"
    bar 5-monday-morning
    adb shell cmd statusbar expand-notifications; sleep 2; tap 'text="4 saaman mangwane hain"'; sleep 4; web; says 'KK.path()' '^/low-stock$' 40; sleep 2; look 6-tapped
    [ -z "$(shown | grep '^stock:' || true)" ]; echo "ok   the tapped message is gone and its screen is open"; close_app; }

monday_11() {
    adb shell am kill "$APP"; clock "2027-01-04 10:59:40"; comes late "2 grahak ne kai din se paisa nahi diya" 150; comes udhar "₹6,830 udhar wapas lena hai"; bar 7-monday-udhar
    # A locked phone that hides private things shows no name and no money
    adb shell locksettings set-pin 1234 > /dev/null; adb shell settings put secure lock_screen_show_notifications 1; adb shell settings put secure lock_screen_allow_private_notifications 0
    adb shell input keyevent KEYCODE_SLEEP; sleep 2; adb shell input keyevent KEYCODE_WAKEUP; sleep 3; look 8-locked
    adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || true; if adb shell cat /sdcard/ui.xml | grep -qE "Suresh|₹"; then echo "FAILED: a name or an amount on the locked phone"; return 1; fi
    echo "ok   no name and no amount on the locked phone"; }

no_internet() {
    open_app "object /dashboard"; says 'navigator.onLine' true
    stop; adb shell cmd connectivity airplane-mode enable; sleep 4; says 'navigator.onLine' false
    for n in 1 2; do ask "KK.offline.save('udhar', '/api/udhar', { customer_id: 1, amount: 250, note: 'Saaman' }, { id: 1, name: 'Suresh Kumar', balance: 2150 }).then(d => { window.saved$n = !!d.waiting; }, e => { window.saved$n = e.message; }); 1" > /dev/null; says "window.saved$n" true; done
    sleep 3; close_app; clock "2027-01-04 14:59:40"; comes net "Internet nahi hai: 2 entry sirf is phone me hai" 150; bar 9-no-internet; wipe
    # The internet is back, the app is still closed
    adb shell am kill "$APP"; start; adb shell cmd connectivity airplane-mode disable; comes net "2 entry abhi server par nahi gayi" 200; bar 10-internet-back
    adb shell cmd statusbar expand-notifications; sleep 2; tap 'text="2 entry abhi server par nahi gayi"'; sleep 4; web
    says 'KK.offline.waiting().then(w => { window.left = w.length; }), String(window.left)' '^0$' 60
    [ "$(python -c "import sqlite3, sys; print(sqlite3.connect(sys.argv[1]).execute('SELECT COUNT(*) FROM bill WHERE credit_amount = 250').fetchone()[0])" "$T/shop.db")" = 2 ]; echo "ok   both entries are on the server, once each"; close_app; }

phone_backup() {
    open_app "object /dashboard"; says 'KK.me.then(me => KK.copies.list(me.phone)).then(l => { window.copies = l.length; }), String(window.copies)' '^[1-9]' 60
    ask 'KK.go("/profile"); 1' > /dev/null; says '[...document.querySelectorAll("[data-alert]")].every(x => x.checked && !x.disabled)' true  # seen once with internet
    stop; adb shell cmd connectivity airplane-mode enable; sleep 4; close_app; clock "2027-01-05 09:59:40"; comes net "Internet nahi hai" 150; bar 11-no-internet-backup
    adb shell cmd statusbar expand-notifications; sleep 2; tap 'text="Internet nahi hai"'; sleep 5; web; says 'KK.path()' '^/profile$' 40; sleep 3
    ask 'document.getElementById("save-file").click(); 1' > /dev/null; sleep 4; look 12-backup-saved
    adb shell ls -la /sdcard/Download | tee "$T/files"; grep -q "KiranaKonnect_Backup_.*json" "$T/files"; echo "ok   the backup is in Downloads, without internet"
    says '[...document.querySelectorAll("[data-alert]")].every(x => x.checked)' true; ask 'document.getElementById("alerts").scrollIntoView(); 1' > /dev/null; sleep 1; look 13-settings; }

alarms() { adb shell dumpsys alarm | tr -d '\r' | grep -cE "^ *tag=\*walarm\*:kk.alerts *$" || true; }  # only those still to come, not the list of the past ones
update() {
    echo "Alarms: $(alarms)"; [ "$(alarms)" -gt 0 ]
    adb install -r "$APK" > /dev/null; sleep 6; echo "After the update: $(alarms) alarms"; [ "$(alarms)" -gt 0 ]; }

restart() {  # the phone is switched off and on; nobody opens the app
    adb reboot; sleep 5; adb wait-for-device; for _ in $(seq 100); do [ "$(adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ] && break; sleep 1; done
    sleep 15; adb root > /dev/null; sleep 3; adb wait-for-device; adb reverse tcp:5000 tcp:5000; adb shell svc power stayon true; clock "2027-01-05 12:00:00"
    for _ in $(seq 40); do [ "$(alarms)" -gt 0 ] && break; sleep 1; done; echo "After the restart: $(alarms) alarms"; [ "$(alarms)" -gt 0 ]
    clock "2027-01-06 08:59:40"; comes expiry "saaman ki date paas hai" 150; }

sign_out() {
    open_app "object /dashboard"; ask 'KK.alerts.test(); 1' > /dev/null; comes test "Phone par message" 10
    ask 'location.href = "/logout"; 1' > /dev/null; sleep 5; says 'location.pathname' '/(login|signin)' 40; sleep 2; [ -z "$(shown)" ]; echo "Signed out: $(alarms) alarms"; [ "$(alarms)" = 0 ]
    adb shell input keyevent KEYCODE_HOME; clock "2027-01-07 09:00:30"; sleep 25; [ -z "$(shown)" ]; echo "ok   the next morning nothing shows"; }

adb root > /dev/null; sleep 3; adb wait-for-device
# The launcher of the test phone sometimes hangs, and its "isn't responding" box covers ours.
# These boxes are off; a crash or hang of OUR app is still found, in the log (at the end).
adb shell settings put global hide_error_dialogs 1
adb shell settings put global auto_time 0; adb shell settings put global auto_time_zone 0
adb shell cmd alarm set-timezone Asia/Kolkata > /dev/null 2>&1 || adb shell setprop persist.sys.timezone Asia/Kolkata
adb shell settings put system screen_off_timeout 1800000; adb shell svc power stayon true
clock "2027-01-03 13:58:00"; (server new); adb reverse tcp:5000 tcp:5000; adb install -r "$APK" > /dev/null

part sign_in "1. Sign in, and Home asks"
[ -z "$BAD" ] || exit 1
part sunday_night "2. Sunday night, the app is closed: sales and backup"
part monday_9 "3. Monday 9: goods and last week. Tap: the right screen"
part monday_11 "4. Monday 11: customers who do not pay; the locked phone"
part no_internet "5. No internet: two entries wait on the phone, then it is back"
part phone_backup "6. No internet and nothing waits: the backup of this phone"
part update "7. After an update of the app the alarms are set again"
part restart "8. The phone was switched off: the next message comes by itself"
part sign_out "9. Signed out: silence"

if adb logcat -d | grep -A20 "FATAL EXCEPTION" | grep -q "$APP"; then echo "FAILED: the app crashed"; adb logcat -d | grep -A25 "FATAL EXCEPTION"; exit 1; fi
if adb logcat -d -b all | grep "ANR in $APP"; then echo "FAILED: the app did not respond"; exit 1; fi
[ -z "$BAD" ] || { echo "FAILED:$BAD"; exit 1; }
echo "Messages come while the app is closed, with and without internet, and lead to the right screen."
