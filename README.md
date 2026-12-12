# duet-bridge

Double-click a **Pebble Index 01** ring, and a few seconds later your iPhone rings, even locked and in Do Not Disturb (once its number is an allowed contact in your Focus). Answer from your headphones or watch and you're in a voice conversation with **Claude Duet**. Hang up, and voice mode stops. Double-click-and-hold instead, and what you said is sent to Duet as a message, with no call.

Why: iOS won't let any app start Duet's voice mode from the background or while locked. A phone call can do both. So a Windows PC runs Duet in Chrome and phones you, with the call audio patched into Duet through virtual audio cables.

> **Unofficial.** This project is not affiliated with Anthropic or Core Devices.
> - **It automates the claude.ai web page** (clicking "Talk with Claude", typing messages). Anthropic's Consumer Terms restrict automated access to their services, and breaking them can get an account restricted. Read them and decide for yourself.
> - **It can break without warning** whenever the page changes.
> - **It's a personal tool:** use it with your own account only.

**Before you start:**
- **Costs:** a SIP phone number, typically about $1 a month plus cents per minute, prepaid. Voicemeeter Banana is donationware.
- **Devices:** an iPhone (Android is untested), a Pebble Index 01, and a Windows PC that stays on with sleep turned off.
- **Time:** roughly 1–2 hours, including editing a softphone settings file by hand.
- **What it changes on your PC:**
  - installs Voicemeeter's audio driver
  - adds a Windows Firewall rule for one port, tailnet only
  - restricts this folder's permissions to your account
  - adds a separate Chrome profile with an unpacked extension that changes how claude.ai pages pick audio devices
  - optionally, a login item
  
  [Uninstall](#uninstall) undoes each.

```
 ring ──▶ Pebble app (iPhone) ──signed webhook over Tailscale──▶ bridge on Windows PC (100.x.y.z:8765)
                                                                   │
               ┌───────────────────────────────────────────────────┴───────────────────┐
               ▼                                                                       ▼
   Chrome, dedicated profile, claude.ai/duet                           MicroSIP softphone ──SIP/TLS──▶ your SIP provider ──▶ your phone number
   duet-bridge extension ◀─ commands (127.0.0.1) ─ bridge                ▲ mic  = VoiceMeeter Aux Output (B2)
     mic     ◀── VoiceMeeter Output (B1) ◀── VAIO strip ◀── call audio ──┘ spkr = VoiceMeeter Input (VAIO)
     speaker ──▶ VoiceMeeter Aux Input (AUX strip) ──▶ B2 ─────────────────┘
```

In words: on a ring press, the softphone dials your mobile and Chrome starts Duet's voice mode. Two one-way virtual cables carry the sound: your voice from the call into Duet's microphone, and Duet's voice into the call.

Python standard library only; nothing is pip-installed. Only one setup has been tested: Windows 11, Python 3.14, Chrome 158, Voicemeeter Banana, MicroSIP 3.23 and voip.ms, with an iPhone and the Pebble app 2.2.

## What happens

| Ring gesture | Pebble app action | Result |
|---|---|---|
| Double click (or triple click) | Send to webhook | The PC calls your phone. Voice mode starts in Duet. Answering puts you in the conversation. |
| Double click & hold (optional, off by default) | Send to webhook, payload "Transcription only" | The app's transcription is typed into Duet's message box and sent. No call. Turn on with `message_triggers` (see [Message mode](#message-mode)). |
| Hold (suggestion) | The Pebble app's own Local or Index agent | Quick phone actions like reminders and timers. Not involved with this bridge. |

During a call:
- **No answer within 25 s:** the bridge hangs up and stops voice mode.
- **You hang up:** voice mode stops.
- **Duet ends voice mode:** the bridge hangs up.
- **"Answered" in under 3 s:** that's voicemail, not you (for example, when Focus silenced the call), so the bridge hangs up.
- **Another click during a call:** ignored.
- **Duet's voice mode never comes up within 20 s of answering**, the call passes 1 hour, or neither side makes a sound for 5 minutes (which also covers a lost hang-up report): the bridge hangs up.
- **Rate limits:** at most 10 calls an hour, 15 s apart, and 20 messages an hour.

Measured latency: the Pebble app takes 2.5–5 s to deliver the webhook, then the phone rings 1–2 s later.

## Requirements

- **A Windows 10/11 PC** that stays on. It will run Chrome, Voicemeeter, MicroSIP and the bridge.
- **Python 3.11+** (`py` launcher).
- **Google Chrome.**
- **Voicemeeter Banana** (donationware, vb-audio.com). It provides the two one-way virtual cables. Standard Voicemeeter lacks the AUX strip and the B2 bus.
- **MicroSIP**, portable, from microsip.org. Free, scriptable from the command line, and supports TLS/SRTP.
- **A SIP provider with a phone number (DID)** that can call your mobile, such as voip.ms. This costs money, usually about $1 a month plus cents per minute. A call from a real number can ring a locked iPhone through Focus like any allowed contact; a SIP app on the iPhone itself depends on its maker's push service to ring at all.
- **Tailscale** on the PC and the phone.
- **A Pebble Index 01 ring** and the Pebble app.
- **A Claude plan with Duet**, signed in once in the bridge's own Chrome profile.

### Terms used here
- **SIP:** the protocol internet phone calls use. A **SIP provider** connects them to the phone network; a **softphone** (MicroSIP) is a phone app on the PC.
- **DID:** a phone number you rent from the SIP provider. It's the number your iPhone sees calling.
- **TLS / SRTP:** encryption for the call's signalling and its audio.
- **POP:** one of the provider's servers. Restricting the account to one makes a stolen password less useful.
- **Virtual cable:** a fake audio device; what one app plays into it, another app hears as a microphone.
- **Strip / bus (Voicemeeter):** a strip is an input, a bus is an output. B1 and B2 are virtual outputs; A1 is a hardware output.
- **Tailscale / tailnet / Taildrop:** a private network between your own devices; Taildrop sends files across it.
- **Focus:** iOS's Do Not Disturb modes, each with its own list of who may ring through.
- **HMAC:** a signature that proves a request was made with the shared secret and wasn't changed.

## Setup

All commands run in a terminal opened in the project folder.

### 0. Get the code and connect Tailscale
1. Clone the repo (`git clone <repo URL>`), or download and unzip it, then `cd duet-bridge`.
2. Install Tailscale on the PC and the iPhone and sign in to the same tailnet on both.
3. In Windows power settings, set sleep to **Never** when plugged in.

### 1. Config
```
py -3 scripts\init_config.py
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\lock-down.ps1
```
Windows blocks unsigned scripts by default, so each `.ps1` here is run with `-ExecutionPolicy Bypass` for that one run only. Read a script before you run it.

1. `init_config.py` creates `config.toml` with a random webhook secret, URL path and control token.
2. `lock-down.ps1` restricts the folder to your Windows account. Files added later, such as MicroSIP in step 3, inherit the restriction. See [Security](#security-and-privacy) for why that matters.
3. Fill in `[phone] call_uri` later, in step 3.

### 2. Voicemeeter
Install Voicemeeter Banana from vb-audio.com, then **restart Windows** so its audio drivers load. The bridge finds it in its default folder, or wherever its installer registered it (set `VOICEMEETER_DIR` otherwise). Then run:
```
py -3 scripts\voicemeeter_setup.py
```
It starts Voicemeeter, sets this routing and checks that audio actually flows:

| Strip | Carries | Routed to |
|---|---|---|
| VAIO ("VoiceMeeter Input") | Incoming call audio | B1 only, which is Duet's mic |
| AUX ("VoiceMeeter Aux Input") | Duet's voice | B2 only, which is the softphone's mic |
| Hardware inputs | Your PC's own mics | Nothing |
| A1 bus | Muted. It only provides the engine's clock (see [Troubleshooting](#troubleshooting)). | — |

Your Windows default sound devices are not changed.

### 3. SIP account and MicroSIP
1. **At your SIP provider**, rent a number and create a **sub-account** just for this. Any SIP provider with TLS works; these are the steps on voip.ms:
   1. Sign up and add a prepaid balance. Don't turn on automatic recharge: a small balance caps what a stolen password can cost.
   2. Order a DID. Pick a number in an area code that doesn't get much spam (some carriers flag numbers from heavily spammed area codes).
      - **CallerID Name Lookup:** No thanks
      - **DID POP:** a server near you. Note its name, such as `newyork1.voip.ms`; you'll use it three times below.
      - **Routing:** System → Hangup, so nobody can call in.
   3. Go to **Sub Accounts → Create Sub Account**:
      - **Protocol:** SIP. **Authentication type:** User/Password.
      - **Device type:** ATA device, IP Phone or Softphone
      - **CallerID Number:** Use one of my DIDs → the number you ordered
      - **Allow International Calls:** No
      - **Record Calls:** No. **Call Transcription:** No.
      - **Allowed Codecs:** G.711U and G.722 only
      - **Encrypted SIP Traffic:** Yes. Without it MicroSIP's TLS login fails, reporting a wrong password.
      - **Security → Enable POP Restriction**, set to the same server as the DID
      - **Internal Extension:** leave empty
      
      Note the full username it shows (your account number, an underscore and the name you chose).
2. **Unzip portable MicroSIP** to `tools\MicroSIP\`.
3. **Add the account in MicroSIP:**
   - **Server and domain:** your provider's server (on voip.ms, the one server you restricted the sub-account to, such as `newyork1.voip.ms`)
   - **Username:** the sub-account
   - **Password:** type it into MicroSIP yourself. MicroSIP stores it in `tools\MicroSIP\MicroSIP.ini`, inside this folder; git ignores that file, and the lock-down keeps other accounts out of it.
   - **Transport:** TLS
   - **Media encryption:** SRTP mandatory
   - **ICE:** off
4. **MicroSIP Settings:**
   - **Speakers and Ringing device:** `VoiceMeeter Input`
   - **Microphone:** `VoiceMeeter Aux Output`
   - **Echo cancellation, noise suppression, VAD:** off
   - **Codecs:** G.722, then G.711 u-law
   - **Deny incoming calls:** all
5. **Add the hooks:** exit MicroSIP, then add these two lines under `[Settings]` in `tools\MicroSIP\MicroSIP.ini`. That file is UTF-16, so edit it in Notepad. Get your `pythonw.exe` path with `py -3 -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"`. The doubled quote at the start is how MicroSIP expects a command with quoted parts:
   ```
   cmdCallStart=""C:\path\to\pythonw.exe" "C:\path\to\duet-bridge\scripts\sip_event.py" answered"
   cmdCallEnd=""C:\path\to\pythonw.exe" "C:\path\to\duet-bridge\scripts\sip_event.py" ended"
   ```
6. **Set `call_uri`** in `config.toml` to **your own mobile number** at your provider's server, for example `sip:1NXXNXXXXXX@newyork1.voip.ms` (North America: 1 + 10 digits).
7. **On the iPhone:**
   - Save the DID as a contact.
   - In each Focus you use, set **Allow calls from → Allowed People Only** and add that contact. Calls from it then ring in your headphones and are silent on the phone when it's on Silent.
   - Emergency Bypass on the contact also works, but it rings out loud.
8. **Test it:**
   ```
   py -3 -m bridge --no-webhook
   py -3 scripts\sip_event.py trigger
   ```
   The locked phone should ring. Duet isn't set up yet, so if you answer you'll hear silence and the bridge hangs up after 20 s.

### 4. Duet in Chrome
1. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start-chrome.ps1`. It opens a **separate** Chrome profile in `%LOCALAPPDATA%\duet-bridge\chrome-profile`.
2. Sign in to claude.ai in that window and open Duet. Solve the Cloudflare check if one appears.
3. Install the extension in that window: `chrome://extensions` → turn on **Developer mode** → **Load unpacked** → pick the `extension` folder. Then reload the Duet tab.
4. Start voice mode once by hand and allow the microphone, then end it.
5. Start the bridge in a second terminal with `py -3 -m bridge --no-webhook` (the webhook needs step 5), then check:
   - `py -3 -m bridge.duet routing`: both cables found
   - `py -3 -m bridge.duet start`, then `py -3 -m bridge.duet stop`

The extension sets up the audio routing in the page, clicks Duet's buttons and reports whether voice mode is on. It gets its commands from the bridge on 127.0.0.1, with the control token. At startup, that token and the `[duet]` settings are written to `extension\bridge-config.json` (git-ignored). When the buttons aren't found, `py -3 -m bridge.duet probe` lists the labels of the page's voice controls; put the right ones in `[duet]` in `config.toml` and restart the bridge.

### 5. Ring webhook
1. **Check Tailscale** is connected on the PC and the phone (step 0).
2. **Open the webhook port**, from an admin PowerShell. This allows tailnet addresses only, on the Tailscale adapter only:
   ```
   New-NetFirewallRule -DisplayName "duet-bridge webhook (tailnet only)" -Direction Inbound -Protocol TCP -LocalPort 8765 -RemoteAddress 100.64.0.0/10 -InterfaceAlias Tailscale -Action Allow
   ```
3. **Start the bridge:** `py -3 -m bridge`. If Windows Firewall asks about Python, choose **Cancel**: the rule above already allows exactly what's needed, and "Allow" would open the port more widely.
4. **Get the URL and secret onto the phone:** `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\send-webhook-to-phone.ps1 -Device <your-phone>`, with your phone's name as `tailscale status` lists it. This sends them with Taildrop, so you can paste them instead of typing.
5. **In the Pebble app**, go to Index → settings → Ring Button:
   - **Double click:** Send to webhook. Enter the URL, turn on signed requests and paste the secret.
   - **Double click & hold** (only if you turn on message mode): the same, with payload "Transcription only".
   
   Paste the secret into every gesture you use: the app stores one per gesture, and with signing on and the secret empty it sends nothing.
6. **Optional:** set `allowed_peers` in `config.toml` to your phone's Tailscale IP, so other devices on your tailnet are refused.
7. **Test:** use "Send test event" (the log shows `test event OK`), then a real double-click.

### 6. Start at login
```
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1          # -Remove to undo
```
This adds a shortcut to your Startup folder (per user, no admin). It runs `scripts\autostart.ps1`, which starts, in order:
1. Voicemeeter, with routing and an audio check
2. MicroSIP, minimized
3. the Duet Chrome window, with its audio routing
4. the bridge, hidden (`pythonw`), which waits up to 10 minutes for Tailscale

Each step is logged to `logs\autostart.log`. Leave the Duet Chrome window open; minimizing it is fine.

## Security and privacy

To report a vulnerability, see [SECURITY.md](SECURITY.md).

**What's exposed, and to whom:**
- **Webhook (tailnet, TCP 8765).** It binds only to this PC's Tailscale address and only accepts peers on 100.64.0.0/10. Every request must pass all of these checks:
  - an HMAC-SHA256 signature over a timestamp, delivery id, trigger and body (signing is always on)
  - a timestamp within 5 minutes
  - a delivery id not seen before, so repeats are ignored
  - a press time in the body: under 20 s old for calls, so the app's late retries can't ring you, and under 10 minutes for messages. Requests without one are ignored.
  - optionally, a sender in `allowed_peers`
  
  The URL path is also secret. Other senders are refused before they get a thread. Bodies are capped at 2 MB and must arrive within 30 s. At most 8 connections are served at once, 4 per sender. Malformed requests get an error response instead of crashing the receiver.

  "Tailnet only" includes every device on your tailnet, plus any you've shared this PC with. `allowed_peers` narrows it to your phone.
- **Control endpoint (127.0.0.1:8766).** The MicroSIP hooks use it to report answer and hang-up, and the extension gets its commands there. Every request is signed with the control token, with a timestamp and a one-time nonce, and every reply is signed back. The token itself never crosses the connection, so a program that grabs the port while the bridge is down learns nothing it can reuse, and the extension ignores commands the bridge didn't sign. If something else already holds either port, the bridge refuses to start.
- **Chrome extension.** Chrome runs with no remote-control port. The duet-bridge extension has host access to claude.ai and 127.0.0.1 only, and acts only on commands signed by the bridge. If the virtual cables aren't found, it fails closed: the page's microphone request fails instead of using your room microphone, and Duet's voice goes to no device instead of your speakers. Anything that can read `config.toml` or `extension\bridge-config.json` can make it start or stop voice mode or send a message, so keep this folder private (see below).

### Message mode

With `message_triggers` set, anyone holding the webhook URL and secret can type any text into your Duet conversation, and Duet acts on it with your connectors. That's why it's off by default. To turn it on safely, keep the secret only in the Pebble app and set `allowed_peers`. A message replaces anything already typed in Duet's message box.

**Secrets and their files:**
- **`config.toml`:** the webhook secret, URL path and control token. The token is copied to `extension\bridge-config.json`.
- **MicroSIP's settings:** your SIP account.
- **The Chrome profile:** your claude.ai session.

The config and MicroSIP files are git-ignored. **Folders outside your user profile (such as `C:\dev`) often let every signed-in account read *and modify* them.** Another account could then read the secrets, or change the code that runs as you. Run `scripts\lock-down.ps1`; the bridge also warns at startup if `config.toml` is readable by others. The Chrome profile lives in your own `%LOCALAPPDATA%`.

**What's logged** (`logs\bridge.log`, rotated at 1 MB): event types, timings and message *lengths*. Never transcripts, URL paths, secrets or page content. The bridge never reads cookies, storage or conversation text from the page. It only reads button labels (a button's own text when it has no label) and device names.

**What leaves the PC, and to whom:**
- **Your SIP provider** sees call metadata, and can technically access call audio (SRTP is encrypted only between hops).
- **The Pebble app's transcription service** hears your hold-and-talk audio. If the app offers on-device transcription, that avoids it.
- **Anthropic** gets your conversation, as with any Duet use.

**SIP toll fraud.** A leaked SIP password can be used to run up charges. Mitigations:
- a prepaid balance with no auto-recharge
- a sub-account with international calls off
- the sub-account restricted to one server
- MicroSIP set to deny incoming calls

**Phone side.** Your phone needs to reach only the PC's port 8765. Tailscale ACLs can enforce that.

## Troubleshooting
- **"claude.ai isn't showing Duet (probably a Cloudflare check)":** claude.ai sometimes shows a "verify you are human" page, especially right after Chrome starts. Solve it in the Duet Chrome window. Until then the page has no microphone, so Duet can't hear calls.
- **Duet sounds garbled or drops words (Voicemeeter clock):** Voicemeeter's engine is paced by the A1 output device, and a bad clock silently drops audio.
  - **Virtual devices:** a virtual output (Steam Streaming, other virtual cables) as the clock lost about 29% of the audio in testing.
  - **Sleeping HDMI:** HDMI audio on a sleeping projector or TV stalls completely.
  
  `voicemeeter_setup.py` picks a real hardware output, or the ones in `[audio] clock_devices`. On every ring, it checks that audio really flows by saying the word "check" into the AUX cable, and switches devices if not. If you answer within a second you may hear that word. To measure the cables yourself: `py -3 scripts\vm_levels.py`, or `scripts\simulate_caller.ps1`, which speaks into the call-audio cable.
- **Duet misunderstands you:** the tab's mic runs with Chrome's echo cancellation and noise suppression off, because they mangle phone-quality audio. There's no echo to cancel anyway, since the cables are one-way.
- **The phone doesn't ring and you get a missed call or voicemail:** your Focus is silencing the caller. Allow the contact, and check the caller ID matches the saved number.
- **The click does nothing:** check the log. If no request arrived, the Pebble app didn't send one. Check the gesture's URL and secret.
- **The Pebble app's webhook sheet closes while you type:** that's Pebble app issue 524. Paste each field in one go.
- **"Talk with Claude" or "End conversation" not found:** the page changed. Run `py -3 -m bridge.duet probe` and update `[duet]` in `config.toml`.

## Files

| Path | Purpose |
|---|---|
| `bridge/receiver.py` | Webhook receiver: tailnet-only binding, signature, freshness and replay checks |
| `bridge/orchestrator.py` | The ring → call → answer or timeout → hang-up sequence, plus message mode |
| `bridge/duet.py` | Starts and stops voice mode and sends messages, through the extension. CLI: `status`, `start`, `stop`, `routing`, `probe`, `devices` |
| `bridge/extlink.py` | The bridge's side of the extension's command channel |
| `extension/` | The Chrome extension: audio routing, button clicks, status |
| `bridge/phone.py` | MicroSIP driver: dial and hang up |
| `bridge/control.py` | Loopback endpoint for the softphone hooks and the extension |
| `bridge/audio.py` | Reapplies and verifies the Voicemeeter routing on each ring |
| `scripts/` | Setup, autostart, Chrome launcher, the MicroSIP hook, diagnostics |
| `tests/` | `py -3 -m unittest discover -s tests -v` |

## Uninstall
1. `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install-autostart.ps1 -Remove`
2. Stop the bridge and MicroSIP, and close the Duet Chrome window.
3. Remove the firewall rule, from an admin PowerShell: `Remove-NetFirewallRule -DisplayName "duet-bridge webhook (tailnet only)"`
4. Delete `%LOCALAPPDATA%\duet-bridge` (the Chrome profile, with its claude.ai sign-in and the extension), then this folder.
5. Uninstall Voicemeeter from Windows' installed apps if nothing else uses it, and cancel the SIP number.

## Related work

Other projects that call you with an AI over a real phone line build their own voice pipeline from APIs (speech-to-text, a model, text-to-speech, or a realtime voice API). duet-bridge instead reuses the voice mode of the claude.ai web app you already use, and patches its audio into a SIP call with virtual cables.

**Phoning an AI**
- [call-me](https://github.com/ZeframLou/call-me): a Claude Code plugin that rings your phone when the agent needs you, over Telnyx or Twilio.
- [claude-phone](https://github.com/theNetworkChuck/claude-phone): a SIP/3CX voice interface for Claude Code, calling in both directions.
- [hey-claude-phone](https://github.com/magiak/hey-claude-phone): an old Android phone that opens the Claude app's voice mode on a wake word, by tapping its button the way this bridge does.
- [1-800-ChatGPT](https://help.openai.com/en/articles/10193193): OpenAI's own call-in line.

**Pebble Index 01 bridges**
- [ringbearer](https://github.com/MDB4241/ringbearer): the ring as push-to-talk into your assistant's Telegram chat.
- [pebble-agent-gateway](https://github.com/sarfata/pebble-agent-gateway): ring voice messages relayed to local agents, with replies sent as notifications.
- [Pebble's launch post](https://repebble.com/blog/meet-pebble-index-01-external-memory-for-your-brain) describes the webhook this bridge receives.

**Techniques**
- [AudioPick](https://github.com/rain-fighters/AudioPick) pins a page's audio output from a Chrome extension; see also [`AudioContext.setSinkId()`](https://developer.chrome.com/blog/audiocontext-setsinkid/).
- [Changes to remote debugging switches](https://developer.chrome.com/blog/remote-debugging-port) (Chrome 136) and the way bot checks spot DevTools-driven browsers ([rebrowser-patches](https://github.com/rebrowser/rebrowser-patches)) are why the bridge drives the page through an extension.
- The webhook checks follow [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks) and [Stripe's signature scheme](https://docs.stripe.com/webhooks): an HMAC over a timestamp, a delivery id and the body, a time window, and dedupe on the id.
- PagerDuty's [Emergency Bypass contact card](https://docs.pagerduty.com/get-started/mobile-app-settings) is the established form of "a real phone number that rings through Focus". Apple documents the mechanism under [allowed people for a Focus](https://support.apple.com/guide/iphone/allow-or-silence-notifications-for-a-focus-iph21d43af5b/ios).

## License

See [LICENSE](LICENSE).
