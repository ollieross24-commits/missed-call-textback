"""Missed-call text-back for Quo or Twilio. Standard library only."""
import base64, hashlib, hmac, json, os, threading, time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape, quoteattr
from zoneinfo import ZoneInfo

MAX_BODY = 100_000
MISSED_QUO = {"unanswered", "abandoned"}
MISSED_TWILIO = {"no-answer", "busy", "failed", "canceled"}
lock = threading.Lock()


def load_config(path="config.json"):
    with open(path) as f:
        return json.load(f)


def is_open(route, now):
    hours = route.get("hours")
    if not hours:
        return True
    return now.weekday() in hours["days"] and hours["start"] <= now.hour < hours["end"]


def pick_message(route, tz, now=None):
    now = now or datetime.now(ZoneInfo(tz))
    return route["message"] if is_open(route, now) else route.get("after_hours_message", route["message"])


def should_text(caller, line, cfg, now=None):
    """One text per caller per line per cooldown. Records the attempt."""
    now = now or time.time()
    path = cfg.get("state_file", "sent.json")
    with lock:
        try:
            with open(path) as f:
                sent = json.load(f)
        except FileNotFoundError:
            sent = {}
        key = f"{line}|{caller}"
        if now - sent.get(key, 0) < cfg.get("cooldown_hours", 24) * 3600:
            return False
        sent[key] = now
        with open(path, "w") as f:
            json.dump(sent, f)
    return True


def post(url, data, headers):
    with urlopen(Request(url, data=data, headers=headers, method="POST"), timeout=8) as r:
        return r.status


def send_quo(line_id, to, text):
    post("https://api.quo.com/messages",
         json.dumps({"content": text, "from": line_id, "to": [to]}).encode(),
         {"Authorization": os.environ["QUO_API_KEY"], "Quo-Api-Version": "2026-03-30",
          "Content-Type": "application/json"})


def send_twilio(number, to, text):
    from urllib.parse import urlencode
    sid, token = os.environ["TWILIO_ACCOUNT_SID"], os.environ["TWILIO_AUTH_TOKEN"]
    auth = base64.b64encode(f"{sid}:{token}".encode()).decode()
    post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
         urlencode({"From": number, "To": to, "Body": text}).encode(),
         {"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"})


def valid_quo(secret, headers, body, now=None):
    mid, ts, sigs = (headers.get(h) for h in ("webhook-id", "webhook-timestamp", "webhook-signature"))
    if not (secret and mid and ts and sigs):
        return False
    try:
        if abs((now or time.time()) - int(ts)) > 300:
            return False
        key = base64.b64decode(secret.removeprefix("whsec_"))
    except ValueError:
        return False
    want = base64.b64encode(hmac.new(key, f"{mid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    return any(hmac.compare_digest(s.encode(), f"v1,{want}".encode()) for s in sigs.split())


def valid_twilio(token, url, params, signature):
    if not (token and signature):
        return False
    data = url + "".join(k + v for k, v in sorted(params.items()))
    want = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(want.encode(), signature.encode())


def handle_missed(cfg, line, caller, send):
    route = cfg["routes"].get(line)
    if not route or not caller or not caller.startswith("+"):
        return False
    if not should_text(caller, line, cfg):
        return False
    send(line, caller, pick_message(route, cfg["timezone"]))
    return True


def handle_quo(cfg, event, send=send_quo):
    if event.get("type") != "call.completed":
        return False
    data = event.get("data", {})
    call, ctx = data.get("resource", {}), data.get("context", {})
    if call.get("direction") != "incoming" or call.get("status") not in MISSED_QUO:
        return False
    external = ctx.get("participants", {}).get("external", [])
    return handle_missed(cfg, ctx.get("phoneNumberId"), external[0] if external else None, send)


def twiml_voice(cfg, to):
    route = cfg["routes"].get(to)
    if not route or not route.get("forward_to"):
        return "<Response><Reject/></Response>"
    action = quoteattr(cfg["public_url"] + "/twilio/status")
    return (f'<Response><Dial timeout="{int(route.get("ring_seconds", 20))}" action={action}>'
            f'{escape(route["forward_to"])}</Dial></Response>')


class Handler(BaseHTTPRequestHandler):
    cfg = None

    def reply(self, code, body="", kind="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                return self.reply(413)
            body = self.rfile.read(length)
            if self.path == "/quo":
                if not valid_quo(os.environ.get("QUO_WEBHOOK_KEY"), self.headers, body):
                    return self.reply(403)
                handle_quo(self.cfg, json.loads(body))
                return self.reply(200, "ok")
            if self.path in ("/twilio/voice", "/twilio/status"):
                params = dict(parse_qsl(body.decode(), keep_blank_values=True))
                if not valid_twilio(os.environ.get("TWILIO_AUTH_TOKEN"), self.cfg["public_url"] + self.path,
                                    params, self.headers.get("X-Twilio-Signature")):
                    return self.reply(403)
                if self.path == "/twilio/voice":
                    return self.reply(200, twiml_voice(self.cfg, params.get("To")), "text/xml")
                if params.get("DialCallStatus") in MISSED_TWILIO:
                    handle_missed(self.cfg, params.get("To"), params.get("From"), send_twilio)
                return self.reply(200, "<Response/>", "text/xml")
            self.reply(404)
        except Exception as e:
            print("error:", type(e).__name__, e)
            self.reply(500)


if __name__ == "__main__":
    Handler.cfg = load_config()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), Handler).serve_forever()
