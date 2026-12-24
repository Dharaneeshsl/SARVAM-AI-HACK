"""Everything the agent can say to a business. No model writes these sentences."""

from datetime import date, time

DAYS = {
    "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
    "hi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split(),
    "ta": "திங்கட்கிழமை செவ்வாய்க்கிழமை புதன்கிழமை வியாழக்கிழமை வெள்ளிக்கிழமை சனிக்கிழமை ஞாயிற்றுக்கிழமை".split(),
}
MONTHS = {
    "en": "January February March April May June July August September October November December".split(),
    "hi": "जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split(),
    "ta": "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்".split(),
}


def say_date(d: date, lang: str) -> str:
    return f"{DAYS[lang][d.weekday()]}, {d.day} {MONTHS[lang][d.month - 1]}"


def say_time(t: time, lang: str) -> str:
    h12 = t.hour % 12 or 12
    clock = f"{h12}:{t.minute:02d}" if t.minute else str(h12)
    part = 0 if t.hour < 12 else 1 if t.hour < 16 else 2 if t.hour < 20 else 3
    if lang == "en":
        return f"{h12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"
    if lang == "hi":
        return f"{('सुबह', 'दोपहर', 'शाम', 'रात')[part]} {clock} बजे"
    return f"{('காலை', 'மதியம்', 'மாலை', 'இரவு')[part]} {clock} மணி"


P = {
    "en": {
        "open_reschedule": "Hello. I'm CallPilot, an AI assistant calling for {user}. This call is being transcribed. {user} would like to move their {service} appointment{current}. Do you have a time {window}?",
        "open_book": "Hello. I'm CallPilot, an AI assistant calling for {user}. This call is being transcribed. {user} would like to book a {service} appointment. Do you have a time {window}?",
        "current": ", which is on {slot}",
        "ask": "Which time do you have {window}?",
        "ask_day": "Which day is that?",
        "ask_time": "What time on {date}?",
        "ask_half": "Is {hour} in the morning or in the evening?",
        "readback": "Let me check I have that right: {slot}. Is that correct?",
        "counter": "{user} was hoping for a time {window}. Is anything free then?",
        "nearest": "I see. What is the nearest time you have?",
        "not_that": "Sorry, that time doesn't work for {user}. Is there another time?",
        "past": "Sorry, that time has already passed. Which time is available?",
        "hold": "Thank you. Please hold for a moment while I check with {user}.",
        "still": "Thank you for waiting. I'm still checking.",
        "confirm": "{user} has agreed to {slot}. Please book it. Is it booked now?",
        "done": "Thank you. {slot} is booked for {user}. Goodbye.",
        "changed": "I can't accept a different time without checking first.",
        "retry": "Sorry, I didn't get that.",
        "wait": "Sure, I'll wait.",
        "hello": "Hello, can you hear me?",
        "timeout": "Sorry, I couldn't reach {user} just now. Please don't book anything yet. We'll call back. Thank you, goodbye.",
        "no_slots": "Alright. I'll let {user} know. Thank you, goodbye.",
        "bye": "Alright, thank you for your time. Goodbye.",
        "wrong": "Sorry to have troubled you. Goodbye.",
        "unverified": "I'm not sure whether that was booked. {user} will check with you. Thank you, goodbye.",
        "ask_user": "Let me check that with {user}. One moment, please.",
        "no_answer": "I don't have that detail right now. Can we carry on without it?",
        "relay": "{user} says: {answer}",
        "q_who": "I'm an AI assistant calling for {user}.",
        "q_name": "The name is {user}.",
        "q_phone": "The contact number is {callback}.",
        "q_when": "{user} would like a time {window}.",
        "q_current": "The current appointment is on {slot}.",
        "q_service": "It is for {service}.",
        "range": "between {a} and {b}", "on": "on {d}", "dates": "from {a} to {b}",
    },
    "hi": {
        "open_reschedule": "नमस्ते। मैं कॉल पायलट हूँ, {user} की ओर से बात कर रहा एक एआई असिस्टेंट। यह बातचीत लिखी जा रही है। {user} अपना {service} का अपॉइंटमेंट बदलना चाहते हैं{current}। क्या {window} कोई समय मिल सकता है?",
        "open_book": "नमस्ते। मैं कॉल पायलट हूँ, {user} की ओर से बात कर रहा एक एआई असिस्टेंट। यह बातचीत लिखी जा रही है। {user} को {service} के लिए अपॉइंटमेंट चाहिए। क्या {window} कोई समय मिल सकता है?",
        "current": ", जो अभी {slot} का है",
        "ask": "{window} आपके पास कौन सा समय है?",
        "ask_day": "यह किस दिन का समय है?",
        "ask_time": "{date} को कितने बजे?",
        "ask_half": "{hour} बजे सुबह या शाम?",
        "readback": "एक बार दोहरा दूँ: {slot}। क्या यह सही है?",
        "counter": "{user} को {window} का समय चाहिए था। क्या उस समय कुछ खाली है?",
        "nearest": "अच्छा। सबसे नज़दीकी समय कौन सा है?",
        "not_that": "माफ़ कीजिए, यह समय {user} के लिए ठीक नहीं है। क्या कोई और समय है?",
        "past": "माफ़ कीजिए, वह समय निकल चुका है। कौन सा समय खाली है?",
        "hold": "धन्यवाद। एक मिनट रुकिए, मैं {user} से पूछ लेता हूँ।",
        "still": "रुकने के लिए धन्यवाद। मैं अभी पूछ रहा हूँ।",
        "confirm": "{user} ने {slot} के लिए हाँ कह दिया है। कृपया इसे बुक कर दीजिए। क्या यह बुक हो गया?",
        "done": "धन्यवाद। {user} के लिए {slot} बुक हो गया है। नमस्ते।",
        "changed": "मैं बिना पूछे दूसरा समय स्वीकार नहीं कर सकता।",
        "retry": "माफ़ कीजिए, मैं समझ नहीं पाया।",
        "wait": "जी, मैं रुकता हूँ।",
        "hello": "हैलो, क्या आप मुझे सुन पा रहे हैं?",
        "timeout": "माफ़ कीजिए, अभी {user} से बात नहीं हो पाई। कृपया अभी कुछ बुक मत कीजिए। हम दोबारा कॉल करेंगे। धन्यवाद, नमस्ते।",
        "no_slots": "ठीक है, मैं {user} को बता दूँगा। धन्यवाद, नमस्ते।",
        "bye": "ठीक है, आपके समय के लिए धन्यवाद। नमस्ते।",
        "wrong": "माफ़ कीजिए, आपको परेशान किया। नमस्ते।",
        "unverified": "मुझे पक्का नहीं है कि बुकिंग हुई या नहीं। {user} आपसे पूछ लेंगे। धन्यवाद, नमस्ते।",
        "ask_user": "मैं {user} से पूछकर बताता हूँ। एक मिनट रुकिए।",
        "no_answer": "यह जानकारी अभी मेरे पास नहीं है। क्या हम इसके बिना आगे बढ़ सकते हैं?",
        "relay": "{user} का जवाब है: {answer}",
        "q_who": "मैं {user} की ओर से बात कर रहा एक एआई असिस्टेंट हूँ।",
        "q_name": "नाम {user} है।",
        "q_phone": "संपर्क नंबर {callback} है।",
        "q_when": "{user} को {window} का समय चाहिए।",
        "q_current": "अभी का अपॉइंटमेंट {slot} का है।",
        "q_service": "यह {service} के लिए है।",
        "range": "{a} से {b} के बीच", "on": "{d} को", "dates": "{a} से {b} तक",
    },
    "ta": {
        "open_reschedule": "வணக்கம். நான் கால் பைலட், {user} சார்பாக பேசும் ஒரு ஏஐ அசிஸ்டன்ட். இந்த உரையாடல் எழுத்தாக பதிவாகிறது. {user} அவங்க {service} அப்பாயின்ட்மென்ட்டை மாற்ற விரும்புறாங்க{current}. {window} ஏதாவது நேரம் கிடைக்குமா?",
        "open_book": "வணக்கம். நான் கால் பைலட், {user} சார்பாக பேசும் ஒரு ஏஐ அசிஸ்டன்ட். இந்த உரையாடல் எழுத்தாக பதிவாகிறது. {user} அவங்களுக்கு {service} அப்பாயின்ட்மென்ட் வேணும். {window} ஏதாவது நேரம் கிடைக்குமா?",
        "current": ", அது இப்போ {slot}க்கு இருக்கு",
        "ask": "{window} எந்த நேரம் கிடைக்கும்?",
        "ask_day": "அது எந்த நாள்?",
        "ask_time": "{date} எத்தனை மணிக்கு?",
        "ask_half": "{hour} மணி காலையிலா, மாலையிலா?",
        "readback": "ஒரு தடவை சரிபார்க்கிறேன்: {slot}. இது சரியா?",
        "counter": "{user} அவங்களுக்கு {window} நேரம் வேணும். அப்போ ஏதாவது காலியா இருக்கா?",
        "nearest": "சரிங்க. அதுக்கு பக்கத்துல எந்த நேரம் கிடைக்கும்?",
        "not_that": "மன்னிக்கணும், அந்த நேரம் {user} அவங்களுக்கு சரிப்படாது. வேற நேரம் இருக்கா?",
        "past": "மன்னிக்கணும், அந்த நேரம் முடிஞ்சிருச்சு. எந்த நேரம் கிடைக்கும்?",
        "hold": "நன்றி. ஒரு நிமிஷம் இருங்க, {user} கிட்ட கேட்டுட்டு சொல்றேன்.",
        "still": "காத்திருக்கிறதுக்கு நன்றி. இன்னும் கேட்டுட்டு இருக்கேன்.",
        "confirm": "{user} அவங்க {slot}க்கு சம்மதிச்சுட்டாங்க. தயவுசெய்து புக் பண்ணுங்க. புக் ஆயிடுச்சா?",
        "done": "நன்றி. {user} அவங்களுக்கு {slot}க்கு புக் ஆயிடுச்சு. வணக்கம்.",
        "changed": "கேட்காம வேற நேரத்தை என்னால ஏத்துக்க முடியாது.",
        "retry": "மன்னிக்கணும், எனக்கு புரியல.",
        "wait": "சரிங்க, நான் காத்திருக்கேன்.",
        "hello": "ஹலோ, நான் பேசுறது கேக்குதா?",
        "timeout": "மன்னிக்கணும், இப்போ {user} அவங்களை தொடர்பு கொள்ள முடியல. தயவுசெய்து இப்போ எதுவும் புக் பண்ண வேண்டாம். நாங்க திரும்ப கூப்பிடுறோம். நன்றி, வணக்கம்.",
        "no_slots": "சரிங்க, நான் {user} கிட்ட சொல்லிடுறேன். நன்றி, வணக்கம்.",
        "bye": "சரிங்க, உங்க நேரத்துக்கு நன்றி. வணக்கம்.",
        "wrong": "மன்னிக்கணும், தொந்தரவு பண்ணிட்டேன். வணக்கம்.",
        "unverified": "புக் ஆச்சான்னு எனக்கு உறுதியா தெரியல. {user} உங்ககிட்ட கேட்டுக்குவாங்க. நன்றி, வணக்கம்.",
        "ask_user": "{user} கிட்ட கேட்டுட்டு சொல்றேன். ஒரு நிமிஷம் இருங்க.",
        "no_answer": "அந்த விவரம் இப்போ என்கிட்ட இல்ல. அது இல்லாம தொடரலாமா?",
        "relay": "{user} சொல்ற பதில்: {answer}",
        "q_who": "நான் {user} சார்பாக பேசும் ஒரு ஏஐ அசிஸ்டன்ட்.",
        "q_name": "பேர் {user}.",
        "q_phone": "தொடர்பு எண் {callback}.",
        "q_when": "{user} அவங்களுக்கு {window} நேரம் வேணும்.",
        "q_current": "இப்போ இருக்கிற அப்பாயின்ட்மென்ட் {slot}.",
        "q_service": "இது {service}க்காக.",
        "range": "{a}லிருந்து {b}க்குள்ள", "on": "{d}", "dates": "{a} முதல் {b} வரை",
    },
}


def say_slot(d: date, t: time, lang: str) -> str:
    sep = {"en": " at ", "hi": ", ", "ta": ", "}[lang]
    return say_date(d, lang) + sep + say_time(t, lang)


def say_window(d1: date, d2: date, t1: time, t2: time, lang: str) -> str:
    p = P[lang]
    days = p["on"].format(d=say_date(d1, lang)) if d1 == d2 else p["dates"].format(a=say_date(d1, lang), b=say_date(d2, lang))
    if t1 <= time(6) and t2 >= time(22):
        return days
    return days + " " + p["range"].format(a=say_time(t1, lang), b=say_time(t2, lang))
