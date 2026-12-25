package com.kiranakonnect.kk;

import android.Manifest;
import android.app.DownloadManager;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothClass;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothSocket;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.print.PrintAttributes;
import android.print.PrintManager;
import android.util.Base64;
import android.util.Log;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.WebView;
import android.widget.Toast;

import androidx.core.content.FileProvider;

import org.apache.cordova.CordovaInterface;
import org.apache.cordova.CordovaPlugin;
import org.apache.cordova.CordovaWebView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * What a WebView cannot do alone: save a file (bill PDF, backup, Excel), print,
 * reach a Bluetooth receipt printer, and hand a PDF to WhatsApp. Pages see it
 * as window.KKNative.
 */
public class KKNative extends CordovaPlugin {
    private static final String TAG = "KKNative";
    private static final int ASK_STORAGE = 71;
    private static final int ASK_BLUETOOTH = 72;
    private static final int ASK_ALERTS = 73;
    private static final UUID SERIAL_PORT = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
    private static final Pattern FILE_NAME = Pattern.compile("filename=\"?([^\";]+)\"?", Pattern.CASE_INSENSITIVE);

    private WebView web;
    private volatile String openLink = "";  // of a tapped message, until the page asks for it
    private DownloadManager.Request waiting;  // until Android 9 and older allow saving

    @Override
    public void initialize(CordovaInterface cordova, CordovaWebView webView) {
        super.initialize(cordova, webView);
        if (!(webView.getView() instanceof WebView)) return;
        web = (WebView) webView.getView();
        web.addJavascriptInterface(new Page(), "KKNative");
        web.setDownloadListener((url, agent, disposition, type, size) -> download(url, agent, disposition, type));
        tapped(cordova.getActivity().getIntent());
    }

    // ------------------------------------------------------------ messages in the notification bar (Alerts.java)

    private void tapped(Intent intent) {
        if (intent == null || (intent.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0) return;
        String link = intent.getStringExtra(Alerts.LINK);
        if (link == null) return;
        intent.removeExtra(Alerts.LINK);
        openLink = link;
    }

    @Override
    public void onNewIntent(Intent intent) {
        tapped(intent);
        if (!openLink.isEmpty()) alerts("open()");
    }

    @Override
    public void onResume(boolean multitasking) {
        Alerts.appOpen = true;
    }

    @Override
    public void onPause(boolean multitasking) {
        Alerts.appOpen = false;
        CookieManager.getInstance().flush();  // the background job needs the sign-in
        Alerts.soon(cordova.getActivity().getApplicationContext(), 3000);  // the numbers after the last bill
    }

    /** Tells static/js/phone-alerts.js something. */
    private void alerts(String call) {
        cordova.getActivity().runOnUiThread(() -> web.evaluateJavascript("window.KK && KK.alerts && KK.alerts." + call, null));
    }

    private void say(String text) {
        cordova.getActivity().runOnUiThread(() -> Toast.makeText(cordova.getActivity(), text, Toast.LENGTH_LONG).show());
    }

    private void download(String url, String agent, String disposition, String type) {
        try {
            Uri uri = Uri.parse(url);
            if (!"https".equals(uri.getScheme())) return;
            Matcher m = FILE_NAME.matcher(disposition == null ? "" : disposition);
            String name = safeName(m.find() ? m.group(1) : URLUtil.guessFileName(url, disposition, type));
            DownloadManager.Request r = new DownloadManager.Request(uri);
            r.setTitle(name);
            r.setMimeType(type);
            String cookies = CookieManager.getInstance().getCookie(url);  // the shop's sign-in
            if (cookies != null) r.addRequestHeader("Cookie", cookies);
            if (agent != null) r.addRequestHeader("User-Agent", agent);
            r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P && !cordova.hasPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)) {
                waiting = r;
                cordova.requestPermission(this, ASK_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE);
                return;
            }
            enqueue(r);
        } catch (Exception e) {
            Log.w(TAG, "download failed", e);
            say("Download nahi hua. Phir koshish karo.");
        }
    }

    private void enqueue(DownloadManager.Request r) {
        ((DownloadManager) cordova.getActivity().getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(r);
        say("Download ho raha hai. File phone ke Downloads folder me milegi.");
    }

    @Override
    public void onRequestPermissionResult(int code, String[] permissions, int[] results) {
        if (code == ASK_BLUETOOTH) {  // when refused the page keeps its own explanation
            if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) page("permission()");
            return;
        }
        if (code == ASK_ALERTS) {
            alerts("answer()");
            return;
        }
        if (code != ASK_STORAGE || waiting == null) return;
        DownloadManager.Request r = waiting;
        waiting = null;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) enqueue(r);
        else say("File save karne ki ijazat nahi mili.");
    }

    /** Tells static/js/printer.js something. */
    private void page(String call) {
        cordova.getActivity().runOnUiThread(() -> web.evaluateJavascript("window.KKPrinter && KKPrinter." + call, null));
    }

    private BluetoothAdapter bluetooth() {
        BluetoothManager m = (BluetoothManager) cordova.getActivity().getSystemService(Context.BLUETOOTH_SERVICE);
        return m == null ? null : m.getAdapter();
    }

    private boolean mayUseBluetooth() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.S || cordova.hasPermission(Manifest.permission.BLUETOOTH_CONNECT);
    }

    /** Headphones, watches and phones are paired too, but never print. */
    private static boolean mayPrint(BluetoothDevice d) {
        BluetoothClass c = d.getBluetoothClass();
        if (c == null) return true;
        switch (c.getMajorDeviceClass()) {
            case BluetoothClass.Device.Major.AUDIO_VIDEO:
            case BluetoothClass.Device.Major.PHONE:
            case BluetoothClass.Device.Major.COMPUTER:
            case BluetoothClass.Device.Major.WEARABLE:
                return false;
            default:
                return true;
        }
    }

    /** Some cheap printers only accept the connection without encryption. */
    private static BluetoothSocket connect(BluetoothDevice d) throws IOException {
        BluetoothSocket s = d.createRfcommSocketToServiceRecord(SERIAL_PORT);
        try {
            s.connect();
            return s;
        } catch (IOException first) {
            s.close();
            s = d.createInsecureRfcommSocketToServiceRecord(SERIAL_PORT);
            try {
                s.connect();
                return s;
            } catch (IOException second) {
                s.close();
                throw second;
            }
        }
    }

    private String send(String mac, byte[] data) {
        if (!mayUseBluetooth()) return "ask";
        BluetoothAdapter a = bluetooth();
        if (a == null || !a.isEnabled()) return "off";
        try (BluetoothSocket s = connect(a.getRemoteDevice(mac)); OutputStream out = s.getOutputStream()) {
            for (int i = 0; i < data.length; i += 1024) out.write(data, i, Math.min(1024, data.length - i));
            out.flush();
            // Closing at once would cut off what the printer has not printed yet.
            Thread.sleep(Math.min(8000, 500 + data.length / 20));
            return "ok";
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "connect";
        } catch (IOException | RuntimeException e) {
            Log.w(TAG, "printer failed", e);
            return "connect";
        }
    }

    private static String safeName(String name) {
        String n = name.replaceAll("[^\\w .()-]", "_").trim();
        return n.isEmpty() || n.startsWith(".") ? "kirana-konnect" + n : n;
    }

    /** Runs on a background thread of the WebView. */
    private class Page {
        /**
         * The number of this app, so that a page can say when a newer one is ready.
         * 0: the Play Store installed it and also updates it.
         */
        @JavascriptInterface
        @SuppressWarnings("deprecation")  // the newer calls need Android 9 and 11
        public int version() {
            try {
                PackageManager pm = cordova.getActivity().getPackageManager();
                String app = cordova.getActivity().getPackageName();
                if ("com.android.vending".equals(pm.getInstallerPackageName(app))) return 0;
                return pm.getPackageInfo(app, 0).versionCode;
            } catch (PackageManager.NameNotFoundException | RuntimeException e) {
                Log.w(TAG, "version unknown", e);
                return 0;
            }
        }

        @JavascriptInterface
        public void print(String title) {
            cordova.getActivity().runOnUiThread(() -> {
                try {
                    PrintManager pm = (PrintManager) cordova.getActivity().getSystemService(Context.PRINT_SERVICE);
                    pm.print(title, web.createPrintDocumentAdapter(title), new PrintAttributes.Builder().build());
                } catch (Exception e) {
                    Log.w(TAG, "print failed", e);
                    say("Is phone me print nahi ho pa raha.");
                }
            });
        }

        /**
         * {"state": "ok" | "off" | "ask", "list": [{"mac", "name"}]} of the paired
         * printers. "ask": the phone is asking the user now; page("permission()") follows.
         */
        @JavascriptInterface
        public String printers() throws JSONException {
            JSONArray list = new JSONArray();
            String state = "ok";
            if (!mayUseBluetooth()) {
                state = "ask";
                cordova.getActivity().runOnUiThread(() -> cordova.requestPermission(KKNative.this, ASK_BLUETOOTH, Manifest.permission.BLUETOOTH_CONNECT));
            } else {
                BluetoothAdapter a = bluetooth();
                if (a == null || !a.isEnabled()) state = "off";
                else for (BluetoothDevice d : a.getBondedDevices())
                    if (mayPrint(d)) list.put(new JSONObject().put("mac", d.getAddress()).put("name", d.getName()));
            }
            return new JSONObject().put("state", state).put("list", list).toString();
        }

        /** Sends finished printer bytes; the result comes as KKPrinter.answer(state). */
        @JavascriptInterface
        public void printRaw(String mac, String base64) {
            cordova.getThreadPool().execute(() -> {
                String state;
                try {
                    state = send(mac, Base64.decode(base64, Base64.DEFAULT));
                } catch (RuntimeException e) {
                    Log.w(TAG, "bad printer data", e);
                    state = "connect";
                }
                page("answer('" + state + "')");
            });
        }

        /** The plan of this phone, see phone-alerts.js and Alerts.java. */
        @JavascriptInterface
        public void alertsSet(String json) {
            try {
                Alerts.set(app(), json);
            } catch (JSONException | RuntimeException e) {
                Log.w(TAG, "bad plan", e);
            }
        }

        @JavascriptInterface
        public void alertsClear() {
            Alerts.clear(app());
        }

        /** "on", "ask" or "off" (the person refused twice, or switched it off in the phone's settings). */
        @JavascriptInterface
        public String alertsState() {
            String state = Alerts.state(app());
            return state.equals("ask") && asked() && !cordova.getActivity().shouldShowRequestPermissionRationale(NOTIFY) ? "off" : state;
        }

        /** Asks the phone; the page hears answer(). "settings": Android does not ask again, so its settings open. */
        @JavascriptInterface
        public String alertsAsk() {
            String state = alertsState();
            if (state.equals("on")) return state;
            if (state.equals("ask")) {
                app().getSharedPreferences("kk_alerts_asked", Context.MODE_PRIVATE).edit().putBoolean("yes", true).apply();
                cordova.getActivity().runOnUiThread(() -> cordova.requestPermission(KKNative.this, ASK_ALERTS, NOTIFY));
                return "ask";
            }
            Intent settings = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                    ? new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, app().getPackageName())
                    : new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + app().getPackageName()));
            cordova.getActivity().runOnUiThread(() -> cordova.getActivity().startActivity(settings));
            return "settings";
        }

        @JavascriptInterface
        public void alertsTest(String json) {
            try {
                Alerts.post(app(), new JSONObject(json), null);
            } catch (JSONException | RuntimeException e) {
                Log.w(TAG, "bad message", e);
            }
        }

        /** Where a tapped message leads; asked once. */
        @JavascriptInterface
        public String alertsOpen() {
            String link = openLink;
            openLink = "";
            return link;
        }

        private static final String NOTIFY = "android.permission.POST_NOTIFICATIONS";

        private Context app() { return cordova.getActivity().getApplicationContext(); }

        private boolean asked() { return app().getSharedPreferences("kk_alerts_asked", Context.MODE_PRIVATE).getBoolean("yes", false); }

        /** One file into Downloads, also without internet. false: this Android is too old for it (then "share" helps). */
        @JavascriptInterface
        public boolean saveFile(String base64, String name, String type) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) return false;
            try {
                android.content.ContentValues v = new android.content.ContentValues();
                v.put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, safeName(name));
                v.put(android.provider.MediaStore.MediaColumns.MIME_TYPE, type);
                v.put(android.provider.MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri file = app().getContentResolver().insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                try (OutputStream out = app().getContentResolver().openOutputStream(file)) {
                    out.write(Base64.decode(base64, Base64.DEFAULT));
                }
                say("File phone ke Downloads folder me hai.");
                return true;
            } catch (Exception e) {
                Log.w(TAG, "save failed", e);
                return false;
            }
        }

        /** Opens "send with" (WhatsApp, Drive, printer apps...) for one file. */
        @JavascriptInterface
        public boolean share(String base64, String name, String type, String text) {
            try {
                File dir = new File(cordova.getActivity().getCacheDir(), "share");
                if (!dir.isDirectory() && !dir.mkdirs()) return false;
                File[] old = dir.listFiles();
                if (old != null) for (File f : old) if (System.currentTimeMillis() - f.lastModified() > 3600000L) f.delete();
                File file = new File(dir, safeName(name));
                try (FileOutputStream out = new FileOutputStream(file)) {
                    out.write(Base64.decode(base64, Base64.DEFAULT));
                }
                Uri uri = FileProvider.getUriForFile(cordova.getActivity(), cordova.getActivity().getPackageName() + ".kkshare", file);
                Intent send = new Intent(Intent.ACTION_SEND).setType(type.toLowerCase(Locale.ROOT))
                        .putExtra(Intent.EXTRA_STREAM, uri).putExtra(Intent.EXTRA_TEXT, text)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                send.setClipData(android.content.ClipData.newRawUri(name, uri));
                cordova.getActivity().runOnUiThread(() -> cordova.getActivity().startActivity(Intent.createChooser(send, name)));
                return true;
            } catch (Exception e) {
                Log.w(TAG, "share failed", e);
                return false;
            }
        }
    }
}
