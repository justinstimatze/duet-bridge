"""Bridge <-> extension command channel over the real control endpoint, with a fake extension."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

os.environ.setdefault("DUET_BRIDGE_LOG", os.path.join(tempfile.gettempdir(), "duet-bridge-tests.log"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bridge import auth, control, extlink  # noqa: E402
from bridge.duet import Duet  # noqa: E402

PORT = 18766
TOKEN = "t" * 24


def post(path, body=None, token=TOKEN, timeout=30):
    """A signed request, as the extension and scripts make them."""
    try:
        return auth.call({"control_token": token, "control_port": PORT}, path, body, timeout=timeout)
    except PermissionError:          # reply signed with a different token
        return 401, None


def raw_post(path, headers, body=b"{}"):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        e.close()
        return e.code


class FakeExtension(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.active = False
        self.seen = []
        self.stop_flag = False

    def run(self):
        while not self.stop_flag:
            code, job = post("/ext/poll")
            if code != 200:
                continue
            self.seen.append(job["cmd"])
            if job["cmd"] == "start":
                self.active = True
                result = {"clicked": "Talk with Claude"}
            elif job["cmd"] == "stop":
                self.active = False
                result = {"clicked": "End conversation"}
            elif job["cmd"] == "status":
                result = {"active": self.active, "page_ok": True}
            elif job["cmd"] == "send":
                result = {"sent": job["args"].get("text") == "hello"}
            else:
                result = {"error": "unknown command"}
            post("/ext/result", {"id": job["id"], "result": result})


class ExtLinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        extlink.POLL_WAIT_S = 1
        cls.link = extlink.Link()
        cfg = {"bridge": {"control_token": TOKEN, "control_port": PORT},
               "duet": {"start_timeout_s": 1}}
        cls.srv = control.serve(cfg, orch=None, link=cls.link)
        cls.duet = Duet(cfg, cls.link)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_not_connected_raises(self):
        link = extlink.Link()
        with self.assertRaises(extlink.NotConnected):
            link.command("status")

    def test_round_trip(self):
        ext = FakeExtension()
        ext.start()
        import time
        end = time.time() + 5
        while not self.link.connected() and time.time() < end:
            time.sleep(0.02)
        try:
            self.assertFalse(self.duet.is_active())
            self.assertTrue(self.duet.start())
            self.assertTrue(self.duet.is_active())
            self.assertTrue(self.duet.stop())
            self.assertFalse(self.duet.is_active())
            self.assertTrue(self.duet.send_text("hello"))
            self.assertFalse(self.duet.start(should_continue=lambda: False))
            self.assertEqual(ext.seen.count("start"), 1)
            code, out = post("/ext/cli", {"cmd": "status"})
            self.assertEqual((code, out["active"]), (200, False))
            code, out = post("/ext/cli", {"cmd": "nonsense"})
            self.assertIn("error", out)
        finally:
            ext.stop_flag = True

    def test_wrong_token_refused(self):
        self.assertEqual(post("/ext/poll", token="x" * 24)[0], 401)
        self.assertEqual(post("/ext/cli", {"cmd": "start"}, token="y" * 24)[0], 401)

    def test_token_header_and_replay_refused(self):
        # The old scheme (token in a header) no longer works; the token is never sent.
        self.assertEqual(raw_post("/ext/cli", {"X-Bridge-Token": TOKEN}), 401)
        # A captured signed request can't be replayed.
        import os as _os
        import time as _time
        body = b'{"cmd": "status"}'
        ts, nonce = str(int(_time.time())), _os.urandom(16).hex()
        h = {"X-Bridge-Ts": ts, "X-Bridge-Nonce": nonce, "Content-Type": "application/json",
             "X-Bridge-Sig": auth.mac(TOKEN, "req", ts, nonce, "/event/none", body)}
        self.assertEqual(raw_post("/event/none", h, body), 404)    # accepted once (unknown path)
        self.assertEqual(raw_post("/event/none", h, body), 401)    # replay refused
        # An old timestamp is refused.
        ts2, n2 = str(int(_time.time()) - 600), _os.urandom(16).hex()
        h2 = {"X-Bridge-Ts": ts2, "X-Bridge-Nonce": n2,
              "X-Bridge-Sig": auth.mac(TOKEN, "req", ts2, n2, "/event/none", body)}
        self.assertEqual(raw_post("/event/none", h2, body), 401)

    def test_second_server_on_same_port_fails(self):
        with self.assertRaises(OSError):
            control.serve({"bridge": {"control_token": TOKEN, "control_port": PORT}}, orch=None, link=self.link)

    def test_bad_result_body(self):
        self.assertEqual(post("/ext/result", {"id": "abc"})[0], 404)


if __name__ == "__main__":
    unittest.main()
