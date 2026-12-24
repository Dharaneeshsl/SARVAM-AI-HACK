from datetime import date, time

import pytest

from callpilot.timeparse import parse, parse_window

THU = date(2026, 12, 24)
SAT = date(2026, 12, 26)


@pytest.mark.parametrize("text,expected", [
    ("Saturday at 11:30", time(11, 30)), ("half past eleven", time(11, 30)), ("quarter to four", time(15, 45)),
    ("eleven thirty is free", time(11, 30)), ("come at 3 pm", time(15)), ("8 a.m. works", time(8)),
    ("7 in the evening", time(19)), ("at noon", time(12)), ("how about 5 o'clock", time(17)),
    ("शनिवार को साढ़े ग्यारह बजे", time(11, 30)), ("शनिवार को 11:30 बजे आ जाइए।", time(11, 30)),
    ("शाम 6 बजे", time(18)), ("सवा दस बजे", time(10, 15)), ("पौने चार बजे", time(15, 45)),
    ("डेढ़ बजे", time(13, 30)), ("ढाई बजे", time(14, 30)), ("saade gyarah baje", time(11, 30)),
    ("subah aath baje", time(8)), ("dhai baje", time(14, 30)), ("११ बजे", time(11)),
    ("சனிக்கிழமை 11:30 மணிக்கு வாங்க", time(11, 30)), ("பதினொன்றரை மணிக்கு", time(11, 30)),
    ("பத்தரை மணி", time(10, 30)), ("மாலை ஆறு மணிக்கு", time(18)), ("காலை எட்டு மணி", time(8)),
    ("pathu mani", time(10)), ("pathinonnarai mani", time(11, 30)), ("மதியம் 3 மணிக்கு", time(15)),
    ("ஒரு மணிக்கு வெச்சுக்கலாம்", time(13)), ("மாலையில ஆறு மணிக்கு", time(18)), ("காலையில எட்டு மணிக்கு", time(8)),
    ("शाम को सात बजे", time(19)), ("ஈவ்னிங் 7 மணிக்கு", time(19)),
    ("naalaikku naalu manikku", time(16)), ("ஒன்பதரை மணி", time(9, 30)),
])
def test_times(text, expected):
    got = parse(text, THU)
    assert got.times == [expected] and not got.unclear_hours


@pytest.mark.parametrize("text", ["come at six", "6 बजे", "ஆறு மணிக்கு வாங்க", "saat baje", "at 8"])
def test_morning_or_evening_is_never_guessed(text):
    got = parse(text, THU)
    assert not got.times and len(got.unclear_hours) == 1


@pytest.mark.parametrize("text", [
    "ஒரு மணி நேரம் ஆகும்", "2 மணி நேரம் ஆகும்", "एक घंटे लगेंगे", "ஒரு அப்பாயின்ட்மென்ட்", "wait two minutes", "एक मिनट रुकिए", "ஒரு நிமிஷம் இருங்க", "it costs 500 rupees", "do you have a file number",
    "the doctor has two patients", "call 9840950950", "it takes 2 hours", "one moment", "aap kya karna chahte hain",
])
def test_other_numbers_are_not_times(text):
    got = parse(text, THU)
    assert not got.times and not got.unclear_hours


@pytest.mark.parametrize("text,expected", [
    ("Saturday", SAT), ("शनिवार को", SAT), ("சனிக்கிழமை", SAT), ("tomorrow", date(2026, 12, 25)),
    ("कल", date(2026, 12, 25)), ("நாளைக்கு", date(2026, 12, 25)), ("परसों", SAT),
    ("day after tomorrow", SAT), ("on the 28th", date(2026, 12, 28)), ("3rd January", date(2027, 1, 3)),
    ("January 3", date(2027, 1, 3)), ("28 तारीख", date(2026, 12, 28)), ("28 தேதி", date(2026, 12, 28)),
    ("next Thursday", date(2026, 12, 31)), ("5 ஜனவரி", date(2027, 1, 5)),
])
def test_dates(text, expected):
    assert parse(text, THU).dates == [expected]


def test_date_number_is_not_also_a_time():
    got = parse("28th December at 4 pm", THU)
    assert got.dates == [date(2026, 12, 28)] and got.times == [time(16)]


def test_two_times():
    assert parse("9 am or 11:30", THU).times[0] == time(9)
    assert len(parse("morning 9 o'clock or evening 5 o'clock", THU).times) == 2


def test_weekday_prefers_requested_date():
    want = date(2027, 1, 2)
    assert parse("Saturday 11 am", THU, prefer=[want]).dates == [want]


@pytest.mark.parametrize("words,want", [
    ("between 11 and 2", (time(11), time(14))), ("10 से 1 के बीच", (time(10), time(13))), ("after 10 in the morning", (time(10), None)),
    ("காலை பத்து மணிக்கு மேல", (time(10), None)), ("before 5", (None, time(17))), ("evening", (time(16), time(20))),
    ("शाम", (time(16), time(20))), ("காலையில", (time(9), time(12))), ("6 to 8 pm", (time(18), time(20))), ("", (None, None)),
    ("5 बजे से पहले", (None, time(17))),
])
def test_wanted_window(words, want):
    assert parse_window(words) == want


@pytest.mark.parametrize("text,expected", [
    ("eleven forty", time(11, 40)), ("eleven forty five", time(11, 45)), ("ten twenty is free", time(10, 20)), ("eleven oh five", time(11, 5)),
    ("twenty past eleven", time(11, 20)), ("twenty to twelve", time(11, 40)), ("half past ten", time(10, 30)),
    ("பதினொன்னே கால் மணிக்கு", time(11, 15)), ("பன்னெண்டே கால்னு சொன்னேன்", time(12, 15)), ("பன்னெண்டே முக்கால்", time(12, 45)),
    ("பத்தே முக்கால் மணி", time(10, 45)), ("பத்துக்கு வாங்க", time(10)), ("பதினொன்றரைக்கு வாங்க", time(11, 30)),
    ("பத்து மணிக்குன்னு சொன்னேன்", time(10)), ("பதினொரு மணி முப்பது நிமிஷம்", time(11, 30)), ("pathinonne kaal", time(11, 15)),
    ("ग्यारह बजकर पंद्रह मिनट", time(11, 15)), ("ग्यारह पैंतालीस", time(11, 45)), ("सवा बजे", time(13, 15)), ("पौन बजे", time(12, 45)),
    ("पौने एक बजे", time(12, 45)), ("सवा बारह", time(12, 15)),
])
def test_spoken_minutes(text, expected):
    got = parse(text, THU)
    assert got.times == [expected] and not got.unclear_hours


@pytest.mark.parametrize("text", ["give me ten fifteen minutes", "ten minutes", "that one is free", "we do have it", "கால் பண்ணுங்க", "பத்து நிமிஷம்"])
def test_ordinary_words_are_not_times_even_in_an_offer(text):
    got = parse(text, THU, loose="reply")
    assert not got.times and not got.unclear_hours


@pytest.mark.parametrize("text,expected", [("we can do eleven", time(11)), ("ten is fine", time(10)), ("Eleven.", time(11)), ("one", time(13))])
def test_bare_hour_in_an_offer(text, expected):
    assert parse(text, THU, loose="reply").times == [expected]


TA = {9: "ஒன்பது ஒன்பத", 10: "பத்து பத்த", 11: "பதினொன்னு பதினொன்ன", 12: "பன்னெண்டு பன்னெண்ட", 1: "ஒன்னு ஒன்ன", 2: "ரெண்டு ரெண்ட", 3: "மூணு மூண", 4: "நாலு நால", 5: "அஞ்சு அஞ்ச"}
TA_CASES = [(f"{form}{end}", h, m) for h, ws in TA.items() for word, stem in [ws.split()] for form, m in (
    (word, 0), (stem + "ரை", 30), (stem + "ே கால்", 15), (stem + "ேகால்", 15), (stem + "ே முக்கால்", 45), (stem + "ேமுக்கால்", 45))
    for end in (" மணிக்கு", " மணிக்குன்னு", "க்கு வாங்க", "ுக்கு வர முடியுமா")
    if (end == "ுக்கு வர முடியுமா") == (form.endswith("கால்") and end[0] not in " ")]
HI = {9: "नौ", 10: "दस", 11: "ग्यारह", 12: "बारह", 1: "एक", 2: "दो", 3: "तीन", 4: "चार", 5: "पाँच"}
HI_CASES = [(f"{pre}{w}{end}", (h - 2) % 12 + 1 if m == 45 else h, m) for h, w in HI.items()
            for pre, m in (("", 0), ("सवा ", 15), ("साढ़े ", 30), ("पौने ", 45)) for end in (" बजे", " बजे आ जाइए", " बजे का समय")]


@pytest.mark.parametrize("text,h,m", TA_CASES + HI_CASES)
def test_every_hour_fraction_and_ending(text, h, m):
    text = text.replace("்ுக்கு", "ுக்கு")  # the way the ending joins on in writing
    if h == 8:
        assert parse(text, THU).unclear_hours == [(8, m)]  # "paune nau" is 8:45, morning or evening
    else:
        assert parse(text, THU).times == [time(h if h >= 9 else h + 12, m)]


@pytest.mark.parametrize("text", ["பன்னெண்டே", "பன்னெண்டே ஏதோ"])
def test_an_unfinished_fraction_is_not_rounded_to_the_hour(text):
    assert not parse(text, THU, loose="reply").times
