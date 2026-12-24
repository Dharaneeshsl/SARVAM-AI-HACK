import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import pytest

from callpilot import telephony
from callpilot.config import Settings


@pytest.fixture
def twilio():
    """A local HTTP server in Twilio's place, so the real request is sent and inspected."""
    seen, reply = [], {"status": 201, "body": {"sid": "CA123"}}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
            seen.append((self.path, self.headers["Authorization"], {k: v[0] for k, v in form.items()}))
            self.send_response(reply["status"])
            self.end_headers()
            self.wfile.write(json.dumps(reply["body"]).encode())

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen, reply
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def s():
    s = Settings()
    s.twilio_account_sid, s.twilio_auth_token, s.twilio_from_number = "AC1", "secret", "+15005550006"
    s.public_url = "https://calls.example.com"
    return s


async def test_the_request_that_places_a_call(s, twilio):
    base, seen, _ = twilio
    assert await telephony.dial(s, "+919800000001", "tok", base) == "CA123"
    path, auth, form = seen[0]
    assert path == "/2010-04-01/Accounts/AC1/Calls.json"
    assert base64.b64decode(auth.split()[1]) == b"AC1:secret"
    assert form["To"] == "+919800000001" and form["From"] == "+15005550006"
    assert form["Twiml"] == '<Response><Connect><Stream url="wss://calls.example.com/ws/phone/tok"/></Connect></Response>'
    assert form["StatusCallback"] == "https://calls.example.com/hooks/twilio/tok"


async def test_twilio_refusal_is_explained(s, twilio):
    base, _, reply = twilio
    reply.update(status=400, body={"message": "The number is unverified"})
    with pytest.raises(telephony.CallNotAllowed, match="unverified"):
        await telephony.dial(s, "+919800000001", "tok", base)


async def test_hanging_up(s, twilio):
    base, seen, _ = twilio
    await telephony.hang_up(s, "CA123", base)
    assert seen[0][0].endswith("/Calls/CA123.json") and seen[0][2] == {"Status": "completed"}
