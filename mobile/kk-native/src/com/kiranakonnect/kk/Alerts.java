package com.kiranakonnect.kk;

import android.Manifest;
import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.util.Log;
import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

/**
 * Messages in the notification bar, also when the app is closed and without
 * internet. The phone keeps a plan of the next days in two parts: "plan" from
 * the server (/api/phone-alerts, words in phone_alerts.py) and "local" from the
 * page (static/js/phone-alerts.js). One message in it:
 *
 *   id     shown once                      at     when (ms)
 *   kind   a newer one takes its place     group  one switch in Android's settings
 *   title, text, lines[], link             short  what a locked phone may show of it
 *   wait   ask the server once more before showing it (sales)
 *   need   "off" / "on": only without / with internet
 *   stale  only when the server was not reached for so long (ms)
 *   when   "back": as soon as the internet is back, not at a time
 *
 * An alarm (AlertsClock) wakes the app for the next message; a job (AlertsJob)
 * fetches a new plan every six hours and after the app was used.
 */
final class Alerts {
    private static final String TAG = "KKAlerts";
    static final String LINK = "kk_link";
    static final int JOB_OFTEN = 7301, JOB_SOON = 7302, JOB_BACK = 7303;
    private static final long MINUTE = 60000L, HOUR = 60 * MINUTE, LATE = 6 * HOUR;
    static volatile boolean appOpen;

    private Alerts() {}

    static SharedPreferences store(Context c) { return c.getSharedPreferences("kk_alerts", Context.MODE_PRIVATE); }

    // ------------------------------------------------------------ what the page and the server say

    /** From the page: {origin, lang, shop, newest, local, done}; done = kinds whose message may go away. */
    static synchronized void set(Context c, String json) throws JSONException {
        JSONObject o = new JSONObject(json);
        SharedPreferences s = store(c);
        SharedPreferences.Editor e = s.edit();
        String shop = o.optString("shop");
        if (!shop.equals(s.getString("shop", ""))) {
            clear(c);  // another shop on this phone
            e.putLong("since", System.currentTimeMillis());
        }
        e.putString("shop", shop).putString("origin", o.getString("origin")).putString("lang", o.optString("lang"))
                .putString("local", o.optJSONArray("local") == null ? "[]" : o.getJSONArray("local").toString()).apply();
        JSONArray done = o.optJSONArray("done");
        for (int i = 0; done != null && i < done.length(); i++) manager(c).cancel(done.optString(i), 1);
        often(c);
        if (o.optBoolean("newest") || System.currentTimeMillis() - s.getLong("fresh", 0) > 2 * MINUTE) soon(c, 0);
        back(c);
        next(c);
    }

    /** Signed out: nothing of that shop may show any more. */
    static synchronized void clear(Context c) {
        store(c).edit().clear().commit();
        manager(c).cancelAll();
        JobScheduler jobs = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        for (int id : new int[]{JOB_OFTEN, JOB_SOON, JOB_BACK}) jobs.cancel(id);
        alarm(c, 0);
    }

    /** The shop's sign-in, from the page's cookies. Call it on the main thread. */
    static String cookie(Context c) {
        String origin = store(c).getString("origin", "");
        try {
            return origin.isEmpty() ? null : CookieManager.getInstance().getCookie(origin);
        } catch (RuntimeException e) {  // the phone is just updating its WebView
            Log.w(TAG, "no cookies", e);
            return null;
        }
    }

    /** Fetches the plan of the next days. A free server sleeps, so a job may wait long; an alarm may not. */
    static boolean fetch(Context c, String cookie, int wait) {
        SharedPreferences s = store(c);
        String origin = s.getString("origin", "");
        boolean test = (c.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0;
        if (cookie == null || !(origin.startsWith("https://") || test && origin.startsWith("http://localhost"))) return false;
        HttpURLConnection h = null;
        try {
            h = (HttpURLConnection) new URL(origin + "/api/phone-alerts?lang=" + Uri.encode(s.getString("lang", ""))).openConnection();
            h.setConnectTimeout(wait);
            h.setReadTimeout(wait);
            h.setInstanceFollowRedirects(false);
            h.setRequestProperty("Cookie", cookie);
            int code = h.getResponseCode();
            if (code == 401) {
                clear(c);
                return false;
            }
            if (code != 200) return false;
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            try (InputStream in = h.getInputStream()) {
                byte[] part = new byte[8192];
                for (int n; (n = in.read(part)) > 0; ) all.write(part, 0, n);
            }
            JSONObject o = new JSONObject(all.toString("UTF-8"));
            JSONArray plan = o.getJSONArray("plan");
            synchronized (Alerts.class) {
                if (!origin.equals(s.getString("origin", ""))) return false;  // signed out meanwhile
                s.edit().putString("plan", plan.toString()).putString("groups", o.getJSONObject("groups").toString())
                        .putString("off", o.getJSONArray("off").toString()).putString("as_of", o.optString("as_of"))
                        .putLong("fresh", System.currentTimeMillis()).commit();
            }
            return true;
        } catch (IOException | JSONException | RuntimeException e) {
            Log.i(TAG, "no new plan: " + e.getClass().getSimpleName());
            return false;
        } finally {
            if (h != null) h.disconnect();
        }
    }

    // ------------------------------------------------------------ showing

    /**
     * Shows what is due. last = false: messages with "wait" stay for a job that has more
     * time to ask the server, unless the plan is new. back = true: the internet is back.
     */
    static synchronized void show(Context c, boolean last, boolean back) {
        SharedPreferences s = store(c);
        if (s.getString("origin", "").isEmpty() || !"on".equals(state(c))) return;
        long now = System.currentTimeMillis(), since = s.getLong("since", now), fresh = s.getLong("fresh", 0);
        boolean online = online(c), waits = false;
        Set<String> seen = new HashSet<>();
        for (String x : s.getStringSet("seen", new HashSet<>()))
            if (now - Long.parseLong(x.substring(x.lastIndexOf('|') + 1)) < 48 * HOUR) seen.add(x);
        String off = s.getString("off", "[]");
        for (String part : new String[]{"plan", "local"}) {
            JSONArray list = list(s, part);
            for (int i = 0; i < list.length(); i++) {
                JSONObject m = list.optJSONObject(i);
                if (m == null || off.contains('"' + m.optString("kind") + '"')) continue;
                long at = m.optLong("at");
                String mark = m.optString("id") + '|' + at, need = m.optString("need");
                if (seen.contains(mark)) continue;
                if ("back".equals(m.optString("when"))) {
                    if (!back || appOpen) continue;
                } else {
                    if (at > now || at < since || now - at > LATE) continue;
                    if (need.equals("off") && online || need.equals("on") && !online) continue;
                    if (now - fresh < m.optLong("stale")) continue;
                    if (m.optBoolean("wait") && !last && now - fresh > 2 * MINUTE) {
                        waits = true;
                        continue;
                    }
                }
                seen.add(mark);
                long old = part.equals("plan") ? now - fresh : 0;
                String note = old > (m.optBoolean("wait") ? HOUR : 20 * HOUR)
                        ? s.getString("as_of", "").replace("{time}", new SimpleDateFormat("d/M, h:mm a", Locale.ENGLISH).format(new Date(fresh))) : null;
                post(c, m, note);
            }
        }
        s.edit().putStringSet("seen", seen).apply();
        if (waits) soon(c, 0);
    }

    static void post(Context c, JSONObject m, String note) {
        String kind = m.optString("kind", "kk"), group = m.optString("group", "safe");
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            String name = "Kirana Konnect";
            try {
                name = new JSONObject(store(c).getString("groups", "{}")).optString(group, name);
            } catch (JSONException ignored) { }
            manager(c).createNotificationChannel(new NotificationChannel(group, name, NotificationManager.IMPORTANCE_DEFAULT));
            b = new Notification.Builder(c, group);
        } else b = old(c);
        String title = m.optString("title"), text = m.optString("text");
        JSONArray lines = m.optJSONArray("lines");
        if (lines != null && lines.length() > 1) {
            Notification.InboxStyle style = new Notification.InboxStyle();
            for (int i = 0; i < lines.length(); i++) style.addLine(lines.optString(i));
            b.setStyle(style);
        } else b.setStyle(new Notification.BigTextStyle().bigText(text));
        Intent open = c.getPackageManager().getLaunchIntentForPackage(c.getPackageName());
        if (open == null) return;
        open.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP).putExtra(LINK, m.optString("link", "/dashboard"));
        b.setSmallIcon(c.getResources().getIdentifier("kk_alert", "drawable", c.getPackageName())).setColor(0xFF2E7D32)
                .setContentTitle(title).setContentText(text).setAutoCancel(true)
                .setGroup(kind)  // alone: Android's own bundle cuts the words off, and a tap on it only opens Home
                .setShowWhen(true).setWhen(System.currentTimeMillis())
                .setContentIntent(PendingIntent.getActivity(c, kind.hashCode(), open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        if (note != null && !note.isEmpty()) b.setSubText(note);
        if (!m.isNull("short")) {  // names and money do not show on a locked phone that hides private things
            Notification.Builder closed = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O ? new Notification.Builder(c, group) : old(c);
            b.setVisibility(Notification.VISIBILITY_PRIVATE).setPublicVersion(closed.setColor(0xFF2E7D32).setContentTitle(m.optString("short"))
                    .setSmallIcon(c.getResources().getIdentifier("kk_alert", "drawable", c.getPackageName())).build());
        }
        manager(c).notify(kind, 1, b.build());
    }

    @SuppressWarnings("deprecation")  // Android 7: no groups yet
    private static Notification.Builder old(Context c) {
        return new Notification.Builder(c).setDefaults(Notification.DEFAULT_ALL);
    }

    /** "on", "ask" (the phone can be asked) or "off" (refused: only the phone's settings help). */
    static String state(Context c) {
        boolean may = Build.VERSION.SDK_INT < 33 || c.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
        return !may ? "ask" : manager(c).areNotificationsEnabled() ? "on" : "off";
    }

    // ------------------------------------------------------------ waking up

    /** Sets the alarm for the next message. */
    static synchronized void next(Context c) {
        SharedPreferences s = store(c);
        long now = System.currentTimeMillis(), best = 0;
        for (String part : new String[]{"plan", "local"}) {
            JSONArray list = list(s, part);
            for (int i = 0; i < list.length(); i++) {
                JSONObject m = list.optJSONObject(i);
                long at = m == null || m.has("when") ? 0 : m.optLong("at");
                if (at > now && (best == 0 || at < best)) best = at;
            }
        }
        alarm(c, best);
    }

    /**
     * Two alarms for the same moment: the first is on time within ten minutes, the second
     * also comes while the phone sleeps deeply, but may be up to an hour late. A message
     * shows once, whichever is first. Exact alarms would need a permission for alarm clocks.
     */
    private static void alarm(Context c, long at) {
        AlarmManager a = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        for (int i = 0; i < 2; i++) {
            PendingIntent p = PendingIntent.getBroadcast(c, i, new Intent(c, AlertsClock.class).setAction("kk.alerts"), PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            if (at == 0) a.cancel(p);
            else if (i == 0) a.setWindow(AlarmManager.RTC_WAKEUP, at, 10 * MINUTE, p);
            else a.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, p);
        }
    }

    private static JobInfo.Builder job(Context c, int id) {
        return new JobInfo.Builder(id, new ComponentName(c, AlertsJob.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY);
    }

    private static void run(Context c, JobInfo.Builder j) {
        try {
            ((JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE)).schedule(j.build());
        } catch (RuntimeException e) {
            Log.w(TAG, "no job", e);
        }
    }

    private static void often(Context c) {
        if (((JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE)).getPendingJob(JOB_OFTEN) == null)
            run(c, job(c, JOB_OFTEN).setPeriodic(6 * HOUR).setPersisted(true));
    }

    /** A new plan as soon as there is internet; without internet after a while with what is known. */
    static void soon(Context c, long delay) {
        if (store(c).getString("origin", "").isEmpty()) return;
        run(c, job(c, JOB_SOON).setMinimumLatency(delay).setOverrideDeadline(delay + 10 * MINUTE));
    }

    /** Entries wait on this phone: say so when the internet is back. */
    static void back(Context c) {
        JSONArray list = list(store(c), "local");
        for (int i = 0; i < list.length(); i++) {
            JSONObject m = list.optJSONObject(i);
            if (m != null && "back".equals(m.optString("when"))) {
                run(c, job(c, JOB_BACK).setMinimumLatency(MINUTE).setPersisted(true));  // a minute: first the app itself may send them
                return;
            }
        }
        ((JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE)).cancel(JOB_BACK);
    }

    // ------------------------------------------------------------ small things

    private static NotificationManager manager(Context c) { return (NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE); }

    private static JSONArray list(SharedPreferences s, String part) {
        try {
            return new JSONArray(s.getString(part, "[]"));
        } catch (JSONException e) {
            return new JSONArray();
        }
    }

    private static boolean online(Context c) {
        ConnectivityManager m = (ConnectivityManager) c.getSystemService(Context.CONNECTIVITY_SERVICE);
        NetworkCapabilities n = m.getNetworkCapabilities(m.getActiveNetwork());
        return n != null && n.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }
}
