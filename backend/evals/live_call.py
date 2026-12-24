"""One complete voice call against live Sarvam speech services.

    python -m evals.live_call ta

Starts the real server and connects to it the way Twilio does (8 kHz mu-law over a
WebSocket). The business's lines are synthesised speech, so the app has to hear,
understand and answer them. No phone call is placed and Twilio is not contacted.
"""

import asyncio
import base64
import json
import socket
import statistics
import sys
import tempfile
import time
import wave
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import numpy as np
import uvicorn
import websockets

from callpilot import telephony
from callpilot.config import Settings
from callpilot.main import create_app

from .scenarios import L

VOICE = {"ta": "nila_ta_customer", "hi": "aparna_hi_customer", "en": "neha_en_customer"}
# "the user" approves in the app; everything else is spoken by the business
SCRIPT = {"en": ["offer", "yes", "APPROVE", "change", "yes", "REJECT", "other", "yes", "APPROVE", "booked"],
          "hi": ["offer", "yes", "APPROVE", "booked"], "ta": ["offer", "yes", "name", "APPROVE", "booked"]}


def ulaw(pcm: np.ndarray) -> bytes:
    x = pcm.astype(np.int32)
    sign = np.where(x < 0, 0x80, 0)
    x = np.minimum(np.abs(x), 32635) + 132
    exp = np.floor(np.log2(x)).astype(int) - 7
    return (~(sign | (exp << 4) | ((x >> (exp + 3)) & 0x0F)) & 0xFF).astype(np.uint8).tobytes()


def unlaw(b: bytes) -> np.ndarray:
    u = ~np.frombuffer(b, np.uint8).astype(np.int32) & 0xFF
    v = (((u & 0x0F) << 3) + 132 << ((u >> 4) & 7)) - 132
    return np.where(u & 0x80, -v, v).astype(np.int16)


async def main(lang: str, out: Path) -> bool:
    s = Settings()
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
    s.app_password, s.data_dir = "live-test-password", Path(tempfile.mkdtemp(dir=out))
    s.public_url, s.twilio_account_sid, s.twilio_auth_token, s.twilio_from_number = "https://live.test", "ACtest", "test", "+15550001111"
    s.call_hour_start, s.call_hour_end = 0, 24
    token = {}

    async def dial(_s, _phone, tok, **_):
        token["t"] = tok
        return "CAtest"
    telephony.dial = dial
    from pipecat.serializers.twilio import TwilioFrameSerializer

    async def no_hangup(self):
        token["hung_up"] = True
    assert hasattr(TwilioFrameSerializer, "_hang_up_call")
    TwilioFrameSerializer._hang_up_call = no_hangup

    async with httpx.AsyncClient(base_url="https://api.sarvam.ai", headers={"api-subscription-key": s.sarvam_api_key}, timeout=30) as c:
        async def synth(k):
            r = await c.post("/text-to-speech", json={"text": L[lang][k], "language_code": f"{lang}-IN", "model": "bulbul:v4-flash",
                                                      "speaker": VOICE[lang], "speech_sample_rate": 8000})
            r.raise_for_status()
            raw = base64.b64decode(r.json()["audios"][0])
            return k, np.frombuffer(raw[44:len(raw) - len(raw) % 2], np.int16)
        clips = dict(await asyncio.gather(*[synth(k) for k in {x for x in SCRIPT[lang] if x.islower()}]))

    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    app = create_app(s)
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    sat = datetime.now(s.tz).date()
    sat += timedelta(days=(5 - sat.weekday()) % 7 or 7)
    heard, bot_audio, last_audio, speech = [], [], [0.0], asyncio.Queue()
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=15) as api:
        (await api.post("/api/session", json={"password": s.app_password})).raise_for_status()
        api.cookies = httpx.Cookies({"callpilot_session": next(iter(api.cookies.jar)).value})
        r = await api.post("/api/tasks", json={
            "kind": "reschedule", "user_name": "Priya", "business": "City Dental", "phone": "+919800000001", "callback": "9800000002",
            "service": "dental", "language": lang, "date_from": str(sat), "date_to": str(sat), "time_from": "10:00", "time_to": "14:00"})
        r.raise_for_status()
        tid = r.json()["id"]
        (await api.post(f"/api/tasks/{tid}/call", json={"channel": "phone", "consent": True})).raise_for_status()
        async with websockets.connect(f"ws://127.0.0.1:{port}/ws/phone/{token['t']}") as ws:
            await ws.send(json.dumps({"event": "connected"}))
            await ws.send(json.dumps({"event": "start", "start": {"streamSid": "MZ1", "callSid": "CAtest"}}))

            async def microphone():
                buf, nxt = np.zeros(0, np.int16), time.perf_counter()
                while True:
                    if len(buf) < 160 and not speech.empty():
                        buf = np.concatenate([buf, speech.get_nowait()])
                    chunk, buf = buf[:160], buf[160:]
                    chunk = np.pad(chunk, (0, 160 - len(chunk)))
                    await ws.send(json.dumps({"event": "media", "streamSid": "MZ1", "media": {"payload": base64.b64encode(ulaw(chunk)).decode()}}))
                    nxt += 0.02
                    await asyncio.sleep(max(0, nxt - time.perf_counter()))

            async def earpiece():
                async for m in ws:
                    m = json.loads(m)
                    if m["event"] == "media":
                        a = unlaw(base64.b64decode(m["media"]["payload"]))
                        bot_audio.append(a)
                        if np.abs(a).max() > 200:
                            last_audio[0] = time.monotonic()
            mic, ear = asyncio.create_task(microphone()), asyncio.create_task(earpiece())

            async def agent_turn(after: int) -> int:
                """Waits for a new agent line to be spoken in full."""
                end = time.monotonic() + 25
                while time.monotonic() < end:
                    ev = [e for e in app.state.db.events(tid) if e["type"] == "agent" and e["id"] > after]
                    if ev and last_audio[0] > ev_seen.setdefault(ev[-1]["id"], time.monotonic()) and time.monotonic() - last_audio[0] > 0.9:
                        return ev[-1]["id"]
                    await asyncio.sleep(0.05)
                raise TimeoutError("the agent did not speak")
            ev_seen, n, problem = {}, 0, ""
            try:
                for step in SCRIPT[lang]:
                    if n == 0 or step:
                        n = await agent_turn(n)
                    if step.isupper():
                        p = app.state.db.one("SELECT * FROM proposals WHERE status='pending'")
                        r = await api.post(f"/api/tasks/{tid}/decision", json={"proposal_id": p["id"] if p else "none", "approve": step == "APPROVE"})
                        r.raise_for_status()
                    else:
                        speech.put_nowait(clips[step])
                await agent_turn(n)
            except Exception as e:
                problem = f"{type(e).__name__}: {e}"
            await asyncio.sleep(1)
            mic.cancel()
            ear.cancel()
    server.should_exit = True
    await serving
    res = app.state.db.task(tid)["result"]
    ms = []
    for e in app.state.db.events(tid):
        if e["type"] in ("agent", "business", "decision", "understood", "warning"):
            print(f"  {e['type']:<10}", e["data"].get("text") or e["data"])
        ms += [e["data"]["ms"]] if e["type"] == "latency" else []
    f = out / f"agent_{lang}.wav"
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
        w.writeframes(np.concatenate(bot_audio).tobytes() if bot_audio else b"")
    ok = bool(res and res["outcome"] == "booked" and res["slot"]["time"] == "11:30" and not problem)
    print(json.dumps({"language": lang, "ok": ok, "result": res, "problem": problem, "hung_up": token.get("hung_up", False),
                      "reply_ms": ms, "median_ms": statistics.median(ms) if ms else None}))
    return ok


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    where = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(tempfile.gettempdir())
    sys.exit(0 if asyncio.run(asyncio.wait_for(main(sys.argv[1], where), 180)) else 1)
