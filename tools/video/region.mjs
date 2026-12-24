// Asks Google for results as seen from the US, so the video doesn't show where it was made.
// node region.mjs PORT   (a Chrome with its own profile must be listening there)
const {webSocketDebuggerUrl} = await (await fetch(`http://127.0.0.1:${process.argv[2]}/json/version`)).json();
const ws = new WebSocket(webSocketDebuggerUrl);
let id = 0;
const send = (method, params = {}, sessionId) => ws.send(JSON.stringify({id: ++id, method, params, sessionId}));
const patterns = ['https://www.google.com/search*', 'https://lens.google.com/v3/upload*', 'https://translate.google.com/*'].map(urlPattern => ({urlPattern, resourceType: 'Document'}));
ws.onopen = () => send('Target.setAutoAttach', {autoAttach: true, waitForDebuggerOnStart: true, flatten: true});
ws.onclose = () => process.exit();
ws.onmessage = ({data}) => {
    const {method, params, sessionId} = JSON.parse(data);
    if (method === 'Target.attachedToTarget') {
        send('Fetch.enable', {patterns}, params.sessionId);
        send('Runtime.runIfWaitingForDebugger', {}, params.sessionId);
    } else if (method === 'Fetch.requestPaused') {
        const url = new URL(params.request.url);
        url.searchParams.set('gl', 'us');
        send('Fetch.continueRequest', {requestId: params.requestId, url: url.href}, sessionId);
    }
};
