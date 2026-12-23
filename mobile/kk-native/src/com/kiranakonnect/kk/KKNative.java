package com.kiranakonnect.kk;

import android.Manifest;
import android.app.DownloadManager;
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

import java.io.File;
import java.io.FileOutputStream;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * What a WebView cannot do alone: save a file (bill PDF, backup, Excel), print,
 * and hand a PDF to WhatsApp. Pages see it as window.KKNative.
 */
public class KKNative extends CordovaPlugin {
    private static final String TAG = "KKNative";
    private static final int ASK_STORAGE = 71;
    private static final Pattern FILE_NAME = Pattern.compile("filename=\"?([^\";]+)\"?", Pattern.CASE_INSENSITIVE);

    private WebView web;
    private DownloadManager.Request waiting;  // until Android 9 and older allow saving

    @Override
    public void initialize(CordovaInterface cordova, CordovaWebView webView) {
        super.initialize(cordova, webView);
        if (!(webView.getView() instanceof WebView)) return;
        web = (WebView) webView.getView();
        web.addJavascriptInterface(new Page(), "KKNative");
        web.setDownloadListener((url, agent, disposition, type, size) -> download(url, agent, disposition, type));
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
        if (code != ASK_STORAGE || waiting == null) return;
        DownloadManager.Request r = waiting;
        waiting = null;
        if (results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) enqueue(r);
        else say("File save karne ki ijazat nahi mili.");
    }

    private static String safeName(String name) {
        String n = name.replaceAll("[^\\w .()-]", "_").trim();
        return n.isEmpty() || n.startsWith(".") ? "kirana-konnect" + n : n;
    }

    /** Runs on a background thread of the WebView. */
    private class Page {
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
