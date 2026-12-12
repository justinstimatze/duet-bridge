"""Receiver tests: requests signed the way the Pebble app signs them.

Run from the repo root:  py -3 -m unittest discover -s tests -v
"""
import hashlib
import hmac
import json
import os
import sys
import time
import unittest
import urllib.error
import urllib.request
import uuid

import tempfile  # noqa: E402
os.environ.setdefault("DUET_BRIDGE_LOG", os.path.join(tempfile.gettempdir(), "duet-bridge-tests.log"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import receiver  # noqa: E402

SECRET = "k" * 40
PORT = 18765


def now_ms():
    return str(int(time.time() * 1000)).encode()


def rec_part(boundary=b"b"):
    return b"--" + boundary + b"\r\nContent-Disposition: form-data; name=\"recordedAt\"\r\n\r\n" + now_ms() + b"\r\n"


def app_signature(secret, ts, delivery, trigger, is_test, body):
    # Mirrors IndexWebhookSigning.kt: "v1\n{ts}\n{delivery}\n{trigger}\n{0|1}\n" + body
    prefix = ("v1\n%s\n%s\n%s\n%s\n" % (ts, delivery, trigger, "1" if is_test else "0")).encode()
    return hmac.new(secret.strip().encode(), prefix + body, hashlib.sha256).hexdigest()


class ReceiverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.calls, cls.messages = [], []
        cfg = {"webhook": {"bind": "127.0.0.1", "port": PORT, "path": "/index/abcdefghijklmnop", "secret": " " + SECRET + "\n",
                           "triggers": ["double-click", "triple-click", "single-click-hold"],
                           "message_triggers": ["double-click-hold"]}}
        cls.srv = receiver.serve(cfg, cls.calls.append, lambda src, text: cls.messages.append(text))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, trigger="double-click", body=None, delivery=None, ts=None, test=False, sig=None,
             path="/index/abcdefghijklmnop", ctype="application/json"):
        delivery = delivery or str(uuid.uuid4())
        ts = str(int(time.time()) if ts is None else ts)
        if body is None:
            body = json.dumps({"event": "button", "gesture": trigger, "clicks": 2,
                               "pressedAt": int(time.time() * 1000), "client": "ring"},
                              separators=(",", ":")).encode()
        h = {"Content-Type": ctype, "X-Index-Webhook-Version": "1", "X-Index-Trigger": trigger,
             "X-Index-Delivery": delivery, "X-Index-Timestamp": ts,
             "X-Index-Signature": sig or app_signature(SECRET, ts, delivery, trigger, test, body)}
        if test:
            h["X-Index-Test"] = "true"
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=body, headers=h, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, ""

    def setUp(self):
        self.calls.clear()
        self.messages.clear()

    def wait_calls(self, n, t=2.0):
        # The receiver replies 202 first, then triggers; allow for that ordering.
        end = time.time() + t
        while len(self.calls) < n and time.time() < end:
            time.sleep(0.01)
        return len(self.calls)

    def test_valid_double_click_triggers(self):
        self.assertEqual(self.post()[0], 202)
        self.assertEqual(self.wait_calls(1), 1)

    def test_bad_signature_rejected(self):
        self.assertEqual(self.post(sig="0" * 64)[0], 401)
        self.assertEqual(self.calls, [])

    def test_tampered_body_rejected(self):
        d, ts = str(uuid.uuid4()), str(int(time.time()))
        body = b'{"event":"button"}'
        sig = app_signature(SECRET, ts, d, "double-click", False, b'{"event":"other"}')
        self.assertEqual(self.post(body=body, delivery=d, ts=ts, sig=sig)[0], 401)

    def test_replay_is_acknowledged_but_not_acted_on(self):
        d = str(uuid.uuid4())
        self.assertEqual(self.post(delivery=d)[0], 202)
        self.assertEqual(self.post(delivery=d), (200, "duplicate"))
        self.assertEqual(self.wait_calls(1), 1)

    def test_old_timestamp_rejected(self):
        self.assertEqual(self.post(ts=int(time.time()) - 3600)[0], 401)

    def test_stale_press_not_acted_on(self):
        body = json.dumps({"event": "button", "gesture": "double-click", "clicks": 2,
                           "pressedAt": int((time.time() - 300) * 1000), "client": "ring"}).encode()
        self.assertEqual(self.post(body=body), (200, "stale"))
        self.assertEqual(self.calls, [])

    def test_test_event_does_not_call(self):
        self.assertEqual(self.post(trigger="test-event", test=True), (200, "test ok"))
        self.assertEqual(self.calls, [])

    def test_unlisted_gesture_ignored(self):
        self.assertEqual(self.post(trigger="click"), (200, "ignored"))
        self.assertEqual(self.calls, [])

    def test_hold_and_talk_as_call_trigger(self):
        body = rec_part() + b"--b\r\nContent-Disposition: form-data; name=\"audio\"\r\n\r\nxx\r\n--b--\r\n"
        self.assertEqual(self.post(trigger="single-click-hold", body=body,
                                   ctype="multipart/form-data; boundary=b")[0], 202)
        self.assertEqual(self.wait_calls(1), 1)

    def wait_messages(self, n, t=2.0):
        end = time.time() + t
        while len(self.messages) < n and time.time() < end:
            time.sleep(0.01)
        return list(self.messages)

    def test_message_from_multipart_transcription_ignores_audio(self):
        body = (b"--XyZ\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"r.m4a\"\r\n"
                b"Content-Type: audio/mp4\r\n\r\n\x00\x01\xff binary\r\n"
                b"--XyZ\r\nContent-Disposition: form-data; name=\"transcription\"\r\n"
                b"Content-Type: text/plain; charset=utf-8\r\n\r\nRemind me to call the dentist \xe2\x80\x94 tomorrow\r\n"
                + rec_part(b"XyZ") +
                b"--XyZ\r\nContent-Disposition: form-data; name=\"client\"\r\n\r\nring\r\n--XyZ--\r\n")
        self.assertEqual(self.post(trigger="double-click-hold", body=body,
                                   ctype="multipart/form-data; boundary=XyZ"), (202, "sending"))
        self.assertEqual(self.wait_messages(1), ["Remind me to call the dentist \u2014 tomorrow"])
        self.assertEqual(self.calls, [])

    def test_message_from_json_mode(self):
        body = json.dumps({"transcription": "Add milk to the list", "recordedAt": int(time.time() * 1000), "client": "ring"}).encode()
        self.assertEqual(self.post(trigger="double-click-hold", body=body)[0], 202)
        self.assertEqual(self.wait_messages(1), ["Add milk to the list"])

    def test_message_without_transcription_is_not_sent(self):
        body = rec_part() + b"--b\r\nContent-Disposition: form-data; name=\"audio\"\r\n\r\nxx\r\n--b--\r\n"
        self.assertEqual(self.post(trigger="double-click-hold", body=body,
                                   ctype="multipart/form-data; boundary=b"), (200, "no transcription"))
        self.assertEqual(self.messages, [])

    def test_bad_content_length_rejected(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        c.putrequest("POST", "/index/abcdefghijklmnop")
        c.putheader("Content-Length", "-1")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_weird_pressed_at_does_not_crash(self):
        body = json.dumps({"event": "button", "pressedAt": "soon"}).encode()
        self.assertEqual(self.post(body=body), (200, "undated"))
        self.assertEqual(self.calls, [])

    def test_undated_press_does_not_call(self):
        self.assertEqual(self.post(body=b'{"event":"button"}'), (200, "undated"))
        body = b"--b\r\nContent-Disposition: form-data; name=\"audio\"\r\n\r\nxx\r\n--b--\r\n"
        self.assertEqual(self.post(trigger="single-click-hold", body=body,
                                   ctype="multipart/form-data; boundary=b"), (200, "undated"))
        self.assertEqual(self.calls, [])

    def test_old_or_undated_message_not_sent(self):
        old = json.dumps({"transcription": "hi", "recordedAt": int((time.time() - 3600) * 1000)}).encode()
        self.assertEqual(self.post(trigger="double-click-hold", body=old), (200, "stale"))
        self.assertEqual(self.post(trigger="double-click-hold", body=b'{"transcription":"hi"}'), (200, "stale"))
        self.assertEqual(self.messages, [])

    def test_overlong_message_not_sent(self):
        body = json.dumps({"transcription": "x" * 5000, "recordedAt": int(time.time() * 1000)}).encode()
        self.assertEqual(self.post(trigger="double-click-hold", body=body), (200, "too long"))
        self.assertEqual(self.messages, [])

    def test_garbage_multipart_is_no_transcription(self):
        self.assertEqual(self.post(trigger="double-click-hold", body=b"\x00\xff--nope",
                                   ctype="multipart/form-data; boundary=b")[0], 200)
        self.assertEqual(self.messages, [])

    def test_placeholder_config_refused(self):
        for bad in ({"secret": "CHANGE-ME"}, {"path": "/index/CHANGE-ME"}, {"path": "/short"}):
            cfg = {"bind": "127.0.0.1", "port": PORT + 1, "path": "/index/abcdefghijklmnop", "secret": SECRET, **bad}
            with self.assertRaises(SystemExit):
                receiver.make_handler(cfg, receiver.Verifier(cfg), lambda s: None)

    def test_non_ascii_digits_and_signature_rejected_cleanly(self):
        import http.client
        for hdrs in ({"Content-Length": "\u00b2"}, ):
            c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
            c.putrequest("POST", "/index/abcdefghijklmnop")
            for k, v in hdrs.items():
                c.putheader(k, v.encode("latin-1"))
            c.endheaders()
            self.assertEqual(c.getresponse().status, 400)
            c.close()
        self.assertEqual(self.post(sig="\u00e9" * 64)[0], 401)
        self.assertEqual(self.post(ts="\u00b9\u00b2")[0], 401)

    def test_wrong_path_404(self):
        self.assertEqual(self.post(path="/other")[0], 404)


if __name__ == "__main__":
    unittest.main()
