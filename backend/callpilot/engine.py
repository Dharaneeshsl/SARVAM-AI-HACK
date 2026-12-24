"""Decides what happens on a call. Knows nothing about audio or the web.

The rules that matter:
  * Only the user's decision on one exact slot can lead to a confirmation.
  * That approval is spent once. If the business changes anything, it is void.
  * A call counts as booked only after the business acknowledges the confirmation.
  * The agent speaks fixed phrases, plus answers the user typed.
"""

import time as clock
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import StrEnum

from .db import DB
from .phrases import P, say_slot, say_date, say_window
from .timeparse import parse

Understand = Callable[[str, str], Awaitable[tuple[str, float, str]]]


class S(StrEnum):
    NEGOTIATING = "negotiating"
    READBACK = "checking"
    APPROVAL = "awaiting_approval"
    COMMITTING = "confirming"
    ENDED = "ended"


class Line(str):
    """A phrase in the call's language that also carries its exact English version."""

    en: str = ""


@dataclass
class Say:
    text: str
    end: bool = False  # hang up after this
    firm: bool = False  # keep talking if interrupted


class CallEngine:
    def __init__(self, db: DB, call_id: str, understand: Understand, *, tz, approval_timeout: int = 45,
                 max_seconds: int = 360, now: Callable[[], float] = clock.time):
        self.db, self.cid, self._understand = db, call_id, understand
        self.call = db.call(call_id)
        self.task_id = self.call["task_id"]
        self.t = db.task(self.task_id)["body"]
        self.lang = self.t["language"]
        self.tz, self.now = tz, now
        self.approval_timeout, self.max_seconds = approval_timeout, max_seconds
        self.d1, self.d2 = date.fromisoformat(self.t["date_from"]), date.fromisoformat(self.t["date_to"])
        self.t1, self.t2 = time.fromisoformat(self.t["time_from"]), time.fromisoformat(self.t["time_to"])

        self.state = S.NEGOTIATING
        self.started = self.active = now()
        self.last_said = ""
        self.slot: tuple[date, time] | None = None
        self.part_date: date | None = None
        self.part_time: time | None = None
        self.half: tuple[int, int] | None = None  # hour that needs morning or evening
        self.pid: str | None = None
        self.expires = self.next_reassure = 0.0
        self.question: tuple[str, float] | None = None  # text, deadline
        self.rejected: set[tuple[date, time]] = set()
        self.countered = self.no_slots = self.unclear = self.silence = self.repeats = 0

    # helpers
    @property
    def ended(self) -> bool:
        return self.state == S.ENDED

    def _today(self) -> date:
        return datetime.fromtimestamp(self.now(), self.tz).date()

    def _render(self, key: str, lang: str, kw: dict) -> str:
        def words(v):
            if isinstance(v, tuple):
                return say_slot(*v, lang)
            return say_date(v, lang) if isinstance(v, date) else v
        kw = {k: words(v) for k, v in kw.items()}
        if "current" in kw:
            kw["current"] = P[lang]["current"].format(slot=kw["current"]) if kw["current"] else ""
        return P[lang][key].format(user=self.t["user_name"], service=self.t["service"], callback=self.t.get("callback") or "",
                                   window=say_window(self.d1, self.d2, self.t1, self.t2, lang), **kw)

    def _line(self, key: str, **kw) -> Line:
        """kw may hold a date or a (date, time) slot, which is spoken in the right language."""
        line = Line(self._render(key, self.lang, kw))
        line.en = self._render(key, "en", kw)
        return line

    def _log(self, type_: str, **data):
        self.db.event(self.task_id, self.cid, type_, data)

    def _set(self, state: S):
        if state != self.state:
            self.state = state
            self._log("state", state=state.value)

    def _say(self, *parts: Line, end=False, firm=False) -> list[Say]:
        text = " ".join(parts)
        self.last_said = text
        self.active = self.now()
        self._log("agent", text=text, **({} if self.lang == "en" else {"en": " ".join(p.en for p in parts)}))
        return [Say(text, end, firm)]

    def _end(self, status: str, reason: str, *parts: str, slot=None) -> list[Say]:
        out = self._say(*parts, end=True, firm=True) if parts else []
        self._set(S.ENDED)
        self.question = None
        data = {"date": slot[0].isoformat(), "time": f"{slot[1]:%H:%M}"} if slot else None
        self.db.finish_call(self.cid, status, reason, data)
        return out

    def touch(self):
        """Someone is speaking, so the line is not silent."""
        self.active = self.now()

    def _in_window(self, s) -> bool:
        return self.d1 <= s[0] <= self.d2 and self.t1 <= s[1] <= self.t2

    # events
    def start(self) -> list[Say]:
        self._log("state", state=self.state.value)
        current = self._current() if self.t["kind"] == "reschedule" and self.t.get("current_date") else None
        return self._say(self._line(f"open_{self.t['kind']}", current=current))

    def _current(self) -> tuple[date, time] | date:
        d = date.fromisoformat(self.t["current_date"])
        ct = self.t.get("current_time")
        return (d, time.fromisoformat(ct)) if ct else d

    async def on_business(self, text: str) -> list[Say]:
        if self.ended or not text.strip():
            return []
        self.active, self.silence = self.now(), 0
        self._log("business", text=text)
        try:
            intent, prob, asked = await self._understand(text, self.last_said)
        except Exception as e:  # understanding is down: never treat that as agreement
            self._log("warning", message=f"Could not interpret a reply: {e}")
            intent, prob, asked = "other", 0.0, "unknown"
        if self.ended:
            return []
        self._log("understood", intent=intent, probability=round(prob, 3))
        near = [self.d1, self.d2] if self.d1 != self.d2 else [self.d1]
        seen = parse(text, self._today(), near)
        if intent == "offer_slot" and not (seen.times or seen.unclear_hours):
            seen = parse(text, self._today(), near, loose="reply")  # "we can do eleven"

        if intent == "wrong_number" and prob >= 0.6:
            return self._end("failed", "wrong_number", self._line("wrong"))
        if intent == "voicemail" and prob >= 0.6:
            return self._end("failed", "voicemail")
        if intent == "refuse" and prob >= 0.6 and self.state != S.COMMITTING:
            return self._end("failed", "refused", self._line("bye"))
        if intent == "no_slots" and prob < 0.5 and seen.times:
            intent = "offer_slot"
        if intent == "agree" and prob < 0.6:
            intent = "other"
        has_time = bool(seen.times or seen.unclear_hours or (self.half and seen.meridiem))
        if self.slot and self.state != S.NEGOTIATING and self.slot[1] in seen.times:
            if len(seen.times) > 1:
                seen.times.remove(self.slot[1])  # "not 11:30, 12:15": the other one is the news
            elif intent == "disagree" and (not seen.dates or self.slot[0] in seen.dates):
                return getattr(self, f"_in_{self.state.name.lower()}")(intent, asked, text)  # "no, 11:30 is wrong"
        if intent == "no_slots" and any(not self.d1 <= d <= self.d2 for d in seen.dates):
            seen.dates = [d for d in seen.dates if not self.d1 <= d <= self.d2]
            return self._offer(seen, agreed=False)  # "nothing until Monday"
        if (has_time or seen.dates) and intent not in ("no_slots", "hold"):
            if not (intent == "disagree" and not has_time):
                return self._offer(seen, agreed=intent == "agree")
        return getattr(self, f"_in_{self.state.name.lower()}")(intent, asked, text)

    # understanding an offered slot
    def _offer(self, seen, agreed: bool) -> list[Say]:
        said = self.slot if self.state != S.NEGOTIATING else None
        dates = seen.dates
        times = list(seen.times)
        if self.half and seen.meridiem and not times:
            h, m = self.half
            times = [time(h % 12 + (12 if seen.meridiem == "pm" else 0), m)]
        unclear = seen.unclear_hours if not times else []
        if said and unclear and any((h % 12, m) == (said[1].hour % 12, said[1].minute) for h, m in unclear):
            times, unclear = [said[1]], []  # "yes, six" while discussing 6 PM

        if said:  # is this the slot we are already on?
            same_date = not dates or said[0] in dates
            same_time = not times and not unclear or said[1] in times and len(times) == 1
            if same_date and same_time:
                return getattr(self, f"_in_{self.state.name.lower()}")(
                    "agree" if agreed or times and self.state != S.COMMITTING else "other", "", "")

        prefix = []
        if self.state in (S.APPROVAL, S.COMMITTING):
            self._void("The business changed the slot")
            prefix = [self._line("changed")]
        d = dates[0] if dates else self.part_date or (said[0] if said else None) or (self.d1 if self.d1 == self.d2 else None)
        if unclear:
            self.half, self.part_date = unclear[0], d
            h, m = self.half
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("ask_half", hour=f"{h}:{m:02d}" if m else str(h)))
        options = [t for t in times if d and self._in_window((d, t)) and (d, t) not in self.rejected]
        t = options[0] if options else times[0] if times else (None if said else self.part_time)
        self.half = None
        if t is None:
            self.part_date = d
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("ask_time", date=d))
        if d is None:
            self.part_time = t
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("ask_day"))
        self.part_date = self.part_time = None
        slot = (d, t)
        if datetime.combine(d, t, self.tz).timestamp() <= self.now():
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("past"))
        if slot in self.rejected:
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("not_that"))
        if not self._in_window(slot) and not self.countered:
            self.countered = 1
            self._set(S.NEGOTIATING)
            return self._say(*prefix, self._line("counter"))
        self.slot, self.repeats = slot, 0
        self._set(S.READBACK)
        return self._say(*prefix, self._line("readback", slot=self.slot))

    def _void(self, why: str):
        self.db.void_proposals(self.cid)
        self.pid = None
        self._log("approval_void", reason=why)

    # replies, by state
    def _answer(self, asked: str, text: str, *then: str) -> list[Say]:
        key = f"q_{asked}"
        known = {"phone": self.t.get("callback"), "current": self.t.get("current_date")}.get(asked, True)
        if asked in ("who", "name", "phone", "when", "current", "service") and known:
            slot = self._current() if asked == "current" else None
            return self._say(self._line(key, slot=slot), *then)
        self.question = (text, self.now() + self.approval_timeout)
        self._log("question", text=text)
        return self._say(self._line("ask_user"))

    def _in_negotiating(self, intent, asked, text) -> list[Say]:
        if intent == "hold":
            return self._say(self._line("wait"))
        if intent == "question":
            return self._answer(asked, text, *([] if asked == "when" else [self._line("ask")]))
        if intent in ("no_slots", "disagree"):  # we only ever ask which time they have, so "no" means none
            self.no_slots += 1
            if self.no_slots == 1:
                self.countered = 1  # we asked for the nearest, so hear it out
                return self._say(self._line("nearest"))
            return self._end("failed", "no_slots", self._line("no_slots"))
        self.unclear += 1
        if self.unclear > 4:
            return self._end("failed", "not_understood", self._line("bye"))
        return self._say(self._line("ask"))

    def _in_readback(self, intent, asked, text) -> list[Say]:
        if intent == "agree":
            self.expires = self.now() + self.approval_timeout
            self.next_reassure = self.now() + 15
            outside = not self._in_window(self.slot)
            self.pid = self.db.propose(self.cid, self.slot[0].isoformat(), f"{self.slot[1]:%H:%M}", outside, self.expires)
            self._set(S.APPROVAL)
            self._log("proposal", id=self.pid, date=self.slot[0].isoformat(), time=f"{self.slot[1]:%H:%M}",
                      outside=outside, expires=self.expires)
            return self._say(self._line("hold"))
        if intent == "hold":
            return self._say(self._line("wait"))
        if intent == "question":
            return self._answer(asked, text, self._line("readback", slot=self.slot))
        if intent in ("disagree", "no_slots"):
            self.slot = None
            self._set(S.NEGOTIATING)
            return self._say(self._line("ask"))
        self.repeats += 1
        if self.repeats > 2:
            return self._end("failed", "not_understood", self._line("bye"))
        return self._say(self._line("retry"), self._line("readback", slot=self.slot))

    def _in_approval(self, intent, asked, text) -> list[Say]:
        if intent in ("no_slots", "disagree"):
            self._void("The business withdrew the slot")
            self.slot = None
            self._set(S.NEGOTIATING)
            return self._say(self._line("ask"))
        if intent == "question":
            return self._answer(asked, text)
        return []  # they are holding, as asked

    def _in_committing(self, intent, asked, text) -> list[Say]:
        if intent == "agree":
            return self._end("booked", "confirmed_by_business", self._line("done", slot=self.slot), slot=self.slot)
        if intent == "hold":
            return self._say(self._line("wait"))
        if intent == "question":
            return self._answer(asked, text, self._line("confirm", slot=self.slot))
        if intent in ("no_slots", "disagree"):
            self._void("The business did not book the slot")
            self.slot = None
            self._set(S.NEGOTIATING)
            return self._say(self._line("ask"))
        self.repeats += 1
        if self.repeats > 2:
            return self._end("unverified", "not_acknowledged", self._line("unverified"), slot=self.slot)
        return self._say(self._line("retry"), self._line("confirm", slot=self.slot))

    # the user
    def decide(self, pid: str, approve: bool) -> list[Say] | None:
        """None means the decision came too late or was for another slot."""
        if self.state != S.APPROVAL or pid != self.pid or not self.db.decide(pid, self.cid, approve, self.now()):
            return None
        self.question = None
        self._log("decision", id=pid, approved=approve)
        if not approve:
            self.rejected.add(self.slot)
            self.slot = self.pid = None
            self._set(S.NEGOTIATING)
            return self._say(self._line("not_that"))
        used = self.db.use_approval(pid)
        if not used:
            return None
        self.slot, self.repeats = (date.fromisoformat(used["date"]), time.fromisoformat(used["time"])), 0
        self._set(S.COMMITTING)
        return self._say(self._line("confirm", slot=self.slot), firm=True)

    def answer(self, text: str) -> list[Say] | None:
        if not self.question or self.ended:
            return None
        self.question = None
        self._log("answered", text=text)
        return self._say(self._line("relay", answer=text), *self._resume())

    def _resume(self) -> list[Line]:
        if self.state == S.NEGOTIATING:
            return [self._line("ask")]
        if self.state == S.READBACK:
            return [self._line("readback", slot=self.slot)]
        if self.state == S.COMMITTING:
            return [self._line("confirm", slot=self.slot)]
        return []

    def stop(self) -> list[Say]:
        if self.ended:
            return []
        if self.state == S.COMMITTING:
            return self._end("unverified", "stopped_by_user", self._line("unverified"), slot=self.slot)
        return self._end("cancelled", "stopped_by_user", self._line("bye"))

    def hung_up(self, reason: str = "hung_up"):
        if self.ended:
            return
        if self.state == S.COMMITTING:
            self._end("unverified", reason, slot=self.slot)
        else:
            self._end("failed", reason)

    def tick(self) -> list[Say]:
        """Called about once a second for everything driven by time."""
        now = self.now()
        if self.ended:
            return []
        if now - self.started > self.max_seconds:
            if self.state == S.COMMITTING:
                return self._end("unverified", "too_long", self._line("unverified"), slot=self.slot)
            return self._end("failed", "too_long", self._line("bye"))
        if self.state == S.APPROVAL and now >= self.expires:
            self._void("No decision in time")
            return self._end("failed", "approval_timeout", self._line("timeout"))
        if self.question and now >= self.question[1]:
            self.question = None
            self._log("question_expired")
            return self._say(self._line("no_answer"))
        if self.state == S.APPROVAL or self.question:
            if now >= self.next_reassure and now - self.active >= 10:
                self.next_reassure = now + 15
                return self._say(self._line("still"))
            return []
        if now - self.active > 12:
            self.silence += 1
            if self.silence > 2:
                if self.state == S.COMMITTING:
                    return self._end("unverified", "silence", self._line("unverified"), slot=self.slot)
                return self._end("failed", "silence", self._line("bye"))
            return self._say(self._line("hello"), *self._resume())
        return []
