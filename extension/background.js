// Asks the local bridge for commands (long poll) and hands them to the Duet tab.
// Talks only to http://127.0.0.1:<port>; the port and token come from bridge-config.json,
// which the bridge writes into this folder at startup (git-ignored).
let running = false;

async function loadConfig() {
  const r = await fetch(chrome.runtime.getURL('bridge-config.json'), { cache: 'no-store' });
  return r.json();
}

const enc = new TextEncoder();
const hex = (buf) => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
let keyCache = { token: null, key: null };

async function mac(token, ...parts) {
  if (keyCache.token !== token) {
    keyCache = { token, key: await crypto.subtle.importKey('raw', enc.encode(token),
      { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']) };
  }
  return hex(await crypto.subtle.sign('HMAC', keyCache.key, enc.encode(parts.join('\n'))));
}

// Signed request to the bridge (the token is never sent); the reply must be signed by the bridge.
async function bridgeCall(cfg, path, payload) {
  const body = JSON.stringify(payload || {});
  const ts = String(Math.floor(Date.now() / 1000));
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  const r = await fetch(`http://127.0.0.1:${cfg.port}${path}`, {
    method: 'POST', body,
    headers: { 'Content-Type': 'application/json', 'X-Bridge-Ts': ts, 'X-Bridge-Nonce': nonce,
               'X-Bridge-Sig': await mac(cfg.token, 'req', ts, nonce, path, body) } });
  const text = await r.text();
  const want = await mac(cfg.token, 'resp', nonce, String(r.status), text);
  if (r.headers.get('X-Bridge-Sig') !== want) throw new Error('reply not signed by the bridge');
  return { status: r.status, json: text ? JSON.parse(text) : null };
}

async function duetTab(cfg, open) {
  const want = new URL(cfg.duet_url);
  const tabs = await chrome.tabs.query({ url: want.origin + '/*' });
  const tab = tabs.find(t => { try { const u = new URL(t.url); return u.origin === want.origin && u.pathname === want.pathname; }
                               catch (_) { return false; } });
  if (tab || !open) return tab;
  const t = await chrome.tabs.create({ url: cfg.duet_url, active: false });
  await new Promise(r => setTimeout(r, 8000));
  return t;
}

async function execute(cfg, job) {
  const tab = await duetTab(cfg, job.cmd === 'start' || job.cmd === 'send');
  if (!tab) return { error: 'no Duet tab open' };
  try {
    return await chrome.tabs.sendMessage(tab.id, { duetBridge: true, cmd: job.cmd, args: job.args, config: cfg.duet });
  } catch (e) {
    return { error: 'tab not ready: ' + e.message };
  }
}

async function loop() {
  if (running) return;
  running = true;
  try {
    while (true) {
      let cfg;
      try { cfg = await loadConfig(); } catch (_) { await new Promise(r => setTimeout(r, 5000)); continue; }
      let job = null;
      try {
        const r = await bridgeCall(cfg, '/ext/poll');
        if (r.status === 200) job = r.json;
        else if (r.status !== 204) await new Promise(r2 => setTimeout(r2, 5000));
      } catch (_) {
        await new Promise(r => setTimeout(r, 3000));   // bridge not running, or not the bridge
        continue;
      }
      if (!job || typeof job.id !== 'number') continue;
      const result = await execute(cfg, job);
      try { await bridgeCall(cfg, '/ext/result', { id: job.id, result }); } catch (_) { /* bridge went away */ }
    }
  } finally {
    running = false;
  }
}

chrome.runtime.onConnect.addListener(async (port) => {
  if (port.name !== 'duet-tab') return;
  try {
    const cfg = await loadConfig();
    port.postMessage({ config: cfg.duet });
  } catch (_) { /* bridge has not written its config yet */ }
  port.onMessage.addListener(() => {});
  loop();
});
chrome.runtime.onStartup.addListener(loop);
chrome.runtime.onInstalled.addListener(loop);
chrome.alarms.create('duet-bridge', { periodInMinutes: 0.5 });   // restarts the loop if the worker was stopped
chrome.alarms.onAlarm.addListener(loop);
loop();
