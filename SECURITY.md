# Security

Report a vulnerability privately through GitHub: the repository's **Security** tab, then **Report a vulnerability**. Please don't open a public issue for it.

A useful report says what an attacker needs, what they can then do, and how to reproduce it. What they need might be a device on your tailnet, another Windows account on the PC, a page on claude.ai, or the webhook URL. In scope is anything that could leak the claude.ai session, the SIP account or the config secrets, or let someone else start calls or send messages: the webhook receiver, the loopback control endpoint and its signing, the Chrome extension, and the setup scripts.

Bugs in Chrome, Voicemeeter, MicroSIP, Tailscale, the Pebble app or claude.ai belong with their makers.

Replies may be slow.
