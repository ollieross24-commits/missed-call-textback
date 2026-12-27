import base64, hashlib, hmac, os, tempfile, unittest
from datetime import datetime
import server


class Tests(unittest.TestCase):
    def setUp(self):
        self.cfg = {"timezone": "America/Halifax", "public_url": "https://x.test",
                    "state_file": os.path.join(tempfile.mkdtemp(), "s.json"),
                    "routes": {"PN1": {"message": "open", "after_hours_message": "closed",
                                       "hours": {"days": [0], "start": 8, "end": 18}},
                               "+1902": {"message": "hi", "forward_to": "+1506"}}}
        self.sent = []

    def event(self, status="unanswered", direction="incoming"):
        return {"type": "call.completed", "data": {
            "resource": {"direction": direction, "status": status},
            "context": {"phoneNumberId": "PN1", "participants": {"external": ["+15550000002"]}}}}

    def send(self, *a):
        self.sent.append(a)

    def test_missed_once(self):
        self.assertTrue(server.handle_quo(self.cfg, self.event(), self.send))
        self.assertFalse(server.handle_quo(self.cfg, self.event(), self.send))
        self.assertEqual(len(self.sent), 1)

    def test_ignored(self):
        self.assertFalse(server.handle_quo(self.cfg, self.event("answered"), self.send))
        self.assertFalse(server.handle_quo(self.cfg, self.event(direction="outgoing"), self.send))

    def test_hours(self):
        r = self.cfg["routes"]["PN1"]
        self.assertEqual(server.pick_message(r, "America/Halifax", datetime(2026, 12, 28, 9)), "open")
        self.assertEqual(server.pick_message(r, "America/Halifax", datetime(2026, 12, 27, 9)), "closed")

    def test_quo_signature(self):
        key = b"k" * 32
        secret = "whsec_" + base64.b64encode(key).decode()
        sig = base64.b64encode(hmac.new(key, b"m.100.{}", hashlib.sha256).digest()).decode()
        h = {"webhook-id": "m", "webhook-timestamp": "100", "webhook-signature": "v1," + sig}
        self.assertTrue(server.valid_quo(secret, h, b"{}", now=100))
        self.assertFalse(server.valid_quo(secret, h, b"{ }", now=100))
        self.assertFalse(server.valid_quo(secret, h, b"{}", now=9999))

    def test_twilio(self):
        sig = base64.b64encode(hmac.new(b"t", b"urlA1B2", hashlib.sha1).digest()).decode()
        self.assertTrue(server.valid_twilio("t", "url", {"B": "2", "A": "1"}, sig))
        self.assertFalse(server.valid_twilio("t", "url", {"A": "1"}, sig))
        self.assertIn("+1506", server.twiml_voice(self.cfg, "+1902"))


if __name__ == "__main__":
    unittest.main()
