// Runs in the claude.ai page, isolated from its scripts. Carries out the bridge's commands on the
// page: start/stop voice mode, report whether it is on, type and send a message.
// It reads button labels only; never conversation text, cookies or storage.
(() => {
  let cfg = null;

  // Keep the background worker awake while a Duet tab is open (reconnects if the worker restarts).
  let port = null;
  function connect() {
    try { port = chrome.runtime.connect({ name: 'duet-tab' }); } catch (_) { return; }  // extension reloaded
    port.onMessage.addListener((m) => { if (m.config) applyConfig(m.config); });
    port.onDisconnect.addListener(() => { port = null; setTimeout(connect, 1000); });
  }
  function applyConfig(c) {
    cfg = c;
    const send = () => document.dispatchEvent(new CustomEvent('duet-bridge-config',
      { detail: JSON.stringify({ mic: cfg.mic_label_regex, spk: cfg.speaker_label_regex }) }));
    send();
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', send, { once: true });
  }
  connect();
  setInterval(() => { try { port && port.postMessage({ ping: 1 }); } catch (_) {} }, 20000);

  // Accessible label, else the button's own text (only used to match the patterns; never sent anywhere).
  const label = (e) => (e.getAttribute('aria-label') || e.getAttribute('title') || e.innerText || '').trim();
  const visible = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  function find(patterns) {
    const els = [...document.querySelectorAll('button, [role="button"]')];
    for (const p of patterns || []) {
      const re = new RegExp(p, 'i');
      const hit = els.find(e => visible(e) && !e.disabled && re.test(label(e)));
      if (hit) return hit;
    }
    return null;
  }
  function click(el) {
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect();
    const at = { bubbles: true, cancelable: true, composed: true, view: window,
                 clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0 };
    el.dispatchEvent(new PointerEvent('pointerdown', { ...at, pointerType: 'mouse', isPrimary: true }));
    el.dispatchEvent(new MouseEvent('mousedown', at));
    el.dispatchEvent(new PointerEvent('pointerup', { ...at, pointerType: 'mouse', isPrimary: true }));
    el.dispatchEvent(new MouseEvent('mouseup', at));
    el.click();
    return label(el);
  }
  function ask(what) {
    return new Promise((resolve) => {
      const on = (e) => { document.removeEventListener('duet-bridge-answer', on); resolve(JSON.parse(e.detail)); };
      document.addEventListener('duet-bridge-answer', on);
      document.dispatchEvent(new CustomEvent('duet-bridge-ask', { detail: what }));
      setTimeout(() => { document.removeEventListener('duet-bridge-answer', on); resolve(null); }, 3000);
    });
  }
  const micAllowed = () => !document.permissionsPolicy || document.permissionsPolicy.allowsFeature('microphone');
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));

  async function run(cmd, args) {
    if (!cfg) return { error: 'no config yet' };
    switch (cmd) {
      case 'status':
        return { active: !!find(cfg.stop_button_regex), page_ok: micAllowed(),
                 start_available: !!find(cfg.start_button_regex) };
      case 'start': {
        if (!micAllowed()) return { clicked: null, page_ok: false };
        if (find(cfg.stop_button_regex)) return { clicked: null, already: true };
        const deadline = Date.now() + (cfg.start_timeout_s || 8) * 1000;
        while (Date.now() < deadline) {
          const b = find(cfg.start_button_regex);
          if (b) return { clicked: click(b) };
          await sleep(250);
        }
        return { clicked: null };
      }
      case 'stop': {
        const b = find(cfg.stop_button_regex);
        if (b) return { clicked: click(b) };
        document.activeElement && document.activeElement.dispatchEvent(
          new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
        return { clicked: null };
      }
      case 'send': {
        const box = [...document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]')]
          .find(e => e.getAttribute('aria-label') === cfg.composer_label);
        if (!box) return { sent: false, why: 'message box not found' };
        box.scrollIntoView({ block: 'center' });
        box.focus();
        document.execCommand('selectAll', false);          // replace any draft rather than append to it
        document.execCommand('insertText', false, String(args.text || ''));
        await sleep(200);
        const b = find(cfg.send_button_regex);
        if (!b) return { sent: false, why: 'Send button not found' };
        click(b);
        return { sent: true };
      }
      case 'routing':
        return { page_ok: micAllowed(), cables: await ask('routing') };
      case 'devices':
        return { devices: await ask('devices') };
      case 'probe': {
        const re = /voice|mic|stop|end|mute|speak|talk|listen|hang|sound|wave|audio|call|pause|send/i;
        return { buttons: [...document.querySelectorAll('button, [role="button"]')].filter(visible)
          .map(e => (e.getAttribute('aria-label') || e.getAttribute('title') || '').trim())
          .filter(l => re.test(l)) };
      }
      default:
        return { error: 'unknown command' };
    }
  }

  chrome.runtime.onMessage.addListener((m, _sender, reply) => {
    if (!m || !m.duetBridge) return false;
    if (m.config) applyConfig(m.config);
    run(m.cmd, m.args || {}).then(reply, (e) => reply({ error: String(e) }));
    return true;   // async reply
  });
})();
