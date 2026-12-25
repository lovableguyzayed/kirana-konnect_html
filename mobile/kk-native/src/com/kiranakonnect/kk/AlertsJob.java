package com.kiranakonnect.kk;

import android.app.job.JobParameters;
import android.app.job.JobService;

/** Fetches a new plan in the background, with time enough for a server that sleeps. */
public class AlertsJob extends JobService {
    @Override
    public boolean onStartJob(JobParameters p) {
        String cookie = Alerts.cookie(this);
        boolean back = p.getJobId() == Alerts.JOB_BACK;
        new Thread(() -> {
            if (!back) Alerts.fetch(getApplicationContext(), cookie, 90000);
            Alerts.show(getApplicationContext(), true, back);
            if (back && Alerts.appOpen) Alerts.back(getApplicationContext());  // the app is open and sends them itself: look again
            Alerts.next(getApplicationContext());
            jobFinished(p, false);
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters p) {
        return true;  // the internet went away: again later
    }
}
