"""Orchestrator tests with a fake phone and Duet.  py -3 -m unittest discover -s tests -v"""
import os
import sys
import time
import unittest
from unittest import mock

import tempfile
os.environ.setdefault("DUET_BRIDGE_LOG", os.path.join(tempfile.gettempdir(), "duet-bridge-tests.log"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import orchestrator  # noqa: E402


class FakeDuet:
    def __init__(self):
        self.active = False
        self.ops = []

    def start(self, should_continue=lambda: True):
        if not should_continue():
            return
        self.ops.append("start")
        self.active = True

    def stop(self):
        self.ops.append("stop")
        self.active = False

    def send_text(self, text):
        self.ops.append(("text", text))
        return True

    def is_active(self):
        return self.active


class FakePhone:
    def __init__(self):
        self.ops = []

    def dial(self):
        self.ops.append("dial")

    def hangup(self):
        self.ops.append("hangup")


def wait(pred, t=5):
    end = time.time() + t
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


@mock.patch.object(orchestrator, "ensure_audio", lambda: True)
class OrchestratorTest(unittest.TestCase):
    def make(self, meter=None, **kw):
        cfg = {"bridge": {"ring_timeout_s": 1.0, "min_answer_s": 0.2, "voice_poll_s": 0.05,
                          "min_call_interval_s": 0, **kw},
               "phone": {"call_uri": "sip:15551234567@sip.example.com"}}
        self.duet, self.phone = FakeDuet(), FakePhone()
        return orchestrator.Orchestrator(cfg, self.duet, self.phone, meter=meter)

    def test_voice_ending_in_duet_hangs_up(self):
        o = self.make()
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        self.assertEqual(o.state, "in_call")
        self.duet.active = False          # Duet ends voice mode on its own
        self.assertTrue(wait(lambda: o.state == "idle"))
        self.assertIn("hangup", self.phone.ops)

    def test_phone_hangup_stops_voice(self):
        o = self.make()
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        o.on_ended("remote")
        self.assertEqual(o.state, "idle")
        self.assertTrue(wait(lambda: not self.duet.active))
        self.assertNotIn("hangup", self.phone.ops)

    def test_no_answer_times_out(self):
        o = self.make()
        o.trigger("t")
        self.assertTrue(wait(lambda: o.state == "idle", 3))
        self.assertIn("hangup", self.phone.ops)
        self.assertTrue(wait(lambda: not self.duet.active))   # stopped on its own thread

    def test_instant_pickup_is_voicemail(self):
        o = self.make(min_answer_s=5)
        o.trigger("t")
        o.on_answered()
        self.assertEqual(o.state, "idle")
        self.assertIn("hangup", self.phone.ops)

    def test_voice_never_started_does_not_hang_up_early(self):
        o = self.make(start_voice="on_answer")
        self.duet.start = lambda **_: None   # voice fails to start: watcher must not cut the call early
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        time.sleep(0.3)
        self.assertEqual(o.state, "in_call")

    def test_message_sends_text_when_idle(self):
        o = self.make()
        self.assertTrue(o.message("t", "  Buy   milk \n"))
        self.assertTrue(wait(lambda: ("text", "Buy milk") in self.duet.ops))
        self.assertEqual(self.phone.ops, [])

    def test_message_refused_during_call(self):
        o = self.make()
        o.trigger("t")
        self.assertFalse(o.message("t", "hello"))

    def test_voice_never_started_hangs_up_after_grace(self):
        o = self.make(start_voice="on_answer", voice_grace_s=0.3)
        self.duet.start = lambda **_: None
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        self.assertTrue(wait(lambda: o.state == "idle", 3))
        self.assertIn("hangup", self.phone.ops)

    def test_max_call_ends_call(self):
        o = self.make(max_call_s=0.5)
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        self.assertTrue(wait(lambda: o.state == "idle", 3))
        self.assertIn("hangup", self.phone.ops)
        self.assertTrue(wait(lambda: not self.duet.active))

    def test_late_start_after_hangup_does_not_start_voice(self):
        o = self.make(start_voice="on_answer")
        o.trigger("t")
        time.sleep(0.3)
        with o.duet_lock:                 # a slow Duet action is in flight...
            o.on_answered()               # ...answer queues a start behind it...
            o.on_ended("remote")          # ...and the call ends before it runs
        time.sleep(0.5)
        self.assertNotIn("start", self.duet.ops)
        self.assertFalse(self.duet.active)

    def test_first_trigger_after_start_not_held_back(self):
        o = self.make(min_call_interval_s=60)
        self.assertTrue(o.trigger("t"))

    def test_min_call_interval(self):
        o = self.make(min_call_interval_s=60)
        o.t_idle = time.time()
        self.assertFalse(o.trigger("t"))
        self.assertEqual(o.state, "idle")

    def test_max_calls_per_hour(self):
        o = self.make(max_calls_per_hour=1)
        self.assertTrue(o.trigger("t"))
        o.on_ended("remote")
        self.assertFalse(o.trigger("t"))

    def test_max_messages_per_hour(self):
        o = self.make(max_messages_per_hour=2)
        self.assertTrue(o.message("t", "a"))
        self.assertTrue(o.message("t", "b"))
        self.assertFalse(o.message("t", "c"))

    def test_softphone_events_for_other_numbers_ignored(self):
        o = self.make()
        o.trigger("t")
        time.sleep(0.3)
        o.softphone_event("answered", "Somebody <sip:15559999999@other.example>")
        self.assertEqual(o.state, "ringing")
        o.softphone_event("answered", "Duet <sip:15551234567@sip.example.com>")
        self.assertEqual(o.state, "in_call")
        o.softphone_event("ended", "+1 (555) 999-9999")
        self.assertEqual(o.state, "in_call")
        o.softphone_event("ended", "")    # no caller id: trusted (hooks without arguments)
        self.assertEqual(o.state, "idle")

    def test_watchdog_stops_stray_voice(self):
        o = self.make(idle_check_s=0.1)
        o.t_idle = time.time() - 10
        self.duet.active = True
        o.start_watchdog()
        self.assertTrue(wait(lambda: not self.duet.active, 2))

    def test_silence_ends_call_with_lost_hangup_report(self):
        class Silent:
            def level(self):
                return 0.0
        o = self.make(meter=Silent(), max_silence_s=0.4)
        o.trigger("t")
        time.sleep(0.3)
        o.on_answered()
        self.assertTrue(wait(lambda: o.state == "idle", 3))
        self.assertIn("hangup", self.phone.ops)

    def test_sound_or_unreadable_meter_keeps_call(self):
        for lvl in (0.5, None):
            class M:
                def level(self, v=lvl):
                    return v
            o = self.make(meter=M(), max_silence_s=0.3)
            o.trigger("t")
            time.sleep(0.3)
            o.on_answered()
            time.sleep(0.8)
            self.assertEqual(o.state, "in_call", lvl)
            o.on_ended("remote")


class CallerIdTest(unittest.TestCase):
    def test_keys(self):
        k = orchestrator._caller_id_key
        self.assertEqual(k("sip:15551234567@x"), "5551234567")
        self.assertEqual(k("<sips:5551234567@x>"), "5551234567")
        self.assertEqual(k("sip:Alice@x"), "alice")


if __name__ == "__main__":
    unittest.main()
