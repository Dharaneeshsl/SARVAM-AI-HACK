import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from callpilot.db import DB
from callpilot.engine import CallEngine

TZ = ZoneInfo("Asia/Kolkata")
BODY = {"kind": "reschedule", "user_name": "Priya", "business": "City Dental", "phone": "+919800000001",
        "callback": "+919800000002", "service": "dental", "language": "en", "current_date": "2026-12-25",
        "current_time": "17:00", "date_from": "2026-12-26", "date_to": "2026-12-26", "time_from": "10:00", "time_to": "14:00"}


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 24, 11, tzinfo=TZ).timestamp()

    def __call__(self):
        return self.t


def rules(reply, said):
    """Keyword stand-in for the Decisions API, so engine tests are exact and offline."""
    r = reply.lower()
    for pat, intent in [("wrong number", "wrong_number"), ("full|not available|no slot", "no_slots"), ("hold on|one minute", "hold"),
                        (r"\?$|your name|which", "question"), ("visit in person", "refuse"), ("^yes|^ok|booked|agreed", "agree"),
                        ("^no\\b|not correct", "disagree"), (r"\d|noon", "offer_slot")]:
        if re.search(pat, r):
            asked = "name" if "name" in r else "who" if "robot" in r else "unknown"
            return intent, 0.95, asked
    return "other", 0.9, "unknown"


@pytest.fixture
def make():
    def _make(**over):
        db, clk = DB(":memory:"), Clock()
        tid = db.create_task({**BODY, **over})
        call = db.create_call(tid, "browser")
        db.claim_call(call["id"])

        async def understand(reply, said):
            return rules(reply, said)

        e = CallEngine(db, call["id"], understand, tz=TZ, now=clk)
        e.clk = clk
        return e
    return _make
