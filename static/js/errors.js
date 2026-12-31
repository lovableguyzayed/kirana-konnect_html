/*
 * Kirana Konnect - tells the server when a screen breaks on somebody's phone.
 * Loaded first, so that a broken file of the app is noticed too. Sends the
 * error, the file and line and the screen; the server removes numbers and
 * names (record_error in app.py). At most 3 per opened screen.
 */
(function () {
    'use strict';
    var sent = {}, n = 0;
    function tell(text, file, line, col) {
        try {
            text = String(text || '');
            var id = text + line;
            if (!text || n >= 3 || sent[id] || /^Script error/.test(text) || !navigator.sendBeacon) return;
            sent[id] = 1; n++;
            navigator.sendBeacon('/api/client-error', new Blob([JSON.stringify({ text: text.slice(0, 300), file: String(file || '').split('?')[0].split('/').pop(), line: line || 0, col: col || 0, screen: location.pathname })], { type: 'application/json' }));
        } catch (e) {}
    }
    window.addEventListener('error', function (e) { if (e.message) tell(e.message, e.filename, e.lineno, e.colno); });
    window.addEventListener('unhandledrejection', function (e) {
        var r = e.reason || {}, m = String(r.message || r);
        // No internet, or a "no" from the server that was already shown: not a fault of the app.
        if (r.offline || r.data || r.name === 'AbortError' || /Failed to fetch|NetworkError|Load failed|Transition was (aborted|skipped)/.test(m)) return;
        var at = /([^/\s(]+?)(?:\?\S*?)?:(\d+):(\d+)/.exec(r.stack || '') || [];
        tell(m, at[1], Number(at[2]), Number(at[3]));
    });
})();
