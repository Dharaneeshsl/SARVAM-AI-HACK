"""The Sarvam HTTP APIs used outside the live audio stream."""

import asyncio
import json
import logging
import re
import unicodedata
from datetime import date, time

import httpx

from .timeparse import parse, parse_window

log = logging.getLogger("callpilot.sarvam")
LANGS = {"ta": "ta-IN", "hi": "hi-IN", "en": "en-IN"}

INTENTS = {
    "offer_slot": "Offers or names a specific day or time the appointment could be, including asking 'is 11 okay?'",
    "no_slots": "Says nothing is available, fully booked, the doctor is away, or an earlier offer is no longer available",
    "agree": "Says yes, correct, okay, booked or done to what the caller just said, with no new time",
    "disagree": "Says no or that what the caller just said is wrong, with no new time",
    "question": "Asks the caller for information such as name, phone number, reason, who is calling, or preferred time",
    "hold": "Asks the caller to wait or hold, or says they are checking",
    "wrong_number": "Says this is the wrong number or not this business",
    "refuse": "Refuses to deal with the caller, or tells them to call later or visit in person",
    "voicemail": "An automated recording, voicemail greeting or phone menu, not a person",
    "other": "Greeting, small talk, unclear, or anything else",
}
QUESTIONS = {
    "who": "Who is calling, or whether the caller is a robot or a real person",
    "name": "The name of the customer or patient",
    "phone": "A phone or contact number",
    "when": "Which day or time the customer prefers",
    "current": "When the existing appointment is",
    "service": "What the appointment is for, or the reason for the visit",
    "unknown": "Any other information, such as age, address, date of birth, payment, medical details or a file number",
}

ANOTHER = "Does the staff name a day or time that IS available or that they suggest, even if another one is not?"

STATED = {
    "existing": "Does the customer already have an appointment that they want to move, shift or change to another time?",
    "current_date": "Does the customer say on which day their existing appointment is now?",
    "current_time": "Does the customer say at what clock time their existing appointment is now?",
    "wanted_day": "Does the customer say which day or days they want the appointment to be?",
    "wanted_from": "Does the customer say a clock time or part of the day (such as morning or evening) that they want?",
    "wanted_to": "Does the customer give an end to the time they want, such as 'before 5', 'between 10 and 1', or a part of the day like morning or evening?",
}


class SarvamError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Sarvam:
    def __init__(self, key: str, base_url: str = "https://api.sarvam.ai"):
        self._c = httpx.AsyncClient(
            base_url=base_url, headers={"api-subscription-key": key}, timeout=httpx.Timeout(20, connect=5),
            limits=httpx.Limits(keepalive_expiry=120),
        )

    async def close(self):
        await self._c.aclose()

    async def _post(self, path: str, tries: int = 2, **kw) -> dict:
        err: SarvamError | None = None
        for _ in range(tries):
            try:
                r = await self._c.post(path, **kw)
            except httpx.HTTPError as e:
                err = SarvamError(f"Sarvam did not respond ({type(e).__name__})")
                continue
            if r.status_code == 200:
                return r.json()
            msg = {402: "Sarvam credits have run out", 401: "Sarvam rejected the API key",
                   403: "Sarvam rejected the API key", 429: "Sarvam rate limit reached"}.get(
                       r.status_code, f"Sarvam returned an error ({r.status_code})")
            err = SarvamError(msg, r.status_code)
            log.warning("%s %s: %s", path, r.status_code, r.text[:300])
            if r.status_code < 500 and r.status_code != 429:
                break
            if r.status_code == 429:
                await asyncio.sleep(1.5)
        raise err or SarvamError("Sarvam request failed")

    async def understand(self, reply: str, said: str) -> tuple[str, float, str]:
        """What the business meant: (intent, probability, question type)."""
        d = await self._post("/v2/systemone", timeout=httpx.Timeout(4, connect=3), json={
            "model": "sarvam-prism",
            "state": f'A phone call to a business about an appointment.\nCaller said: "{said}"\nStaff replied: "{reply}"',
            "questions": {
                "intent": {"type": "choice", "instructions": "What did the staff do in their reply?", "criteria": INTENTS},
                "asked": {"type": "choice", "instructions": "If the staff asked the caller something, what did they ask for?", "criteria": QUESTIONS},
                "another": {"type": "noul", "instructions": ANOTHER},
            },
        })
        a = d["answers"]["intent"]
        if a["choice"] == "no_slots" and d["answers"]["another"]["noul"] >= 0.6:  # "that's gone, how about 12:45?"
            return "offer_slot", d["answers"]["another"]["noul"], "unknown"
        return a["choice"], a["probabilities"][a["choice"]], d["answers"]["asked"]["choice"]

    async def transcribe(self, audio: bytes, filename: str, mime: str) -> dict:
        d = await self._post("/speech-to-text", data={"model": "saaras:v4", "mode": "transcribe", "language_code": "unknown"},
                             files={"file": (filename, audio, mime)})
        return {"text": d["transcript"], "language": (d.get("language_code") or "en-IN")[:2]}

    async def to_english(self, text: str, lang: str) -> str:
        d = await self._post("/translate", json={"input": text[:900], "source_language_code": LANGS[lang], "target_language_code": "en-IN"})
        return d["translated_text"]

    async def extract_task(self, text: str, today: date) -> dict:
        """Drafts a task from the user's words. The user always reviews it before any call."""
        s = {"type": ["string", "null"]}
        props = {
            "kind": {"type": "string", "enum": ["reschedule", "book", "unsupported"]},
            "business": s, "phone": s, "service": s, "current_day_words": s, "current_time_words": s,
            "wanted_day_words": s, "wanted_time_words": s,
        }
        d = await self._post("/v2/chat/completions", json={
            "model": "sarvam-105b", "temperature": 0, "max_tokens": 3000, "reasoning_effort": "low",
            "messages": [
                {"role": "system", "content": (
                    "Turn the user's request into appointment details. Write every value in English, except the *_words fields. "
                    "kind: 'reschedule' to move an existing appointment, 'book' for a new one, 'unsupported' for anything else. "
                    "business: the place to call. service: a short noun phrase such as 'dentist' or 'bike service'. "
                    "current_*: the existing appointment. wanted_*: when the user wants it. "
                    "*_day_words: copy the exact words the user used for the day, in their own script, such as 'Saturday' or 'कल'. "
                    "*_time_words: copy the exact words for the time, such as 'after 10 in the morning', 'between 11 and 2' or 'शाम'. "
                    "Never calculate a date or time. "
                    "When the user names both the existing appointment and the new time, fill in both. "
                    "Use null for anything the user did not say. Never guess a phone number.")},
                {"role": "user", "content": text},
            ],
            "response_format": {"type": "json_schema", "json_schema": {"name": "task", "strict": True, "schema": {
                "type": "object", "additionalProperties": False, "required": list(props), "properties": props}}},
        })
        try:
            draft = json.loads(d["choices"][0]["message"]["content"])
        except (TypeError, ValueError, KeyError, IndexError) as e:
            raise SarvamError("Sarvam returned an unreadable draft") from e
        return await self._grounded(draft, text, today)

    async def _grounded(self, draft: dict, text: str, today: date) -> dict:
        """Drops details the user never said. The chat model tends to fill blanks with guesses."""
        d = await self._post("/v2/systemone", json={
            "model": "sarvam-prism", "state": f'A customer\'s request about an appointment: "{text}"',
            "questions": {k: {"type": "noul", "instructions": q} for k, q in STATED.items()},
        })
        said = {k: d["answers"][k]["noul"] >= 0.6 for k in STATED}
        if not said["current_date"] and not said["current_time"]:
            # Only one day and time in the request, so read them directly if the model left them out.
            draft["wanted_day_words"] = draft["wanted_day_words"] or text
            draft["wanted_time_words"] = draft["wanted_time_words"] or re.sub(r"\d{5,}|\d+[ -]\d{4,}", " ", text)
        at = parse(draft.pop("current_time_words") or "", today, loose=True)
        at = at.times or [time(h % 12 + 12, m) for h, m in at.unclear_hours]
        start, end = parse_window(draft.pop("wanted_time_words") or "")
        for k, v in (("current_time", at[0] if at else None), ("time_from", start), ("time_to", end)):
            draft[k] = f"{v:%H:%M}" if v else None
        # The model copies the user's words for a day; the parser works out the date. Times work the same way.
        now, wanted = (parse(draft.pop(k) or "", today).dates for k in ("current_day_words", "wanted_day_words"))
        draft["current_date"] = now[0].isoformat() if now else None
        draft["date_from"], draft["date_to"] = (min(wanted).isoformat(), max(wanted).isoformat()) if wanted else (None, None)
        for field, need in (("current_date", "current_date"), ("current_time", "current_time"), ("date_from", "wanted_day"),
                            ("date_to", "wanted_day"), ("time_from", "wanted_from"), ("time_to", "wanted_to")):
            if not said[need]:
                draft[field] = None
        if not draft["current_date"]:  # a lone time is usually the wanted one, and the call never uses it without a day
            draft["current_time"] = None
        if draft["kind"] != "unsupported":
            draft["kind"] = "reschedule" if said["existing"] else "book"
        digits = "".join(str(unicodedata.digit(c)) for c in text if c.isdigit())
        if draft.get("phone") and re.sub(r"\D", "", draft["phone"])[-10:] not in digits:
            draft["phone"] = None
        return draft
