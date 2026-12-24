"""Real outbound phone calls through Twilio."""

import base64
import hashlib
import hmac
import re
from datetime import datetime
from xml.sax.saxutils import quoteattr

import httpx

from .config import Settings

# Outcomes Twilio reports when nobody could talk to us.
UNANSWERED = {"busy": "busy", "no-answer": "no_answer", "failed": "could_not_connect", "canceled": "cancelled"}


class CallNotAllowed(Exception):
    pass


def normalise_phone(raw: str) -> str:
    n = re.sub(r"[\s\-().]", "", raw or "")
    if re.fullmatch(r"0?[1-9]\d{9}", n):
        n = "+91" + n[-10:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", n):
        raise CallNotAllowed("Enter a full phone number, for example +91 98000 00000")
    return n


def check_allowed(s: Settings, phone: str, calls_today: int, now: datetime | None = None):
    now = now or datetime.now(s.tz)
    if not s.phone_ready:
        raise CallNotAllowed("Phone calls are not set up yet. Add the Twilio settings and an HTTPS PUBLIC_URL")
    if not any(phone.startswith(p.strip()) for p in s.allowed_prefixes.split(",") if p.strip()):
        raise CallNotAllowed(f"Only numbers starting with {s.allowed_prefixes} can be called")
    if not s.call_hour_start <= now.hour < s.call_hour_end:
        raise CallNotAllowed(f"Calls are made only between {s.call_hour_start}:00 and {s.call_hour_end}:00")
    if calls_today >= s.max_calls_per_day:
        raise CallNotAllowed("The daily call limit has been reached")


def twiml(s: Settings, token: str) -> str:
    url = s.public_url.replace("https://", "wss://", 1) + f"/ws/phone/{token}"
    return f"<Response><Connect><Stream url={quoteattr(url)}/></Connect></Response>"


async def dial(s: Settings, phone: str, token: str, base_url: str = "https://api.twilio.com") -> str:
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(
            f"{base_url}/2010-04-01/Accounts/{s.twilio_account_sid}/Calls.json",
            auth=(s.twilio_account_sid, s.twilio_auth_token),
            data={"To": phone, "From": s.twilio_from_number, "Twiml": twiml(s, token), "Timeout": "35",
                  "TimeLimit": str(s.max_call_seconds + 30), "StatusCallback": f"{s.public_url}/hooks/twilio/{token}",
                  "StatusCallbackEvent": "completed"},
        )
    if r.status_code != 201:
        try:
            why = r.json().get("message", "")
        except ValueError:
            why = ""
        raise CallNotAllowed(f"Twilio could not place the call: {why or r.status_code}")
    return r.json()["sid"]


async def hang_up(s: Settings, sid: str, base_url: str = "https://api.twilio.com"):
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(f"{base_url}/2010-04-01/Accounts/{s.twilio_account_sid}/Calls/{sid}.json",
                     auth=(s.twilio_account_sid, s.twilio_auth_token), data={"Status": "completed"})


def signature_ok(s: Settings, url: str, params: dict[str, str], signature: str) -> bool:
    msg = url + "".join(k + params[k] for k in sorted(params))
    want = base64.b64encode(hmac.new(s.twilio_auth_token.encode(), msg.encode(), hashlib.sha1).digest()).decode()
    return bool(s.twilio_auth_token) and hmac.compare_digest(want, signature or "")
