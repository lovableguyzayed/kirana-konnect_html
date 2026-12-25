package com.kiranakonnect.kk;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/**
 * The next message is due - or the phone was switched on, its clock was changed, or
 * the app was updated: Android forgets the alarms then, so they are set again.
 */
public class AlertsClock extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Context c = context.getApplicationContext();
        if (Alerts.store(c).getString("origin", "").isEmpty()) return;
        String cookie = Alerts.cookie(c);
        PendingResult done = goAsync();
        new Thread(() -> {
            try {
                Alerts.fetch(c, cookie, 3500);  // Android gives an alarm about ten seconds
                Alerts.show(c, false, false);
                Alerts.next(c);
            } finally {
                done.finish();
            }
        }).start();
    }
}
