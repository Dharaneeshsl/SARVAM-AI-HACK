"""Finds appointment dates and times in spoken Tamil, Hindi and English.

Deterministic on purpose: a wrong time is the worst silent failure this product
can have, so no model decides what "saade gyarah" means. When a time could be
morning or evening, the result says so and the agent asks.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, time, timedelta

HOURS = {
    1: "one ek onnu ondru oru एक ஒன்று ஒண்ணு ஒன்னு ஒரு",
    2: "two do rendu irandu दो இரண்டு ரெண்டு",
    3: "three teen moonu moondru तीन மூன்று மூணு",
    4: "four char chaar naalu naangu चार நான்கு நாலு",
    5: "five paanch panch anju ainthu पांच पाँच ஐந்து அஞ்சு",
    6: "six chhe chah cheh aaru छह छः छे ஆறு",
    7: "seven saat ezhu yezhu सात ஏழு",
    8: "eight aath ettu आठ எட்டு",
    9: "nine nau ombathu onbadhu नौ ஒன்பது ஒம்பது",
    10: "ten das dus pathu patthu दस பத்து",
    11: "eleven gyarah gyaarah pathinonnu padhinonnu ग्यारह பதினொன்று பதினொன்னு பதினோரு பதினொரு பதினொண்ணு",
    12: "twelve barah baarah pannendu pannirendu बारह பன்னிரண்டு பன்னெண்டு",
}
WORD_HOUR = {w: h for h, ws in HOURS.items() for w in ws.split()}

# Tamil joins the fraction to the hour: "pathinonnarai" is 11:30.
EMPHATIC = set()  # "pannende": 12 plus a fraction still to come
TAMIL_STEMS = {
    1: "onn ஒன்ற ஒண்ண ஒன்ன", 2: "rend irand இரண்ட ரெண்ட", 3: "moon moondr மூன்ற மூண",
    4: "naal நால நான்க", 5: "anj ainth ஐந்த அஞ்ச", 6: "aar ஆற", 7: "ezh yezh ஏழ",
    8: "ett எட்ட", 9: "ombath ஒன்பத ஒம்பத", 10: "path patth பத்த",
    11: "pathinonn padhinonn பதினொன்ற பதினொன்ன பதினொண்ண", 12: "pannend பன்னிரண்ட பன்னெண்ட",
}
for _h, _stems in TAMIL_STEMS.items():
    for _s in _stems.split():
        _latin = _s.isascii()
        for _suffix, _m in ((("arai", 30), ("ekaal", 15), ("emukkaal", 45)) if _latin
                            else (("ரை", 30), ("ே கால்".replace(" ", ""), 15), ("ே முக்கால்".replace(" ", ""), 45))):
            WORD_HOUR[_s + _suffix] = (_h, _m)
        WORD_HOUR[_s + ("e" if _latin else "ே")] = _h  # "pathinonne kaal", said as two words
        EMPHATIC.add(_s + ("e" if _latin else "ே"))
AFTER_HOUR = {"kaal": 15, "கால்": 15, "mukkaal": 45, "முக்கால்": 45, "arai": 30, "அரை": 30}

TENS = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
MINUTES = {w: m for m, ws in {
    5: "paanch पांच पाँच ஐந்து அஞ்சு", 10: "ten das दस பத்து", 15: "fifteen pandrah पंद्रह पन्द्रह பதினைந்து பதினஞ்சு",
    20: "twenty bees बीस இருபது", 25: "pachees पच्चीस இருபத்தைந்து இருபத்தஞ்சு", 30: "thirty tees तीस முப்பது",
    35: "paintees पैंतीस முப்பத்தைந்து முப்பத்தஞ்சு", 40: "forty chalis चालीस நாற்பது",
    45: "paintalis पैंतालीस நாற்பத்தைந்து நாற்பத்தஞ்சு", 50: "fifty pachas पचास ஐம்பது", 55: "pachpan पचपन ஐம்பத்தைந்து ஐம்பத்தஞ்சு",
}.items() for w in ws.split()}
PAST_HOUR = "bajkar bajke बजकर बजके மணி mani".split()  # "gyarah bajkar pandrah minute"

AM = "am a.m a.m. morning subah savere kaalai kaalaila காலை காலையில் காலையில காலைல மார்னிங் सुबह सवेरे मॉर्निंग".split()
PM = ("pm p.m p.m. afternoon evening night noon dopahar shaam sham raat madhiyam maalai saayangaalam "
      "iravu दोपहर शाम रात इवनिंग नाइट மதியம் மத்தியானம் மாலை மாலையில் மாலையில "
      "சாயங்காலம் சாயந்திரம் சாயங்காலத்துல ஈவ்னிங் நைட் இரவு ராத்திரி").split()
CLOCK = "baje bajay mani manikku oclock o'clock बजे மணி மணிக்கு மணிக்கே மணிலிருந்து க்கு".split()

WEEKDAYS = {
    0: "monday mon somvar somwar thingal सोमवार திங்கள் திங்கட்கிழமை திங்கள்கிழமை",
    1: "tuesday tue mangalvar mangalwar sevvai मंगलवार செவ்வாய் செவ்வாய்க்கிழமை",
    2: "wednesday wed budhvar budhwar budhan बुधवार புதன் புதன்கிழமை",
    3: "thursday thu guruvar guruwar vyazhan गुरुवार बृहस्पतिवार வியாழன் வியாழக்கிழமை",
    4: "friday fri shukravar shukrawar velli शुक्रवार வெள்ளி வெள்ளிக்கிழமை",
    5: "saturday sat shanivar shaniwar sani शनिवार சனி சனிக்கிழமை",
    6: "sunday sun ravivar raviwar itwar nyayiru रविवार इतवार ஞாயிறு ஞாயிற்றுக்கிழமை",
}
WORD_DAY = {w: d for d, ws in WEEKDAYS.items() for w in ws.split()}
RELATIVE = {
    0: "today aaj innaikku inniki आज இன்று இன்னைக்கு இன்னிக்கு",
    1: "tomorrow kal naalaikku nalaikku naalaiku कल நாளை நாளைக்கு",
    2: "parso parson परसों நாளன்னைக்கு",
}
WORD_REL = {w: n for n, ws in RELATIVE.items() for w in ws.split()}
MONTHS = {
    1: "january jan जनवरी ஜனவரி", 2: "february feb फरवरी பிப்ரவரி", 3: "march mar मार्च மார்ச்",
    4: "april apr अप्रैल ஏப்ரல்", 5: "may मई மே", 6: "june jun जून ஜூன்", 7: "july jul जुलाई ஜூலை",
    8: "august aug अगस्त ஆகஸ்ட்", 9: "september sep sept सितंबर செப்டம்பர்",
    10: "october oct अक्टूबर அக்டோபர்", 11: "november nov नवंबर நவம்பர்", 12: "december dec दिसंबर டிசம்பர்",
}
WORD_MONTH = {w: m for m, ws in MONTHS.items() for w in ws.split()}
DATE_WORDS = "tarikh tareekh तारीख தேதி தேதிக்கு".split()
SKIP_AFTER_NUMBER = ("minute minutes min mins मिनट நிமிஷம் நிமிடம் day days din दिन நாள் rupees rupaye रुपये ரூபாய் "
                     "hour hours ghante घंटे மணிநேரம் people log").split()


# Spoken Tamil glues small words to the end: "மணிக்குன்னு" is "மணிக்கு" + "that".
ENDINGS = {"ுக்குள்ள": "்", "ுக்கு": "்", "க்குள்ள": "", "க்கு": "", "ுன்னு": "்", "ன்னு": "", "னு": "", "ங்க": "", "தான்": "",
           "யில": "", "ல": "", "ே": "", "ா": "்"}
KNOWN = {*WORD_HOUR, *AFTER_HOUR, *MINUTES, *AM, *PM, *CLOCK, *WORD_DAY, *WORD_REL, *WORD_MONTH, *DATE_WORDS, *SKIP_AFTER_NUMBER}


def _split_endings(tok: str) -> list[str]:
    todo = [(tok, False)]
    while todo:
        base, at = todo.pop(0)
        if base in KNOWN:
            return [base, "மணிக்கு"] if at and (base in WORD_HOUR or base in AFTER_HOUR) else [base]
        todo += [(base[: -len(e)] + r, at or "க்கு" in e) for e, r in ENDINGS.items() if base.endswith(e) and len(base) > len(e)]
    return [tok]


@dataclass
class Parsed:
    times: list[time] = field(default_factory=list)  # certain
    unclear_hours: list[tuple[int, int]] = field(default_factory=list)  # morning or evening?
    dates: list[date] = field(default_factory=list)
    meridiem: str | None = None


def _normalise(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)
    text = re.sub(r"(\d{1,2})\s*[:.]\s*(\d{2})(?!\d)", r"\1:\2", text)
    text = re.sub(r"\b([ap])\.?\s?m\b\.?", r"\1m", text)
    text = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1 ordinalmark", text)
    text = re.sub(r"(\d)([^\d\s:])", r"\1 \2", text)
    toks = [t for t in re.split(r"[\s,;!?()\"“”।\-–/…]+|(?<!\d)[.:]|[.:](?!\d)", text) if t]
    return [p for t in toks for p in _split_endings(t)]


def _resolve(hour: int, minute: int, mer: str | None) -> time | None:
    """24-hour time, or None when morning and evening are both plausible."""
    if hour > 12 or hour == 0:
        return time(hour, minute)
    if mer == "am":
        return time(hour % 12, minute)
    if mer == "pm":
        return time(hour % 12 + 12, minute)
    if hour in (9, 10, 11):
        return time(hour, minute)
    if hour == 12 or hour <= 5:
        return time(hour % 12 + 12, minute)
    return None  # 6, 7 and 8 happen in both halves of the day


def parse(text: str, today: date, prefer: list[date] | None = None, loose: bool | str = False) -> Parsed:
    """With loose, any hour-sized number is a time. Use it only on words known to describe one.

    loose="reply" is for a whole spoken reply, where "one" and "do" are usually ordinary words.
    """
    toks = _normalise(text)
    out = Parsed()
    used: set[int] = set()

    def nxt(i):
        return toks[i + 1] if i + 1 < len(toks) else ""

    def prv(i):
        return toks[i - 1] if i else ""

    def add_date(d):
        if d and d not in out.dates:
            out.dates.append(d)

    def day_of_month(day, month=None):
        for k in range(13):
            y, m = divmod(today.month - 1 + k, 12)
            if month and m + 1 != month:
                continue
            try:
                d = date(today.year + y, m + 1, day)
            except ValueError:
                continue
            if d >= today:
                return d
        return None

    for i, t in enumerate(toks):
        if t in WORD_REL:
            # "nahi" context aside, these words always point forward when booking.
            add_date(today + timedelta(days=WORD_REL[t] + (1 if t == "tomorrow" and prv(i) == "after" else 0)))
        elif t in WORD_DAY and not (t in ("sun", "sat", "mon", "wed") and len(toks) > 1 and nxt(i) == "down"):
            delta = (WORD_DAY[t] - today.weekday()) % 7
            options = [d for d in (prefer or []) if d.weekday() == WORD_DAY[t]]
            add_date(options[0] if options and prv(i) != "next" else today + timedelta(days=delta or 7 if prv(i) == "next" else delta))
        elif t in WORD_MONTH and (t != "may" or prv(i).isdigit() or nxt(i).isdigit() or prv(i) == "ordinalmark"):
            for j in (i - 1, i + 1, i - 2, i - 3):
                if 0 <= j < len(toks) and toks[j].isdigit() and 1 <= int(toks[j]) <= 31:
                    add_date(day_of_month(int(toks[j]), WORD_MONTH[t]))
                    used.add(j)
                    break
        elif t.isdigit() and 1 <= int(t) <= 31 and i not in used and nxt(i) in ("ordinalmark", *DATE_WORDS):
            if not any(w in WORD_MONTH for w in toks[i + 1 : i + 4]):
                add_date(day_of_month(int(t)))
            used.add(i)

    marks = [(i, "am" if t in AM else "pm") for i, t in enumerate(toks) if t in AM or t in PM]
    if marks and len({m for _, m in marks}) == 1:
        out.meridiem = marks[0][1]

    def mer_for(i):
        if not marks:
            return None
        if len({m for _, m in marks}) == 1:
            return marks[0][1]
        return min(marks, key=lambda m: abs(m[0] - i))[1]

    def minutes_at(k):
        """Minutes said after the hour, and how many words they took."""
        k0 = k
        if at(k) in PAST_HOUR:
            k += 1
        w, w2 = at(k), at(k + 1)
        if w == "oh" and WORD_HOUR.get(w2) in range(1, 10):
            m, k = WORD_HOUR[w2], k + 2
        elif w in TENS and w != "ten" and w2.isascii() and WORD_HOUR.get(w2) in range(1, 10):
            m, k = TENS[w] + WORD_HOUR[w2], k + 2
        elif w in MINUTES and (MINUTES[w] > 10 or k > k0 and at(k + 1) in SKIP_AFTER_NUMBER):
            m, k = MINUTES[w], k + 1
        elif w.isdigit() and len(w) == 2 and int(w) < 60 and k > k0 and at(k + 1) in SKIP_AFTER_NUMBER:
            m, k = int(w), k + 1
        else:
            return 0, 0
        if at(k) in SKIP_AFTER_NUMBER:
            if k0 + 1 >= k or at(k0) not in PAST_HOUR:
                return 0, -1  # "ten fifteen minutes" is a wait, not a time
            k += 1
        return m, k - k0

    def at(k):
        return toks[k] if 0 <= k < len(toks) else ""

    def add_time(i, hour, minute):
        got = _resolve(hour, minute, mer_for(i))
        if got is None:
            if (hour, minute) not in out.unclear_hours:
                out.unclear_hours.append((hour, minute))
        elif got not in out.times:
            out.times.append(got)

    i = 0
    while i < len(toks):
        t = toks[i]
        if i in used:
            i += 1
            continue
        if m := re.fullmatch(r"(\d{1,2}):(\d{2})", t):
            if int(m[1]) < 24 and int(m[2]) < 60:
                add_time(i, int(m[1]), int(m[2]))
            i += 1
            continue
        if t in ("dedh", "डेढ़", "डेढ़") and nxt(i) in CLOCK:
            add_time(i, 1, 30)
        elif t in ("dhai", "ढाई", "ढाई") and nxt(i) in CLOCK:
            add_time(i, 2, 30)
        elif t in ("sava", "सवा") and nxt(i) in CLOCK:
            add_time(i, 1, 15)
        elif t in ("paune", "पौने", "paun", "पौन") and nxt(i) in CLOCK:
            add_time(i, 12, 45)
        else:
            hour, minute, j = None, 0, i
            frac = {"saade": 30, "sadhe": 30, "साढ़े": 30, "साढ़े": 30, "sava": 15, "सवा": 15,
                    "paune": -15, "पौने": -15}.get(t)
            half_past = t in ("half", "quarter") and nxt(i) in ("past", "to")
            if frac is not None:
                j = i + 1
            elif half_past:
                frac = 30 if t == "half" else (15 if nxt(i) == "past" else -15)
                j = i + 2
            elif t in MINUTES and nxt(i) == "past":
                frac, j = MINUTES[t], i + 2
            elif t == "twenty" and nxt(i) == "to":
                frac, j = -20, i + 2
            if j < len(toks) and j not in used:
                w = toks[j]
                if w.isdigit() and int(w) < 24:
                    hour = int(w)
                elif w in WORD_HOUR:
                    v = WORD_HOUR[w]
                    hour, minute = v if isinstance(v, tuple) else (v, 0)
            if hour is not None:
                after, before = (toks[j + 1] if j + 1 < len(toks) else ""), prv(i)
                took = 0
                if frac is None and not minute:
                    if after in AFTER_HOUR:
                        minute, took = AFTER_HOUR[after], 1
                    else:
                        minute, took = minutes_at(j + 1)
                ordinary = loose == "reply" and (hour > 12 or prv(i) in TENS or w in ("one", "ek", "एक", "oru", "ஒரு", "do") and len(toks) > 2)
                marked = (loose and not ordinary) or (
                    after in CLOCK or after in AM or after in PM
                    or frac is not None or minute != 0
                    or before in ("at", "around", "by", "after", "from") or before in AM or before in PM
                    or (after == "in" and out.meridiem)
                )
                # "oru mani neram" is a duration, one hour, not one o'clock.
                duration = took < 0 or (w in EMPHATIC and not took and after not in CLOCK) or (after in SKIP_AFTER_NUMBER and not took) or (j + 2 < len(toks) and toks[j + 2] in ("நேரம்", "நேரத்துல", "neram"))
                if marked and not duration:
                    if frac is not None and frac < 0:
                        hour, minute = (hour - 1 or 12), 60 + frac
                    elif frac:
                        minute = frac
                    add_time(j, hour, minute)
                    i = j + 1 + took
                    continue
            if t in ("noon", "midday") and prv(i) not in ("after", "before"):
                out.times.append(time(12, 0)) if time(12, 0) not in out.times else None
        i += 1
    return out


PARTS = [  # part of day, usual hours
    ("morning subah savere kaalai kaalaila காலை காலையில் காலையில காலைல மார்னிங் सुबह सवेरे", (time(9), time(12))),
    ("afternoon noon dopahar madhiyam दोपहर மதியம் மத்தியானம்", (time(12), time(16))),
    ("evening shaam sham maalai saayangaalam शाम மாலை மாலையில் மாலையில சாயங்காலம் சாயந்திரம் ஈவ்னிங்", (time(16), time(20))),
    ("night raat iravu रात இரவு நைட் ராத்திரி", (time(18), time(22))),
]
BEFORE = "before by until till pehle tak पहले तक முன்னாடி முன் முன்பு உள்ள மணிக்குள்ள மணிக்குள் munnadi".split()


def parse_window(words: str) -> tuple[time | None, time | None]:
    """Turns "between 11 and 2" or "evening" into the times the user would accept."""
    toks = _normalise(words)
    p = parse(words, date.today(), loose=True)
    times = p.times + [time(h % 12 + 12, m) for h, m in p.unclear_hours]
    if len(times) >= 2:
        return min(times), max(times)
    if times:
        return (None, times[0]) if any(t in BEFORE for t in toks) else (times[0], None)
    for names, hours in PARTS:
        if any(t in names.split() for t in toks):
            return hours
    return None, None
