"""Trigger -> start Duet voice + ring the phone -> answered / no answer / hung up.

States: idle -> ringing -> in_call -> idle
  * trigger while idle: start voice (or wait for the answer, per config) and dial.
  * no answer within ring_timeout_s: hang up and stop voice.
  * call ends (either side): stop voice. Duet ending voice mode: hang up.
Safety nets: triggers are rate-limited; all Duet actions are serialized so a slow start can never
land after the call ended; a watchdog stops voice mode that is on with no call; calls end if
voice never came up, after max_silence_s with no sound either way (a lost hang-up report), or after
max_call_s; softphone events must carry the dialed number.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque

from .audio import ensure_audio
from .config import log


class Orchestrator:
    def __init__(self, cfg: dict, duet, phone, meter=None):
        self.cfg = cfg["bridge"]
        self.duet = duet
        self.phone = phone
        self.meter = meter          # call-audio levels (audio.CallAudioMeter), for the silence check
        self.state = "idle"
        self.call_seq = 0
        self.lock = threading.Lock()
        self.duet_lock = threading.RLock()      # one Duet action at a time
        self.t_trigger = 0.0
        self.t_answer = 0.0
        self.t_idle = 0.0                        # no previous call: the first trigger isn't held back
        self.recent_calls: deque[float] = deque()
        self.recent_messages: deque[float] = deque()
        self.dialed_id = _caller_id_key(cfg.get("phone", {}).get("call_uri", ""))

    def _c(self, key: str, default: float) -> float:
        return float(self.cfg.get(key, default))

    def _current(self, seq: int) -> bool:
        with self.lock:
            return self.call_seq == seq and self.state != "idle"

    # --- inputs -----------------------------------------------------------
    def trigger(self, source: str) -> bool:
        now = time.time()
        with self.lock:
            if self.state != "idle":
                log(f"trigger from {source} ignored: state={self.state}")
                return False
            if now - self.t_idle < self._c("min_call_interval_s", 15):
                log(f"trigger from {source} ignored: last call ended {now - self.t_idle:.0f}s ago")
                return False
            if not _allow(self.recent_calls, now, int(self._c("max_calls_per_hour", 10))):
                log(f"trigger from {source} ignored: more than max_calls_per_hour")
                return False
            self.state = "ringing"
            self.call_seq += 1
            seq = self.call_seq
            self.t_trigger = now
        log(f"trigger from {source}: call #{seq}")
        threading.Thread(target=self._dial, args=(seq,), daemon=True).start()
        threading.Thread(target=self._safe, args=(ensure_audio,), daemon=True).start()
        if self.cfg.get("start_voice", "on_trigger") == "on_trigger":
            threading.Thread(target=self._start_voice, args=(seq,), daemon=True).start()
        threading.Thread(target=self._ring_timer, args=(seq,), daemon=True).start()
        threading.Thread(target=self._watch_call, args=(seq,), daemon=True).start()
        return True

    def message(self, source: str, text: str) -> bool:
        """Send a spoken command to Duet as a text message; no call."""
        text = " ".join(text.split())
        if not text:
            log(f"message from {source} ignored: empty transcription")
            return False
        now = time.time()
        with self.lock:
            if self.state != "idle":
                log(f"message from {source} ignored: a call is in progress")
                return False
            if not _allow(self.recent_messages, now, int(self._c("max_messages_per_hour", 20))):
                log(f"message from {source} ignored: more than max_messages_per_hour")
                return False
        log(f"message from {source}: {len(text)} characters")

        def send():
            with self.duet_lock:
                self.duet.send_text(text)
        threading.Thread(target=self._safe, args=(send,), daemon=True).start()
        return True

    def softphone_event(self, kind: str, caller_id: str = "") -> None:
        """answered/ended from the softphone hooks; ignored unless it is about the number we dialed."""
        if caller_id and self.dialed_id and self.dialed_id not in _caller_id_key(caller_id):
            log(f"softphone {kind} event for another call ignored")
            return
        if kind == "answered":
            self.on_answered()
        elif kind == "ended":
            self.on_ended("softphone reported end")

    def on_answered(self) -> None:
        elapsed = time.time() - self.t_trigger
        with self.lock:
            if self.state != "ringing":
                return
            self.state = "in_call"
            self.t_answer = time.time()
            seq = self.call_seq
        # A pickup within seconds of dialing is voicemail (e.g. Focus silenced the call), not a person.
        if elapsed < self._c("min_answer_s", 3):
            log("answered after %.1fs: too fast for a person, assuming voicemail; hanging up" % elapsed)
            self._safe(self.phone.hangup)
            self.on_ended("voicemail")
            return
        log("call answered after %.1fs" % elapsed)
        if self.cfg.get("start_voice", "on_trigger") == "on_answer":
            threading.Thread(target=self._start_voice, args=(seq,), daemon=True).start()

    def on_ended(self, reason: str = "hangup") -> None:
        with self.lock:
            if self.state == "idle":
                return
            self.state = "idle"
            self.t_idle = time.time()
        if reason == "voice ended":
            log("call ended (Duet ended voice mode)")
            return
        log(f"call ended ({reason}); stopping voice")
        threading.Thread(target=self._stop_voice, daemon=True).start()

    # --- Duet actions (serialized) ------------------------------------------
    def _start_voice(self, seq: int) -> None:
        with self.duet_lock:
            if not self._current(seq):
                return                                   # the call already ended: don't start voice
            self._safe(lambda: self.duet.start(should_continue=lambda: self._current(seq)))

    def _stop_voice(self) -> None:
        with self.duet_lock:
            for _ in range(2):
                self._safe(self.duet.stop)
                time.sleep(1.0)
                try:
                    if not self.duet.is_active():
                        return
                except Exception:  # noqa: BLE001
                    return
            log("WARNING: voice mode still on after stopping twice")

    def start_watchdog(self) -> None:
        """Stop voice mode that is on while no call is running (e.g. left over after a crash)."""
        def run():
            interval = self._c("idle_check_s", 30)
            while True:
                time.sleep(interval)
                with self.lock:
                    idle_long = self.state == "idle" and time.time() - self.t_idle > interval
                if not idle_long:
                    continue
                try:
                    with self.duet_lock:
                        with self.lock:
                            if self.state != "idle":      # a call started meanwhile: leave its voice alone
                                continue
                        if self.duet.is_active():
                            log("watchdog: voice mode on with no call; stopping it")
                            self.duet.stop()
                except Exception:  # noqa: BLE001  (Chrome not up yet, etc.)
                    pass
        threading.Thread(target=run, daemon=True).start()

    # --- internals --------------------------------------------------------
    def _dial(self, seq: int) -> None:
        try:
            self.phone.dial()
            log("dialing (%.2fs after trigger)" % (time.time() - self.t_trigger))
        except Exception as e:  # noqa: BLE001
            log(f"dial failed: {e!r}")
            if self._current(seq):
                self.on_ended("dial failed")

    def _ring_timer(self, seq: int) -> None:
        time.sleep(self._c("ring_timeout_s", 25))
        with self.lock:
            timed_out = self.state == "ringing" and self.call_seq == seq
        if timed_out:
            log("no answer; hanging up")
            self._safe(self.phone.hangup)
            self.on_ended("no answer")

    def _watch_call(self, seq: int) -> None:
        """While the call lasts: hang up if Duet ends voice mode, if voice never comes up after the
        answer, or after max_call_s. Keeps the bridge from ever getting stuck in a call."""
        interval = self._c("voice_poll_s", 1.0)
        grace = self._c("voice_grace_s", 20)
        max_call = self._c("max_call_s", 3600)
        max_silence = self._c("max_silence_s", 300)
        seen, misses = False, 0
        last_sound = time.time()
        last_check_error = 0.0
        while True:
            time.sleep(interval)
            with self.lock:
                if self.state == "idle" or self.call_seq != seq:
                    return
                in_call_for = time.time() - self.t_answer if self.state == "in_call" else 0.0
                total = time.time() - self.t_trigger
            reason = None
            if self.meter is not None and in_call_for > 0:
                lvl = self.meter.level()
                if lvl is None or lvl > SOUND_LEVEL:
                    last_sound = time.time()          # unknown counts as sound: never hang up blind
            if total > max_call:
                reason = "max_call_s reached"
            elif self.meter is not None and in_call_for > max_silence and \
                    time.time() - last_sound > max_silence:
                reason = f"no sound on the call for {max_silence:.0f}s (hang-up report lost?)"
            else:
                try:
                    active = self.duet.is_active()
                except Exception as e:  # noqa: BLE001
                    if time.time() - last_check_error > 30:      # e.g. queued behind a slow start
                        log(f"voice check failed: {e!r}")
                        last_check_error = time.time()
                    continue
                if active:
                    if not seen:
                        log("voice mode is on")
                    seen, misses = True, 0
                elif seen:
                    misses += 1
                    if misses == 1:
                        log("voice mode looks off; checking again")
                    if misses >= 2:
                        reason = "voice ended"
                elif in_call_for > grace:
                    reason = "voice mode never started"
            if reason:
                if not self._current(seq):
                    return
                log(f"{reason}; hanging up")
                self._safe(self.phone.hangup)
                self.on_ended(reason)
                return

    @staticmethod
    def _safe(fn) -> None:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            log(f"{getattr(fn, '__qualname__', fn)} failed: {e!r}")


SOUND_LEVEL = 0.01   # Voicemeeter level (0..1) above which a path counts as carrying sound


def _allow(window: deque, now: float, limit: int) -> bool:
    """Sliding one-hour rate limit; records the event if allowed."""
    while window and window[0] < now - 3600:
        window.popleft()
    if len(window) >= limit:
        return False
    window.append(now)
    return True


def _caller_id_key(s: str) -> str:
    """Comparable form of a number/SIP id: the last 10 digits, else the lowercased user part."""
    user = re.sub(r"^sips?:", "", s.strip().strip("<>\"'"), flags=re.I).split("@")[0]
    digits = re.sub(r"\D", "", user)
    return digits[-10:] if len(digits) >= 7 else user.lower()
