// Runs one expression in the page of the app (WebView debugging port 9222).
(async () => {
    const pages = await (await fetch('http://127.0.0.1:9222/json')).json();
    const ws = new WebSocket(pages.find(p => p.type === 'page').webSocketDebuggerUrl);
    await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
    ws.onmessage = m => {
        const r = JSON.parse(m.data).result;
        console.log(String(r.exceptionDetails ? 'ERROR ' + r.exceptionDetails.exception.description : r.result.value));
        process.exit(r.exceptionDetails ? 1 : 0);
    };
    ws.send(JSON.stringify({ id: 1, method: 'Runtime.evaluate', params: { expression: process.argv[2], returnByValue: true } }));
    setTimeout(() => { console.error('no answer'); process.exit(1); }, 15000);
})().catch(e => { console.error(e.message || e); process.exit(1); });
