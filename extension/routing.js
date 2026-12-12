// Runs in the claude.ai page before its own scripts (MAIN world). Pins the page's microphone and
// speaker to the virtual cables by device label, so no Windows default devices change.
// Device-label patterns arrive from agent.js as a JSON string in a 'duet-bridge-config' event.
(() => {
  if (window.__duetBridgeRouting) return;
  window.__duetBridgeRouting = true;
  let MIC_RE = /^VoiceMeeter Output/i, SPK_RE = /^VoiceMeeter Aux Input/i;
  const md = navigator.mediaDevices;
  let cache = null;
  document.addEventListener('duet-bridge-config', (e) => {
    try {
      const c = JSON.parse(e.detail);
      if (c.mic) MIC_RE = new RegExp(c.mic, 'i');
      if (c.spk) SPK_RE = new RegExp(c.spk, 'i');
      cache = null;
    } catch (_) { /* ignore malformed config */ }
  });
  async function ids() {
    if (cache) return cache;
    const ds = await md.enumerateDevices();
    const pick = (kind, re) => (ds.find(d => d.kind === kind && re.test(d.label)) || {}).deviceId || null;
    const r = { mic: pick('audioinput', MIC_RE), spk: pick('audiooutput', SPK_RE) };
    if (r.mic && r.spk) cache = r;
    return r;
  }
  // agent.js asks which cables were found (true/false only) and which audio devices exist (labels).
  document.addEventListener('duet-bridge-ask', async (e) => {
    let answer;
    try {
      if (e.detail === 'routing') {
        const r = await ids();
        answer = { mic: !!r.mic, spk: !!r.spk };
      } else if (e.detail === 'devices') {
        const ds = await md.enumerateDevices();
        answer = ds.filter(d => d.kind.startsWith('audio')).map(d => d.kind + ': ' + d.label);
      }
    } catch (err) { answer = { error: String(err && err.name) }; }
    document.dispatchEvent(new CustomEvent('duet-bridge-answer', { detail: JSON.stringify(answer) }));
  });
  const gum = md.getUserMedia.bind(md);
  md.getUserMedia = async (c) => {
    const { mic } = await ids();
    // Fail closed: without the cable, don't fall back to the room microphone.
    if (c && c.audio && !mic) throw new DOMException('duet-bridge: virtual cable microphone not found', 'NotFoundError');
    if (c && c.audio && mic) {
      const a = typeof c.audio === 'object' ? { ...c.audio } : {};
      a.deviceId = { exact: mic };
      // Phone audio arrives clean and echo-free over the cable; Chrome's processing only mangles it.
      a.echoCancellation = false; a.noiseSuppression = false; a.autoGainControl = true;
      c = { ...c, audio: a };
    }
    return gum(c);
  };
  // Subclass (not a stand-in function) so code that extends AudioContext keeps working.
  const AC = window.AudioContext;
  if (AC) {
    class RoutedAudioContext extends AC {
      constructor(opts) {
        const spk = cache && cache.spk;
        super(spk && !(opts && opts.sinkId) ? { ...(opts || {}), sinkId: spk } : opts);
        // Fail closed: without the cable, play to no device rather than this PC's speakers.
        if (!spk) ids().then(r => { if (this.setSinkId) this.setSinkId(r.spk || { type: 'none' }).catch(() => {}); });
      }
    }
    window.AudioContext = RoutedAudioContext;
  }
  // Media elements: start playing immediately; switch the output device alongside.
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    const spk = cache && cache.spk;
    if (spk && this.sinkId !== spk && this.setSinkId) this.setSinkId(spk).catch(() => {});
    else if (!spk) ids().then(r => { if (r.spk && this.sinkId !== r.spk) this.setSinkId(r.spk).catch(() => {}); });
    return play.apply(this, arguments);
  };
})();
