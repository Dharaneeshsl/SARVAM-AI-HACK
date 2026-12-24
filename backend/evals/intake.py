"""Checks that a spoken request becomes the right draft, with nothing invented. Uses live Sarvam APIs.

    python -m evals.intake
"""

import asyncio
import sys
from datetime import date

from callpilot.config import Settings
from callpilot.sarvam import Sarvam

THU = date(2026, 12, 24)
SAT, FRI = "2026-12-26", "2026-12-25"
N = None
# text, (kind, current_date, current_time, date_from, date_to, time_from, time_to)
CASES = [
    ("Move my dentist appointment at City Dental to Saturday, after 10 in the morning", ("reschedule", N, N, SAT, SAT, "10:00", ...)),
    ("என் டென்டல் அப்பாயின்ட்மென்ட்டை சனிக்கிழமை காலை பத்து மணிக்கு மேல மாத்தணும், சிட்டி டென்டல் கிளினிக்ல.", ("reschedule", N, N, SAT, SAT, "10:00", ...)),
    ("मेरा डेंटिस्ट का अपॉइंटमेंट कल शाम पाँच बजे का है, उसे शनिवार को 10 से 1 के बीच करवा दो", ("reschedule", FRI, "17:00", SAT, SAT, "10:00", "13:00")),
    ("Book a haircut at Green Salon tomorrow evening", ("book", N, N, FRI, FRI, "16:00", "20:00")),
    ("Book a bike service at Sri Murugan Motors, call 98765 43210", ("book", N, N, N, N, N, N)),
    ("My eye checkup is on Friday at 4 pm. Shift it to Saturday between 11 and 2.", ("reschedule", FRI, "16:00", SAT, SAT, "11:00", "14:00")),
    ("நாளைக்கு சாயங்காலம் கண் டாக்டர் அப்பாயின்ட்மென்ட் புக் பண்ணு", ("book", N, N, FRI, FRI, "16:00", "20:00")),
    ("शनिवार को दाँतों की सफ़ाई के लिए अपॉइंटमेंट बुक करो", ("book", N, N, SAT, SAT, N, N)),
    ("Order a pizza for me", ("unsupported", ..., ..., ..., ..., ..., ...)),
]
KEYS = ("kind", "current_date", "current_time", "date_from", "date_to", "time_from", "time_to")


async def main():
    ai = Sarvam(Settings().sarvam_api_key)
    got = await asyncio.gather(*[ai.extract_task(t, THU) for t, _ in CASES], return_exceptions=True)
    await ai.close()
    good = 0
    for (text, want), g in zip(CASES, got):
        bad = [f"{g}"] if isinstance(g, Exception) else [f"{k}: wanted {w}, got {g[k]}" for k, w in zip(KEYS, want) if w is not ... and g[k] != w]
        good += not bad
        print("ok  " if not bad else "FAIL", text, "" if isinstance(g, Exception) else (g["business"], g["phone"], g["service"]), *bad, sep="\n      " if bad else " | ")
    print(f"{good}/{len(CASES)}")
    return good == len(CASES)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if asyncio.run(asyncio.wait_for(main(), 90)) else 1)
