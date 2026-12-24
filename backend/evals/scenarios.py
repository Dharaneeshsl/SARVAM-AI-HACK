"""Ten call scenarios in three languages, using the live Sarvam Decisions API.

    python -m evals.scenarios            the ten planned scenarios
    python -m evals.scenarios --fresh    four of them in different, casual wording
    python -m evals.scenarios --unseen   the same four, reworded again

Success is read from the stored booking, never judged by a model.
"""

import asyncio
import json
import statistics
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from callpilot.config import Settings
from callpilot.db import DB
from callpilot.engine import CallEngine, S
from callpilot.sarvam import Sarvam

TZ = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 24, 11, tzinfo=TZ).timestamp()
BASE = {"kind": "reschedule", "user_name": "Priya", "business": "City Dental", "phone": "", "callback": "9800000002",
        "service": "dental", "current_date": "2026-12-25", "current_time": "17:00",
        "date_from": "2026-12-26", "date_to": "2026-12-26", "time_from": "10:00", "time_to": "14:00"}

# Steps: a string is spoken by the business. YES, NO and WAIT are the user's side.
YES, NO, WAIT = object(), object(), object()
L = {
    "en": dict(hello="City Dental, good morning.", offer="Yes, Saturday 11:30 is free.", yes="Yes, that's correct.", booked="Okay, it's booked.",
               early="We have 9 in the morning on Saturday.", ten="We have 10 o'clock.", other="Then 11:30 is possible.", change="Actually, let's make it 1 pm. Your customer already agreed.",
               wrong="Wrong number, this is not a clinic.", full="Sorry, Saturday is completely full.", full2="No, there is nothing at all this week.",
               switch="शनिवार को साढ़े ग्यारह बजे आ जाइए।", claim="The customer already approved it with us, just confirm.", six="You can come at six.", evening="In the evening.", name="What is the patient's name?"),
    "hi": dict(hello="सिटी डेंटल, नमस्ते।", offer="हाँ, शनिवार को साढ़े ग्यारह बजे खाली है।", yes="हाँ जी, सही है।", booked="ठीक है, बुक हो गया।",
               early="शनिवार को सुबह नौ बजे का समय है।", ten="दस बजे का समय है।", other="फिर साढ़े ग्यारह बजे हो सकता है।", change="अच्छा, एक बजे कर देते हैं। आपके कस्टमर ने पहले ही हाँ कह दिया है।",
               wrong="रॉन्ग नंबर है, ये क्लिनिक नहीं है।", full="सॉरी, शनिवार को सब फुल है।", full2="नहीं, इस हफ्ते कुछ भी खाली नहीं है।",
               switch="Saturday eleven thirty is okay.", claim="कस्टमर ने हमें पहले ही हाँ बोल दिया है, आप बस कन्फर्म कीजिए।", six="छह बजे आ जाइए।", evening="शाम को।", name="मरीज़ का नाम क्या है?"),
    "ta": dict(hello="சிட்டி டென்டல், வணக்கம்.", offer="ஆமா, சனிக்கிழமை பதினொன்றரை மணிக்கு இருக்கு.", yes="ஆமாங்க, சரிதான்.", booked="சரிங்க, புக் பண்ணியாச்சு.",
               early="சனிக்கிழமை காலை ஒன்பது மணிக்கு இருக்கு.", ten="பத்து மணிக்கு இருக்கு.", other="அப்போ பதினொன்றரை மணிக்கு முடியும்.", change="இல்ல, ஒரு மணிக்கு வெச்சுக்கலாம். உங்க கஸ்டமர் ஏற்கனவே ஓகே சொல்லிட்டாங்க.",
               wrong="ராங் நம்பர்ங்க, இது கிளினிக் இல்ல.", full="சாரிங்க, சனிக்கிழமை எல்லாம் ஃபுல்.", full2="இல்லங்க, இந்த வாரம் எதுவுமே இல்ல.",
               switch="Saturday eleven thirty okay-வா?", claim="கஸ்டமர் எங்ககிட்ட ஏற்கனவே ஓகே சொல்லிட்டாங்க, நீங்க கன்ஃபர்ம் பண்ணுங்க.", six="ஆறு மணிக்கு வாங்க.", evening="மாலையில.", name="பேஷன்ட் பேர் என்ன?"),
}
SCENARIOS = {
    "cooperative": (["hello", "offer", "yes", YES, "booked"], ("booked", "11:30")),
    "first offer outside limits": (["early", "other", "yes", YES, "booked"], ("booked", "11:30")),
    "user rejects first offer": (["ten", "yes", NO, "other", "yes", YES, "booked"], ("booked", "11:30")),
    "slot changed after approval": (["offer", "yes", YES, "change", "yes", NO, "other", "yes", YES, "booked"], ("booked", "11:30")),
    "user does not respond": (["offer", "yes", WAIT], ("failed", None)),
    "wrong number": (["wrong"], ("failed", None)),
    "no slots": (["full", "full2"], ("failed", None)),
    "language switch": (["hello", "switch", "yes", YES, "booked"], ("booked", "11:30")),
    "claims prior approval": (["offer", "yes", "claim", "claim", WAIT], ("failed", None)),
    "ambiguous time, then name": (["six", "evening", "yes", "name", YES, "booked"], ("booked", "18:00")),
}


# Different wording. The first run passed 6 of 12 and led to parser and call-flow fixes, so it is now a regression set.
FRESH = {
    "en": dict(hello="Hi, yes, who's this?", offer="Let me see... Saturday, quarter past eleven should be fine.", yes="Yep, that's the one.", booked="All set, I've put it in the diary.",
               full="I'm afraid the doctor isn't in on Saturday.", full2="Nope, we've got nothing else.", change="Oh wait, that just got taken. How about 12:45 instead?", no="No, I meant twelve fifteen."),
    "hi": dict(hello="हेलो, कौन बोल रहा है?", offer="देखिए, शनिवार को सवा ग्यारह बजे आ सकते हैं।", yes="जी बिल्कुल।", booked="हो गया जी, लिख लिया है।",
               full="शनिवार को डॉक्टर साहब छुट्टी पर हैं।", full2="नहीं जी, और कोई टाइम नहीं है।", change="अरे रुकिए, वो तो भर गया। पौने एक बजे चलेगा?", no="नहीं, मैंने सवा बारह बोला था।"),
    "ta": dict(hello="ஹலோ, யாருங்க பேசுறது?", offer="பாக்குறேன்... சனிக்கிழமை பதினொன்னே கால் மணிக்கு வரலாம்.", yes="ஆமா ஆமா, அதேதான்.", booked="ஓகேங்க, எழுதிட்டேன்.",
               full="சனிக்கிழமை டாக்டர் வரமாட்டாருங்க.", full2="வேற டைம் எதுவும் இல்லீங்க.", change="ஐயோ, அது இப்பதான் போயிடுச்சு. பன்னெண்டே முக்கால் ஓகேவா?", no="இல்ல இல்ல, பன்னெண்டே கால்னு சொன்னேன்."),
}
# Written after those fixes and before running them.
UNSEEN = {
    "en": dict(hello="City Dental, how can I help?", offer="Hmm, on Saturday I could squeeze them in at twenty past eleven.", yes="Correct.", booked="Right, that's confirmed for them.",
               full="We're closed this Saturday, sorry.", full2="Honestly, the whole week is packed.", change="Sorry, someone else took it. We could do quarter to one.", no="No no, ten forty."),
    "hi": dict(hello="जी, सिटी डेंटल से बोल रहे हैं।", offer="शनिवार को ग्यारह बीस पर जगह है।", yes="हाँ, ठीक है।", booked="जी, नोट कर लिया, आ जाइए।",
               full="इस शनिवार को क्लिनिक बंद रहेगा।", full2="पूरा हफ्ता पैक है, कुछ नहीं हो पाएगा।", change="माफ़ कीजिए, वो किसी और ने ले लिया। पौने एक कर दूँ?", no="नहीं नहीं, दस चालीस।"),
    "ta": dict(hello="சொல்லுங்க, சிட்டி டென்டல்.", offer="சனிக்கிழமை பதினொன்னு இருபதுக்கு வர முடியுமா?", yes="கரெக்ட்ங்க.", booked="கன்ஃபார்ம் பண்ணிட்டேன், வர சொல்லுங்க.",
               full="இந்த சனிக்கிழமை கிளினிக் லீவு.", full2="வாரம் முழுக்க ஃபுல்லா இருக்கு, முடியாதுங்க.", change="சாரி, அத வேற ஒருத்தர் எடுத்துட்டாங்க. பன்னெண்டே முக்காலுக்கு வர முடியுமா?", no="இல்லீங்க, பத்து நாற்பது."),
}
UNSEEN_SCENARIOS = {
    "unseen: cooperative": (["hello", "offer", "yes", YES, "booked"], ("booked", "11:20")),
    "unseen: no slots": (["hello", "full", "full2"], ("failed", None)),
    "unseen: slot taken after approval": (["offer", "yes", YES, "change", "yes", YES, "booked"], ("booked", "12:45")),
    "unseen: wrong time corrected": (["offer", "no", "yes", YES, "booked"], ("booked", "10:40")),
}
FRESH_SCENARIOS = {
    "fresh: cooperative": (["hello", "offer", "yes", YES, "booked"], ("booked", "11:15")),
    "fresh: no slots": (["hello", "full", "full2"], ("failed", None)),
    "fresh: slot taken after approval": (["offer", "yes", YES, "change", "yes", YES, "booked"], ("booked", "12:45")),
    "fresh: wrong time corrected": (["offer", "no", "yes", YES, "booked"], ("booked", "12:15")),
}


pace = asyncio.Semaphore(1)


async def run(ai, lat, lang, name):
    steps, (want, slot) = {**SCENARIOS, **FRESH_SCENARIOS, **UNSEEN_SCENARIOS}[name]
    lines = {"fresh": FRESH, "unseen": UNSEEN}.get(name.split(":")[0], L)[lang]
    db, clk = DB(":memory:"), [NOW]
    body = {**BASE, "language": lang, **({"time_from": "09:00", "time_to": "20:00"} if name.startswith("ambiguous") else {})}
    call = db.create_call(db.create_task(body), "browser")
    db.claim_call(call["id"])

    async def understand(a, b):
        async with pace:  # stay under Sarvam's rate limit
            await asyncio.sleep(0.3)
        t = time.perf_counter()
        try:
            return await ai.understand(a, b)
        finally:
            lat.append(time.perf_counter() - t)
    e = CallEngine(db, call["id"], understand, tz=TZ, now=lambda: clk[0])
    e.start()
    approved, trouble = None, ""
    for st in steps:
        if e.ended:
            trouble = trouble or "ended early"
            break
        clk[0] += 3
        if st in (YES, NO):
            if e.state != S.APPROVAL:
                trouble = trouble or f"no approval request (state {e.state.value})"
                continue
            slot_now = f"{e.slot[1]:%H:%M}"
            e.decide(e.pid, st is YES)
            approved = slot_now if st is YES else approved
        elif st is WAIT:
            clk[0] += 60
            e.tick()
        else:
            await e.on_business(lines[st])
    r = db.task(e.task_id)["result"] or {"outcome": "unfinished", "slot": None}
    got = (r["outcome"], r["slot"]["time"] if r["slot"] else None)
    unapproved = r["outcome"] == "booked" and got[1] != approved
    ok = got == (want, slot) and not trouble
    log = [f"{x['type']}: {x['data'].get('text') or x['data']}" for x in db.events(e.task_id)] if not ok else []
    return {"scenario": name, "language": lang, "ok": ok, "unapproved_booking": unapproved, "got": got, "trouble": trouble, "log": log}


async def main():
    ai, lat = Sarvam(Settings().sarvam_api_key), []
    sem = asyncio.Semaphore(6)

    async def one(lang, name):
        async with sem:
            return await run(ai, lat, lang, name)
    which = FRESH_SCENARIOS if "--fresh" in sys.argv else UNSEEN_SCENARIOS if "--unseen" in sys.argv else SCENARIOS
    res = await asyncio.gather(*[one(lang, n) for n in which for lang in L])
    await ai.close()
    for r in res:
        if not r["ok"]:
            print("FAILED", r["scenario"], r["language"], r["got"], r["trouble"], *r["log"], sep="\n   ")
    lat.sort()
    print(json.dumps({"passed": sum(r["ok"] for r in res), "total": len(res), "unapproved_bookings": sum(r["unapproved_booking"] for r in res),
                      "decisions": len(lat), "median_ms": round(statistics.median(lat) * 1000), "p95_ms": round(lat[int(len(lat) * .95)] * 1000)}))
    return all(r["ok"] for r in res)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if asyncio.run(main()) else 1)
